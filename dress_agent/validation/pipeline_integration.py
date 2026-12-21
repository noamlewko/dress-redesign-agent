"""
Pipeline-level integration of deterministic validation checks.

Runs plan_checks on both DesignCreatorAgent output (design_concept) and
DesignValidatorAgent output (final_design_concept), then computes a unified
validation status that explicitly distinguishes:

  technical_execution_success  — pipeline ran without exception (set by caller)
  structural_validity          — all deterministic blocking checks passed on
                                  both design_concept and final_design_concept
  semantic_validity            — None when AI validation did not run;
                                  False when fabrication detected or status
                                  inconsistency found; True when AI ran and
                                  no deterministically-detectable semantic
                                  failures were found. True does NOT mean full
                                  semantic correctness — it means no detectable
                                  failures. Absence of detected errors is not
                                  proof of semantic correctness.
  has_unresolved_physical_dependencies — final_design_concept PHYSICAL DEPENDENCY
                                  field has content; physical inspection required
                                  before execution
  design_approved              — unconditionally approved: structural_validity=True,
                                  semantic_validity=True, no physical dependencies,
                                  AI validation ran. Mutually exclusive with
                                  design_conditionally_approved.
  design_conditionally_approved — conditionally approved: structural_validity=True,
                                  semantic_validity=True, has physical dependencies,
                                  AI validation ran. Mutually exclusive with
                                  design_approved.
  design_eligible              — design_approved OR design_conditionally_approved.
                                  The gate flag for downstream paid operations.

Invariants:
  - design_approved and design_conditionally_approved are mutually exclusive.
  - Neither can be True when final_design_concept was not provided (AI did not run).
  - semantic_validity=None ≠ semantic_validity=True. Missing validator output
    cannot produce unconditional approval.
  - technical_execution_success is independent of all validation states.

Blocking failures cannot silently proceed as approved designs:
  design_approved and design_eligible are False whenever pre_check or post_check
  has blocking failures, fabrication was detected, status was inconsistent, or
  the AI validator did not run.

This module makes no API calls. Called from run.py after final session state
is available.
"""

import re
from typing import Optional

from .plan_checks import (
    _extract_plan_block,
    _extract_plan_field,
    _is_empty_field,
    run_all_checks,
)


_STATUS_MISSING_PLAN = "⚠️ תוכנית שינוי חסרה"
_STATUS_APPROVED_UNCHANGED = "✅ עיצוב אושר ללא שינויים"


def _extract_ai_status_lines(text: str) -> str:
    """Return validation status line(s) from the top of validator output."""
    lines = []
    for line in text.strip().splitlines():
        s = line.strip()
        if s.startswith(("✅", "⚠️")):
            lines.append(s)
        elif not s:
            continue
        else:
            break
    return "\n".join(lines)


def _design_has_unresolved_physical_dependencies(design_concept: str) -> bool:
    """Return True when PHYSICAL DEPENDENCY field has substantive content."""
    block = _extract_plan_block(design_concept)
    if block is None:
        return False
    dep = _extract_plan_field(block, "PHYSICAL DEPENDENCY")
    return not _is_empty_field(dep)


