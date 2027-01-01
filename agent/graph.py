"""LangGraph bounded investigation workflow with HITL interrupt and guardrails."""

from __future__ import annotations

from typing import Any, Optional, Protocol, TypedDict, Type, TypeVar

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel

from agent.letter import build_masked_demand_letter
from agent.prompts import (
    EXTRACTION_SYSTEM_PROMPT,
    INVESTIGATION_SYSTEM_PROMPT,
    LIABILITY_SYSTEM_PROMPT,
    OPPONENT_SYSTEM_PROMPT,
    InvestigationAction,
)
from agent.schemas import (
    ClaimRecord,
    ClaimStatus,
    DecisionType,
    ExtractedFacts,
    LiabilityAssessment,
    OpponentObjection,
    OpponentReview,
    RecoveryCalculation,
)
from tools.calculator import calculate_recovery
from tools.pdf_reader import PageText, search_pages, verify_verbatim_quote
from tools.rules_loader import check_knock_for_knock

T = TypeVar("T", bound=BaseModel)

MAX_INVESTIGATION_ROUNDS = 3


class StructuredLLM(Protocol):
    """Protocol allowing real GeminiStructuredClient or deterministic test mocks."""

    def generate_structured(
        self,
        system_instruction: str,
        user_content: str,
        response_schema: Type[T],
        max_retries: int = 2,
    ) -> T:
        ...


class SubrogationState(TypedDict, total=False):
    claim: ClaimRecord
    rules: dict[str, Any]
    masked_notes: str
    all_masked_pages: list[PageText]
    inspected_pages: list[PageText]
    extracted_facts: Optional[ExtractedFacts]
    round_count: int
    next_action: str
    pending_keywords: list[str]
    human_questions: list[str]
    human_answer: Optional[str]
    assessment: Optional[LiabilityAssessment]
    initial_decision: Optional[DecisionType]
    initial_fault_percent: Optional[int]
    enable_opponent_check: bool
    opponent_objections: list[OpponentObjection]
    opponent_check_failed: bool
    opponent_error: Optional[str]
    calculation: Optional[RecoveryCalculation]
    draft_letter_masked: str
    trace: list[dict[str, str]]
    status: ClaimStatus


def _format_rules_for_prompt(rules: dict[str, Any]) -> str:
    lines = ["AVAILABLE LIABILITY RULES (YAML):"]
    for r in rules.get("liability_rules", []):
        lines.append(
            f"- rule_id: {r['rule_id']} | fault_pct: {r['starting_fault_percent']} | "
            f"decision: {r['decision_if_verified']} | citation: {r['citation']} | "
            f"desc: {r['description'].strip()}"
        )
    return "\n".join(lines)


def _format_pages_for_prompt(pages: list[PageText]) -> str:
    blocks = []
    for p in pages:
        blocks.append(f"[DOCUMENT: {p.document} | PAGE: {p.page}]\n{p.text}")
    return "\n\n".join(blocks)


