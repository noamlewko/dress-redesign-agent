"""
Behavioral tests for generation_approach propagation through run.py → ADK → tool.

Covers the gap identified in Phase 2: generation_approach was not set in run.py
full-mode initial_state, causing text_only fallback for all Phase 2 baseline runs.

Three test classes:
  1. TestBuildFullInitialState   — unit tests for the extracted build function
  2. TestGenerationApproachEndToEnd — full chain: ADK session → ToolContext → tool routing
  3. TestProductionRegenerationPath — validate_sketch triggers regen → hybrid used throughout
"""
import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

# run.py is not an installed package — add its directory to path
sys.path.insert(0, str(Path(__file__).parent / "baseline" / "scripts"))

from run import build_full_initial_state
from dress_agent.tools.imagen_tool import (
    GENERATION_APPROACH_KEY,
    DEFAULT_GENERATION_APPROACH,
    generate_dress_sketch,
)

DESIGN_WITH_IMAGE_PROMPT = """\
IMAGE_PROMPT: Red floral midi dress
PRESERVE: Floral print, red base color, A-line silhouette
MODIFY: Neckline to V-neck
ADD: Self-fabric tie at center waist
REMOVE: Center back zipper
"""


class MockToolContext:
    def __init__(self, state=None):
        self.state = state or {}


# ── A. Unit tests for build_full_initial_state() ─────────────────────────────


class TestBuildFullInitialState:

    def test_includes_generation_approach(self):
        """build_full_initial_state() returns a dict with the generation_approach key."""
        state = build_full_initial_state({})
        assert GENERATION_APPROACH_KEY in state

    def test_defaults_to_hybrid(self):
        """Empty case_data → default is DEFAULT_GENERATION_APPROACH ('hybrid')."""
        state = build_full_initial_state({})
        assert state[GENERATION_APPROACH_KEY] == DEFAULT_GENERATION_APPROACH
        assert DEFAULT_GENERATION_APPROACH == "hybrid"

    def test_respects_case_override_to_text_only(self):
        """case_data with generation_approach='text_only' overrides the default."""
        state = build_full_initial_state({GENERATION_APPROACH_KEY: "text_only"})
        assert state[GENERATION_APPROACH_KEY] == "text_only"


# ── B. Full chain: build → ADK session → MockToolContext → tool routing ───────


