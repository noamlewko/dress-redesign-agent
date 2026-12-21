"""
Production pipeline gates — before_agent_callback functions for ADK sub-agents.

Gate flow:
  DesignCreatorAgent produces design_concept
      ↓ gate_design_validator (before_agent_callback on DesignValidatorAgent)
  DesignValidatorAgent [skipped when design_concept has blocking structural failures]
      ↓ gate_image_generator (before_agent_callback on ImageGeneratorAgent)
  ImageGeneratorAgent [skipped when design is not eligible]
      ↓ gate_downstream (before_agent_callback on Sketch/Seamstress agents)
  SketchValidatorAgent, SeamstressGuideAgent, SeamstressValidatorAgent [skipped when
  image generation was blocked — no paid downstream calls on invalid designs]

Each gate ALWAYS resets its own gate state key (True or False) on every invocation.
This prevents prior-run state from bypassing gates in replay mode.

Gate state keys written to session state:
  pre_design_gate_blocked   bool   True when design_concept has blocking structural failures
  pre_design_gate_reason    str    Human-readable summary of blocking failures
  image_gate_blocked        bool   True when image generation is skipped
  image_gate_reason         str    Human-readable reason image generation was skipped

Stale gate state from prior runs is cleared by load_prior_state in run.py.
"""

from typing import Optional

from google.genai import types

from .plan_checks import run_all_checks, strip_exploration_block

_GATE_PRE_BLOCKED = "pre_design_gate_blocked"
_GATE_PRE_REASON = "pre_design_gate_reason"
_GATE_IMAGE_BLOCKED = "image_gate_blocked"
_GATE_IMAGE_REASON = "image_gate_reason"

# All gate state keys — used by run.py to clear stale state before replay runs
GATE_STATE_KEYS = frozenset({
    _GATE_PRE_BLOCKED,
    _GATE_PRE_REASON,
    _GATE_IMAGE_BLOCKED,
    _GATE_IMAGE_REASON,
})


def gate_design_validator(callback_context) -> Optional[types.Content]:
    """Before-agent gate for DesignValidatorAgent.

    Runs structural (deterministic) checks on design_concept. If blocking
    failures are found, the agent is skipped and the failure is recorded in
    state so that gate_image_generator also fires.

    Always resets _GATE_PRE_BLOCKED (even on pass) to prevent stale prior-run
    state from incorrectly blocking or unblocking a fresh run.

    Returns:
        types.Content to skip DesignValidatorAgent, or None to proceed normally.
    """
    # Always reset gate state — clears any stale value from prior runs
    callback_context.state[_GATE_PRE_BLOCKED] = False
    callback_context.state[_GATE_PRE_REASON] = ""

    design_concept = callback_context.state.get("design_concept", "")

    if not design_concept:
        reason = "design_concept absent — DesignCreatorAgent did not complete"
        callback_context.state[_GATE_PRE_BLOCKED] = True
        callback_context.state[_GATE_PRE_REASON] = reason
        return types.Content(
            role="model",
            parts=[types.Part(text=f"[DesignValidator gated: {reason}]")],
        )

    # Strip exploration block before validator reads design_concept.
    # Exploration notes are internal to DesignCreatorAgent — they must not
    # reach AI validation, structural checks, or status-consistency comparison.
    # Preserve the raw output (with exploration) separately for evaluation.
    cleaned = strip_exploration_block(design_concept)
    if cleaned != design_concept:
        callback_context.state["design_concept_with_exploration"] = design_concept
        callback_context.state["design_concept"] = cleaned
        design_concept = cleaned

    report = run_all_checks(design_concept)
    if report.has_blocking_failures:
        reason = report.summary()
        callback_context.state[_GATE_PRE_BLOCKED] = True
        callback_context.state[_GATE_PRE_REASON] = reason
        return types.Content(
            role="model",
            parts=[
                types.Part(
                    text=(
                        f"[DesignValidator gated: structural validation failed — {reason}. "
                        "DesignCreatorAgent must produce a complete TRANSFORMATION PLAN "
                        "before AI validation can proceed.]"
                    )
                )
            ],
        )

    return None


