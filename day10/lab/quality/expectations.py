"""
Expectation suite for Day 10.

The lab does not require Great Expectations specifically; these checks act like
data-quality unit tests with clear halt/warn behavior.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from transform.cleaning_rules import ALLOWED_DOC_IDS


@dataclass
class ExpectationResult:
    name: str
    passed: bool
    severity: str  # "warn" | "halt"
    detail: str


def run_expectations(cleaned_rows: List[Dict[str, Any]]) -> Tuple[List[ExpectationResult], bool]:
    """
    Return (results, should_halt).

    should_halt = True if any halt-severity expectation fails.
    """
    results: List[ExpectationResult] = []

    ok = len(cleaned_rows) >= 1
    results.append(
        ExpectationResult(
            "min_one_row",
            ok,
            "halt",
            f"cleaned_rows={len(cleaned_rows)}",
        )
    )

    bad_doc = [row for row in cleaned_rows if not (row.get("doc_id") or "").strip()]
    ok2 = len(bad_doc) == 0
    results.append(
        ExpectationResult(
            "no_empty_doc_id",
            ok2,
            "halt",
            f"empty_doc_id_count={len(bad_doc)}",
        )
    )

    bad_refund = [
        row
        for row in cleaned_rows
        if row.get("doc_id") == "policy_refund_v4" and "14 ngày làm việc" in (row.get("chunk_text") or "")
    ]
    ok3 = len(bad_refund) == 0
    results.append(
        ExpectationResult(
            "refund_no_stale_14d_window",
            ok3,
            "halt",
            f"violations={len(bad_refund)}",
        )
    )

    short_chunks = [row for row in cleaned_rows if len((row.get("chunk_text") or "")) < 8]
    ok4 = len(short_chunks) == 0
    results.append(
        ExpectationResult(
            "chunk_min_length_8",
            ok4,
            "warn",
            f"short_chunks={len(short_chunks)}",
        )
    )

    iso_bad = [
        row
        for row in cleaned_rows
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", (row.get("effective_date") or "").strip())
    ]
    ok5 = len(iso_bad) == 0
    results.append(
        ExpectationResult(
            "effective_date_iso_yyyy_mm_dd",
            ok5,
            "halt",
            f"non_iso_rows={len(iso_bad)}",
        )
    )

    bad_hr_annual = [
        row
        for row in cleaned_rows
        if row.get("doc_id") == "hr_leave_policy"
        and "10 ngày phép năm" in (row.get("chunk_text") or "")
        and "Nghỉ ốm" not in (row.get("chunk_text") or "")
    ]
    ok6 = len(bad_hr_annual) == 0
    results.append(
        ExpectationResult(
            "hr_leave_no_stale_10d_annual",
            ok6,
            "halt",
            f"violations={len(bad_hr_annual)}",
        )
    )

    exported_at_bad = [
        row
        for row in cleaned_rows
        if not re.match(r"^\d{4}-\d{2}-\d{2}T", (row.get("exported_at") or "").strip())
    ]
    ok7 = len(exported_at_bad) == 0
    results.append(
        ExpectationResult(
            "exported_at_iso_timestamp",
            ok7,
            "halt",
            f"non_iso_exported_at_rows={len(exported_at_bad)}",
        )
    )

    doc_counts = Counter((row.get("doc_id") or "").strip() for row in cleaned_rows if (row.get("doc_id") or "").strip())
    missing_required = sorted(doc_id for doc_id in ALLOWED_DOC_IDS if doc_counts.get(doc_id, 0) == 0)
    ok8 = len(missing_required) == 0
    results.append(
        ExpectationResult(
            "required_doc_coverage",
            ok8,
            "halt",
            f"missing_required_doc_ids={missing_required}",
        )
    )

    noisy_markers = [
        row
        for row in cleaned_rows
        if "Nội dung không rõ ràng:" in (row.get("chunk_text") or "") or "!!!" in (row.get("chunk_text") or "")
    ]
    ok9 = len(noisy_markers) == 0
    results.append(
        ExpectationResult(
            "no_noise_markers_after_clean",
            ok9,
            "warn",
            f"rows_with_noise_markers={len(noisy_markers)}",
        )
    )

    halt = any(not result.passed and result.severity == "halt" for result in results)
    return results, halt
