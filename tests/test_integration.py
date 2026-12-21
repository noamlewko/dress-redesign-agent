"""
Behavioral integration tests for the dress redesign pipeline.

Covers three areas not fully addressed by test_tools.py unit tests:
  1. generate_dress_sketch() routing logic (hybrid vs. text-only, fallback, correction state)
  2. validate_sketch() end-to-end with two-image path and JSON contract
  3. ImageGeneratorAgent via ADK Runner in isolation with mocked API calls

No live API calls — genai.Client is mocked throughout.
"""
import asyncio
import json
from pathlib import Path
from unittest.mock import MagicMock, patch, call


class MockToolContext:
    def __init__(self, state=None):
        self.state = state or {}


def _make_image_response(image_bytes: bytes) -> MagicMock:
    part = MagicMock()
    part.inline_data = MagicMock()
    part.inline_data.data = image_bytes
    content = MagicMock()
    content.parts = [part]
    candidate = MagicMock()
    candidate.content = content
    response = MagicMock()
    response.candidates = [candidate]
    return response


def _approved_json() -> str:
    return json.dumps({"overall_status": "approved", "correction_instructions": []})


def _correction_json(corrections) -> str:
    return json.dumps({"overall_status": "correction_required",
                       "correction_instructions": corrections})


# ── A. generate_dress_sketch routing ─────────────────────────────────────────


DESIGN_WITH_IMAGE_PROMPT = """\
IMAGE_PROMPT: Red floral midi dress with self-fabric tie at center waist
PRESERVE: Floral print, red base color, A-line silhouette
MODIFY: Neckline to V-neck
ADD: Self-fabric tie at center waist
REMOVE: Center back zipper
"""


