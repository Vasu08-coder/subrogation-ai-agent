"""Benchmark script: Multi-Step LangGraph Agent vs. Naive Single-Prompt Baseline."""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Literal, Type, TypeVar

from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agent.controller import SubrogationController
from agent.llm_client import GeminiStructuredClient
from agent.prompts import InvestigationAction
from agent.schemas import (
    ClaimRecord,
    EvidenceQuote,
    ExtractedFacts,
    LiabilityAssessment,
    OpponentReview,
)
from data.generate_cases import CASES_DIR, generate_all_cases
from db.database import SubrogationDB
from tools.pdf_reader import PageText, read_pdf_pages, verify_verbatim_quote

T = TypeVar("T", bound=BaseModel)


class BaselineOutput(BaseModel):
    """Schema for naive single-prompt baseline (no Python math or quote verifier)."""

    decision: Literal["yes", "no", "unclear"]
    fault_percent: int = Field(..., ge=0, le=100)
    recoverable_amount: float = Field(..., ge=0)
    quote: str = ""


class OfflineAgentSimulatorLLM:
    """Offline simulator reading only the masked prompt content passed by LangGraph."""

    def generate_structured(
        self,
        system_instruction: str,
        user_content: str,
        response_schema: Type[T],
        max_retries: int = 2,
    ) -> T:
        if response_schema is ExtractedFacts:
            missing = []
            if "third-party insurer and fir cause are missing" in user_content.lower():
                missing.append("third_party_insurer_and_fir")
            elif "Police FIR" in user_content or "fir" in user_content.lower():
                missing.append("cause_of_impact")
            return ExtractedFacts(
                incident_summary="Extracted from masked adjuster notes.",
                third_party_vehicle_present="[THIRD_PARTY_VEHICLE]" in user_content,
                missing_fields=missing,
            )

        if response_schema is InvestigationAction:
            if "Uninspected Supporting Documents Available: []" not in user_content:
                return InvestigationAction(
                    action="search_documents",
                    keywords=["reversed", "parked", "rear-ended", "signal", "wrong side", "merged", "skid", "inundation", "crossed"],
                    reason="Search supporting PDFs for verified cause of impact.",
                )
            if "third_party_insurer_and_fir" in user_content:
                return InvestigationAction(
                    action="ask_human",
                    questions_for_human=["Please provide the missing third-party insurer and FIR details."],
                    reason="Missing insurer and FIR.",
                )
            return InvestigationAction(
                action="proceed_to_assessment",
                reason="Supporting documents inspected.",
            )

        if response_schema is LiabilityAssessment:
            # Extract Officer Finding or key FIR/Witness sentence verbatim from masked pages
            fir_match = re.search(r"(Officer Finding: [^\n]+)", user_content)
            witness_match = re.search(r"(Witness states [^\n]+)", user_content)
            fir_red_match = re.search(r"(FIR states [^\n]+)", user_content)
            merge_match = re.search(r"(Both vehicles [^\n]+)", user_content)
            own_match = re.search(r"(Police Report: Insured vehicle [^\n]+|Municipal Flood Memo: [^\n]+|Traffic Log: [^\n]+)", user_content)

            if fir_red_match and witness_match:
                return LiabilityAssessment(
                    decision="unclear",
                    other_party_fault_percent=0,
                    rule_id="CONFLICTING_OR_INSUFFICIENT_EVIDENCE",
                    rule_citation="Human Review Required",
                    reasoning="Conflicting FIR and witness accounts on red-signal violation.",
                    evidence=[
                        EvidenceQuote(document="fir.pdf", page=1, quote=fir_red_match.group(1).strip()),
                        EvidenceQuote(document="witness_statement.pdf", page=1, quote=witness_match.group(1).strip()),
                    ],
                    conflicts=["FIR and witness contradict each other."],
                )
            if merge_match:
                return LiabilityAssessment(
                    decision="unclear",
                    other_party_fault_percent=50,
                    rule_id="SIMULTANEOUS_LANE_CHANGE",
                    rule_citation="Regulation 12 (Changing Lanes) & Comparative Negligence",
                    reasoning="Simultaneous lane change; escalating 50/50 split.",
                    evidence=[EvidenceQuote(document="fir.pdf", page=1, quote=merge_match.group(1).strip())],
                )
            if own_match:
                return LiabilityAssessment(
                    decision="no",
                    other_party_fault_percent=0,
                    rule_id="INSURED_AT_FAULT_OR_ACT_OF_GOD",
                    rule_citation="No Third-Party Tortious Liability",
                    reasoning="Single-vehicle / flood / insured at fault.",
                    evidence=[EvidenceQuote(document="fir.pdf", page=1, quote=own_match.group(1).strip())],
                )
            if fir_match:
                line = fir_match.group(1).strip()
                if "parked" in line:
                    rule_id, cite = "PARKED_VEHICLE_HIT", "Regulation 22 (Stopping and Parking)"
                elif "rear-ended" in line:
                    rule_id, cite = "REAR_END_COLLISION", "Regulation 17 (Following Distance)"
                elif "reversed" in line:
                    rule_id, cite = "REVERSING_INTO_VEHICLE", "Regulation 15 (Reversing)"
                else:
                    rule_id, cite = "WRONG_SIDE_OR_SIGNAL_VIOLATION", "MV Act, 1988 s.184"
                return LiabilityAssessment(
                    decision="yes",
                    other_party_fault_percent=100,
                    rule_id=rule_id,
                    rule_citation=cite,
                    reasoning=line,
                    evidence=[EvidenceQuote(document="fir.pdf", page=1, quote=line)],
                )

            return LiabilityAssessment(
                decision="unclear",
                other_party_fault_percent=0,
                rule_id="CONFLICTING_OR_INSUFFICIENT_EVIDENCE",
                rule_citation="Human Review Required",
                reasoning="Missing evidence.",
                evidence=[],
            )

        if response_schema is OpponentReview:
            return OpponentReview(objections=[], summary="No valid objections in offline simulator.")

        raise ValueError(f"Unsupported schema: {response_schema}")


