"""
Mocked integration tests for production pipeline gates.

Tests the actual before_agent_callback functions (gate_design_validator,
gate_image_generator) that are wired into DesignValidatorAgent and
ImageGeneratorAgent in production. Uses MockCallbackContext to avoid
ADK runner instantiation and paid API calls.

What these tests establish:
  - Valid designs pass both gates and reach ImageGeneratorAgent.
  - Blocking structural failures prevent DesignValidatorAgent from running
    (and therefore prevent final_design_concept from being set).
  - ImageGeneratorAgent is blocked when upstream gate fired, final_design_concept
    is absent, or final_design_concept has blocking failures.
  - Physical dependencies do NOT block image generation (design is eligible).
  - Missing validator output cannot produce unconditional approval.
  - The two gates chain correctly: a blocked pre-gate also blocks the image gate.

These tests do not cover the full ADK runner — they verify that the callback
logic itself is correct, which is the substance of the production gate.
"""

import pytest
from pathlib import Path

from google.genai import types

from dress_agent.validation.callbacks import (
    GATE_STATE_KEYS,
    _GATE_IMAGE_BLOCKED,
    _GATE_IMAGE_REASON,
    _GATE_PRE_BLOCKED,
    _GATE_PRE_REASON,
    gate_design_validator,
    gate_downstream,
    gate_image_generator,
)

TESTS_DIR = Path(__file__).parent
RESULTS_P1_03 = TESTS_DIR / "fixtures" / "p1_03"
RESULTS_P1_12 = TESTS_DIR / "fixtures" / "p1_12"


# ---------------------------------------------------------------------------
# MockCallbackContext — minimal stand-in for google.adk.agents.CallbackContext
# ---------------------------------------------------------------------------


class MockState(dict):
    """Dict that also supports the ADK State.get() interface."""

    def get(self, key, default=None):
        return super().get(key, default)


class MockCallbackContext:
    """Minimal mock of ADK CallbackContext for unit-testing gate callbacks.

    The real CallbackContext wraps a State object that tracks a delta.
    For testing purposes, a plain dict is sufficient because the callbacks
    only use state.get(key) and state[key] = value.
    """

    def __init__(self, state_dict=None):
        self.state = MockState(state_dict or {})


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _load(path: Path) -> str:
    return path.read_text(encoding="utf-8")


VALID_DESIGN = """\
**HERITAGE SILHOUETTE:** 1950s Fit-and-Flare Midi
**STYLE FABRIC/MATERIAL:** Chantilly lace
**MODERN ELEMENT:** Asymmetric diagonal seam

**TRANSFORMATION PLAN:**
PRESERVE: original collar and waist seam
MODIFY: hem length to midi
ADD: Chantilly lace overlay on upper bodice
REMOVE: None
HOW: flat-felled technique along diagonal design line
PHYSICAL DEPENDENCY: None

**IMAGE_PROMPT:** Black Chantilly lace overlay on 1950s midi dress.
**Neckline:** mock neck
**Sleeves:** sleeveless
**Length:** midi
**Silhouette:** fit-and-flare
**Fabric combination:** Chantilly lace over black pleated base
**Color:** black
**Key design details:**
  1. Chantilly lace on upper bodice
**Seamstress notes:** Apply lace flat-felled along diagonal.
**Overall vision:** Vintage charm with a modern touch.
"""

VALID_FINAL_DESIGN = """\
✅ עיצוב אושר ללא שינויים

**HERITAGE SILHOUETTE:** 1950s Fit-and-Flare Midi
**STYLE FABRIC/MATERIAL:** Chantilly lace
**MODERN ELEMENT:** Asymmetric diagonal seam

**TRANSFORMATION PLAN:**
PRESERVE: original collar and waist seam
MODIFY: hem length to midi
ADD: Chantilly lace overlay on upper bodice
REMOVE: None
HOW: flat-felled technique along diagonal design line
PHYSICAL DEPENDENCY: None

**IMAGE_PROMPT:** Black Chantilly lace overlay on 1950s midi dress.
**Neckline:** mock neck
**Sleeves:** sleeveless
**Length:** midi
**Silhouette:** fit-and-flare
**Fabric combination:** Chantilly lace over black pleated base
**Color:** black
**Key design details:**
  1. Chantilly lace on upper bodice
**Seamstress notes:** Apply lace flat-felled along diagonal.
**Overall vision:** Vintage charm with a modern touch.
"""