class TestGenerateDressSketchRouting:
    """Route-selection logic in generate_dress_sketch() — no live API calls."""

    def _ctx(self, state):
        return MockToolContext(state=state)

    def test_hybrid_approach_routes_to_hybrid_function(self, tmp_path):
        """When generation_approach=hybrid and all state present → calls hybrid function."""
        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8FAKE")

        ctx = self._ctx({
            "generation_approach": "hybrid",
            "final_design_concept": DESIGN_WITH_IMAGE_PROMPT,
            "original_image_path": str(fake_jpg),
            "sketch_path": str(tmp_path / "sketch.png"),
        })

        with patch("dress_agent.tools.imagen_tool.generate_dress_sketch_hybrid") as mock_hybrid:
            mock_hybrid.return_value = "Sketch saved to output/sketch_hybrid.png"
            from dress_agent.tools.imagen_tool import generate_dress_sketch
            result = generate_dress_sketch("design description", ctx)

        mock_hybrid.assert_called_once()
        assert ctx.state["generation_approach_used"] == "hybrid"

    def test_text_only_approach_does_not_call_hybrid(self, tmp_path):
        """When generation_approach=text_only → calls genai.Client directly, not hybrid."""
        ctx = self._ctx({
            "generation_approach": "text_only",
            "sketch_path": str(tmp_path / "sketch.png"),
        })
        mock_resp = _make_image_response(b"\x89PNG\r\n")

        with patch("dress_agent.tools.imagen_tool.generate_dress_sketch_hybrid") as mock_hybrid, \
             patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_file:
            MockClient.return_value.models.generate_content.return_value = mock_resp
            mock_file.return_value.__enter__ = lambda s: s
            mock_file.return_value.__exit__ = MagicMock(return_value=False)
            mock_file.return_value.write = MagicMock()
            from dress_agent.tools.imagen_tool import generate_dress_sketch
            generate_dress_sketch("design description", ctx)

        mock_hybrid.assert_not_called()
        assert ctx.state["generation_approach_used"] == "text_only"

    def test_hybrid_falls_back_to_text_only_when_original_image_missing(self, tmp_path):
        """Hybrid requested but original_image_path missing → falls back to text-only."""
        ctx = self._ctx({
            "generation_approach": "hybrid",
            "final_design_concept": DESIGN_WITH_IMAGE_PROMPT,
            # original_image_path intentionally absent
            "sketch_path": str(tmp_path / "sketch.png"),
        })
        mock_resp = _make_image_response(b"\x89PNG\r\n")

        with patch("dress_agent.tools.imagen_tool.generate_dress_sketch_hybrid") as mock_hybrid, \
             patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_file:
            MockClient.return_value.models.generate_content.return_value = mock_resp
            mock_file.return_value.__enter__ = lambda s: s
            mock_file.return_value.__exit__ = MagicMock(return_value=False)
            mock_file.return_value.write = MagicMock()
            from dress_agent.tools.imagen_tool import generate_dress_sketch
            generate_dress_sketch("design description", ctx)

        mock_hybrid.assert_not_called()
        assert "text_only" in ctx.state["generation_approach_used"]
        assert "hybrid fallback" in ctx.state["generation_approach_used"]

    def test_hybrid_falls_back_when_image_file_does_not_exist(self, tmp_path):
        """Hybrid path missing image file → falls back, records 'not found' reason."""
        ctx = self._ctx({
            "generation_approach": "hybrid",
            "final_design_concept": DESIGN_WITH_IMAGE_PROMPT,
            "original_image_path": str(tmp_path / "nonexistent.jpg"),
            "sketch_path": str(tmp_path / "sketch.png"),
        })
        mock_resp = _make_image_response(b"\x89PNG\r\n")

        with patch("dress_agent.tools.imagen_tool.generate_dress_sketch_hybrid") as mock_hybrid, \
             patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_file:
            MockClient.return_value.models.generate_content.return_value = mock_resp
            mock_file.return_value.__enter__ = lambda s: s
            mock_file.return_value.__exit__ = MagicMock(return_value=False)
            mock_file.return_value.write = MagicMock()
            from dress_agent.tools.imagen_tool import generate_dress_sketch
            generate_dress_sketch("design description", ctx)

        mock_hybrid.assert_not_called()
        assert "not found" in ctx.state["generation_approach_used"]

    def test_correction_instructions_appended_to_hybrid_image_prompt(self, tmp_path):
        """sketch_correction_instructions in state are appended to the hybrid IMAGE_PROMPT."""
        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8FAKE")
        corrections = ["Add self-fabric tie at center waist", "Remove text annotations"]

        ctx = self._ctx({
            "generation_approach": "hybrid",
            "final_design_concept": DESIGN_WITH_IMAGE_PROMPT,
            "original_image_path": str(fake_jpg),
            "sketch_path": str(tmp_path / "sketch.png"),
            "sketch_correction_instructions": corrections,
        })

        captured_prompt = []

        def capture_hybrid(**kwargs):
            captured_prompt.append(kwargs.get("image_prompt", ""))
            return "Sketch saved to output/sketch_hybrid.png"

        with patch("dress_agent.tools.imagen_tool.generate_dress_sketch_hybrid",
                   side_effect=capture_hybrid):
            from dress_agent.tools.imagen_tool import generate_dress_sketch
            generate_dress_sketch("description", ctx)

        assert len(captured_prompt) == 1
        assert "CORRECTIONS" in captured_prompt[0]
        assert "Add self-fabric tie at center waist" in captured_prompt[0]
        assert "Remove text annotations" in captured_prompt[0]

    def test_hybrid_path_is_idempotent_on_retry(self, tmp_path):
        """_hybrid_path() does not double-suffix when sketch_path already ends in _hybrid.png."""
        from dress_agent.tools.imagen_tool import _hybrid_path
        base = str(tmp_path / "output/sketch.png")
        first = _hybrid_path(base)
        second = _hybrid_path(first)
        assert first == second, "Path must not double-suffix on retry"
        assert first.endswith("_hybrid.png")


# ── B. validate_sketch() end-to-end with two-image path ──────────────────────


class TestValidateSketchTwoImagePath:
    """validate_sketch() with original photo in state — exercises two-image JSON path."""

    def _make_context(self, tmp_path):
        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8FAKE_JPG")
        sketch = tmp_path / "sketch.png"
        sketch.write_bytes(b"\x89PNG\r\n")
        return MockToolContext(state={
            "sketch_path": str(sketch),
            "final_design_concept": DESIGN_WITH_IMAGE_PROMPT,
            "original_image_path": str(fake_jpg),
        })

    def _text_response(self, text):
        r = MagicMock()
        r.text = text
        return r

    def test_two_image_path_approved_sets_passed_status(self, tmp_path):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = self._make_context(tmp_path)

        with patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = \
                self._text_response(_approved_json())
            result = validate_sketch(tool_context=ctx)

        assert ctx.state["sketch_validation_status"] == "passed"
        assert ctx.state.get("sketch_validation_mode", "").startswith("two-image")

    def test_two_image_path_correction_required_stores_instructions(self, tmp_path):
        """correction_required response stores corrections in state before regen."""
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = self._make_context(tmp_path)
        stored = []

        def capture_regen(prompt, tool_context):
            stored.append(list(tool_context.state.get("sketch_correction_instructions", [])))
            return "Sketch saved to output/sketch_hybrid.png"

        responses = [
            self._text_response(_correction_json(["Add self-fabric tie at center waist"])),
            self._text_response(_approved_json()),
        ]

        with patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.validate_sketch_tool.generate_dress_sketch",
                   side_effect=capture_regen):
            MockClient.return_value.models.generate_content.side_effect = responses
            validate_sketch(tool_context=ctx)

        assert stored == [["Add self-fabric tie at center waist"]]
        assert ctx.state["sketch_validation_status"] == "passed"

    def test_malformed_json_response_does_not_trigger_regen(self, tmp_path):
        """Malformed JSON → tool_error immediately, no regeneration call."""
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = self._make_context(tmp_path)

        with patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.validate_sketch_tool.generate_dress_sketch") as mock_regen:
            MockClient.return_value.models.generate_content.return_value = \
                self._text_response("TASK 1: APPROVED\nTASK 2: APPROVED\nAPPROVED")
            validate_sketch(tool_context=ctx)

        mock_regen.assert_not_called()
        assert ctx.state["sketch_validation_status"] == "tool_error"


