#!/usr/bin/env python3
"""
Lab Day 10 - ETL entrypoint: ingest -> clean -> validate -> embed.

This pipeline keeps the raw export workflow from the lab, but adds better
observability so each run leaves enough evidence for grading and debugging.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from monitoring.freshness_check import check_manifest_freshness
from quality.expectations import run_expectations
from transform.cleaning_rules import clean_rows, load_raw_csv, write_cleaned_csv, write_quarantine_csv

load_dotenv()

ROOT = Path(__file__).resolve().parent
RAW_DEFAULT = ROOT / "data" / "raw" / "policy_export_dirty.csv"
ART = ROOT / "artifacts"
LOG_DIR = ART / "logs"
MAN_DIR = ART / "manifests"
QUAR_DIR = ART / "quarantine"
CLEAN_DIR = ART / "cleaned"


def _log(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def cmd_run(args: argparse.Namespace) -> int:
    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%MZ")
    raw_path = Path(args.raw)
    if not raw_path.is_file():
        print(f"ERROR: raw file not found: {raw_path}", file=sys.stderr)
        return 1

    log_path = LOG_DIR / f"run_{run_id.replace(':', '-')}.log"
    for path in (LOG_DIR, MAN_DIR, QUAR_DIR, CLEAN_DIR):
        path.mkdir(parents=True, exist_ok=True)

    def log(message: str) -> None:
        print(message)
        _log(log_path, message)

    rows = load_raw_csv(raw_path)
    raw_count = len(rows)
    log(f"run_id={run_id}")
    log(f"raw_records={raw_count}")

    cleaned, quarantine = clean_rows(
        rows,
        apply_refund_window_fix=not args.no_refund_fix,
    )
    cleaned_path = CLEAN_DIR / f"cleaned_{run_id.replace(':', '-')}.csv"
    quarantine_path = QUAR_DIR / f"quarantine_{run_id.replace(':', '-')}.csv"
    write_cleaned_csv(cleaned_path, cleaned)
    write_quarantine_csv(quarantine_path, quarantine)

    cleaned_doc_counts = Counter(row.get("doc_id", "") for row in cleaned)
    quarantine_reason_counts = Counter(row.get("reason", "") for row in quarantine)

    log(f"cleaned_records={len(cleaned)}")
    log(f"quarantine_records={len(quarantine)}")
    log(f"cleaned_doc_counts={json.dumps(dict(cleaned_doc_counts), ensure_ascii=False, sort_keys=True)}")
    log(f"quarantine_reason_counts={json.dumps(dict(quarantine_reason_counts), ensure_ascii=False, sort_keys=True)}")
    log(f"cleaned_csv={cleaned_path.relative_to(ROOT)}")
    log(f"quarantine_csv={quarantine_path.relative_to(ROOT)}")

    expectation_results, halt = run_expectations(cleaned)
    for result in expectation_results:
        sym = "OK" if result.passed else "FAIL"
        log(f"expectation[{result.name}] {sym} ({result.severity}) :: {result.detail}")
    if halt and not args.skip_validate:
        log("PIPELINE_HALT: expectation suite failed (halt).")
        return 2
    if halt and args.skip_validate:
        log("WARN: expectation failed but --skip-validate -> continue embed (Sprint 3 inject only).")

    embed_ok = cmd_embed_internal(
        cleaned_path,
        run_id=run_id,
        log=log,
    )
    if not embed_ok:
        return 3

    latest_exported = max((row.get("exported_at") or "" for row in cleaned), default="")
    manifest = {
        "run_id": run_id,
        "run_timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "raw_path": str(raw_path.relative_to(ROOT)),
        "raw_records": raw_count,
        "cleaned_records": len(cleaned),
        "quarantine_records": len(quarantine),
        "cleaned_doc_counts": dict(cleaned_doc_counts),
        "quarantine_reason_counts": dict(quarantine_reason_counts),
        "latest_exported_at": latest_exported,
        "no_refund_fix": bool(args.no_refund_fix),
        "skipped_validate": bool(args.skip_validate and halt),
        "cleaned_csv": str(cleaned_path.relative_to(ROOT)),
        "quarantine_csv": str(quarantine_path.relative_to(ROOT)),
        "chroma_path": os.environ.get("CHROMA_DB_PATH", "./chroma_db"),
        "chroma_collection": os.environ.get("CHROMA_COLLECTION", "day10_kb"),
        "expectations": [
            {
                "name": result.name,
                "passed": result.passed,
                "severity": result.severity,
                "detail": result.detail,
            }
            for result in expectation_results
        ],
    }
    manifest_path = MAN_DIR / f"manifest_{run_id.replace(':', '-')}.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"manifest_written={manifest_path.relative_to(ROOT)}")

    status, detail = check_manifest_freshness(
        manifest_path,
        sla_hours=float(os.environ.get("FRESHNESS_SLA_HOURS", "24")),
    )
    log(f"freshness_check={status} {json.dumps(detail, ensure_ascii=False)}")
    log("PIPELINE_OK")
    return 0


def cmd_embed_internal(cleaned_csv: Path, *, run_id: str, log) -> bool:
    try:
        import chromadb
        from chromadb.utils import embedding_functions
    except ImportError:
        log("ERROR: chromadb missing. Run pip install -r requirements.txt")
        return False

    db_path = os.environ.get("CHROMA_DB_PATH", str(ROOT / "chroma_db"))
    collection_name = os.environ.get("CHROMA_COLLECTION", "day10_kb")
    model_name = os.environ.get("EMBEDDING_MODEL", "all-MiniLM-L6-v2")

    rows = load_raw_csv(cleaned_csv)
    if not rows:
        log("WARN: cleaned CSV empty - skip embed.")
        return True

    client = chromadb.PersistentClient(path=db_path)
    emb = embedding_functions.SentenceTransformerEmbeddingFunction(model_name=model_name)
    col = client.get_or_create_collection(name=collection_name, embedding_function=emb)

    ids = [row["chunk_id"] for row in rows]
    try:
        prev = col.get(include=[])
        prev_ids = set(prev.get("ids") or [])
        drop = sorted(prev_ids - set(ids))
        if drop:
            col.delete(ids=drop)
            log(f"embed_prune_removed={len(drop)}")
    except Exception as exc:
        log(f"WARN: embed prune skipped: {exc}")

    documents = [row["chunk_text"] for row in rows]
    metadatas = [
        {
            "doc_id": row.get("doc_id", ""),
            "effective_date": row.get("effective_date", ""),
            "exported_at": row.get("exported_at", ""),
            "run_id": run_id,
        }
        for row in rows
    ]
    col.upsert(ids=ids, documents=documents, metadatas=metadatas)
    log(f"embed_upsert count={len(ids)} collection={collection_name}")
    return True


def cmd_freshness(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest)
    if not manifest_path.is_file():
        print(f"manifest not found: {manifest_path}", file=sys.stderr)
        return 1
    sla_hours = float(os.environ.get("FRESHNESS_SLA_HOURS", "24"))
    status, detail = check_manifest_freshness(manifest_path, sla_hours=sla_hours)
    print(status, json.dumps(detail, ensure_ascii=False))
    return 0 if status != "FAIL" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Day 10 ETL pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="ingest -> clean -> validate -> embed")
    p_run.add_argument("--raw", default=str(RAW_DEFAULT), help="Path to the raw CSV export")
    p_run.add_argument("--run-id", default="", help="Optional run ID (default: UTC timestamp)")
    p_run.add_argument(
        "--no-refund-fix",
        action="store_true",
        help="Skip the 14-day -> 7-day refund cleanup (for Sprint 3 inject).",
    )
    p_run.add_argument(
        "--skip-validate",
        action="store_true",
        help="Continue to embed even if halt-level expectations fail.",
    )
    p_run.set_defaults(func=cmd_run)

    p_freshness = sub.add_parser("freshness", help="Read a manifest and check freshness SLA")
    p_freshness.add_argument("--manifest", required=True)
    p_freshness.set_defaults(func=cmd_freshness)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