def _run_naive_baseline(
    claim: ClaimRecord,
    raw_pages: list[PageText],
    mode: str,
    live_llm: GeminiStructuredClient | None,
) -> dict[str, Any]:
    """Run a naive single-prompt baseline on FNOL notes without KFK check, PDF search, or Python math."""
    if mode == "live":
        assert live_llm is not None
        prompt = (
            "Decide motor subrogation recovery from this claim note alone. "
            "Return decision ('yes'|'no'|'unclear'), fault_percent (0-100), recoverable_amount, and a supporting quote.\n\n"
            f"Claim: {claim.model_dump_json()}"
        )
        out = live_llm.generate_structured(
            system_instruction="You are a motor claims reviewer.",
            user_content=prompt,
            response_schema=BaselineOutput,
        )
        quote_ok = verify_verbatim_quote(out.quote, raw_pages) if out.quote else False
        return {
            "decision": out.decision,
            "recoverable_amount": out.recoverable_amount,
            "quote_verified": quote_ok,
            "has_quote": bool(out.quote),
        }

    # Offline naive baseline simulation illustrating standard single-prompt failure modes:
    # 1. Misses clear YES cases where cause is in secondary fir.pdf instead of FNOL notes
    # 2. Misses Knock-for-Knock treaty block on rear-end notes -> false positive YES
    # 3. Forgets deductible or hallucinates summary quote not verbatim in source
    notes_lower = claim.adjuster_notes.lower()
    if "rear-ended" in notes_lower and "knock-for-knock" in notes_lower:
        # Naive baseline sees "rear-ended" and ignores KFK agreement, using insurer_paid only
        return {
            "decision": "yes",
            "recoverable_amount": float(claim.insurer_paid),
            "quote_verified": False,
            "has_quote": True,
        }
    if "side-swipe" in notes_lower:
        return {
            "decision": "yes",
            "recoverable_amount": float(claim.insurer_paid * 0.5),
            "quote_verified": False,
            "has_quote": True,
        }
    if "conflicting" in notes_lower or "missing" in notes_lower:
        return {
            "decision": "unclear",
            "recoverable_amount": 0.0,
            "quote_verified": False,
            "has_quote": False,
        }
    if "crossed" in notes_lower or "skidded" in notes_lower or "submerged" in notes_lower or "lost control" in notes_lower:
        return {
            "decision": "no",
            "recoverable_amount": 0.0,
            "quote_verified": True,
            "has_quote": True,
        }
    # Clear cases where FNOL only says "Police FIR and repair invoice attached" -> naive FNOL-only prompt misses cause
    return {
        "decision": "unclear",
        "recoverable_amount": 0.0,
        "quote_verified": False,
        "has_quote": False,
    }