def gate_image_generator(callback_context) -> Optional[types.Content]:
    """Before-agent gate for ImageGeneratorAgent.

    Checks four conditions (in priority order):
    1. Upstream gate fired (pre_design_gate_blocked = True in state).
    2. final_design_concept absent — DesignValidatorAgent did not complete.
    3. final_design_concept has structural blocking failures.
    4. Status inconsistency — validator claimed 'unchanged' but content was modified.
       A status inconsistency means design_eligible=False; image generation must not
       proceed on a design whose validation status does not match its actual state.

    Physical dependencies are NOT a blocking condition. A design with unresolved
    physical inspection requirements is conditionally approved and eligible for image
    generation (design_conditionally_approved=True).

    Always resets _GATE_IMAGE_BLOCKED to prevent stale state from prior runs.

    Returns:
        types.Content to skip ImageGeneratorAgent, or None to proceed normally.
    """
    # Always reset gate state — clears any stale value from prior runs
    callback_context.state[_GATE_IMAGE_BLOCKED] = False
    callback_context.state[_GATE_IMAGE_REASON] = ""

    # Condition 1: upstream gate fired
    if callback_context.state.get(_GATE_PRE_BLOCKED):
        upstream_reason = callback_context.state.get(
            _GATE_PRE_REASON, "upstream design validation blocked"
        )
        reason = f"upstream blocked: {upstream_reason}"
        callback_context.state[_GATE_IMAGE_BLOCKED] = True
        callback_context.state[_GATE_IMAGE_REASON] = reason
        return types.Content(
            role="model",
            parts=[types.Part(text=f"[ImageGenerator gated: {reason}]")],
        )

    # Condition 2: AI validation did not complete
    final_concept = callback_context.state.get("final_design_concept", "")
    if not final_concept:
        reason = (
            "final_design_concept absent — DesignValidatorAgent did not complete. "
            "Missing validator output cannot produce unconditional approval."
        )
        callback_context.state[_GATE_IMAGE_BLOCKED] = True
        callback_context.state[_GATE_IMAGE_REASON] = reason
        return types.Content(
            role="model",
            parts=[types.Part(text=f"[ImageGenerator gated: {reason}]")],
        )

    # Condition 3: structural blocking failures in the corrected concept
    struct_report = run_all_checks(final_concept)
    if struct_report.has_blocking_failures:
        reason = f"structural failures in final_design_concept: {struct_report.summary()}"
        callback_context.state[_GATE_IMAGE_BLOCKED] = True
        callback_context.state[_GATE_IMAGE_REASON] = reason
        return types.Content(
            role="model",
            parts=[types.Part(text=f"[ImageGenerator gated: {reason}]")],
        )

    # Condition 4: status inconsistency — validator claimed unchanged but content differs
    # This is a semantic failure that makes design_eligible=False.
    design_concept = callback_context.state.get("design_concept", "")
    if design_concept:
        sc_report = run_all_checks(
            final_concept,
            validator_input=design_concept,
            validator_output=final_concept,
        )
        sc_checks = [c for c in sc_report.warnings if c.check_id == "status_consistency"]
        if sc_checks and not sc_checks[0].passed:
            reason = (
                "status inconsistency detected: validator claimed 'approved unchanged' "
                "but Seamstress notes or TRANSFORMATION PLAN were modified. "
                "design_eligible=False; image generation blocked."
            )
            callback_context.state[_GATE_IMAGE_BLOCKED] = True
            callback_context.state[_GATE_IMAGE_REASON] = reason
            return types.Content(
                role="model",
                parts=[types.Part(text=f"[ImageGenerator gated: {reason}]")],
            )

    return None  # design is eligible — proceed to image generation


def gate_downstream(callback_context) -> Optional[types.Content]:
    """Before-agent gate for SketchValidatorAgent, SeamstressGuideAgent, SeamstressValidatorAgent.

    Skips the agent when image generation was blocked (image_gate_blocked=True).
    Prevents paid API calls (sketch vision checks, guide generation, guide validation)
    from running on designs that did not reach image generation.

    Returns:
        types.Content to skip the agent, or None to proceed normally.
    """
    if callback_context.state.get(_GATE_IMAGE_BLOCKED):
        reason = callback_context.state.get(
            _GATE_IMAGE_REASON, "image generation was blocked"
        )
        return types.Content(
            role="model",
            parts=[types.Part(text=f"[downstream agent gated: {reason}]")],
        )
    return None