DESIGN_NO_PLAN = "Some design concept with no transformation plan."

DESIGN_WITH_PHYSICAL_DEP = """\
**HERITAGE SILHOUETTE:** 1950s Fit-and-Flare Midi
**STYLE FABRIC/MATERIAL:** jersey
**MODERN ELEMENT:** Side slit

**TRANSFORMATION PLAN:**
PRESERVE: original neckline
MODIFY: add side slit
ADD: None
REMOVE: None
HOW: N/A
PHYSICAL DEPENDENCY: Verify jersey stretch recovery along new neckline curve.

**IMAGE_PROMPT:** jersey midi dress with left side slit.
**Neckline:** mock neck
**Sleeves:** sleeveless
**Length:** midi
**Silhouette:** column
**Fabric combination:** original jersey
**Color:** original
**Key design details:**
  1. Left side slit
**Seamstress notes:** Ensure bar-tack at apex. Verify stretch recovery before proceeding.
**Overall vision:** Minimal and modern.
"""


# ---------------------------------------------------------------------------
# TestGateDesignValidator
# ---------------------------------------------------------------------------


class TestGateDesignValidator:
    """gate_design_validator: fires before DesignValidatorAgent."""

    def test_valid_design_passes_gate(self):
        ctx = MockCallbackContext({"design_concept": VALID_DESIGN})
        result = gate_design_validator(ctx)
        assert result is None, (
            "Valid design_concept should pass the gate (None = agent runs normally)"
        )
        assert not ctx.state.get(_GATE_PRE_BLOCKED)

    def test_missing_design_concept_blocks_gate(self):
        ctx = MockCallbackContext({})
        result = gate_design_validator(ctx)
        assert isinstance(result, types.Content), (
            "Absent design_concept should trigger gate"
        )
        assert ctx.state[_GATE_PRE_BLOCKED] is True
        assert "absent" in ctx.state[_GATE_PRE_REASON].lower()

    def test_no_transformation_plan_blocks_gate(self):
        # DESIGN_NO_PLAN contains "transformation plan" in lowercase — check_plan_present
        # uses re.IGNORECASE so it passes. But check_required_fields fails because none
        # of PRESERVE/MODIFY/ADD/REMOVE/HOW/PHYSICAL DEPENDENCY fields are present.
        ctx = MockCallbackContext({"design_concept": DESIGN_NO_PLAN})
        result = gate_design_validator(ctx)
        assert isinstance(result, types.Content), (
            "Missing required TRANSFORMATION PLAN fields is a blocking failure"
        )
        assert ctx.state[_GATE_PRE_BLOCKED] is True
        assert "blocking failure" in ctx.state[_GATE_PRE_REASON]

    def test_gate_records_reason_in_state(self):
        ctx = MockCallbackContext({"design_concept": DESIGN_NO_PLAN})
        gate_design_validator(ctx)
        assert _GATE_PRE_REASON in ctx.state
        assert ctx.state[_GATE_PRE_REASON]  # non-empty

    def test_design_with_physical_dep_passes_gate(self):
        # Physical dependencies are warnings (non-blocking) — gate should pass
        ctx = MockCallbackContext({"design_concept": DESIGN_WITH_PHYSICAL_DEP})
        result = gate_design_validator(ctx)
        assert result is None, (
            "Physical dependency is a warning, not a blocking failure — gate must pass"
        )
        assert not ctx.state.get(_GATE_PRE_BLOCKED)

    def test_fixture_dev01_old_blocked(self):
        """dev_01_old design_concept (no TRANSFORMATION PLAN) should block the gate."""
        path = RESULTS_P1_03 / "dev_01" / "DesignCreatorAgent" / "old_output.txt"
        if not path.exists():
            pytest.skip("P1-03 dev_01 old_output fixture not found")
        ctx = MockCallbackContext({"design_concept": _load(path)})
        result = gate_design_validator(ctx)
        assert isinstance(result, types.Content), (
            "dev_01_old design_concept should trigger gate (missing TRANSFORMATION PLAN)"
        )
        assert ctx.state[_GATE_PRE_BLOCKED] is True

    def test_fixture_dev03_new_passes(self):
        """dev_03_new design_concept (complete with PHYSICAL DEPENDENCY) should pass."""
        path = RESULTS_P1_03 / "dev_03" / "DesignCreatorAgent" / "new_output.txt"
        if not path.exists():
            pytest.skip("P1-03 dev_03 new_output fixture not found")
        ctx = MockCallbackContext({"design_concept": _load(path)})
        result = gate_design_validator(ctx)
        assert result is None, "dev_03_new design_concept should pass the gate"


