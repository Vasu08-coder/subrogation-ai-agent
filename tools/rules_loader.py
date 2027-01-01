"""Loader and deterministic Knock-for-Knock evaluator for liability_rules.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from agent.schemas import ClaimRecord, LiabilityAssessment

DEFAULT_RULES_PATH = Path(__file__).resolve().parent.parent / "rules" / "liability_rules.yaml"


def load_liability_rules(rules_path: Path | str = DEFAULT_RULES_PATH) -> dict[str, Any]:
    """Load the external YAML ruleset."""
    path = Path(rules_path)
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def check_knock_for_knock(claim: ClaimRecord, rules: dict[str, Any]) -> LiabilityAssessment | None:
    """Short-circuit recovery if GI Council Knock-for-Knock blocks inter-insurer recovery.

    Returns a LiabilityAssessment with decision='no' when blocked; otherwise None.
    """
    kfk_cfg = rules.get("knock_for_knock", {})
    if (
        claim.insured_cover_type == "comprehensive"
        and claim.insured_kfk_signatory is True
        and claim.other_kfk_signatory is True
    ):
        return LiabilityAssessment(
            decision="no",
            other_party_fault_percent=0,
            rule_id=kfk_cfg.get("rule_id", "KFK_SIGNATORY_BLOCKED"),
            rule_citation=kfk_cfg.get(
                "source", "General Insurance Council (GI Council) Knock-for-Knock Agreement"
            ),
            knock_for_knock_blocked=True,
            reasoning=(
                f"Both {claim.insured_insurer} and {claim.other_insurer or 'the adverse insurer'} "
                "are signatories to India's GI Council Knock-for-Knock agreement on a comprehensive "
                "own-damage claim. Each insurer bears its own vehicle damage loss without subrogation."
            ),
            evidence=[],
            missing_information=[],
            conflicts=[],
        )
    return None