class TestGenerationApproachEndToEnd:

    def _make_image_response(self):
        part = MagicMock()
        part.inline_data = MagicMock()
        part.inline_data.data = b"\x89PNG\r\n\x1a\nFAKE"
        part.text = None
        content = MagicMock()
        content.parts = [part]
        candidate = MagicMock()
        candidate.content = content
        response = MagicMock()
        response.candidates = [candidate]
        return response

    def test_hybrid_full_chain_via_adk(self, tmp_path):
        """run.py build → ADK session → MockToolContext → generate_dress_sketch_hybrid called.

        Verifies: original_image_path and final_design_concept reach the tool during
        initial generation (not regeneration).
        """
        from google.adk.sessions import InMemorySessionService

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8FAKE")
        sketch_path = str(tmp_path / "output" / "sketch.png")
        (tmp_path / "output").mkdir()

        # Build via actual production function — not hand-constructed
        initial_state = build_full_initial_state({GENERATION_APPROACH_KEY: "hybrid"})
        initial_state["original_image_path"] = str(fake_jpg)
        initial_state["sketch_path"] = sketch_path
        initial_state["final_design_concept"] = DESIGN_WITH_IMAGE_PROMPT

        ss = InMemorySessionService()
        asyncio.run(ss.create_session(
            app_name="test_hybrid_chain", user_id="u", session_id="s1",
            state=initial_state,
        ))
        session = asyncio.run(ss.get_session(
            app_name="test_hybrid_chain", user_id="u", session_id="s1"
        ))
        tc = MockToolContext(state=dict(session.state))

        hybrid_calls = []

        def capture_hybrid(**kwargs):
            hybrid_calls.append(kwargs)
            return "output/sketch_hybrid.png"

        with patch("dress_agent.tools.imagen_tool.generate_dress_sketch_hybrid",
                   side_effect=capture_hybrid), \
             patch("dress_agent.tools.imagen_tool.os.makedirs"):
            generate_dress_sketch("desc", tc)

        assert len(hybrid_calls) == 1, "generate_dress_sketch_hybrid must be called once"
        # original_image_path is read from tool_context.state inside generate_dress_sketch_hybrid
        assert hybrid_calls[0]["tool_context"].state.get("original_image_path") == str(fake_jpg)
        # validated design reached the tool (via IMAGE_PROMPT parsing)
        assert "Red floral midi dress" in hybrid_calls[0].get("image_prompt", "")
        assert tc.state.get("generation_approach_used") == "hybrid"
        assert tc.state.get(GENERATION_APPROACH_KEY) == "hybrid"

    def test_text_only_selection_does_not_call_hybrid(self, tmp_path):
        """Intentional text_only selection does not call hybrid even when image is in state.

        Verifies that explicit text_only configuration is respected — this is distinct
        from the fallback path that fires when hybrid prerequisites are absent.
        """
        from google.adk.sessions import InMemorySessionService

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8FAKE")
        sketch_path = str(tmp_path / "output" / "sketch.png")
        (tmp_path / "output").mkdir()

        # Explicit text_only override — image and design are present but must not be used
        initial_state = build_full_initial_state({GENERATION_APPROACH_KEY: "text_only"})
        initial_state["original_image_path"] = str(fake_jpg)
        initial_state["sketch_path"] = sketch_path
        initial_state["final_design_concept"] = DESIGN_WITH_IMAGE_PROMPT

        ss = InMemorySessionService()
        asyncio.run(ss.create_session(
            app_name="test_text_only_chain", user_id="u", session_id="s2",
            state=initial_state,
        ))
        session = asyncio.run(ss.get_session(
            app_name="test_text_only_chain", user_id="u", session_id="s2"
        ))
        tc = MockToolContext(state=dict(session.state))

        with patch("dress_agent.tools.imagen_tool.generate_dress_sketch_hybrid") as mock_hybrid, \
             patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_file:
            MockClient.return_value.models.generate_content.return_value = \
                self._make_image_response()
            mock_file.return_value.__enter__ = lambda s: s
            mock_file.return_value.__exit__ = MagicMock(return_value=False)
            mock_file.return_value.write = MagicMock()
            generate_dress_sketch("desc", tc)

        mock_hybrid.assert_not_called()
        assert tc.state.get("generation_approach_used") == "text_only"

    def test_hybrid_fallback_records_reason(self, tmp_path):
        """When hybrid is requested but original image is missing, fallback reason is recorded.

        Verifies that generation_approach_used captures the fallback reason, distinguishing
        a configured request from an effective result — both should appear in the log.
        """
        sketch_path = str(tmp_path / "output" / "sketch.png")
        (tmp_path / "output").mkdir()

        # Hybrid requested, but original_image_path is NOT provided
        initial_state = build_full_initial_state({GENERATION_APPROACH_KEY: "hybrid"})
        initial_state["sketch_path"] = sketch_path
        initial_state["final_design_concept"] = DESIGN_WITH_IMAGE_PROMPT
        # original_image_path intentionally absent

        tc = MockToolContext(state=dict(initial_state))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_file:
            MockClient.return_value.models.generate_content.return_value = \
                self._make_image_response()
            mock_file.return_value.__enter__ = lambda s: s
            mock_file.return_value.__exit__ = MagicMock(return_value=False)
            mock_file.return_value.write = MagicMock()
            generate_dress_sketch("desc", tc)

        approach_used = tc.state.get("generation_approach_used", "")
        assert "text_only" in approach_used
        assert "hybrid fallback" in approach_used
        assert "original_image_path not in state" in approach_used


# ── C. Production regeneration path ──────────────────────────────────────────