# ---------------------------------------------------------------------------
# TestGateImageGenerator
# ---------------------------------------------------------------------------


class TestGateImageGenerator:
    """gate_image_generator: fires before ImageGeneratorAgent."""

    def test_valid_final_concept_passes_gate(self):
        ctx = MockCallbackContext({"final_design_concept": VALID_FINAL_DESIGN})
        result = gate_image_generator(ctx)
        assert result is None, (
            "Valid final_design_concept should pass the gate"
        )
        assert not ctx.state.get(_GATE_IMAGE_BLOCKED)

    def test_upstream_blocked_propagates(self):
        # Simulate gate_design_validator having fired
        ctx = MockCallbackContext({
            _GATE_PRE_BLOCKED: True,
            _GATE_PRE_REASON: "1 blocking failure(s): plan_present",
            "design_concept": DESIGN_NO_PLAN,
        })
        result = gate_image_generator(ctx)
        assert isinstance(result, types.Content), (
            "Upstream blocked state must propagate to image gate"
        )
        assert ctx.state[_GATE_IMAGE_BLOCKED] is True
        assert "upstream blocked" in ctx.state[_GATE_IMAGE_REASON]

    def test_missing_final_concept_blocks_gate(self):
        # final_design_concept absent — DesignValidatorAgent did not complete
        ctx = MockCallbackContext({"design_concept": VALID_DESIGN})
        result = gate_image_generator(ctx)
        assert isinstance(result, types.Content), (
            "Missing final_design_concept must block image generation"
        )
        assert ctx.state[_GATE_IMAGE_BLOCKED] is True
        assert "absent" in ctx.state[_GATE_IMAGE_REASON].lower()

    def test_missing_final_concept_cannot_produce_approval(self):
        # Specific requirement: missing validator output ≠ unconditional approval
        ctx = MockCallbackContext({})
        result = gate_image_generator(ctx)
        assert isinstance(result, types.Content), (
            "Missing validator output must not allow image generation to proceed"
        )
        reason = ctx.state.get(_GATE_IMAGE_REASON, "")
        assert "absent" in reason.lower() or "did not complete" in reason.lower()

    def test_blocking_failures_in_final_concept_block_gate(self):
        # final_design_concept with structural failures (no TRANSFORMATION PLAN)
        ctx = MockCallbackContext({"final_design_concept": "No plan here."})
        result = gate_image_generator(ctx)
        assert isinstance(result, types.Content), (
            "Blocking failures in final_design_concept must block image generation"
        )
        assert ctx.state[_GATE_IMAGE_BLOCKED] is True

    def test_physical_dep_does_not_block_image_generation(self):
        # Physical dependencies are warnings — image generation should proceed
        final_with_phys_dep = "✅ עיצוב אושר ללא שינויים\n\n" + DESIGN_WITH_PHYSICAL_DEP
        ctx = MockCallbackContext({"final_design_concept": final_with_phys_dep})
        result = gate_image_generator(ctx)
        assert result is None, (
            "Physical dependency is a warning (non-blocking) — "
            "image generation must proceed for conditionally approved designs"
        )
        assert not ctx.state.get(_GATE_IMAGE_BLOCKED)

    def test_fixture_dev01_old_chain_both_gates_fire(self):
        """Full chain: dev_01_old with no plan → both gates fire, image blocked."""
        design_path = RESULTS_P1_03 / "dev_01" / "DesignCreatorAgent" / "old_output.txt"
        final_path = RESULTS_P1_12 / "dev_01_old" / "DesignValidatorAgent" / "output.txt"
        if not design_path.exists() or not final_path.exists():
            pytest.skip("P1-12 dev_01_old fixtures not found")
        design_concept = _load(design_path)
        # In production, final_design_concept would be absent (DesignValidator skipped).
        # Simulate the state as it would exist after gate_design_validator fires:
        ctx = MockCallbackContext({"design_concept": design_concept})
        pre_result = gate_design_validator(ctx)
        assert isinstance(pre_result, types.Content), "gate_design_validator must fire"
        assert ctx.state[_GATE_PRE_BLOCKED] is True

        # Now simulate gate_image_generator — final_design_concept is absent
        # (because DesignValidatorAgent was skipped, output_key was never set)
        image_result = gate_image_generator(ctx)
        assert isinstance(image_result, types.Content), "gate_image_generator must fire"
        assert ctx.state[_GATE_IMAGE_BLOCKED] is True

    def test_fixture_dev03_new_valid_chain_passes(self):
        """Full chain: dev_03_new passes both gates (physical dep is non-blocking)."""
        design_path = RESULTS_P1_03 / "dev_03" / "DesignCreatorAgent" / "new_output.txt"
        final_path = RESULTS_P1_12 / "dev_03_new" / "DesignValidatorAgent" / "output.txt"
        if not design_path.exists() or not final_path.exists():
            pytest.skip("P1-12 dev_03_new fixtures not found")
        design_concept = _load(design_path)
        final_design_concept = _load(final_path)

        ctx = MockCallbackContext({"design_concept": design_concept})
        pre_result = gate_design_validator(ctx)
        assert pre_result is None, "gate_design_validator must pass for dev_03_new"

        ctx.state["final_design_concept"] = final_design_concept
        image_result = gate_image_generator(ctx)
        assert image_result is None, (
            "gate_image_generator must pass for dev_03_new — "
            "physical dep is non-blocking, design is conditionally approved"
        )
        assert not ctx.state.get(_GATE_IMAGE_BLOCKED)