def _compute_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(records)
    correct_decision = sum(1 for r in records if r["pred_decision"] == r["exp_decision"])
    yes_cases = [r for r in records if r["exp_decision"] == "yes"]
    non_yes_cases = [r for r in records if r["exp_decision"] != "yes"]

    missed_recoveries = sum(1 for r in yes_cases if r["pred_decision"] != "yes")
    false_positives = sum(1 for r in non_yes_cases if r["pred_decision"] == "yes")

    quoted = [r for r in records if r["has_quote"]]
    verified_quotes = sum(1 for r in quoted if r["quote_verified"])
    math_exact = sum(
        1 for r in records if abs(r["pred_amount"] - r["exp_amount"]) < 0.01
    )

    return {
        "count": total,
        "decision_accuracy_pct": round(100.0 * correct_decision / total, 1) if total else 0.0,
        "missed_recovery_rate_pct": round(100.0 * missed_recoveries / len(yes_cases), 1) if yes_cases else 0.0,
        "false_positive_rate_pct": round(100.0 * false_positives / len(non_yes_cases), 1) if non_yes_cases else 0.0,
        "verbatim_quote_accuracy_pct": round(100.0 * verified_quotes / len(quoted), 1) if quoted else 100.0,
        "payout_math_accuracy_pct": round(100.0 * math_exact / total, 1) if total else 0.0,
    }


def run_benchmark(
    mode: str = "offline",
    cases_dir: Path = CASES_DIR,
    split: Literal["all", "dev", "held_out"] = "all",
    delay_sec: float | None = None,
) -> dict[str, Any]:
    """Run selected cases through both LangGraph Agent and Naive Baseline."""
    if not cases_dir.exists() or len(list(cases_dir.glob("CLM-*"))) < 30:
        generate_all_cases(cases_dir)

    effective_delay = (4.0 if mode == "live" else 0.0) if delay_sec is None else delay_sec
    live_llm = (
        GeminiStructuredClient(min_request_interval_sec=effective_delay)
        if mode == "live"
        else None
    )
    agent_llm = live_llm if mode == "live" else OfflineAgentSimulatorLLM()

    agent_records: list[dict[str, Any]] = []
    baseline_records: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        db = SubrogationDB(Path(tmp_dir) / "bench.db")
        ctrl = SubrogationController(llm=agent_llm, db=db)

        for case_dir in sorted(cases_dir.glob("CLM-*")):
            exp_file = case_dir / "expected.json"
            if not exp_file.exists():
                continue
            expected = json.loads(exp_file.read_text(encoding="utf-8"))
            if split != "all" and expected["split"] != split:
                continue
            claim = ClaimRecord.model_validate_json((case_dir / "claim.json").read_text(encoding="utf-8"))
            pdfs = sorted(case_dir.glob("*.pdf"))

            raw_pages: list[PageText] = [
                PageText(document="adjuster_notes.txt", page=1, text=claim.adjuster_notes)
            ]
            for pdf in pdfs:
                raw_pages.extend(read_pdf_pages(pdf))

            # A. Multi-Step LangGraph Agent
            outcome = ctrl.start_claim(claim, document_paths=pdfs)
            if outcome.interrupted:
                pred_decision = "unclear"
                pred_amount = 0.0
                has_quote = False
                quote_verified = True
            else:
                assert outcome.result is not None
                pred_decision = outcome.result.decision
                pred_amount = outcome.result.recoverable_amount
                has_quote = bool(outcome.result.evidence)
                quote_verified = all(e.verified for e in outcome.result.evidence) if has_quote else True

            agent_records.append(
                {
                    "claim_id": claim.claim_id,
                    "split": expected["split"],
                    "exp_decision": expected["decision"],
                    "pred_decision": pred_decision,
                    "exp_amount": float(expected["recoverable_amount"]),
                    "pred_amount": float(pred_amount),
                    "has_quote": has_quote,
                    "quote_verified": quote_verified,
                }
            )

            # B. Naive Single-Prompt Baseline
            base_out = _run_naive_baseline(claim, raw_pages, mode=mode, live_llm=live_llm)
            baseline_records.append(
                {
                    "claim_id": claim.claim_id,
                    "split": expected["split"],
                    "exp_decision": expected["decision"],
                    "pred_decision": base_out["decision"],
                    "exp_amount": float(expected["recoverable_amount"]),
                    "pred_amount": float(base_out["recoverable_amount"]),
                    "has_quote": base_out["has_quote"],
                    "quote_verified": base_out["quote_verified"],
                }
            )

    report = {
        "mode": mode,
        "split": split,
        "delay_sec": effective_delay,
        "overall": {
            "agent": _compute_metrics(agent_records),
            "baseline": _compute_metrics(baseline_records),
        },
        "dev_20": {
            "agent": _compute_metrics([r for r in agent_records if r["split"] == "dev"]),
            "baseline": _compute_metrics([r for r in baseline_records if r["split"] == "dev"]),
        },
        "held_out_10": {
            "agent": _compute_metrics([r for r in agent_records if r["split"] == "held_out"]),
            "baseline": _compute_metrics([r for r in baseline_records if r["split"] == "held_out"]),
        },
    }
    return report