def build_subrogation_graph(llm: StructuredLLM, checkpointer: Any = None):
    """Build and compile the bounded LangGraph workflow."""

    def node_kfk_check(state: SubrogationState) -> SubrogationState:
        claim = state["claim"]
        rules = state["rules"]
        trace = list(state.get("trace", []))

        kfk_result = check_knock_for_knock(claim, rules)
        if kfk_result is not None:
            trace.append(
                {
                    "step": "knock_for_knock_check",
                    "tool": "rules_loader.check_knock_for_knock",
                    "detail": (
                        f"Blocked by {kfk_result.rule_id}: both insurers are GI Council "
                        "Knock-for-Knock signatories on comprehensive cover."
                    ),
                }
            )
            return {
                "assessment": kfk_result,
                "next_action": "blocked_kfk",
                "trace": trace,
            }

        trace.append(
            {
                "step": "knock_for_knock_check",
                "tool": "rules_loader.check_knock_for_knock",
                "detail": "Eligible for subrogation check (not blocked by Knock-for-Knock).",
            }
        )
        return {"next_action": "extract", "trace": trace}

    def route_after_kfk(state: SubrogationState) -> str:
        return "finalize" if state.get("next_action") == "blocked_kfk" else "extract_facts"

    def node_extract_facts(state: SubrogationState) -> SubrogationState:
        claim = state["claim"]
        trace = list(state.get("trace", []))
        user_payload = (
            f"Claim ID: {claim.claim_id}\n"
            f"Loss Date: {claim.loss_date}\n"
            f"Other Insurer: {claim.other_insurer or 'UNKNOWN'}\n"
            f"Other Cover Type: {claim.other_cover_type}\n\n"
            f"MASKED ADJUSTER NOTES:\n{state['masked_notes']}"
        )
        facts = llm.generate_structured(
            system_instruction=EXTRACTION_SYSTEM_PROMPT,
            user_content=user_payload,
            response_schema=ExtractedFacts,
        )
        trace.append(
            {
                "step": "extract_facts",
                "tool": "GeminiStructuredClient",
                "detail": (
                    f"Extracted incident facts. Missing: {facts.missing_fields or 'none'}; "
                    f"Conflicts: {facts.conflicts_detected or 'none'}."
                ),
            }
        )
        return {"extracted_facts": facts, "trace": trace}

    def node_investigate_decide(state: SubrogationState) -> SubrogationState:
        trace = list(state.get("trace", []))
        round_count = state.get("round_count", 0)
        if round_count >= MAX_INVESTIGATION_ROUNDS:
            trace.append(
                {
                    "step": "investigation_loop",
                    "tool": "bounded_controller",
                    "detail": f"Reached max {MAX_INVESTIGATION_ROUNDS} investigation rounds; proceeding to assessment.",
                }
            )
            return {"next_action": "proceed_to_assessment", "trace": trace}

        inspected_keys = {(p.document, p.page) for p in state.get("inspected_pages", [])}
        uninspected_docs = sorted(
            {p.document for p in state.get("all_masked_pages", []) if (p.document, p.page) not in inspected_keys}
        )
        facts = state["extracted_facts"]
        prompt_text = (
            f"Investigation Round: {round_count + 1} of {MAX_INVESTIGATION_ROUNDS}\n"
            f"Extracted Facts: {facts.model_dump_json() if facts else '{}'}\n"
            f"Uninspected Supporting Documents Available: {uninspected_docs}\n"
            f"Human Follow-up Answer Provided: {state.get('human_answer') or 'None'}\n"
            f"Currently Inspected Documents: {sorted({p.document for p in state.get('inspected_pages', [])})}"
        )
        action = llm.generate_structured(
            system_instruction=INVESTIGATION_SYSTEM_PROMPT,
            user_content=prompt_text,
            response_schema=InvestigationAction,
        )

        # Prevent searching when no uninspected pages remain
        chosen_action = action.action
        if chosen_action == "search_documents" and not uninspected_docs:
            chosen_action = "ask_human" if (facts and facts.missing_fields and not state.get("human_answer")) else "proceed_to_assessment"

        trace.append(
            {
                "step": f"investigate_round_{round_count + 1}",
                "tool": "InvestigationPlanner",
                "detail": f"Action='{chosen_action}' ({action.reason})",
            }
        )
        return {
            "next_action": chosen_action,
            "pending_keywords": action.keywords,
            "human_questions": action.questions_for_human or (
                [f"Please supply missing claim information: {', '.join(facts.missing_fields)}"]
                if facts and facts.missing_fields
                else ["Please provide any missing third-party insurer or FIR details."]
            ),
            "trace": trace,
        }

    def route_investigation(state: SubrogationState) -> str:
        act = state.get("next_action")
        if act == "search_documents":
            return "search_docs"
        if act == "ask_human":
            return "human_interrupt"
        return "assess_liability"

    def node_search_docs(state: SubrogationState) -> SubrogationState:
        trace = list(state.get("trace", []))
        round_count = state.get("round_count", 0) + 1
        inspected = list(state.get("inspected_pages", []))
        inspected_keys = {(p.document, p.page) for p in inspected}
        uninspected = [
            p for p in state.get("all_masked_pages", []) if (p.document, p.page) not in inspected_keys
        ]
        keywords = state.get("pending_keywords") or []
        hits = search_pages(uninspected, keywords, top_k=3)
        if not hits and uninspected:
            # Fallback: inspect next uninspected document pages so synonym mismatch never hides a PDF
            hits = uninspected[:2]

        inspected.extend(hits)
        found_desc = ", ".join(f"{p.document}#p{p.page}" for p in hits) or "none"
        trace.append(
            {
                "step": f"search_documents_round_{round_count}",
                "tool": "pdf_reader.search_pages",
                "detail": f"Keywords={keywords} -> loaded [{found_desc}]",
            }
        )
        return {
            "inspected_pages": inspected,
            "round_count": round_count,
            "trace": trace,
        }

    def node_human_interrupt(state: SubrogationState) -> SubrogationState:
        trace = list(state.get("trace", []))
        questions = state.get("human_questions", [])
        trace.append(
            {
                "step": "human_interrupt",
                "tool": "LangGraph.interrupt",
                "detail": f"Paused for adjuster input: {questions}",
            }
        )
        # Pauses execution until resumed via Command(resume=...)
        human_reply = interrupt(
            {
                "claim_id": state["claim"].claim_id,
                "questions": questions,
                "status": "awaiting_human_info",
            }
        )
        reply_text = str(human_reply).strip() if human_reply is not None else ""
        all_pages = list(state.get("all_masked_pages", []))
        inspected = list(state.get("inspected_pages", []))
        if reply_text:
            followup_page = PageText(
                document="adjuster_followup.txt",
                page=1,
                text=reply_text,
            )
            all_pages.append(followup_page)
            inspected.append(followup_page)

        trace.append(
            {
                "step": "human_resumed",
                "tool": "AdjusterInput",
                "detail": "Received adjuster follow-up details; continuing assessment.",
            }
        )
        return {
            "human_answer": reply_text,
            "all_masked_pages": all_pages,
            "inspected_pages": inspected,
            "round_count": state.get("round_count", 0) + 1,
            "trace": trace,
        }

    def node_assess_liability(state: SubrogationState) -> SubrogationState:
        claim = state["claim"]
        rules = state["rules"]
        trace = list(state.get("trace", []))
        all_pages = state.get("all_masked_pages", [])
        inspected = state.get("inspected_pages", []) or all_pages

        prompt_content = (
            f"CLAIM METADATA:\n"
            f"- claim_id: {claim.claim_id}\n"
            f"- loss_date: {claim.loss_date}\n"
            f"- other_insurer: {claim.other_insurer or 'UNKNOWN'}\n"
            f"- other_kfk_signatory: {claim.other_kfk_signatory}\n"
            f"- other_cover_type: {claim.other_cover_type}\n\n"
            f"{_format_rules_for_prompt(rules)}\n\n"
            f"EXTRACTED FACTS:\n{state['extracted_facts'].model_dump_json() if state.get('extracted_facts') else '{}'}\n\n"
            f"DOCUMENT PAGES (MASKED):\n{_format_pages_for_prompt(inspected)}"
        )

        assessment = llm.generate_structured(
            system_instruction=LIABILITY_SYSTEM_PROMPT,
            user_content=prompt_content,
            response_schema=LiabilityAssessment,
        )

        # HARD GUARDRAIL: Verbatim substring verification against masked source pages
        all_verified = bool(assessment.evidence)
        for ev in assessment.evidence:
            ev.verified = verify_verbatim_quote(
                ev.quote,
                all_pages,
                document=ev.document,
                page=ev.page,
            )
            if not ev.verified:
                all_verified = False

        if assessment.decision == "yes" and not all_verified:
            assessment.decision = "unclear"
            assessment.other_party_fault_percent = 0
            assessment.rule_id = "CONFLICTING_OR_INSUFFICIENT_EVIDENCE"
            assessment.rule_citation = "Verbatim Quote Verification Guardrail"
            assessment.conflicts.append(
                "One or more cited quotes could not be verified verbatim in source documents."
            )

        trace.append(
            {
                "step": "assess_liability",
                "tool": "Gemini + verify_verbatim_quote",
                "detail": (
                    f"Decision={assessment.decision.upper()}, Rule={assessment.rule_id}, "
                    f"Fault={assessment.other_party_fault_percent}%, "
                    f"VerifiedQuotes={sum(1 for e in assessment.evidence if e.verified)}/{len(assessment.evidence)}"
                ),
            }
        )
        return {
            "assessment": assessment,
            "initial_decision": assessment.decision,
            "initial_fault_percent": assessment.other_party_fault_percent,
            "trace": trace,
        }

    def route_after_liability(state: SubrogationState) -> str:
        assessment = state.get("assessment")
        enabled = state.get("enable_opponent_check", True)
        if enabled and assessment is not None and assessment.decision == "yes":
            return "opponent_check"
        return "finalize"

    def _infer_missing_doc_type(obj: OpponentObjection) -> str:
        if obj.missing_doc_type:
            return obj.missing_doc_type
        low = obj.text.lower()
        if "fir" in low or "police" in low:
            return "fir"
        if "invoice" in low or "repair" in low or "bill" in low or "estimate" in low:
            return "repair_invoice"
        if "witness" in low or "statement" in low:
            return "witness_statement"
        return "other"

    def node_opponent_check(state: SubrogationState) -> SubrogationState:
        claim = state["claim"]
        assessment = state["assessment"]
        assert assessment is not None
        trace = list(state.get("trace", []))
        all_pages = state.get("all_masked_pages", [])
        inspected = state.get("inspected_pages", []) or all_pages

        if assessment.decision != "yes":
            return {
                "opponent_objections": [],
                "opponent_check_failed": False,
                "opponent_error": None,
                "trace": trace,
            }

        prompt_content = (
            f"CLAIM METADATA:\n"
            f"- claim_id: {claim.claim_id}\n"
            f"- loss_date: {claim.loss_date}\n"
            f"- other_insurer: {claim.other_insurer or 'UNKNOWN'}\n"
            f"- other_cover_type: {claim.other_cover_type}\n\n"
            f"PRELIMINARY LIABILITY FINDING:\n"
            f"- decision: {assessment.decision}\n"
            f"- rule_id: {assessment.rule_id}\n"
            f"- fault_percent: {assessment.other_party_fault_percent}%\n"
            f"- reasoning: {assessment.reasoning}\n\n"
            f"DOCUMENT PAGES (MASKED):\n{_format_pages_for_prompt(inspected)}"
        )

        try:
            review = llm.generate_structured(
                system_instruction=OPPONENT_SYSTEM_PROMPT,
                user_content=prompt_content,
                response_schema=OpponentReview,
            )
        except Exception as exc:
            err_msg = f"Check failed ({type(exc).__name__}): Opponent review did not complete; claim marked unclear."
            updated_assessment = assessment.model_copy(update={"decision": "unclear"})
            trace.append(
                {
                    "step": "opponent_check",
                    "tool": "OpponentReviewer",
                    "detail": err_msg,
                }
            )
            return {
                "assessment": updated_assessment,
                "opponent_objections": [],
                "opponent_check_failed": True,
                "opponent_error": err_msg,
                "trace": trace,
            }

        uploaded_names = [
            p.document.lower()
            for p in all_pages
            if p.document not in ("adjuster_notes.txt", "adjuster_followup.txt")
        ]
        has_fir = any("fir" in n or "police" in n for n in uploaded_names)
        has_invoice = any(k in n for n in uploaded_names for k in ("invoice", "bill", "repair", "estimate"))
        has_witness = any("witness" in n or "statement" in n for n in uploaded_names)
        has_non_fir_evidence = any(
            ev.verified
            and ev.document != "adjuster_notes.txt"
            and "fir" not in ev.document.lower()
            and "police" not in ev.document.lower()
            for ev in assessment.evidence
        )

        evaluated: list[OpponentObjection] = []
        serious_triggered = False

        for raw_obj in review.objections:
            obj = raw_obj.model_copy()
            quote_text = (obj.quote or "").strip()

            if quote_text:
                verified = verify_verbatim_quote(
                    quote_text,
                    all_pages,
                    document=obj.document,
                    page=obj.page,
                )
                obj.quote_verified = verified
                if not verified:
                    # Unverified quote cannot support an objection
                    obj.status = "not_supported"
            elif obj.missing_document:
                doc_type = _infer_missing_doc_type(obj)
                obj.missing_doc_type = doc_type  # type: ignore[assignment]
                already_uploaded = (
                    (doc_type == "fir" and has_fir)
                    or (doc_type == "repair_invoice" and has_invoice)
                    or (doc_type == "witness_statement" and has_witness)
                )
                if already_uploaded or len(obj.text.strip()) < 10:
                    obj.status = "not_supported"
                elif doc_type == "fir" and has_non_fir_evidence and obj.severity == "serious":
                    # Missing FIR is serious only if other verified evidence cannot establish fault
                    obj.severity = "minor"
            else:
                # Generic doubt with neither verified quote nor specific missing document
                obj.status = "not_supported"

            if obj.severity == "serious" and obj.status in ("supported", "not_established"):
                serious_triggered = True

            evaluated.append(obj)

        updated_assessment = assessment
        if serious_triggered and assessment.decision == "yes":
            updated_conflicts = list(assessment.conflicts)
            for obj in evaluated:
                if obj.severity == "serious" and obj.status in ("supported", "not_established"):
                    updated_conflicts.append(f"Opponent serious objection ({obj.status}): {obj.text}")
            updated_assessment = assessment.model_copy(
                update={
                    "decision": "unclear",
                    "conflicts": updated_conflicts,
                }
            )

        trace.append(
            {
                "step": "opponent_check",
                "tool": "OpponentReviewer + verify_verbatim_quote",
                "detail": (
                    f"Raised {len(evaluated)} objection(s); "
                    f"decision={'UNCLEAR (serious objection)' if serious_triggered else 'YES maintained'}."
                ),
            }
        )
        return {
            "assessment": updated_assessment,
            "opponent_objections": evaluated,
            "opponent_check_failed": False,
            "opponent_error": None,
            "trace": trace,
        }

    def node_finalize(state: SubrogationState) -> SubrogationState:
        claim = state["claim"]
        assessment = state["assessment"]
        assert assessment is not None
        trace = list(state.get("trace", []))

        # HARD GUARDRAIL: Zero LLM math — deterministic Python only
        effective_fault = assessment.other_party_fault_percent if assessment.decision == "yes" else 0
        calc = calculate_recovery(
            insurer_paid=claim.insurer_paid,
            deductible=claim.deductible,
            fault_percent=effective_fault,
        )
        draft_letter = build_masked_demand_letter(claim, assessment, calc)

        trace.append(
            {
                "step": "deterministic_math_and_draft",
                "tool": "calculator.calculate_recovery",
                "detail": (
                    f"Recoverable=INR {calc.total_recoverable:,.2f} "
                    f"(Insurer: {calc.insurer_recovery:,.2f}, Deductible Refund: {calc.customer_deductible_refund:,.2f})"
                ),
            }
        )
        return {
            "calculation": calc,
            "draft_letter_masked": draft_letter,
            "status": "awaiting_review",
            "trace": trace,
        }

    workflow = StateGraph(SubrogationState)
    workflow.add_node("kfk_check", node_kfk_check)
    workflow.add_node("extract_facts", node_extract_facts)
    workflow.add_node("investigate_decide", node_investigate_decide)
    workflow.add_node("search_docs", node_search_docs)
    workflow.add_node("human_interrupt", node_human_interrupt)
    workflow.add_node("assess_liability", node_assess_liability)
    workflow.add_node("opponent_check", node_opponent_check)
    workflow.add_node("finalize", node_finalize)

    workflow.set_entry_point("kfk_check")
    workflow.add_conditional_edges(
        "kfk_check",
        route_after_kfk,
        {"finalize": "finalize", "extract_facts": "extract_facts"},
    )
    workflow.add_edge("extract_facts", "investigate_decide")
    workflow.add_conditional_edges(
        "investigate_decide",
        route_investigation,
        {
            "search_docs": "search_docs",
            "human_interrupt": "human_interrupt",
            "assess_liability": "assess_liability",
        },
    )
    workflow.add_edge("search_docs", "investigate_decide")
    workflow.add_edge("human_interrupt", "investigate_decide")
    workflow.add_conditional_edges(
        "assess_liability",
        route_after_liability,
        {"opponent_check": "opponent_check", "finalize": "finalize"},
    )
    workflow.add_edge("opponent_check", "finalize")
    workflow.add_edge("finalize", END)

    return workflow.compile(checkpointer=checkpointer or MemorySaver())