# ---------------------------------------------------------------------------
# Final integration check: three properties verified with offline tests
# ---------------------------------------------------------------------------


class TestFinalIntegrationCheck:
    """
    Offline verification of three integration properties:
    1. ImageGeneratorAgent respects design_eligible, including status inconsistencies.
    2. Blocked image generation does not trigger downstream paid operations.
    3. Prior-run state cannot bypass the validation gates.
    """

    # ── Property 1: design_eligible respects status inconsistency (plan body only) ─

    def test_seamstress_notes_addition_does_not_block_image_gate(self):
        """P2-01: Seamstress notes additions are legitimate validator annotations.
        When only Seamstress notes differ (not TRANSFORMATION PLAN body), the gate
        must NOT block — status_inconsistency_detected=False, design_eligible=True.
        """
        modified_final = VALID_FINAL_DESIGN.replace(
            "**Seamstress notes:** Apply lace flat-felled along diagonal.",
            "**Seamstress notes:** Apply lace flat-felled along diagonal. Advisory: physical dependency note added.",
        )
        ctx = MockCallbackContext({
            "design_concept": VALID_DESIGN,
            "final_design_concept": modified_final,
        })
        result = gate_image_generator(ctx)
        assert result is None, (
            "Seamstress notes additions must NOT block image generation (P2-01)"
        )
        assert ctx.state.get(_GATE_IMAGE_BLOCKED) is not True

    def test_transformation_plan_change_blocks_image_gate(self):
        """P2-01: If TRANSFORMATION PLAN body changed while claiming 'approved unchanged',
        status_inconsistency_detected=True → design_eligible=False → gate fires.
        """
        modified_final = VALID_FINAL_DESIGN.replace(
            "PRESERVE: original collar and waist seam",
            "PRESERVE: original collar and waist seam, added panel",
        )
        ctx = MockCallbackContext({
            "design_concept": VALID_DESIGN,
            "final_design_concept": modified_final,
        })
        result = gate_image_generator(ctx)
        assert isinstance(result, types.Content), (
            "TRANSFORMATION PLAN body change while claiming 'approved unchanged' must block"
        )
        assert ctx.state[_GATE_IMAGE_BLOCKED] is True
        assert "status inconsistency" in ctx.state[_GATE_IMAGE_REASON].lower()

    def test_fixture_dev01_new_seamstress_only_does_not_block_image(self):
        """P2-01: dev_01_new changed only Seamstress notes — image gate must NOT fire."""
        design_path = RESULTS_P1_03 / "dev_01" / "DesignCreatorAgent" / "new_output.txt"
        final_path = RESULTS_P1_12 / "dev_01_new" / "DesignValidatorAgent" / "output.txt"
        if not design_path.exists() or not final_path.exists():
            pytest.skip("P1-12 dev_01_new fixtures not found")
        ctx = MockCallbackContext({
            "design_concept": _load(design_path),
            "final_design_concept": _load(final_path),
        })
        result = gate_image_generator(ctx)
        assert result is None, (
            "dev_01_new only extended Seamstress notes — P2-01 must not block image gate"
        )

    def test_fixture_dev04_new_seamstress_only_does_not_block_image(self):
        """P2-01: dev_04_new changed only Seamstress notes — image gate must NOT fire."""
        design_path = RESULTS_P1_03 / "dev_04" / "DesignCreatorAgent" / "new_output.txt"
        final_path = RESULTS_P1_12 / "dev_04_new" / "DesignValidatorAgent" / "output.txt"
        if not design_path.exists() or not final_path.exists():
            pytest.skip("P1-12 dev_04_new fixtures not found")
        ctx = MockCallbackContext({
            "design_concept": _load(design_path),
            "final_design_concept": _load(final_path),
        })
        result = gate_image_generator(ctx)
        assert result is None, (
            "dev_04_new only extended Seamstress notes — P2-01 must not block image gate"
        )

    # ── Property 2: blocked image gate blocks downstream paid operations ────

    def test_downstream_gate_blocks_when_image_gate_blocked(self):
        """gate_downstream fires when image_gate_blocked=True in state.

        SketchValidatorAgent, SeamstressGuideAgent, SeamstressValidatorAgent all
        use gate_downstream. This test verifies the shared gate fires correctly.
        """
        ctx = MockCallbackContext({
            _GATE_IMAGE_BLOCKED: True,
            _GATE_IMAGE_REASON: "upstream blocked: 1 blocking failure(s): plan_present",
        })
        result = gate_downstream(ctx)
        assert isinstance(result, types.Content), (
            "gate_downstream must fire when image_gate_blocked=True"
        )

    def test_downstream_gate_passes_when_image_not_blocked(self):
        """gate_downstream passes when image_gate_blocked is False or absent."""
        ctx = MockCallbackContext({_GATE_IMAGE_BLOCKED: False})
        assert gate_downstream(ctx) is None

        ctx2 = MockCallbackContext({})
        assert gate_downstream(ctx2) is None

    def test_full_chain_bad_design_all_downstream_blocked(self):
        """Full chain: bad design_concept → all gates fire → downstream blocked.

        Verifies that a design with blocking structural failures prevents all
        paid downstream operations via the two-gate chain.
        """
        ctx = MockCallbackContext({"design_concept": DESIGN_NO_PLAN})

        # Gate 1: design validator gate fires
        pre_result = gate_design_validator(ctx)
        assert isinstance(pre_result, types.Content)
        assert ctx.state[_GATE_PRE_BLOCKED] is True

        # Gate 2: image generator gate fires (upstream blocked + no final_concept)
        image_result = gate_image_generator(ctx)
        assert isinstance(image_result, types.Content)
        assert ctx.state[_GATE_IMAGE_BLOCKED] is True

        # Gate 3: downstream gate fires (SketchValidator, SeamstressGuide, SeamstressValidator)
        sketch_result = gate_downstream(ctx)
        guide_result = gate_downstream(ctx)
        validator_result = gate_downstream(ctx)
        assert isinstance(sketch_result, types.Content)
        assert isinstance(guide_result, types.Content)
        assert isinstance(validator_result, types.Content)

    # ── Property 3: prior-run state cannot bypass validation gates ──────────

    def test_stale_blocked_state_cleared_by_valid_design(self):
        """Stale pre_design_gate_blocked=True from prior run is overwritten.

        Scenario: prior run had a bad design (gate blocked). New run has a valid
        design. Gate must reset the stale state and return None.
        """
        stale_state = {
            "design_concept": VALID_DESIGN,
            _GATE_PRE_BLOCKED: True,  # stale from prior run
            _GATE_PRE_REASON: "stale reason from prior run",
        }
        ctx = MockCallbackContext(stale_state)
        result = gate_design_validator(ctx)
        assert result is None, (
            "Valid design must pass gate even if prior run left blocked=True in state"
        )
        assert ctx.state[_GATE_PRE_BLOCKED] is False, (
            "gate_design_validator must reset pre_design_gate_blocked to False on pass"
        )

    def test_stale_unblocked_state_does_not_bypass_invalid_design(self):
        """Stale pre_design_gate_blocked=False from prior run does not bypass bad design.

        Scenario: prior run had a valid design. New run has bad design_concept.
        Gate must detect failure regardless of stale state.
        """
        stale_state = {
            "design_concept": DESIGN_NO_PLAN,
            _GATE_PRE_BLOCKED: False,  # stale from prior successful run
            _GATE_PRE_REASON: "",
        }
        ctx = MockCallbackContext(stale_state)
        result = gate_design_validator(ctx)
        assert isinstance(result, types.Content), (
            "Bad design must trigger gate regardless of prior run's unblocked state"
        )
        assert ctx.state[_GATE_PRE_BLOCKED] is True

    def test_gate_state_keys_constant_covers_all_keys(self):
        """GATE_STATE_KEYS constant includes all keys written by gate functions."""
        assert _GATE_PRE_BLOCKED in GATE_STATE_KEYS
        assert _GATE_PRE_REASON in GATE_STATE_KEYS
        assert _GATE_IMAGE_BLOCKED in GATE_STATE_KEYS
        assert _GATE_IMAGE_REASON in GATE_STATE_KEYS

    def test_image_gate_reset_clears_stale_blocked_state(self):
        """gate_image_generator resets image_gate_blocked on pass.

        Scenario: prior run left image_gate_blocked=True. New run has valid designs.
        Image gate must reset the flag when the design passes.
        """
        ctx = MockCallbackContext({
            "design_concept": VALID_DESIGN,
            "final_design_concept": VALID_FINAL_DESIGN,
            _GATE_PRE_BLOCKED: False,
            _GATE_IMAGE_BLOCKED: True,  # stale from prior blocked run
            _GATE_IMAGE_REASON: "stale reason",
        })
        result = gate_image_generator(ctx)
        assert result is None, (
            "Valid design passes image gate even if prior run left image_gate_blocked=True"
        )
        assert ctx.state[_GATE_IMAGE_BLOCKED] is False, (
            "gate_image_generator must reset image_gate_blocked to False on pass"
        )