class TestProductionRegenerationPath:
    """Exercises the actual call chain during correction cycles.

    In production: SketchValidatorAgent calls validate_sketch() → gets
    correction_required → calls generate_dress_sketch() → which picks up
    generation_approach=hybrid from state → calls generate_dress_sketch_hybrid
    with original image + correction instructions.

    These tests do NOT manually construct a correction state — they let
    validate_sketch() trigger the correction cycle naturally.
    """

    def _make_text_response(self, text):
        r = MagicMock()
        r.text = text
        return r

    def _correction_json(self, instructions):
        return json.dumps({
            "overall_status": "correction_required",
            "correction_instructions": instructions,
        })

    def _approved_json(self):
        return json.dumps({"overall_status": "approved", "correction_instructions": []})

    def test_regeneration_uses_hybrid_and_passes_corrections(self, tmp_path):
        """validate_sketch() correction cycle: hybrid called with original image + instructions.

        Verifies:
        - generate_dress_sketch_hybrid is called (not text_only) during regen
        - sketch_correction_instructions are appended to the image_prompt
        - generation_approach_used = "hybrid" after the correction cycle
        - validated design (final_design_concept) is still present in state
        """
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8FAKE_JPG")
        sketch = tmp_path / "sketch.png"
        sketch.write_bytes(b"\x89PNG\r\n\x1a\n")

        CORRECTION = "Show tribal print clearly on the back view"

        # Build initial_state via production function — same path as a real run
        initial_state = build_full_initial_state({GENERATION_APPROACH_KEY: "hybrid"})
        initial_state["original_image_path"] = str(fake_jpg)
        initial_state["sketch_path"] = str(sketch)
        initial_state["final_design_concept"] = DESIGN_WITH_IMAGE_PROMPT

        tc = MockToolContext(state=dict(initial_state))

        hybrid_calls = []

        def capture_hybrid(**kwargs):
            hybrid_calls.append(dict(kwargs))
            # Must contain "Sketch saved to" — validate_sketch_tool checks this string
            # to decide if regeneration succeeded (validate_sketch_tool.py:557)
            return "Sketch saved to output/sketch_hybrid.png"

        with patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockValidateClient, \
             patch("dress_agent.tools.imagen_tool.generate_dress_sketch_hybrid",
                   side_effect=capture_hybrid), \
             patch("dress_agent.tools.imagen_tool.os.makedirs"):
            MockValidateClient.return_value.models.generate_content.side_effect = [
                self._make_text_response(self._correction_json([CORRECTION])),
                self._make_text_response(self._approved_json()),
            ]
            validate_sketch(tool_context=tc)

        # generate_dress_sketch_hybrid was called during the correction cycle
        assert len(hybrid_calls) == 1, "hybrid must be called once during correction"

        # Correction instructions were appended to the image_prompt sent to hybrid
        image_prompt = hybrid_calls[0].get("image_prompt", "")
        assert CORRECTION in image_prompt
        assert "CORRECTIONS" in image_prompt

        # original_image_path is in tool_context.state — accessible to generate_dress_sketch_hybrid
        assert hybrid_calls[0]["tool_context"].state.get("original_image_path") == str(fake_jpg)

        # generation_approach_used records hybrid (not a fallback string)
        assert tc.state.get("generation_approach_used") == "hybrid"

        # validated design was not modified during the correction cycle
        assert tc.state.get("final_design_concept") == DESIGN_WITH_IMAGE_PROMPT

        # validation passed after correction
        assert tc.state.get("sketch_validation_status") == "passed"


# ── S-04: current_date format consistency ────────────────────────────────────


class TestCurrentDateFormat:
    """Regression tests for S-04: run.py and app.py must use the same current_date format.

    Both must use strftime('%B %Y') so that TrendResearchAgent receives the same
    date string in baseline evaluation runs and in production."""

    _APP_PY = Path(__file__).parent.parent / "app.py"

    def test_build_full_initial_state_uses_month_year_format(self):
        """build_full_initial_state() must produce 'Month YYYY', e.g. 'December 2026'."""
        import re
        state = build_full_initial_state({})
        date_str = state["current_date"]
        assert re.match(r"^[A-Z][a-z]+ \d{4}$", date_str), (
            f"current_date must be 'Month YYYY' format (e.g. 'December 2026'), got: {date_str!r}"
        )

    def test_app_py_uses_percent_B_percent_Y_format(self):
        """app.py must use strftime('%B %Y') for current_date — same as run.py."""
        content = self._APP_PY.read_text(encoding="utf-8")
        assert '"%B %Y"' in content or "'%B %Y'" in content, (
            "app.py must use strftime('%B %Y') for current_date to match run.py"
        )

    def test_run_py_does_not_use_iso_date_format_for_current_date(self):
        """run.py must not use '%Y-%m-%d' for current_date (ISO format divergence fix)."""
        import sys
        run_py_path = Path(__file__).parent / "baseline" / "scripts" / "run.py"
        content = run_py_path.read_text(encoding="utf-8")
        # Find the current_date assignment in build_full_initial_state
        start = content.find("def build_full_initial_state(")
        end = content.find("\ndef ", start + 1)
        fn_body = content[start:end] if end != -1 else content[start:]
        assert '"%Y-%m-%d"' not in fn_body and "'%Y-%m-%d'" not in fn_body, (
            "run.py build_full_initial_state must not use ISO date format for current_date"
        )
