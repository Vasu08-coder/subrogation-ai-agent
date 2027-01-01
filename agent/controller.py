"""High-level controller tying together masking, PDF loading, LangGraph, Guidewire JSON, and SQLite."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from agent.graph import StructuredLLM, SubrogationState, build_subrogation_graph
from agent.llm_client import GeminiStructuredClient
from agent.schemas import (
    ClaimRecord,
    ClaimResult,
    EvidenceQuote,
    GuidewirePayload,
    OpponentObjection,
)
from db.database import SubrogationDB
from tools.masking import PIIMasker
from tools.pdf_reader import PageText, UnreadablePDFError, read_pdf_pages, read_text_file
from tools.rules_loader import load_liability_rules


@dataclass
class RunOutcome:
    """Outcome returned to UI/CLI after starting or resuming a claim workflow."""

    interrupted: bool
    questions: list[str] = field(default_factory=list)
    result: Optional[ClaimResult] = None
    trace: list[dict[str, str]] = field(default_factory=list)
    masked_pages: list[PageText] = field(default_factory=list)
    pii_mapping: dict[str, str] = field(default_factory=dict)
    unreadable_files: list[str] = field(default_factory=list)


def build_guidewire_payload(claim: ClaimRecord, result: ClaimResult, restored_evidence: list[EvidenceQuote]) -> GuidewirePayload:
    """Create a Guidewire ClaimCenter-ready subrogation JSON payload."""
    return GuidewirePayload(
        claimNumber=claim.claim_id,
        policyNumber=claim.policy_number,
        lossDate=claim.loss_date,
        subrogationEligible=(result.decision == "yes" and result.recoverable_amount > 0),
        decisionStatus=result.decision,
        adversePartyFaultPct=result.other_party_fault_percent,
        adverseInsurerName=claim.other_insurer,
        matchedRuleCode=result.rule_id,
        statutoryCitation=result.rule_citation,
        knockForKnockBlocked=result.knock_for_knock_blocked,
        totalDemandAmountINR=result.recoverable_amount,
        insurerRecoveryAmountINR=result.insurer_recovery,
        insuredDeductibleRecoveryINR=result.customer_deductible_refund,
        verifiedEvidence=restored_evidence,
    )


class SubrogationController:
    """Orchestrates end-to-end claim execution, HITL resume, and SQLite audit logging."""

    def __init__(
        self,
        llm: Optional[StructuredLLM] = None,
        db: Optional[SubrogationDB] = None,
        rules_path: Optional[Path] = None,
        enable_opponent_check: bool = True,
    ) -> None:
        self.llm: StructuredLLM = llm or GeminiStructuredClient()
        self.db = db or SubrogationDB()
        self.rules = load_liability_rules(rules_path) if rules_path else load_liability_rules()
        self.enable_opponent_check = enable_opponent_check
        self.checkpointer = MemorySaver()
        self.graph = build_subrogation_graph(self.llm, checkpointer=self.checkpointer)
        self._maskers: dict[str, PIIMasker] = {}
        self._claims: dict[str, ClaimRecord] = {}
        self._masked_pages_by_claim: dict[str, list[PageText]] = {}

    def _prepare_masker(self, claim: ClaimRecord) -> PIIMasker:
        masker = PIIMasker()
        masker.register_known_entities(
            insured_name=claim.insured_name,
            insured_vehicle=claim.insured_vehicle,
            other_vehicle=claim.other_vehicle,
            policy_number=claim.policy_number,
        )
        return masker

    def start_claim(
        self,
        claim: ClaimRecord,
        document_paths: list[Path | str] | None = None,
        extra_text_docs: list[tuple[str, str]] | None = None,
        enable_opponent_check: Optional[bool] = None,
    ) -> RunOutcome:
        """Ingest claim + supporting PDFs, mask PII locally, and run LangGraph."""
        masker = self._prepare_masker(claim)
        self._maskers[claim.claim_id] = masker
        self._claims[claim.claim_id] = claim

        masked_notes = masker.mask(claim.adjuster_notes)
        all_masked_pages: list[PageText] = [
            PageText(document="adjuster_notes.txt", page=1, text=masked_notes)
        ]
        unreadable: list[str] = []

        for doc_path in document_paths or []:
            path = Path(doc_path)
            try:
                raw_pages = (
                    read_pdf_pages(path)
                    if path.suffix.lower() == ".pdf"
                    else read_text_file(path)
                )
                for p in raw_pages:
                    all_masked_pages.append(
                        PageText(document=p.document, page=p.page, text=masker.mask(p.text))
                    )
            except UnreadablePDFError as exc:
                unreadable.append(f"{path.name}: {exc}")

        for doc_name, raw_text in extra_text_docs or []:
            all_masked_pages.append(
                PageText(document=doc_name, page=1, text=masker.mask(raw_text))
            )

        self._masked_pages_by_claim[claim.claim_id] = all_masked_pages

        self.db.upsert_claim(
            claim.claim_id,
            claim.loss_date,
            claim.policy_number,
            "investigating",
            claim.model_dump(),
        )
        for p in all_masked_pages:
            self.db.add_document_page(claim.claim_id, p.document, p.page, p.text)
        self.db.log_audit(
            claim.claim_id,
            "pii_masking",
            "PIIMasker",
            f"Masked {masker.masked_count} unique PII identifiers across {len(all_masked_pages)} pages.",
        )

        opp_enabled = (
            self.enable_opponent_check
            if enable_opponent_check is None
            else enable_opponent_check
        )
        initial_state: SubrogationState = {
            "claim": claim,
            "rules": self.rules,
            "masked_notes": masked_notes,
            "all_masked_pages": all_masked_pages,
            "inspected_pages": [all_masked_pages[0]],
            "round_count": 0,
            "enable_opponent_check": opp_enabled,
            "trace": [
                {
                    "step": "pii_masking",
                    "tool": "PIIMasker",
                    "detail": f"Masked {masker.masked_count} PII fields locally before any LLM call.",
                }
            ],
        }
        config = {"configurable": {"thread_id": claim.claim_id}}
        output = self.graph.invoke(initial_state, config=config)
        return self._format_output(claim, output, unreadable)

    def resume_claim(self, claim_id: str, human_answer: str) -> RunOutcome:
        """Mask human follow-up answer locally and resume a paused LangGraph claim."""
        claim = self._claims[claim_id]
        masker = self._maskers[claim_id]
        masked_answer = masker.mask(human_answer)
        self.db.log_audit(
            claim_id,
            "human_followup_input",
            "AdjusterUI",
            "Adjuster provided missing claim details (masked locally).",
            human_action="provide_info",
        )
        config = {"configurable": {"thread_id": claim_id}}
        output = self.graph.invoke(Command(resume=masked_answer), config=config)
        return self._format_output(claim, output, [])

    def restore_letter(self, claim_id: str, masked_letter: str) -> str:
        """Restore real PII locally only when finalizing an approved letter."""
        masker = self._maskers[claim_id]
        return masker.restore(masked_letter)

    def record_human_decision(
        self,
        claim_id: str,
        action: str,
        result: ClaimResult,
        notes: str = "",
    ) -> None:
        """Persist human adjuster approval or rejection in SQLite."""
        new_status = "approved" if action == "approve" else "rejected"
        claim = self._claims[claim_id]
        self.db.upsert_claim(
            claim_id,
            claim.loss_date,
            claim.policy_number,
            new_status,
            claim.model_dump(),
        )
        self.db.save_decision(
            claim_id=claim_id,
            decision=result.decision,
            fault_percent=result.other_party_fault_percent,
            recoverable_amount=result.recoverable_amount,
            rule_id=result.rule_id,
            result_json=result.model_dump(),
            human_action=action,
            human_notes=notes,
        )
        self.db.log_audit(
            claim_id,
            "human_final_decision",
            "AdjusterWorkbench",
            f"Adjuster marked claim as {new_status}. Notes: {notes or 'None'}",
            human_action=action,
        )

    def _format_output(
        self,
        claim: ClaimRecord,
        state_output: dict[str, Any],
        unreadable: list[str],
    ) -> RunOutcome:
        masker = self._maskers[claim.claim_id]
        masked_pages = self._masked_pages_by_claim.get(claim.claim_id, [])

        # Check for LangGraph interrupt payload
        if "__interrupt__" in state_output and state_output["__interrupt__"]:
            intr = state_output["__interrupt__"][0]
            payload = getattr(intr, "value", intr)
            questions = payload.get("questions", []) if isinstance(payload, dict) else [str(payload)]
            self.db.upsert_claim(
                claim.claim_id,
                claim.loss_date,
                claim.policy_number,
                "awaiting_human_info",
                claim.model_dump(),
            )
            self.db.log_audit(
                claim.claim_id,
                "hitl_interrupt",
                "LangGraph",
                f"Workflow paused awaiting human input: {questions}",
            )
            return RunOutcome(
                interrupted=True,
                questions=questions,
                trace=state_output.get("trace", []),
                masked_pages=masked_pages,
                pii_mapping=masker.mapping,
                unreadable_files=unreadable,
            )

        assessment = state_output["assessment"]
        calc = state_output["calculation"]
        trace = state_output.get("trace", [])

        for entry in trace[1:]:
            self.db.log_audit(
                claim.claim_id,
                entry.get("step", "step"),
                entry.get("tool", "LangGraph"),
                entry.get("detail", ""),
            )

        restored_evidence = [
            ev.model_copy(update={"quote": masker.restore(ev.quote)})
            for ev in assessment.evidence
        ]
        raw_objections: list[OpponentObjection] = state_output.get("opponent_objections", [])
        for obj in raw_objections:
            # Persist masked objection details in audit_log without leaking raw PII
            self.db.log_audit(
                claim.claim_id,
                "opponent_objection",
                "OpponentReviewer",
                f"[{obj.severity.upper()} | {obj.status}] {obj.text}",
            )

        restored_objections = [
            obj.model_copy(
                update={
                    "text": masker.restore(obj.text),
                    "quote": masker.restore(obj.quote) if obj.quote else None,
                }
            )
            for obj in raw_objections
        ]
        initial_decision = state_output.get("initial_decision") or assessment.decision
        initial_fault = (
            state_output.get("initial_fault_percent")
            if state_output.get("initial_fault_percent") is not None
            else assessment.other_party_fault_percent
        )

        result = ClaimResult(
            claim_id=claim.claim_id,
            decision=assessment.decision,
            other_party_fault_percent=assessment.other_party_fault_percent,
            initial_decision=initial_decision,
            initial_fault_percent=initial_fault,
            recoverable_amount=calc.total_recoverable,
            insurer_recovery=calc.insurer_recovery,
            customer_deductible_refund=calc.customer_deductible_refund,
            rule_id=assessment.rule_id,
            rule_citation=assessment.rule_citation,
            knock_for_knock_blocked=assessment.knock_for_knock_blocked,
            evidence=restored_evidence,
            missing_information=assessment.missing_information,
            conflicts=assessment.conflicts,
            opponent_check_enabled=bool(state_output.get("enable_opponent_check", True)),
            opponent_check_failed=bool(state_output.get("opponent_check_failed", False)),
            opponent_error=state_output.get("opponent_error"),
            opponent_objections=restored_objections,
            status="awaiting_review",
            draft_letter_masked=state_output.get("draft_letter_masked", ""),
        )
        result.guidewire_payload = build_guidewire_payload(claim, result, restored_evidence)

        self.db.upsert_claim(
            claim.claim_id,
            claim.loss_date,
            claim.policy_number,
            "awaiting_review",
            claim.model_dump(),
        )
        self.db.save_decision(
            claim_id=claim.claim_id,
            decision=result.decision,
            fault_percent=result.other_party_fault_percent,
            recoverable_amount=result.recoverable_amount,
            rule_id=result.rule_id,
            result_json=result.model_dump(),
        )

        return RunOutcome(
            interrupted=False,
            result=result,
            trace=trace,
            masked_pages=masked_pages,
            pii_mapping=masker.mapping,
            unreadable_files=unreadable,
        )