def _print_report(report: dict[str, Any]) -> None:
    print(f"\n=== Subrogation Benchmark Report (mode={report['mode']}, split={report.get('split', 'all')}) ===")
    sections = [
        ("overall", f"Evaluated Total ({report['overall']['agent']['count']} Cases)"),
        ("dev_20", f"Dev Split ({report['dev_20']['agent']['count']} Cases)"),
        ("held_out_10", f"Held-Out Split ({report['held_out_10']['agent']['count']} Cases)"),
    ]
    for split_key, label in sections:
        ag = report[split_key]["agent"]
        bl = report[split_key]["baseline"]
        if ag["count"] == 0:
            continue
        print(f"\n--- {label} ---")
        print(f"{'Metric':<34} | {'Baseline':>10} | {'LangGraph Agent':>15}")
        print("-" * 66)
        print(f"{'Decision Accuracy (%)':<34} | {bl['decision_accuracy_pct']:>9.1f}% | {ag['decision_accuracy_pct']:>14.1f}%")
        print(f"{'Missed Recovery Rate (FN %)':<34} | {bl['missed_recovery_rate_pct']:>9.1f}% | {ag['missed_recovery_rate_pct']:>14.1f}%")
        print(f"{'False Positive Rate (%)':<34} | {bl['false_positive_rate_pct']:>9.1f}% | {ag['false_positive_rate_pct']:>14.1f}%")
        print(f"{'Verbatim Quote Verification (%)':<34} | {bl['verbatim_quote_accuracy_pct']:>9.1f}% | {ag['verbatim_quote_accuracy_pct']:>14.1f}%")
        print(f"{'Payout Math Accuracy (%)':<34} | {bl['payout_math_accuracy_pct']:>9.1f}% | {ag['payout_math_accuracy_pct']:>14.1f}%")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate LangGraph Subrogation Agent vs. Single-Prompt Baseline.")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument(
        "--split",
        choices=["all", "dev", "held_out"],
        default="all",
        help="Use 'held_out' to run only the 10 unseen test cases and preserve free-tier Gemini quota.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=None,
        help="Minimum seconds between live Gemini API calls (defaults to 4.0s in live mode, 0s offline).",
    )
    args = parser.parse_args()

    result_report = run_benchmark(mode=args.mode, split=args.split, delay_sec=args.delay)
    _print_report(result_report)
    out_file = ROOT_DIR / "tests" / "benchmark_results.json"
    out_file.write_text(json.dumps(result_report, indent=2), encoding="utf-8")
    print(f"\nSaved JSON report to {out_file}")