# ── C. ADK session + tool call pipeline ───────────────────────────────────────


class TestADKSessionWithToolCall:
    """Verify that generate_dress_sketch() can be called through real ADK session plumbing.

    The full ADK runner flow requires mocking the async LLM internals which are
    ADK-version-specific (see IG-05). These tests use InMemorySessionService +
    real ToolContext to verify the state pipeline without coupling to ADK LLM internals.
    """

    def _make_image_response(self) -> MagicMock:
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

    def test_text_only_tool_updates_state_via_adk_session(self, tmp_path):
        """State from ADK session flows through MockToolContext to the tool and back.

        Pattern follows TestBehavioralIntegrationSessionPlumbing in test_tools.py:
        create a real InMemorySession, extract its state dict, build MockToolContext,
        call the tool, verify state mutations.
        """
        from google.adk.sessions import InMemorySessionService

        sketch_path = str(tmp_path / "output" / "sketch.png")
        (tmp_path / "output").mkdir()

        ss = InMemorySessionService()
        asyncio.run(ss.create_session(
            app_name="test_tool_state", user_id="tester", session_id="t1",
            state={"sketch_path": sketch_path, "generation_approach": "text_only"},
        ))
        session = asyncio.run(ss.get_session(
            app_name="test_tool_state", user_id="tester", session_id="t1"
        ))
        tc = MockToolContext(state=dict(session.state))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_file:
            MockClient.return_value.models.generate_content.return_value = \
                self._make_image_response()
            mock_file.return_value.__enter__ = lambda s: s
            mock_file.return_value.__exit__ = MagicMock(return_value=False)
            mock_file.return_value.write = MagicMock()
            from dress_agent.tools.imagen_tool import generate_dress_sketch
            generate_dress_sketch("Red floral midi dress", tc)

        assert tc.state.get("image_generation_status") == "passed"
        assert tc.state.get("sketch_path") == sketch_path
        assert tc.state.get("generation_approach_used") == "text_only"

    def test_hybrid_tool_updates_state_via_adk_session(self, tmp_path):
        """Hybrid route with state sourced from real ADK InMemorySession."""
        from google.adk.sessions import InMemorySessionService

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8FAKE")
        sketch_path = str(tmp_path / "output" / "sketch.png")
        (tmp_path / "output").mkdir()

        ss = InMemorySessionService()
        asyncio.run(ss.create_session(
            app_name="test_hybrid_state", user_id="tester", session_id="t2",
            state={
                "sketch_path": sketch_path,
                "generation_approach": "hybrid",
                "original_image_path": str(fake_jpg),
                "final_design_concept": DESIGN_WITH_IMAGE_PROMPT,
            },
        ))
        session = asyncio.run(ss.get_session(
            app_name="test_hybrid_state", user_id="tester", session_id="t2"
        ))
        tc = MockToolContext(state=dict(session.state))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_file:
            MockClient.return_value.models.generate_content.return_value = \
                self._make_image_response()
            mock_file.return_value.__enter__ = lambda s: s
            mock_file.return_value.__exit__ = MagicMock(return_value=False)
            mock_file.return_value.write = MagicMock()
            from dress_agent.tools.imagen_tool import generate_dress_sketch
            generate_dress_sketch("Red floral midi dress", tc)

        assert tc.state.get("image_generation_status") == "passed"
        assert tc.state.get("generation_approach_used") == "hybrid"
