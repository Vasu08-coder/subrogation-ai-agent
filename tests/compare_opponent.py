"""Offline workflow comparison: Opponent Check ON vs. OFF on the 30 synthetic cases.

NOTE: This offline script uses deterministic simulators to test workflow routing,
verbatim quote verification, and demand-letter removal only. It does NOT measure
live Gemini AI accuracy.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Type, TypeVar

from pydantic import BaseModel

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agent.controller import SubrogationController
from agent.schemas import ClaimRecord, OpponentObjection, OpponentReview
from data.generate_cases import CASES_DIR, generate_all_cases
from db.database import SubrogationDB
from tests.evaluate import OfflineAgentSimulatorLLM

T = TypeVar("T", bound=BaseModel)


class OfflineOpponentComparisonLLM(OfflineAgentSimulatorLLM):
    """Extends the offline workflow simulator with a realistic serious-objection case."""

    def generate_structured(
        self,
        system_instruction: str,
        user_content: str,
        response_schema: Type[T],
        max_retries: int = 2,
    ) -> T:
        if response_schema is OpponentReview:
            # Simulate a verified adverse-party objection on CLM-003 (reversing case) to exercise workflow flipping
            if "CLM-003" in user_content:
                return OpponentReview(
                    objections=[
                        OpponentObjection(
                            text="Workflow test: adverse party challenges parking location using verbatim FIR line.",
                            status="supported",
                            severity="serious",
                            document="fir.pdf",
                            page=1,
                            quote="Officer Finding: Vehicle [THIRD_PARTY_VEHICLE] reversed without lookout into [INSURED_VEHICLE]",
                        )
                    ],
                    summary="Simulated serious objection for workflow verification.",
                )  # type: ignore[return-value]
            return OpponentReview(objections=[], summary="No adverse objections raised.")  # type: ignore[return-value]
        return super().generate_structured(system_instruction, user_content, response_schema, max_retries=max_retries)


def run_offline_opponent_comparison(cases_dir: Path = CASES_DIR) -> dict[str, Any]:
    """Run all 30 synthetic cases with Opponent check ON vs. OFF using the offline workflow simulator."""
    if not cases_dir.exists() or len(list(cases_dir.glob("CLM-*"))) < 30:
        generate_all_cases(cases_dir)

    summary: dict[str, dict[str, Any]] = {}
    for label, enabled in [("opponent_off", False), ("opponent_on", True)]:
        counts = {"yes": 0, "no": 0, "unclear": 0, "interrupted": 0, "letters_drafted": 0, "flipped_to_unclear": 0}
        with tempfile.TemporaryDirectory() as tmp_dir:
            ctrl = SubrogationController(
                llm=OfflineOpponentComparisonLLM(),
                db=SubrogationDB(Path(tmp_dir) / f"{label}.db"),
                enable_opponent_check=enabled,
            )
            for case_dir in sorted(cases_dir.glob("CLM-*")):
                claim = ClaimRecord.model_validate_json((case_dir / "claim.json").read_text(encoding="utf-8"))
                pdfs = sorted(case_dir.glob("*.pdf"))
                out = ctrl.start_claim(claim, document_paths=pdfs)
                if out.interrupted:
                    counts["interrupted"] += 1
                    counts["unclear"] += 1
                else:
                    assert out.result is not None
                    counts[out.result.decision] += 1
                    if out.result.draft_letter_masked:
                        counts["letters_drafted"] += 1
                    if out.result.initial_decision == "yes" and out.result.decision == "unclear":
                        counts["flipped_to_unclear"] += 1
        summary[label] = counts
    return summary


if __name__ == "__main__":
    print(
        "\nNOTE: This offline comparison only tests workflow routing, quote verification, "
        "and letter removal using deterministic simulators. It does NOT measure live Gemini AI accuracy."
    )
    report = run_offline_opponent_comparison()
    print(json.dumps(report, indent=2))
