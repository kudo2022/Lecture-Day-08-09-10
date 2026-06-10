"""
Cleaning rules - raw export -> cleaned rows + quarantine.

Baseline Day 10 now loads source allowlists/version cutoffs from the contract so the
pipeline and docs stay aligned. The rules below are intentionally measurable:

1. Keep only registered source documents.
2. Normalize effective_date/exported_at to stable ISO forms.
3. Drop rows older than each document's contract cutoff.
4. Remove stale HR annual-leave content and stale refund windows.
5. Clean noisy markers and duplicate/repeated phrases before dedupe.
"""

from __future__ import annotations

import csv
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "contracts" / "data_contract.yaml"

DEFAULT_ALLOWED_DOC_IDS = (
    "policy_refund_v4",
    "sla_p1_2026",
    "it_helpdesk_faq",
    "hr_leave_policy",
    "access_control_sop",
)
DEFAULT_MIN_EFFECTIVE_DATES = {
    "policy_refund_v4": "2026-02-01",
    "sla_p1_2026": "2026-01-15",
    "it_helpdesk_faq": "2026-01-20",
    "hr_leave_policy": "2026-01-01",
    "access_control_sop": "2026-01-01",
}

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DMY_SLASH = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
_NOISY_PREFIXES = (
    "Nội dung không rõ ràng:",
    "!!!",
)
_TRAILING_NOTES = (
    "Chú ý: effective_date không đồng nhất giữa các nguồn.",
    "Ghi chú: bản sync cũ policy-v3 — lỗi migration.",
    "Ghi chú: bản sync cũ policy-v3 - lỗi migration.",
    "Nội dung có thể bị trùng do sync lại dữ liệu.",
)
_PHRASE_FIXES = (
    ("làm việc làm việc làm việc", "làm việc"),
    ("làm việc làm việc", "làm việc"),
)


def _load_contract_settings() -> Tuple[frozenset[str], Dict[str, str]]:
    allowed = frozenset(DEFAULT_ALLOWED_DOC_IDS)
    min_effective_dates = dict(DEFAULT_MIN_EFFECTIVE_DATES)
    if not CONTRACT_PATH.is_file():
        return allowed, min_effective_dates

    try:
        data = yaml.safe_load(CONTRACT_PATH.read_text(encoding="utf-8")) or {}
    except Exception:
        return allowed, min_effective_dates

    contract_allowed = data.get("allowed_doc_ids") or []
    if contract_allowed:
        allowed = frozenset(str(item).strip() for item in contract_allowed if str(item).strip())

    versioning = data.get("policy_versioning") or {}
    contract_min_dates = versioning.get("doc_min_effective_dates") or {}
    for doc_id, cutoff in contract_min_dates.items():
        if doc_id and cutoff:
            min_effective_dates[str(doc_id)] = str(cutoff)

    # Backward-compatible fallback with the older single-HR cutoff key.
    hr_cutoff = versioning.get("hr_leave_min_effective_date")
    if hr_cutoff:
        min_effective_dates["hr_leave_policy"] = str(hr_cutoff)

    return allowed, min_effective_dates


ALLOWED_DOC_IDS, DOC_MIN_EFFECTIVE_DATES = _load_contract_settings()


def _norm_text(s: str) -> str:
    return " ".join((s or "").strip().split()).lower()


def _stable_chunk_id(doc_id: str, effective_date: str, chunk_text: str) -> str:
    digest = hashlib.sha256(f"{doc_id}|{effective_date}|{chunk_text}".encode("utf-8")).hexdigest()[:16]
    return f"{doc_id}_{digest}"


def _normalize_effective_date(raw: str) -> Tuple[str, str]:
    s = (raw or "").strip()
    if not s:
        return "", "missing_effective_date"
    if _ISO_DATE.match(s):
        try:
            datetime.fromisoformat(s)
        except ValueError:
            return "", "invalid_effective_date_format"
        return s, ""
    match = _DMY_SLASH.match(s)
    if not match:
        return "", "invalid_effective_date_format"
    dd, mm, yyyy = match.groups()
    iso = f"{yyyy}-{mm}-{dd}"
    try:
        datetime.fromisoformat(iso)
    except ValueError:
        return "", "invalid_effective_date_format"
    return iso, ""


def _normalize_exported_at(raw: str) -> Tuple[str, str]:
    s = (raw or "").strip()
    if not s:
        return "", "missing_exported_at"
    candidate = s.replace("/", "-")
    if " " in candidate and "T" not in candidate:
        candidate = candidate.replace(" ", "T", 1)
    try:
        dt = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        return "", "invalid_exported_at_format"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z"), ""


def _collapse_repeated_sentences(text: str) -> str:
    parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()]
    if not parts:
        return ""
    deduped: List[str] = []
    for part in parts:
        if not deduped or part != deduped[-1]:
            deduped.append(part)
    return " ".join(deduped)


