"""Phase 4 tests: 30 synthetic cases generation and offline benchmark execution."""

from __future__ import annotations

import json
from pathlib import Path

from data.generate_cases import generate_all_cases
from tests.evaluate import run_benchmark


def test_generate_30_cases_and_offline_benchmark(tmp_path: Path) -> None:
    cases_dir = tmp_path / "cases"
    created = generate_all_cases(cases_dir)
    assert len(created) == 30

    splits = {"dev": 0, "held_out": 0}
    categories = {
        "clear_third_party_fault": 0,
        "knock_for_knock_or_own_fault": 0,
        "shared_fault_50_50": 0,
        "missing_or_conflicting": 0,
    }
    for d in created:
        exp = json.loads((d / "expected.json").read_text(encoding="utf-8"))
        splits[exp["split"]] += 1
        categories[exp["category"]] += 1

    assert splits == {"dev": 20, "held_out": 10}
    assert categories == {
        "clear_third_party_fault": 10,
        "knock_for_knock_or_own_fault": 8,
        "shared_fault_50_50": 6,
        "missing_or_conflicting": 6,
    }

    report = run_benchmark(mode="offline", cases_dir=cases_dir)
    assert report["overall"]["agent"]["count"] == 30
    assert report["dev_20"]["agent"]["count"] == 20
    assert report["held_out_10"]["agent"]["count"] == 10
    assert report["overall"]["agent"]["decision_accuracy_pct"] == 100.0
    assert report["overall"]["agent"]["verbatim_quote_accuracy_pct"] == 100.0
    assert report["overall"]["agent"]["payout_math_accuracy_pct"] == 100.0
    assert report["overall"]["agent"]["decision_accuracy_pct"] > report["overall"]["baseline"]["decision_accuracy_pct"]

    held_out_only = run_benchmark(mode="offline", cases_dir=cases_dir, split="held_out")
    assert held_out_only["overall"]["agent"]["count"] == 10
    assert held_out_only["dev_20"]["agent"]["count"] == 0
    assert held_out_only["held_out_10"]["agent"]["count"] == 10