def validate_design_outputs(
    design_concept: str,
    final_design_concept: Optional[str] = None,
) -> dict:
    """
    Run deterministic checks on both design pipeline outputs and return a
    structured validation status.

    Args:
        design_concept: Output from DesignCreatorAgent (state key: design_concept).
        final_design_concept: Output from DesignValidatorAgent including status
            lines at the top (state key: final_design_concept). Pass None when
            the validator did not run (e.g. single-agent replay of an earlier step,
            or when gate_design_validator blocked the DesignValidatorAgent).

    Returns a dict with:
        pre_check_summary              str — deterministic check summary on design_concept
        pre_check_has_blocking_failures bool
        pre_check_blocking_ids         list[str] — check_id of each blocking failure
        post_check_summary             str — deterministic check summary on final_design_concept
        post_check_has_blocking_failures bool
        status_inconsistency_detected  bool — validator claimed 'unchanged' but content changed
        ai_validator_status            str — first status line(s) from final_design_concept
        ai_reported_missing_plan       bool — AI explicitly flagged missing TRANSFORMATION PLAN
        fabrication_detected           bool — plan absent AND AI did not flag it (AI fabricated)
        has_unresolved_physical_dependencies bool — physical inspection required before execution
        structural_validity            bool — no blocking failures on either output
        semantic_validity              None|bool
            None  = AI validation did not run (final_design_concept absent)
            False = fabrication detected OR status inconsistency (evidence of semantic failure)
            True  = AI ran, no deterministically-detectable semantic failures found.
                    Does NOT mean full semantic correctness — absence of detected errors
                    is not proof of correctness. AI semantic checks (MODERN ELEMENT↔IMAGE_PROMPT
                    consistency, material compatibility, etc.) are not fully captured here.
        design_approved                bool — unconditionally approved (see module docstring)
        design_conditionally_approved  bool — conditionally approved (see module docstring)
        design_eligible                bool — design_approved OR design_conditionally_approved
        technical_execution_success    None|bool — set by caller (run.py)
        summary                        str — human-readable single-line status
    """
    # ── Pre-check: design_concept (DesignCreator output) ───────────────────
    pre_report = run_all_checks(design_concept)
    pre_has_blocking = pre_report.has_blocking_failures
    pre_summary = pre_report.summary()
    pre_blocking_ids = [c.check_id for c in pre_report.blocking_failures]

    # ── Post-check: final_design_concept (DesignValidator output) ──────────
    post_has_blocking = False
    post_summary = "skipped — final_design_concept not provided"
    status_inconsistency = False
    ai_status = ""
    ai_reported_missing_plan = False
    has_unresolved_phys_dep = False
    validator_ran = bool(final_design_concept)

    if final_design_concept:
        post_report = run_all_checks(
            final_design_concept,
            validator_input=design_concept,
            validator_output=final_design_concept,
        )
        post_has_blocking = post_report.has_blocking_failures
        post_summary = post_report.summary()

        sc_checks = [c for c in post_report.warnings if c.check_id == "status_consistency"]
        status_inconsistency = bool(sc_checks and not sc_checks[0].passed)

        ai_status = _extract_ai_status_lines(final_design_concept)
        ai_reported_missing_plan = _STATUS_MISSING_PLAN in ai_status

        has_unresolved_phys_dep = _design_has_unresolved_physical_dependencies(
            final_design_concept
        )

    # ── Fabrication detection ──────────────────────────────────────────────
    # If design_concept is structurally missing a TRANSFORMATION PLAN AND the
    # AI validator did not flag it, the AI likely fabricated content to fill the gap.
    fabrication_detected = (
        pre_has_blocking
        and "plan_present" in pre_blocking_ids
        and validator_ran
        and not ai_reported_missing_plan
    )

    # ── Validity summary ───────────────────────────────────────────────────
    structural_valid = not pre_has_blocking and not post_has_blocking

    # semantic_validity: None when AI did not run; bool when it did.
    # True means "AI ran and no deterministically-detectable semantic failures found."
    # This is NOT full semantic correctness — only the absence of detected failures.
    if not validator_ran:
        semantic_valid = None
    elif fabrication_detected or status_inconsistency:
        semantic_valid = False
    else:
        semantic_valid = True

    # design_approved and design_conditionally_approved are mutually exclusive.
    # Both require: AI ran + structural valid + semantic valid.
    base_eligible = (
        structural_valid
        and validator_ran
        and semantic_valid is True
    )
    design_conditionally_approved = base_eligible and has_unresolved_phys_dep
    design_approved = base_eligible and not has_unresolved_phys_dep
    design_eligible = design_approved or design_conditionally_approved

    # ── Human-readable summary ─────────────────────────────────────────────
    if design_conditionally_approved:
        summary = "conditionally approved — physical inspection required before execution"
    elif design_approved:
        summary = "design fully approved"
    elif not validator_ran:
        summary = (
            "design not approved: AI validation did not run "
            "(final_design_concept absent — missing validator output cannot produce approval)"
        )
    else:
        reasons = []
        if pre_has_blocking:
            reasons.append(f"structural failures on design_concept: {pre_summary}")
        if post_has_blocking:
            reasons.append(f"structural failures on final_design_concept: {post_summary}")
        if fabrication_detected:
            reasons.append(
                "AI validator fabricated content — TRANSFORMATION PLAN was absent "
                "and AI did not flag it"
            )
        if status_inconsistency:
            reasons.append(
                "status inconsistency: validator claimed 'approved unchanged' "
                "but Seamstress notes or TRANSFORMATION PLAN were modified"
            )
        summary = "design not approved: " + "; ".join(reasons)

    return {
        "pre_check_summary": pre_summary,
        "pre_check_has_blocking_failures": pre_has_blocking,
        "pre_check_blocking_ids": pre_blocking_ids,
        "post_check_summary": post_summary,
        "post_check_has_blocking_failures": post_has_blocking,
        "status_inconsistency_detected": status_inconsistency,
        "ai_validator_status": ai_status,
        "ai_reported_missing_plan": ai_reported_missing_plan,
        "fabrication_detected": fabrication_detected,
        "has_unresolved_physical_dependencies": has_unresolved_phys_dep,
        "structural_validity": structural_valid,
        "semantic_validity": semantic_valid,
        "design_approved": design_approved,
        "design_conditionally_approved": design_conditionally_approved,
        "design_eligible": design_eligible,
        "technical_execution_success": None,  # filled in by caller
        "summary": summary,
    }