def _sanitize_chunk_text(text: str) -> str:
    cleaned = " ".join((text or "").strip().split())
    for prefix in _NOISY_PREFIXES:
        while cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
    for source, target in _PHRASE_FIXES:
        while source in cleaned:
            cleaned = cleaned.replace(source, target)
    for note in _TRAILING_NOTES:
        cleaned = cleaned.replace(note, "").strip()
    cleaned = _collapse_repeated_sentences(cleaned)
    return " ".join(cleaned.split())


def _is_stale_hr_annual_leave(text: str) -> bool:
    normalized = _norm_text(text)
    return "10 ngày phép năm" in normalized and "nghỉ ốm" not in normalized


def load_raw_csv(path: Path) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append({key: (value or "").strip() for key, value in row.items()})
    return rows


def clean_rows(
    rows: List[Dict[str, str]],
    *,
    apply_refund_window_fix: bool = True,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Return (cleaned, quarantine).

    The sequence intentionally mirrors the Day 10 storyline:
    source registration -> metadata normalization -> version control -> content cleanup -> dedupe.
    """
    quarantine: List[Dict[str, Any]] = []
    seen_text: set[tuple[str, str]] = set()
    cleaned: List[Dict[str, Any]] = []

    for raw in rows:
        doc_id = raw.get("doc_id", "")
        chunk_text = raw.get("chunk_text", "")
        effective_date_raw = raw.get("effective_date", "")
        exported_at_raw = raw.get("exported_at", "")

        if doc_id not in ALLOWED_DOC_IDS:
            quarantine.append({**raw, "reason": "unknown_doc_id"})
            continue

        effective_date, effective_err = _normalize_effective_date(effective_date_raw)
        if effective_err:
            quarantine.append({**raw, "reason": effective_err, "effective_date_raw": effective_date_raw})
            continue

        exported_at, exported_err = _normalize_exported_at(exported_at_raw)
        if exported_err:
            quarantine.append({**raw, "reason": exported_err, "exported_at_raw": exported_at_raw})
            continue

        min_effective_date = DOC_MIN_EFFECTIVE_DATES.get(doc_id)
        if min_effective_date and effective_date < min_effective_date:
            quarantine.append(
                {
                    **raw,
                    "reason": "stale_effective_date_before_contract",
                    "effective_date_normalized": effective_date,
                    "min_effective_date": min_effective_date,
                }
            )
            continue

        cleaned_text = _sanitize_chunk_text(chunk_text)
        if not cleaned_text:
            quarantine.append({**raw, "reason": "missing_chunk_text"})
            continue

        if doc_id == "hr_leave_policy" and _is_stale_hr_annual_leave(cleaned_text):
            quarantine.append(
                {
                    **raw,
                    "reason": "stale_hr_policy_content",
                    "effective_date_normalized": effective_date,
                }
            )
            continue

        if (
            not apply_refund_window_fix
            and doc_id == "policy_refund_v4"
            and "Yêu cầu được gửi trong vòng 7 ngày làm việc kể từ thời điểm xác nhận đơn hàng." in cleaned_text
        ):
            quarantine.append(
                {
                    **raw,
                    "reason": "inject_mode_refund_window_shadowed",
                    "effective_date_normalized": effective_date,
                }
            )
            continue

        if apply_refund_window_fix and doc_id == "policy_refund_v4" and "14 ngày làm việc" in cleaned_text:
            cleaned_text = cleaned_text.replace("14 ngày làm việc", "7 ngày làm việc")
            cleaned_text += " [cleaned: stale_refund_window]"

        dedupe_key = (doc_id, _norm_text(cleaned_text))
        if dedupe_key in seen_text:
            quarantine.append({**raw, "reason": "duplicate_chunk_text"})
            continue
        seen_text.add(dedupe_key)

        cleaned.append(
            {
                "chunk_id": _stable_chunk_id(doc_id, effective_date, cleaned_text),
                "doc_id": doc_id,
                "chunk_text": cleaned_text,
                "effective_date": effective_date,
                "exported_at": exported_at,
            }
        )

    return cleaned, quarantine


def write_cleaned_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("chunk_id,doc_id,chunk_text,effective_date,exported_at\n", encoding="utf-8")
        return
    fieldnames = ["chunk_id", "doc_id", "chunk_text", "effective_date", "exported_at"]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})


def write_quarantine_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("chunk_id,doc_id,chunk_text,effective_date,exported_at,reason\n", encoding="utf-8")
        return
    keys: List[str] = []
    seen_keys: set[str] = set()
    for row in rows:
        for key in row.keys():
            if key not in seen_keys:
                seen_keys.add(key)
                keys.append(key)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore", restval="")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
