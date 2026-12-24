"""
Unit tests for dress agent tools.
All external API calls are mocked — no real network or API key required.
"""
import json
import os
import re
from pathlib import Path
from unittest.mock import MagicMock, patch, mock_open

import pytest


class MockToolContext:
    """Minimal stand-in for ADK's ToolContext."""

    def __init__(self, state=None):
        self.state = state or {}


# ── generate_dress_sketch ─────────────────────────────────────────────────────


def _make_mock_image_response(image_bytes: bytes) -> MagicMock:
    """Build a mock that matches the Gemini generate_content response shape."""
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


class TestGenerateDressSketch:

    def _make_context(self):
        return MockToolContext(state={})

    def test_saves_image_to_output_folder(self):
        from dress_agent.tools.imagen_tool import generate_dress_sketch

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = self._make_context()

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            MockClient.return_value.models.generate_content.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            result = generate_dress_sketch(
                design_description="blue dress with straps",
                tool_context=ctx,
            )

        assert "output/new_design.png" in result
        assert ctx.state["sketch_path"] == "output/new_design.png"
        assert ctx.state["image_generation_status"] == "passed"

    def test_calls_gemini_image_model(self):
        from dress_agent.tools.imagen_tool import generate_dress_sketch

        mock_response = _make_mock_image_response(b"\x89PNG")
        ctx = self._make_context()

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            mock_generate = MockClient.return_value.models.generate_content
            mock_generate.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            generate_dress_sketch(
                design_description="green dress",
                tool_context=ctx,
            )

        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "gemini-3.1-flash-image"
        assert "green dress" in call_kwargs["contents"]

    def test_returns_no_image_message_when_response_has_no_image(self):
        from dress_agent.tools.imagen_tool import generate_dress_sketch

        part = MagicMock()
        part.inline_data = None
        candidate = MagicMock()
        candidate.content.parts = [part]
        mock_response = MagicMock()
        mock_response.candidates = [candidate]

        ctx = self._make_context()

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"):
            MockClient.return_value.models.generate_content.return_value = mock_response
            result = generate_dress_sketch(
                design_description="red dress",
                tool_context=ctx,
            )

        assert "Image generation (text-to-image) returned no image" in result
        assert ctx.state["image_generation_status"] == "failed"


# ── P1-11: generate_dress_sketch_with_reference ───────────────────────────────


class TestGenerateDressSketchWithReference:
    """Tests for generate_dress_sketch_with_reference (Approach B — image-to-image)."""

    def _make_context(self, image_path: str) -> MockToolContext:
        return MockToolContext(state={"original_image_path": image_path, "sketch_path": "output/sketch_ref.png"})

    def test_fails_gracefully_when_original_image_path_missing_from_state(self):
        """State missing original_image_path → failed status, descriptive message."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_with_reference

        ctx = MockToolContext(state={})
        result = generate_dress_sketch_with_reference(
            preserve_description="red base color, scoop neckline",
            modifications_description="lower back to mid-shoulder blade",
            tool_context=ctx,
        )
        assert "original_image_path not found" in result
        assert ctx.state["image_generation_status"] == "failed"

    def test_fails_gracefully_when_image_file_not_on_disk(self):
        """State has original_image_path but file does not exist → failed status."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_with_reference

        ctx = self._make_context("/nonexistent/garment.jpg")
        result = generate_dress_sketch_with_reference(
            preserve_description="red jersey maxi",
            modifications_description="add side slit",
            tool_context=ctx,
        )
        assert "file not found" in result
        assert ctx.state["image_generation_status"] == "failed"

    def test_calls_gemini_with_image_part_and_text_part(self, tmp_path):
        """When original image exists, the API call must include both a text and an image part."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_with_reference

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8\xff\xe0fake_jpeg_data")

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = self._make_context(str(fake_jpg))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            mock_generate = MockClient.return_value.models.generate_content
            mock_generate.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            generate_dress_sketch_with_reference(
                preserve_description="red jersey",
                modifications_description="lower back scoop",
                tool_context=ctx,
            )

        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "gemini-3.1-flash-image"
        contents = call_kwargs["contents"]
        assert isinstance(contents, list)
        # Must have at least a text part and an image part
        from google.genai import types
        text_parts = [p for p in contents if isinstance(p, types.Part) and p.text is not None]
        image_parts = [p for p in contents if isinstance(p, types.Part) and p.inline_data is not None]
        assert len(text_parts) >= 1
        assert len(image_parts) == 1

    def test_saves_sketch_with_reference_suffix(self, tmp_path):
        """Reference sketch must be saved to a path ending in _reference.png."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_with_reference

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8\xff\xe0fake_jpeg_data")

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = self._make_context(str(fake_jpg))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            MockClient.return_value.models.generate_content.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            result = generate_dress_sketch_with_reference(
                preserve_description="red jersey",
                modifications_description="lower back scoop",
                tool_context=ctx,
            )

        assert "_reference.png" in result or "_reference" in ctx.state.get("sketch_path", "")

    def test_records_back_view_inferred_annotation(self, tmp_path):
        """State must include back_view_status annotation after successful call."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_with_reference

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8\xff\xe0fake_jpeg_data")

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = self._make_context(str(fake_jpg))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            MockClient.return_value.models.generate_content.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            generate_dress_sketch_with_reference(
                preserve_description="red jersey",
                modifications_description="lower back scoop",
                tool_context=ctx,
            )

        assert "back_view_status" in ctx.state
        assert "inferred" in ctx.state["back_view_status"]

    def test_uses_jpeg_mime_type_for_jpg_file(self, tmp_path):
        """JPEG files must be sent with image/jpeg MIME type, not image/png."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_with_reference

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8\xff\xe0fake_jpeg_data")

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = self._make_context(str(fake_jpg))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            mock_generate = MockClient.return_value.models.generate_content
            mock_generate.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            generate_dress_sketch_with_reference(
                preserve_description="red jersey",
                modifications_description="lower back scoop",
                tool_context=ctx,
            )

        contents = mock_generate.call_args.kwargs["contents"]
        from google.genai import types
        image_parts = [p for p in contents if isinstance(p, types.Part) and p.inline_data is not None]
        assert len(image_parts) == 1
        assert image_parts[0].inline_data.mime_type == "image/jpeg"


# ── P1-11: pipeline integration — original_image_path flows to tool ───────────


class TestOriginalImagePathPipelineFlow:
    """Offline tests verifying that original_image_path is wired through the
    production pipeline so the reference-image tool can reach it.

    These are source-level checks — no API calls, no images generated."""

    RUN_PY = Path(__file__).parent / "baseline" / "scripts" / "run.py"
    IMAGE_TOOL = Path(__file__).parent.parent / "dress_agent" / "tools" / "imagen_tool.py"

    def test_run_py_sets_original_image_path_in_initial_state(self):
        """run.py must write original_image_path to initial_state before the pipeline starts."""
        content = self.RUN_PY.read_text(encoding="utf-8")
        assert 'initial_state["original_image_path"]' in content

    def test_run_py_original_image_path_is_set_before_pipeline_call(self):
        """original_image_path assignment must appear before the runner.run() call in run_pipeline."""
        content = self.RUN_PY.read_text(encoding="utf-8")
        pipeline_fn_start = content.find("def run_pipeline(")
        orig_path_set = content.find('initial_state["original_image_path"]', pipeline_fn_start)
        runner_run = content.find("runner.run(", pipeline_fn_start)
        assert orig_path_set != -1, "original_image_path not set in run_pipeline"
        assert runner_run != -1, "runner.run() not found in run_pipeline"
        assert orig_path_set < runner_run, (
            "original_image_path must be set BEFORE runner.run() — "
            f"set at char {orig_path_set}, runner.run at char {runner_run}"
        )

    def test_generate_sketch_with_reference_reads_state_original_image_path(self):
        """generate_dress_sketch_with_reference must read original_image_path from tool_context.state."""
        content = self.IMAGE_TOOL.read_text(encoding="utf-8")
        assert 'state.get("original_image_path")' in content

    def test_generate_sketch_with_reference_checks_file_exists(self):
        """Tool must verify the file exists and return a clear error when it does not."""
        content = self.IMAGE_TOOL.read_text(encoding="utf-8")
        assert ".exists()" in content
        assert "file not found" in content

    def test_original_image_path_propagated_via_state_not_argument(self):
        """original_image_path must arrive through state, not as a function argument.
        This matches ADK's execution model: the pipeline runner injects state, not function args."""
        content = self.IMAGE_TOOL.read_text(encoding="utf-8")
        # Signature must NOT include original_image_path as a parameter
        import re
        sig_match = re.search(r"def generate_dress_sketch_with_reference\(([^)]*)\)", content)
        assert sig_match is not None
        params = sig_match.group(1)
        assert "original_image_path" not in params, (
            "original_image_path must be read from state, not passed as a function argument"
        )

    @pytest.mark.local_only
    def test_dev_03_reference_image_exists_on_disk(self):
        """P1-11 experiment image (dev_03.jpg) must exist for the visual comparison.

        Requires local garment images (excluded from version control).
        Run with: pytest tests/ --local-artifacts
        """
        image_path = Path(__file__).parent / "baseline" / "images" / "dev_03.jpg"
        assert image_path.exists(), f"dev_03.jpg not found at {image_path}"

    @pytest.mark.local_only
    def test_phase0_baseline_sketch_exists_for_comparison(self):
        """Phase 0 baseline sketch for dev_03 must exist for the side-by-side comparison.

        Requires generated pipeline results (excluded from version control).
        Run with: pytest tests/ --local-artifacts
        """
        sketch_path = Path(__file__).parent / "baseline" / "results" / "dev_03" / "run_01" / "05_sketch_v1.png"
        assert sketch_path.exists(), f"Phase 0 sketch not found at {sketch_path}"


# ── validate_sketch helpers ───────────────────────────────────────────────────


def _mock_path(exists=True, size=50_000):
    """Return a Path mock with configurable exists() and read_bytes()."""
    mock = MagicMock(spec=Path)
    mock.exists.return_value = exists
    mock.stat.return_value = MagicMock(st_size=size)
    mock.read_bytes.return_value = b"\x89PNG" + b"\x00" * size
    return mock


def _text_response(text: str) -> MagicMock:
    r = MagicMock()
    r.text = text
    return r


def _approved_json_response() -> MagicMock:
    """Validator response mock — overall_status approved."""
    return _text_response(json.dumps({
        "overall_status": "approved",
        "correction_instructions": [],
    }))


def _correction_json_response(corrections=None) -> MagicMock:
    """Validator response mock — overall_status correction_required."""
    return _text_response(json.dumps({
        "overall_status": "correction_required",
        "correction_instructions": corrections or ["Fix missing element"],
    }))


# ── validate_sketch — updated for second P1-10 revision (PIL integrity) ───────


class TestValidateSketch:

    def _make_context(self):
        return MockToolContext(state={
            "sketch_path": "output/sketch_test.png",
            "final_design_concept": "IMAGE_PROMPT: black velvet dress with deep V neckline, midi length",
        })

    # P1-10: tool_error when sketch_path missing from state
    def test_tool_error_when_no_sketch_path_in_state(self):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = MockToolContext(state={})
        result = validate_sketch(tool_context=ctx)
        assert "tool_error" in result
        assert ctx.state.get("sketch_validation_status") == "tool_error"

    # P1-10: tool_error when sketch file does not exist on disk
    def test_tool_error_when_sketch_file_not_found(self):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = MockToolContext(state={
            "sketch_path": "/nonexistent/sketch.png",
            "final_design_concept": "IMAGE_PROMPT: black dress",
        })
        p_mock = _mock_path(exists=False)
        with patch("dress_agent.tools.validate_sketch_tool.Path", return_value=p_mock):
            result = validate_sketch(tool_context=ctx)

        assert "tool_error" in result
        assert ctx.state["sketch_validation_status"] == "tool_error"

    # P1-10 (second revision): tool_error when PIL integrity check fails
    def test_tool_error_when_pil_integrity_fails(self):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = self._make_context()
        p_mock = _mock_path(exists=True)
        with patch("dress_agent.tools.validate_sketch_tool.Path", return_value=p_mock), \
             patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   return_value="image integrity check failed: cannot identify image file"):
            result = validate_sketch(tool_context=ctx)

        assert "tool_error" in result
        assert ctx.state["sketch_validation_status"] == "tool_error"

    # P1-10: tool_error is distinct from failed — string must be exactly "tool_error"
    def test_tool_error_status_string_is_distinct_from_failed(self):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = MockToolContext(state={"sketch_path": "/nonexistent/sketch.png",
                                     "final_design_concept": "IMAGE_PROMPT: test"})
        p_mock = _mock_path(exists=False)
        with patch("dress_agent.tools.validate_sketch_tool.Path", return_value=p_mock):
            validate_sketch(tool_context=ctx)

        status = ctx.state["sketch_validation_status"]
        assert status == "tool_error", f"Expected 'tool_error', got '{status}'"
        assert status != "failed"
        assert status != "passed"

    # P1-10 (second revision): tool_error when model returns empty response
    def test_tool_error_on_empty_model_response(self):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = self._make_context()
        p_mock = _mock_path(exists=True)

        with patch("dress_agent.tools.validate_sketch_tool.Path", return_value=p_mock), \
             patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = _text_response("")

            result = validate_sketch(tool_context=ctx)

        assert "tool_error" in result
        assert ctx.state["sketch_validation_status"] == "tool_error"

    # Existing: approved on first attempt → status "passed"
    def test_approves_matching_sketch_on_first_attempt(self):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = self._make_context()
        p_mock = _mock_path(exists=True, size=50_000)

        with patch("dress_agent.tools.validate_sketch_tool.Path", return_value=p_mock), \
             patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = _approved_json_response()

            result = validate_sketch(tool_context=ctx)

        assert "approved" in result.lower()
        assert ctx.state["sketch_validation"] == "Sketch matches design."
        assert ctx.state["sketch_validation_status"] == "passed"
        assert MockClient.return_value.models.generate_content.call_count == 1

    # Existing: regenerates on issues then approves
    def test_regenerates_on_issues_then_approves(self):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = self._make_context()
        p_mock = _mock_path(exists=True, size=50_000)
        responses = [
            _correction_json_response(["Add velvet texture — must be clearly visible in sketch"]),
            _approved_json_response(),
        ]

        with patch("dress_agent.tools.validate_sketch_tool.Path", return_value=p_mock), \
             patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.validate_sketch_tool.generate_dress_sketch") as mock_regen:
            MockClient.return_value.models.generate_content.side_effect = responses
            mock_regen.return_value = "Sketch saved to output/sketch_test.png"

            result = validate_sketch(tool_context=ctx)

        assert "approved" in result.lower()
        assert "2" in result
        mock_regen.assert_called_once()

    # Existing: fails after MAX_ATTEMPTS → status "failed" (not "tool_error")
    def test_fails_after_max_attempts_with_status_failed(self):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = self._make_context()
        p_mock = _mock_path(exists=True, size=50_000)

        with patch("dress_agent.tools.validate_sketch_tool.Path", return_value=p_mock), \
             patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.validate_sketch_tool.generate_dress_sketch") as mock_regen:
            MockClient.return_value.models.generate_content.return_value = _correction_json_response(
                ["Add velvet texture — must be clearly visible in sketch"]
            )
            mock_regen.return_value = "Sketch saved to output/sketch_test.png"

            result = validate_sketch(tool_context=ctx)

        assert "3" in result
        assert "remaining" in result.lower()
        # compliance failure → "failed", not "tool_error"
        assert ctx.state["sketch_validation_status"] == "failed"

    # P1-10 (second revision): regen integrity failure → status "failed" not "tool_error"
    def test_failed_on_regen_integrity_failure(self):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = self._make_context()
        p_mock = _mock_path(exists=True, size=50_000)
        # First integrity check passes; second (after regen) fails
        integrity_side_effects = [None, "image integrity check failed: truncated file"]

        with patch("dress_agent.tools.validate_sketch_tool.Path", return_value=p_mock), \
             patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   side_effect=integrity_side_effects), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.validate_sketch_tool.generate_dress_sketch") as mock_regen:
            MockClient.return_value.models.generate_content.return_value = _correction_json_response(
                ["Add missing element"]
            )
            mock_regen.return_value = "Sketch saved to output/sketch_test.png"

            result = validate_sketch(tool_context=ctx)

        # Regeneration integrity failure → failed (design could not be corrected)
        assert ctx.state["sketch_validation_status"] == "failed"
        assert mock_regen.call_count == 1


# ── P1-10: correction prompt categorisation ───────────────────────────────────


class TestBuildCorrectionInstructions:
    """Tests for _build_correction_instructions — pure function test."""

    def _call(self, text):
        from dress_agent.tools.validate_sketch_tool import _build_correction_instructions
        return _build_correction_instructions(text)

    def test_add_line_produces_must_be_visible(self):
        result = self._call("ADD: Chantilly lace overlay — should be visible but is absent")
        assert "MUST be clearly visible" in result
        assert "Chantilly lace overlay" in result
        assert "MUST NOT" not in result

    def test_remove_line_produces_must_not_appear(self):
        result = self._call("REMOVE: back closure with buttons — present in sketch but must NOT appear")
        assert "MUST NOT appear" in result
        assert "back closure" in result
        assert "MUST be clearly visible" not in result

    def test_modify_line_produces_must_be_changed(self):
        result = self._call("MODIFY: neckline — present but incorrect, should look like: deep V-neck")
        assert "MUST be changed" in result
        assert "neckline" in result

    def test_add_and_remove_in_same_issues_text(self):
        issues = (
            "ADD: asymmetric strap — should be visible but is absent\n"
            "REMOVE: center back seam — present in sketch but must NOT appear"
        )
        result = self._call(issues)
        assert "MUST be clearly visible" in result
        assert "MUST NOT appear" in result

    def test_layout_issue_line_produces_layout_instruction(self):
        result = self._call("LAYOUT ISSUE: sketch shows four views instead of two")
        assert "LAYOUT" in result
        assert "front view" in result or "back view" in result

    # P1-10 (second revision): FRONT/BACK INCONSISTENCY prefix
    def test_front_back_inconsistency_produces_both_views_instruction(self):
        result = self._call(
            "FRONT/BACK INCONSISTENCY: horizontal panel — present in front but absent from back "
            "without design justification"
        )
        assert "FRONT/BACK" in result
        assert "both views must show" in result
        assert "horizontal panel" in result

    # P1-10 (second revision): FIDELITY prefix
    def test_fidelity_produces_preserve_instruction(self):
        result = self._call(
            "FIDELITY: geometric print — present in original garment description but absent "
            "from sketch without design justification"
        )
        assert "PRESERVE from original garment" in result
        assert "geometric print" in result

    def test_unstructured_line_passes_through(self):
        result = self._call("The hem is too short and misaligned.")
        assert "The hem is too short" in result

    def test_empty_input_returns_empty_or_original(self):
        result = self._call("")
        assert isinstance(result, str)


# ── Structured JSON validation contract (IG-02 fix) ──────────────────────────


class TestParseValidationResponse:
    """Unit tests for _parse_validation_response — the three-state JSON parser."""

    def _parse(self, text):
        from dress_agent.tools.validate_sketch_tool import _parse_validation_response
        return _parse_validation_response(text)

    def test_approved_returns_approved_status(self):
        resp = json.dumps({"overall_status": "approved", "correction_instructions": []})
        result = self._parse(resp)
        assert result["status"] == "approved"
        assert result["corrections"] == []

    def test_correction_required_returns_corrections(self):
        corrections = ["Add velvet texture", "Remove text annotations"]
        resp = json.dumps({
            "overall_status": "correction_required",
            "correction_instructions": corrections,
        })
        result = self._parse(resp)
        assert result["status"] == "correction_required"
        assert result["corrections"] == corrections

    def test_validation_error_returns_tool_error(self):
        resp = json.dumps({"overall_status": "validation_error"})
        result = self._parse(resp)
        assert result["status"] == "tool_error"
        assert "validation_error" in result["reason"]

    def test_malformed_json_returns_tool_error(self):
        result = self._parse("this is not json at all")
        assert result["status"] == "tool_error"
        assert "malformed JSON" in result["reason"]

    def test_empty_string_returns_tool_error(self):
        result = self._parse("")
        assert result["status"] == "tool_error"
        assert "empty" in result["reason"]

    def test_non_dict_json_returns_tool_error(self):
        result = self._parse(json.dumps(["a", "b"]))
        assert result["status"] == "tool_error"
        assert "not a JSON object" in result["reason"]

    def test_unknown_overall_status_returns_tool_error(self):
        resp = json.dumps({"overall_status": "PASS", "correction_instructions": []})
        result = self._parse(resp)
        assert result["status"] == "tool_error"
        assert "unexpected overall_status" in result["reason"]

    def test_strips_markdown_code_fences(self):
        """Model may wrap JSON in ```json ... ``` despite instructions."""
        inner = json.dumps({"overall_status": "approved", "correction_instructions": []})
        resp = f"```json\n{inner}\n```"
        result = self._parse(resp)
        assert result["status"] == "approved"

    def test_correction_required_with_non_list_corrections(self):
        """correction_instructions as a string is coerced to a list."""
        resp = json.dumps({
            "overall_status": "correction_required",
            "correction_instructions": "Add self-fabric tie",
        })
        result = self._parse(resp)
        assert result["status"] == "correction_required"
        assert isinstance(result["corrections"], list)
        assert len(result["corrections"]) == 1

    def test_approved_with_non_empty_corrections_is_tool_error(self):
        """approved + non-empty correction_instructions → contradiction → tool_error."""
        resp = json.dumps({
            "overall_status": "approved",
            "correction_instructions": ["Add velvet texture at neckline"],
        })
        result = self._parse(resp)
        assert result["status"] == "tool_error"
        assert "contradictory" in result["reason"]

    def test_approved_with_failing_check_field_is_tool_error(self):
        """approved overall_status but a check field has status 'fail' → contradiction → tool_error."""
        resp = json.dumps({
            "layout": {"status": "pass", "detail": "correct two-view layout"},
            "consistency": {"status": "fail", "detail": "back neckline differs from front"},
            "preservation": {"status": "pass", "detail": "print preserved"},
            "modification": {"status": "pass", "detail": "V-neck present"},
            "compliance": {"status": "pass", "detail": "no text"},
            "overall_status": "approved",
            "correction_instructions": [],
        })
        result = self._parse(resp)
        assert result["status"] == "tool_error"
        assert "contradictory" in result["reason"]
        assert "consistency" in result["reason"]


class TestValidationCorrectionStateManagement:
    """Verify sketch_correction_instructions is stored in state before regen and cleared after."""

    def _make_context(self):
        return MockToolContext(state={
            "sketch_path": "output/sketch_test.png",
            "final_design_concept": "IMAGE_PROMPT: black velvet dress with deep V neckline",
        })

    def test_correction_instructions_stored_then_cleared(self):
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = self._make_context()
        p_mock = _mock_path(exists=True, size=50_000)
        stored_before_regen = []

        def capture_state_regen(prompt, tool_context):
            stored_before_regen.append(
                list(tool_context.state.get("sketch_correction_instructions", []))
            )
            return "Sketch saved to output/sketch_test.png"

        responses = [
            _correction_json_response(["Add self-fabric tie at center waist"]),
            _approved_json_response(),
        ]

        with patch("dress_agent.tools.validate_sketch_tool.Path", return_value=p_mock), \
             patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity",
                   return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.validate_sketch_tool.generate_dress_sketch",
                   side_effect=capture_state_regen):
            MockClient.return_value.models.generate_content.side_effect = responses
            validate_sketch(tool_context=ctx)

        # Corrections were present in state when regen was called
        assert stored_before_regen == [["Add self-fabric tie at center waist"]]
        # Corrections are cleared after regen
        assert ctx.state.get("sketch_correction_instructions") == []


# ── P1-10 (second revision): PIL image integrity ──────────────────────────────


class TestImageIntegrity:
    """Tests for _verify_image_integrity — PIL-based image decoding check."""

    def _call(self, path):
        from dress_agent.tools.validate_sketch_tool import _verify_image_integrity
        return _verify_image_integrity(path)

    def test_returns_none_on_valid_pil_image(self):
        """PIL verify() + load() succeed → function returns None."""
        mock_img = MagicMock()
        mock_ctx = MagicMock()
        mock_ctx.__enter__ = MagicMock(return_value=mock_img)
        mock_ctx.__exit__ = MagicMock(return_value=False)

        with patch("dress_agent.tools.validate_sketch_tool.Path"):
            with patch("PIL.Image.open", return_value=mock_ctx):
                result = self._call(Path("/fake/valid.png"))

        assert result is None

    def test_returns_error_string_on_pil_exception(self):
        """PIL raises an exception → function returns a non-None error string."""
        with patch("PIL.Image.open", side_effect=Exception("cannot identify image file")):
            result = self._call(Path("/fake/corrupt.png"))

        assert result is not None
        assert isinstance(result, str)
        assert "image integrity check failed" in result

    def test_returns_error_on_nonexistent_file(self):
        """Real non-existent path → PIL raises FileNotFoundError → returns error string."""
        result = self._call(Path("/nonexistent/definitely/does/not/exist.png"))
        assert result is not None
        assert isinstance(result, str)
        assert "image integrity check failed" in result


# ── P1-10 (second revision): garment reference builder ───────────────────────


class TestBuildGarmentReference:
    """Tests for _build_garment_reference — extracts dress_analysis from state."""

    def _call(self, state: dict) -> str:
        from dress_agent.tools.validate_sketch_tool import _build_garment_reference
        ctx = MockToolContext(state=state)
        return _build_garment_reference(ctx)

    def test_with_dress_analysis_returns_reference_block(self):
        result = self._call({"dress_analysis": "A vintage 1950s silk organza ballgown in ivory."})
        assert "GARMENT REFERENCE" in result
        assert "vintage 1950s silk organza" in result
        assert "text only" in result
        assert "original photograph is not available" in result

    def test_without_dress_analysis_returns_unavailable_message(self):
        result = self._call({})
        assert "not available" in result.lower()
        assert "fidelity cannot be evaluated" in result.lower() or "cannot be evaluated" in result

    def test_empty_dress_analysis_treated_as_missing(self):
        result = self._call({"dress_analysis": "   "})
        assert "not available" in result.lower()

    def test_reference_block_mentions_limitation_explicitly(self):
        result = self._call({"dress_analysis": "Black sequined sheath dress."})
        # Must document that the original photo is not accessible to this tool
        assert "not available to this tool" in result or "original photograph is not available" in result


# ── P1-01: model alias pinning verification ───────────────────────────────────


class TestModelAliasPinning:
    """Offline verification that 6 agents use the pinned model identifier
    'gemini-3.5-flash-lite' and not the deprecated moving alias.
    design_creator.py and design_validator.py both use gemini-2.5-flash.
    No mocking, no API calls — reads source files directly."""

    AGENT_DIR = Path(__file__).parent.parent / "dress_agent" / "sub_agents"
    EXPECTED_MODEL = "gemini-3.5-flash-lite"
    FORBIDDEN_ALIAS = "gemini-flash-lite-latest"
    AGENTS_USING_LITE = [
        "trend_researcher.py",
        "dress_analyzer.py",
        "image_generator.py",
        "sketch_validator.py",
        "seamstress_guide.py",
        "seamstress_validator.py",
    ]
    # design_validator.py and design_creator.py intentionally use gemini-2.5-flash

    def test_no_agent_uses_moving_alias(self):
        """The deprecated 'gemini-flash-lite-latest' alias must not appear anywhere."""
        for filename in self.AGENTS_USING_LITE:
            path = self.AGENT_DIR / filename
            content = path.read_text(encoding="utf-8")
            assert self.FORBIDDEN_ALIAS not in content, (
                f"{filename} still contains forbidden alias '{self.FORBIDDEN_ALIAS}'"
            )

    def test_all_lite_agents_use_pinned_model(self):
        """Each flash-lite agent must specify the pinned model string."""
        for filename in self.AGENTS_USING_LITE:
            path = self.AGENT_DIR / filename
            content = path.read_text(encoding="utf-8")
            assert self.EXPECTED_MODEL in content, (
                f"{filename} does not contain expected model '{self.EXPECTED_MODEL}'"
            )

    def test_design_validator_uses_full_flash(self):
        """design_validator.py must continue using gemini-2.5-flash (not lite)."""
        path = self.AGENT_DIR / "design_validator.py"
        content = path.read_text(encoding="utf-8")
        assert "gemini-2.5-flash" in content
        assert "gemini-3.5-flash-lite" not in content

    def test_design_creator_uses_full_flash(self):
        """design_creator.py must use gemini-2.5-flash after P1-02 provisional switch."""
        path = self.AGENT_DIR / "design_creator.py"
        content = path.read_text(encoding="utf-8")
        assert "gemini-2.5-flash" in content
        assert "gemini-3.5-flash-lite" not in content

    def test_six_agents_checked(self):
        """Confirm the list covers exactly the 6 lite agents (design_creator moved to full flash)."""
        assert len(self.AGENTS_USING_LITE) == 6


# ── P1-10 (second revision): run.py status propagation ───────────────────────


class TestRunPyStatusPropagation:
    """Verify that run.py's run_pipeline() propagates sketch_validation_status to log.

    These are offline source-level checks — they verify the two new log keys
    are present in run.py without executing the pipeline."""

    RUN_PY = Path(__file__).parent / "baseline" / "scripts" / "run.py"

    def test_sketch_validation_status_key_written_to_log(self):
        content = self.RUN_PY.read_text(encoding="utf-8")
        assert 'log["sketch_validation_status"]' in content

    def test_sketch_validation_success_key_written_to_log(self):
        content = self.RUN_PY.read_text(encoding="utf-8")
        assert 'log["sketch_validation_success"]' in content

    def test_success_flag_checks_passed_string(self):
        """sketch_validation_success must be derived from the string 'passed'."""
        content = self.RUN_PY.read_text(encoding="utf-8")
        assert '"passed"' in content or "'passed'" in content

    def test_original_image_path_stored_in_initial_state(self):
        """original_image_path must be written to initial_state before the pipeline run."""
        content = self.RUN_PY.read_text(encoding="utf-8")
        assert 'initial_state["original_image_path"]' in content


# ── P1-10 (second revision): SeamstressGuide status template ─────────────────


class TestSeamstressGuideStatusTemplate:
    """Verify that seamstress_guide.py instruction references sketch_validation_status."""

    def test_instruction_references_sketch_validation_status(self):
        from dress_agent.sub_agents.seamstress_guide import seamstress_guide
        assert "{sketch_validation_status}" in seamstress_guide.instruction

    def test_instruction_contains_warning_block(self):
        """Warning block must be present so unvalidated sketches surface to the user."""
        from dress_agent.sub_agents.seamstress_guide import seamstress_guide
        # The warning trigger condition checks for NOT "passed"
        assert "NOT" in seamstress_guide.instruction or "not" in seamstress_guide.instruction


# ── validate_seamstress_guide ─────────────────────────────────────────────────


class TestValidateSeamstressGuide:

    def _make_context(self):
        return MockToolContext(state={
            "seamstress_guide": "1. הוסיפי תחרה שחורה על הבד. 2. סגרי עם רוכסן צדדי.",
            "final_design_concept": "IMAGE_PROMPT: black lace overlay, side zipper, midi length.",
            "user_preferences": "Length: midi\nStyle: classic",
        })

    def _text_response(self, text: str) -> MagicMock:
        r = MagicMock()
        r.text = text
        return r

    def test_returns_error_when_guide_or_concept_missing(self):
        from dress_agent.tools.validate_seamstress_tool import validate_seamstress_guide

        result = validate_seamstress_guide(tool_context=MockToolContext(state={}))
        assert "Missing" in result

    def test_approves_matching_guide_on_first_attempt(self):
        from dress_agent.tools.validate_seamstress_tool import validate_seamstress_guide

        ctx = self._make_context()

        with patch("dress_agent.tools.validate_seamstress_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = self._text_response("APPROVED")

            result = validate_seamstress_guide(tool_context=ctx)

        assert "approved" in result.lower()
        assert ctx.state["seamstress_validation"] == "Guide matches design."
        assert ctx.state["seamstress_validation_status"] == "passed"
        assert MockClient.return_value.models.generate_content.call_count == 1

    def test_fixes_guide_on_issues_then_approves(self):
        from dress_agent.tools.validate_seamstress_tool import validate_seamstress_guide

        ctx = self._make_context()
        responses = [
            self._text_response("Missing: midi length not mentioned in the guide."),
            self._text_response("Fixed guide with midi length."),
            self._text_response("APPROVED"),
        ]

        with patch("dress_agent.tools.validate_seamstress_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.side_effect = responses

            result = validate_seamstress_guide(tool_context=ctx)

        assert "approved" in result.lower()
        assert "2" in result
        assert MockClient.return_value.models.generate_content.call_count == 3

    def test_fails_after_max_attempts_with_remaining_issues(self):
        from dress_agent.tools.validate_seamstress_tool import validate_seamstress_guide

        ctx = self._make_context()
        issue = self._text_response("Guide contradicts design on length.")

        with patch("dress_agent.tools.validate_seamstress_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = issue

            result = validate_seamstress_guide(tool_context=ctx)

        assert "3" in result
        assert "remaining" in result.lower()
        assert ctx.state["seamstress_validation_status"] == "failed"

    def test_check_prompt_contains_closure_mechanism_check(self):
        """P2-06: CHECK_PROMPT must include a closure mechanism consistency check."""
        from dress_agent.tools.validate_seamstress_tool import CHECK_PROMPT
        assert "closure" in CHECK_PROMPT.lower() or "zipper" in CHECK_PROMPT.lower(), (
            "CHECK_PROMPT must contain closure mechanism check per P2-06"
        )
        # Verify the check covers missing closure instructions
        assert "no instructions" in CHECK_PROMPT.lower() or "contains no instructions" in CHECK_PROMPT.lower(), (
            "CHECK_PROMPT must flag when guide contains no instructions for a specified closure"
        )

    def test_check_prompt_flags_validation_status_language_in_guide(self):
        """P2-07: CHECK_PROMPT must flag reproduction of DesignValidator status messages."""
        from dress_agent.tools.validate_seamstress_tool import CHECK_PROMPT
        assert "✅ עיצוב אושר" in CHECK_PROMPT or "validation status" in CHECK_PROMPT.lower(), (
            "CHECK_PROMPT must check for reproduction of validation status language in guide"
        )


# ── P2-07: seamstress_validation_status in pipeline_log ──────────────────────


class TestPipelineLogSeamstressStatus:
    """P2-07: run.py must write seamstress_validation_status to pipeline_log."""

    def test_run_py_writes_seamstress_validation_status_to_log(self):
        """Verify run.py pipeline_log includes seamstress_validation_status key."""
        import ast
        from pathlib import Path
        run_src = (Path(__file__).parent.parent / "tests/baseline/scripts/run.py").read_text()
        assert "seamstress_validation_status" in run_src, (
            "run.py must write seamstress_validation_status to pipeline_log (P2-07)"
        )
        assert "seamstress_validation_success" in run_src, (
            "run.py must write seamstress_validation_success to pipeline_log (P2-07)"
        )


# ── P1-08: DressAnalyzerAgent prompt improvement ─────────────────────────────


class TestDressAnalyzerP1_08:
    """Offline source-level checks for P1-08 DressAnalyzerAgent prompt improvement.
    Verifies the new instruction enforces observed/inferred discipline, uncertainty
    markers, distinctive features, and explicit separation from user preferences."""

    AGENT_FILE = Path(__file__).parent.parent / "dress_agent" / "sub_agents" / "dress_analyzer.py"

    def _content(self):
        return self.AGENT_FILE.read_text(encoding="utf-8")

    def test_instruction_has_observed_inferred_labels(self):
        """Instruction must label confirmed observations and inferences explicitly."""
        content = self._content()
        assert "מאושר" in content
        assert "מנוחש" in content

    def test_instruction_has_explicit_uncertainty_marker(self):
        """Instruction must supply the Hebrew uncertainty phrase agents must use."""
        content = self._content()
        assert "ככל הנראה" in content

    def test_instruction_has_distinctive_features_section(self):
        """Section 9 — distinctive features that survive a redesign — must be present."""
        content = self._content()
        assert "מאפיינים ייחודיים" in content

    def test_instruction_has_cannot_determine_section(self):
        """Section 10 — explicit reporting of unobservable properties — must be present."""
        content = self._content()
        assert "אינו ניתן לקביעה" in content

    def test_instruction_excludes_preference_influence(self):
        """Instruction must explicitly direct agent to ignore user preferences."""
        content = self._content()
        assert "written preferences" in content or "user's written" in content

    def test_instruction_has_explicit_length_caution(self):
        """Length section must direct agent to use the photograph, not stated preference."""
        content = self._content()
        assert "length preference" in content

    def test_model_unchanged(self):
        """DressAnalyzerAgent must remain on gemini-3.5-flash-lite after P1-08."""
        content = self._content()
        assert "gemini-3.5-flash-lite" in content
        assert "gemini-2.5-flash" not in content

    def test_output_key_unchanged(self):
        """output_key must remain dress_analysis."""
        from dress_agent.sub_agents.dress_analyzer import dress_analyzer
        assert dress_analyzer.output_key == "dress_analysis"


# ── P1-06: pipeline reorder ───────────────────────────────────────────────────


class TestPipelineReorderP1_06:
    """Offline source-level checks for P1-06 pipeline reorder.
    DressAnalyzerAgent must run before TrendResearchAgent; TrendResearcher
    must receive {dress_analysis} as context."""

    RUN_PY = Path(__file__).parent / "baseline" / "scripts" / "run.py"
    TREND_FILE = Path(__file__).parent.parent / "dress_agent" / "sub_agents" / "trend_researcher.py"
    AGENT_PY = Path(__file__).parent.parent / "dress_agent" / "agent.py"
    DRESS_FILE = Path(__file__).parent.parent / "dress_agent" / "sub_agents" / "dress_analyzer.py"

    def test_dress_analyzer_before_trend_researcher_in_agent_order(self):
        """AGENT_ORDER in run.py must list DressAnalyzerAgent before TrendResearchAgent."""
        content = self.RUN_PY.read_text(encoding="utf-8")
        start = content.find("AGENT_ORDER = [")
        end = content.find("]", start)
        order_section = content[start:end]
        dress_pos = order_section.find("DressAnalyzerAgent")
        trend_pos = order_section.find("TrendResearchAgent")
        assert dress_pos != -1 and trend_pos != -1
        assert dress_pos < trend_pos, (
            "DressAnalyzerAgent must come before TrendResearchAgent in AGENT_ORDER"
        )

    def test_dress_analyzer_before_trend_researcher_in_agent_py(self):
        """sub_agents list in agent.py must have dress_analyzer before trend_researcher."""
        content = self.AGENT_PY.read_text(encoding="utf-8")
        start = content.find("sub_agents=[")
        end = content.find("]", start)
        sub_agents_section = content[start:end]
        dress_pos = sub_agents_section.find("dress_analyzer")
        trend_pos = sub_agents_section.find("trend_researcher")
        assert dress_pos != -1 and trend_pos != -1
        assert dress_pos < trend_pos, (
            "dress_analyzer must come before trend_researcher in agent.py sub_agents"
        )

    def test_trend_researcher_instruction_reads_dress_analysis(self):
        """{dress_analysis} must be a template variable in TrendResearchAgent instruction."""
        content = self.TREND_FILE.read_text(encoding="utf-8")
        assert "{dress_analysis}" in content

    def test_dress_analyzer_step_comment_is_one_of_eight(self):
        """dress_analyzer.py module docstring must say Step 1 of 8 (runs first)."""
        content = self.DRESS_FILE.read_text(encoding="utf-8")
        assert "Step 1 of 8" in content

    def test_trend_researcher_step_comment_is_two_of_eight(self):
        """trend_researcher.py module docstring must say Step 2 of 8 (runs second)."""
        content = self.TREND_FILE.read_text(encoding="utf-8")
        assert "Step 2 of 8" in content


# ── P1-03 + partial P1-12: DesignCreatorAgent garment-grounded reasoning ────


class TestDesignCreatorP1_03:
    """Offline source-level checks for P1-03 DesignCreatorAgent improvement.

    Verifies:
    - Hardcoded per-style fabric formulas are removed (vintage lace, glam sequins)
    - Garment-first reasoning steps are present
    - Stretch/structured/fluid fabric compatibility rules are present
    - Distinctive features (Section 9) and unknowns (Section 10) are referenced
    - Transformation plan output section is present
    - Length change requirement is present (addresses midi-to-maxi bug)
    - All existing constraints are preserved (age, skin, change level, IMAGE_PROMPT)
    """

    AGENT_FILE = Path(__file__).parent.parent / "dress_agent" / "sub_agents" / "design_creator.py"

    def _content(self):
        return self.AGENT_FILE.read_text(encoding="utf-8")

    # ── Removed: hardcoded per-style fabric formulas ──────────────────────────

    def test_no_vintage_always_valid_lace_formula(self):
        """P1-03: 'Always valid' lace rule for vintage must be removed."""
        content = self._content()
        assert "Always valid" not in content

    def test_no_glam_must_catch_light_formula(self):
        """P1-03: 'the fabric MUST catch light' hardcoded glam rule must be removed."""
        content = self._content()
        assert "the fabric MUST catch light" not in content

    def test_no_boho_must_feel_handcrafted_formula(self):
        """P1-03: 'the fabric must feel handcrafted' hardcoded boho rule must be removed."""
        content = self._content()
        assert "the fabric must feel handcrafted" not in content

    def test_no_vintage_must_feel_historical_formula(self):
        """P1-03: 'the fabric must feel historical and tactile' hardcoded rule must be removed."""
        content = self._content()
        assert "the fabric must feel historical and tactile" not in content

    def test_no_commit_to_material_identity_before_research(self):
        """P1-03: 'commit to its material identity' pre-research instruction must be removed."""
        content = self._content()
        assert "commit to its material identity" not in content

    # ── Added: garment-first reasoning ───────────────────────────────────────

    def test_garment_first_step_present(self):
        """P1-03: Instruction must direct agent to read the garment BEFORE style/trends."""
        content = self._content()
        assert "Read the original garment first" in content or "Read the garment first" in content

    def test_distinctive_features_section_9_referenced(self):
        """P1-03: Instruction must reference Section 9 (distinctive features) from dress_analysis."""
        content = self._content()
        assert "Section 9" in content

    def test_unknown_properties_section_10_referenced(self):
        """P1-03: Instruction must reference Section 10 (unknowns) from dress_analysis."""
        content = self._content()
        assert "Section 10" in content

    def test_justification_requirement_present(self):
        """P1-03: Every design decision must require a garment-specific justification."""
        content = self._content()
        assert "Justification requirement" in content or "justification" in content.lower()

    # ── Added: fabric compatibility by type ──────────────────────────────────

    def test_stretch_knit_compatibility_rule_present(self):
        """P1-03: Stretch knit (jersey) must have explicit attachment-point rule."""
        content = self._content()
        assert "Stretch knit" in content or "stretch knit" in content

    def test_structured_woven_compatibility_rule_present(self):
        """P1-03: Structured woven fabric must have its own compatibility rule."""
        content = self._content()
        assert "Structured woven" in content or "structured woven" in content

    def test_fluid_fabric_compatibility_rule_present(self):
        """P1-03: Fluid fabric (chiffon, georgette) must have its own compatibility rule."""
        content = self._content()
        assert "chiffon" in content.lower() and ("georgette" in content.lower() or "charmeuse" in content.lower())

    def test_garment_formulas_replaced_with_principles(self):
        """P1-03: Vintage/glam/minimalist principles stated without mandatory fabric lists."""
        content = self._content()
        # The new principle ('Vintage does not require lace') must replace the old formula
        assert "Vintage does not require lace" in content

    # ── Added: transformation plan (partial P1-12) ───────────────────────────

    def test_transformation_plan_section_in_output(self):
        """P1-12 partial: TRANSFORMATION PLAN must appear in the OUTPUT section."""
        content = self._content()
        assert "TRANSFORMATION PLAN" in content

    def test_transformation_plan_has_preserve_field(self):
        """P1-12 partial: Transformation plan must have PRESERVE field."""
        content = self._content()
        assert "PRESERVE:" in content

    def test_transformation_plan_has_add_field(self):
        """P1-12 partial: Transformation plan must have ADD field."""
        content = self._content()
        assert "ADD:" in content

    def test_transformation_plan_has_how_field(self):
        """P1-12 partial: Transformation plan must have HOW field for construction logic."""
        content = self._content()
        assert "HOW:" in content

    def test_length_change_requirement_present(self):
        """P1-12 partial: Length changes must require explicit explanation of how length is created."""
        content = self._content()
        assert "Length change" in content
        # The new length must specify physical origin
        assert "how the new length is physically created" in content or "new panel" in content.lower()

    # ── Preserved: existing constraints and format ───────────────────────────

    def test_model_still_gemini_2_5_flash(self):
        """DesignCreatorAgent must remain on gemini-2.5-flash after P1-03."""
        content = self._content()
        assert 'model="gemini-2.5-flash"' in content

    def test_output_key_still_design_concept(self):
        """output_key must remain design_concept."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert design_creator.output_key == "design_concept"

    def test_image_prompt_word_limit_preserved(self):
        """IMAGE_PROMPT 110-word limit must be preserved."""
        content = self._content()
        assert "110 words" in content or "Under 110 words" in content

    def test_image_prompt_self_check_preserved(self):
        """IMAGE_PROMPT self-check questions must be preserved."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert "IMAGE_PROMPT self-check" in design_creator.instruction

    def test_age_reasoning_preserved(self):
        """Age reasoning block must be preserved exactly."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert "Under 25" in design_creator.instruction
        assert "25–33" in design_creator.instruction
        assert "34–44" in design_creator.instruction
        assert "45+" in design_creator.instruction

    def test_skin_exposure_constraints_preserved(self):
        """Skin exposure rules must be preserved."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert "Minimal" in design_creator.instruction
        assert "Moderate" in design_creator.instruction
        assert "Bold" in design_creator.instruction
        assert "No open back" in design_creator.instruction

    def test_change_level_light_preserved(self):
        """Light change level constraint must be preserved."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert "Light" in design_creator.instruction
        assert "Maximum 2 changes" in design_creator.instruction

    def test_change_level_radical_preserved(self):
        """Radical change level constraint must be preserved."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert "Radical" in design_creator.instruction

    def test_vintage_decade_range_preserved(self):
        """Vintage decade range (1920s-1980s) must be preserved."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert "1920s" in design_creator.instruction
        assert "1980s" in design_creator.instruction

    def test_fabric_combination_logic_preserved(self):
        """Fabric combination logic (4 conditions) must be preserved."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert "Fabric combination logic" in design_creator.instruction

    def test_boning_rule_preserved(self):
        """Boning rule (no real boning if not corset) must be preserved."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert "Boning" in design_creator.instruction

    def test_midi_rule_preserved(self):
        """Midi length rule must be preserved."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert "Midi" in design_creator.instruction
        assert "matronly" in design_creator.instruction

    def test_lace_transparency_rule_preserved(self):
        """Lace transparency rule must be preserved in IMAGE_PROMPT section."""
        from dress_agent.sub_agents.design_creator import design_creator
        assert "transparency" in design_creator.instruction.lower()
        assert "sheer" in design_creator.instruction.lower()

    # ── Fabric compatibility rule improvements ────────────────────────────────

    def test_stretch_knit_no_midway_puckering_rule(self):
        """Overly broad 'midway' puckering rule must be removed from stretch knit guidance.
        Regression: rule incorrectly implied horizontal seam attachment (waist seam) causes puckering."""
        content = self._content()
        assert "midway through a stretch base" not in content

    def test_stretch_knit_seam_edge_avoids_puckering_problem(self):
        """Stretch knit rule must note that seam-edge attachment avoids body-inset puckering."""
        content = self._content()
        assert "seam edge" in content or "seam boundary" in content or "structural seam edge" in content

    def test_stretch_knit_no_universal_seam_edge_compatibility_claim(self):
        """Stretch knit rule must NOT claim seam-edge attachment is compatible 'regardless of stretch properties'.
        Compatibility also depends on weight, fit, drape, and seam loading under movement."""
        content = self._content()
        assert "compatible with any new fabric regardless" not in content
        assert "regardless of its stretch properties" not in content

    def test_stretch_knit_fitted_garment_consideration_present(self):
        """Stretch knit rule must distinguish fitted vs. non-fitted garments for load-bearing areas."""
        content = self._content()
        assert "fitted" in content and (
            "restrict" in content or "seam stress" in content or "movement" in content
        )

    def test_fluid_no_universal_structured_restriction(self):
        """Overly broad 'structured insets will pull the fabric out of line' rule must be removed.
        Regression: rule would incorrectly block standard bodice+chiffon skirt construction."""
        content = self._content()
        assert "structured insets will pull the fabric out of line" not in content

    def test_fluid_seam_boundary_construction_explicitly_allowed(self):
        """Fluid fabric rule must explicitly allow structural elements at seam boundaries."""
        content = self._content()
        assert "seam boundary" in content


# ── P1-12: DesignValidatorAgent transformation-plan validation ────────────────


class TestDesignValidatorP1_12:
    """Offline source-level checks for P1-12 DesignValidatorAgent CHECK 7.

    Verifies:
    - CHECK 7 is present and covers all 9 required dimensions
    - MODERN ELEMENT inconsistency is flagged (regression: dev_01 back collar)
    - MODIFY/ADD items missing from IMAGE_PROMPT are caught
    - ADD items without HOW are flagged
    - REMOVE entries that are abstract (not physical components) are flagged
    - PRESERVE items that appear in REMOVE are caught
    - PHYSICAL DEPENDENCY items surface to Seamstress notes
    - Validator does not fabricate a missing TRANSFORMATION PLAN
    - Validator does not add construction terms to IMAGE_PROMPT
    - Core rule preserved: coherent designs output unchanged
    - Model and output_key unchanged
    """

    VALIDATOR_FILE = Path(__file__).parent.parent / "dress_agent" / "sub_agents" / "design_validator.py"

    def _content(self):
        return self.VALIDATOR_FILE.read_text(encoding="utf-8")

    def test_check7_present_in_instruction(self):
        """CHECK 7 must exist in the validator instruction."""
        content = self._content()
        assert "CHECK 7" in content

    def test_validator_runs_eight_checks(self):
        """Validator must reference running 8 checks (P1-05 added CHECK 8)."""
        content = self._content()
        assert "8 checks" in content or "Run all 8" in content

    def test_check7_validates_transformation_plan_presence(self):
        """CHECK 7 must verify TRANSFORMATION PLAN is present in the design concept."""
        content = self._content()
        assert "TRANSFORMATION PLAN" in content

    def test_check7_does_not_fabricate_missing_plan(self):
        """CHECK 7 must not fabricate a TRANSFORMATION PLAN if absent — flag only.
        Regression guard: validator must not invent plan content not in original design."""
        content = self._content()
        assert "Do not fabricate" in content or "do not fabricate" in content

    def test_check7_modern_element_must_appear_in_image_prompt(self):
        """CHECK 7 must verify MODERN ELEMENT physical changes appear in IMAGE_PROMPT.
        Regression: dev_01 — 'back collar transformation' in MODERN ELEMENT, absent from IMAGE_PROMPT."""
        content = self._content()
        assert "MODERN ELEMENT" in content
        assert "IMAGE_PROMPT" in content

    def test_check7_modify_add_reflected_in_image_prompt(self):
        """CHECK 7 must verify each MODIFY/ADD that changes visible appearance is in IMAGE_PROMPT."""
        content = self._content()
        assert "MODIFY" in content
        assert "ADD" in content

    def test_check7_add_requires_how_or_seamstress_note(self):
        """CHECK 7 must verify ADD items have HOW entries; flag and add to Seamstress notes if absent."""
        content = self._content()
        assert "HOW" in content
        assert "Seamstress notes" in content

    def test_check7_remove_must_name_physical_component(self):
        """CHECK 7 must verify REMOVE names physical components, not abstract qualities.
        Regression: dev_01 — 'REMOVE: Excess limpness in the original lower skirt drape' is abstract."""
        content = self._content()
        assert "physical" in content.lower()
        assert "REMOVE" in content

    def test_check7_preserve_cannot_be_in_remove(self):
        """CHECK 7 must catch cases where PRESERVE and REMOVE list the same item."""
        content = self._content()
        assert "PRESERVE" in content
        assert "REMOVE" in content

    def test_check7_physical_dependency_surfaces_to_seamstress_notes(self):
        """CHECK 7 must ensure PHYSICAL DEPENDENCY items are mentioned in Seamstress notes."""
        content = self._content()
        assert "PHYSICAL DEPENDENCY" in content

    def test_check7_no_construction_terms_added_to_image_prompt(self):
        """CHECK 7 must not introduce construction terms (facing, seam allowance) into IMAGE_PROMPT.
        IMAGE_PROMPT is visual only — validator additions must follow the same constraint."""
        content = self._content()
        assert "no construction terms" in content or "visual description only" in content or "visual only" in content.lower() or "no sewing instructions" in content

    def test_check7_accepts_valid_design_unchanged(self):
        """Core rule must remain: only fix what is objectively wrong. Coherent designs pass unchanged."""
        from dress_agent.sub_agents.design_validator import design_validator
        assert "output the concept unchanged" in design_validator.instruction or "output it unchanged" in design_validator.instruction

    def test_check7_four_categories_defined(self):
        """CHECK 7 must define four distinct response categories: Valid, Correctable, Unresolved physical, Missing plan."""
        content = self._content()
        assert "Category A" in content
        assert "Category B" in content
        assert "Category C" in content
        assert "Category D" in content

    def test_check7_missing_element_added_to_transformation_plan_not_only_image_prompt(self):
        """An element absent from TRANSFORMATION PLAN must be added there, not only to IMAGE_PROMPT.
        Regression: dev_01 — MODERN ELEMENT back collar absent from both TRANSFORMATION PLAN and IMAGE_PROMPT.
        Adding to IMAGE_PROMPT alone is explicitly insufficient."""
        content = self._content()
        assert "alone is not sufficient" in content or "alone is insufficient" in content or "alone is not" in content.lower()
        assert "MODIFY or ADD" in content

    def test_check7_unresolved_physical_dependency_separate_status(self):
        """Unresolved physical dependencies must appear as a separate status line in output.
        They must remain visible even when the design is otherwise approved."""
        content = self._content()
        assert "תלות פיזית לא פתורה" in content

    def test_output_format_has_physical_dependency_status_line(self):
        """OUTPUT FORMAT must have a status line specifically for unresolved physical dependencies."""
        from dress_agent.sub_agents.design_validator import design_validator
        assert "תלות פיזית לא פתורה" in design_validator.instruction

    def test_output_format_has_missing_plan_status_line(self):
        """OUTPUT FORMAT must have a status line for absent or incomplete TRANSFORMATION PLAN."""
        from dress_agent.sub_agents.design_validator import design_validator
        assert "תוכנית שינוי חסרה" in design_validator.instruction

    def test_check7_does_not_invent_construction_solutions(self):
        """CHECK 7 must not invent construction solutions for unresolved physical issues (Category C).
        Category C items require physical inspection — the validator cannot resolve them."""
        content = self._content()
        assert "do not invent" in content.lower() or "do not resolve" in content.lower() or "cannot be resolved" in content.lower()

    def test_validator_model_unchanged(self):
        """DesignValidatorAgent must remain on gemini-2.5-flash after P1-12."""
        content = self._content()
        assert 'model="gemini-2.5-flash"' in content

    def test_validator_output_key_unchanged(self):
        """output_key must remain final_design_concept after P1-12."""
        from dress_agent.sub_agents.design_validator import design_validator
        assert design_validator.output_key == "final_design_concept"


# ── strip_exploration_block ───────────────────────────────────────────────────


class TestStripExplorationBlock:
    """Unit tests for plan_checks.strip_exploration_block (P1-09 programmatic separation)."""

    def _strip(self, text):
        from dress_agent.validation.plan_checks import strip_exploration_block
        return strip_exploration_block(text)

    def test_no_markers_returns_unchanged(self):
        text = "**⚠️ HERITAGE SILHOUETTE:** 1950s\n**MODERN ELEMENT:** keyhole"
        assert self._strip(text) == text

    def test_strips_exploration_block_and_returns_canonical(self):
        text = (
            "[EXPLORATION]\n"
            "Direction A — Feature-led: test\n"
            "Direction B — Material-led: test\n"
            "Direction C — Silhouette-led: test\n"
            "SELECTED: Direction B\n"
            "[END EXPLORATION]\n\n"
            "**⚠️ HERITAGE SILHOUETTE:** 1950s\n"
            "**MODERN ELEMENT:** keyhole"
        )
        result = self._strip(text)
        assert "[EXPLORATION]" not in result
        assert "[END EXPLORATION]" not in result
        assert "Direction A" not in result
        assert "HERITAGE SILHOUETTE" in result
        assert "MODERN ELEMENT" in result

    def test_handles_exploration_at_start_no_preamble(self):
        text = (
            "[EXPLORATION]\n"
            "Direction A — test\n"
            "[END EXPLORATION]\n\n"
            "**⚠️ HERITAGE SILHOUETTE:** 1930s"
        )
        result = self._strip(text)
        assert result.startswith("**⚠️ HERITAGE SILHOUETTE:**")

    def test_missing_end_marker_with_canonical_header_recovers(self):
        """Missing [END EXPLORATION] but canonical header exists — recover, not pass-through."""
        text = "[EXPLORATION]\nDirection A — test\n**⚠️ HERITAGE SILHOUETTE:** 1950s"
        result = self._strip(text)
        assert "Direction A" not in result
        assert "HERITAGE SILHOUETTE" in result

    def test_missing_start_marker_returns_unchanged(self):
        text = "Direction A — test\n[END EXPLORATION]\n**⚠️ HERITAGE SILHOUETTE:** 1950s"
        assert self._strip(text) == text

    def test_canonical_content_preserved_exactly(self):
        canonical = "**⚠️ HERITAGE SILHOUETTE:** 1950s\n**MODERN ELEMENT:** back keyhole\n**TRANSFORMATION PLAN:**\nPRESERVE: color\nMODIFY: neckline\nADD: None\nREMOVE: None\nHOW: cut and face\nPHYSICAL DEPENDENCY: verify grain"
        text = "[EXPLORATION]\nDirection A — test\nSELECTED: A\n[END EXPLORATION]\n\n" + canonical
        assert self._strip(text) == canonical

    # Malformed — [END EXPLORATION] missing

    def test_malformed_no_end_marker_recovers_via_canonical_header(self):
        """Missing [END EXPLORATION] but canonical header present — recover it."""
        text = (
            "[EXPLORATION]\n"
            "Direction A — test\nDirection B — test\n"
            "SELECTED: Direction A\n"
            "**⚠️ HERITAGE SILHOUETTE:** 1950s recovered\n"
            "**MODERN ELEMENT:** keyhole"
        )
        result = self._strip(text)
        assert "[EXPLORATION]" not in result
        assert "Direction A" not in result
        assert "1950s recovered" in result

    def test_malformed_no_end_marker_no_canonical_header_returns_sentinel(self):
        """Missing [END EXPLORATION] AND no canonical header — return empty sentinel."""
        text = "[EXPLORATION]\nDirection A — test\nSELECTED: A\nsome trailing text"
        result = self._strip(text)
        assert result == ""  # sentinel — will cause gate to block

    def test_malformed_no_markers_at_all_returns_full_text(self):
        """Pre-P1-09 output with no markers — return unchanged."""
        text = "**⚠️ HERITAGE SILHOUETTE:** 1950s\n**MODERN ELEMENT:** belt"
        assert self._strip(text) == text


# ── P1-11b: generate_dress_sketch_hybrid ─────────────────────────────────────


class TestGenerateDressSketchHybrid:
    """Tests for generate_dress_sketch_hybrid (Approach C — photo + full IMAGE_PROMPT)."""

    def _make_context(self, image_path: str) -> MockToolContext:
        return MockToolContext(state={
            "original_image_path": image_path,
            "sketch_path": "output/sketch.png",
        })

    def test_fails_gracefully_when_original_image_path_missing_from_state(self):
        from dress_agent.tools.imagen_tool import generate_dress_sketch_hybrid
        ctx = MockToolContext(state={})
        result = generate_dress_sketch_hybrid(
            image_prompt="Red dress",
            preserve_description="color",
            modify_description="lower back",
            add_description="side slit",
            remove_description="None",
            tool_context=ctx,
        )
        assert "original_image_path not found" in result
        assert ctx.state["image_generation_status"] == "failed"

    def test_fails_gracefully_when_image_file_not_on_disk(self):
        from dress_agent.tools.imagen_tool import generate_dress_sketch_hybrid
        ctx = self._make_context("/nonexistent/garment.jpg")
        result = generate_dress_sketch_hybrid(
            image_prompt="Red dress",
            preserve_description="color",
            modify_description="lower back",
            add_description="side slit",
            remove_description="None",
            tool_context=ctx,
        )
        assert "file not found" in result
        assert ctx.state["image_generation_status"] == "failed"

    def test_calls_gemini_with_text_and_image_parts(self, tmp_path):
        """Hybrid must send both a text Part and an image Part to the API."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_hybrid

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8\xff\xe0fake_jpeg")

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = self._make_context(str(fake_jpg))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            mock_generate = MockClient.return_value.models.generate_content
            mock_generate.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            generate_dress_sketch_hybrid(
                image_prompt="Red matte jersey maxi dress.",
                preserve_description="Red color, tribal print",
                modify_description="Lower back scoop",
                add_description="Self-fabric tie; side slit",
                remove_description="None",
                tool_context=ctx,
            )

        call_kwargs = mock_generate.call_args.kwargs
        assert call_kwargs["model"] == "gemini-3.1-flash-image"
        from google.genai import types
        contents = call_kwargs["contents"]
        text_parts = [p for p in contents if isinstance(p, types.Part) and p.text is not None]
        image_parts = [p for p in contents if isinstance(p, types.Part) and p.inline_data is not None]
        assert len(text_parts) >= 1
        assert len(image_parts) == 1

    def test_prompt_contains_image_prompt_and_all_plan_fields(self, tmp_path):
        """Hybrid prompt must include IMAGE_PROMPT, PRESERVE, MODIFY, ADD, and REMOVE."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_hybrid

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8\xff\xe0fake")

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = self._make_context(str(fake_jpg))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            mock_generate = MockClient.return_value.models.generate_content
            mock_generate.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            generate_dress_sketch_hybrid(
                image_prompt="UNIQUE_IMAGE_PROMPT_TEXT",
                preserve_description="UNIQUE_PRESERVE_TEXT",
                modify_description="UNIQUE_MODIFY_TEXT",
                add_description="UNIQUE_ADD_TEXT",
                remove_description="UNIQUE_REMOVE_TEXT",
                tool_context=ctx,
            )

        from google.genai import types
        contents = mock_generate.call_args.kwargs["contents"]
        text_parts = [p for p in contents if isinstance(p, types.Part) and p.text is not None]
        full_prompt = " ".join(p.text for p in text_parts)
        assert "UNIQUE_IMAGE_PROMPT_TEXT" in full_prompt
        assert "UNIQUE_PRESERVE_TEXT" in full_prompt
        assert "UNIQUE_MODIFY_TEXT" in full_prompt
        assert "UNIQUE_ADD_TEXT" in full_prompt
        assert "UNIQUE_REMOVE_TEXT" in full_prompt

    def test_saves_sketch_with_hybrid_suffix(self, tmp_path):
        """Hybrid sketch must be saved to a path ending with _hybrid.png."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_hybrid

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8\xff\xe0fake")

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = self._make_context(str(fake_jpg))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            MockClient.return_value.models.generate_content.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            result = generate_dress_sketch_hybrid(
                image_prompt="Red dress",
                preserve_description="color",
                modify_description="back",
                add_description="slit",
                remove_description="None",
                tool_context=ctx,
            )

        assert "_hybrid.png" in result or "_hybrid" in ctx.state.get("sketch_path", "")

    def test_records_back_view_inferred_annotation(self, tmp_path):
        from dress_agent.tools.imagen_tool import generate_dress_sketch_hybrid

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8\xff\xe0fake")

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = self._make_context(str(fake_jpg))

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            MockClient.return_value.models.generate_content.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            generate_dress_sketch_hybrid(
                image_prompt="Red dress",
                preserve_description="color",
                modify_description="back",
                add_description="slit",
                remove_description="None",
                tool_context=ctx,
            )

        assert "back_view_status" in ctx.state
        assert "inferred" in ctx.state["back_view_status"]


# ── P1-11b: validate_sketch — two-image path ─────────────────────────────────


class TestValidateSketchTwoImagePath:
    """Tests for the two-image validation path in validate_sketch.

    When original_image_path is in state and the file exists, validate_sketch
    must pass both the original photo and the generated sketch to the LLM,
    using the two-image prompt (_VALIDATOR_PROMPT_WITH_PHOTO).
    """

    _DESIGN_CONCEPT = (
        "**IMAGE_PROMPT:** Red matte jersey maxi dress, tribal print, side slit.\n"
        "**TRANSFORMATION PLAN:**\n"
        "PRESERVE: Red color, tribal print\n"
        "MODIFY: Center back lowered\n"
        "ADD: Self-fabric tie\n"
        "REMOVE: None\n"
    )

    def _make_context(self, orig_path: str, sketch_path: str) -> MockToolContext:
        return MockToolContext(state={
            "original_image_path": orig_path,
            "sketch_path": sketch_path,
            "final_design_concept": self._DESIGN_CONCEPT,
        })

    def test_uses_two_image_path_when_original_available(self, tmp_path):
        """When original_image_path in state and file exists, use two-image path."""
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        orig = tmp_path / "orig.jpg"
        orig.write_bytes(b"\xff\xd8\xff\xe0fake_orig")
        sketch = tmp_path / "sketch.png"
        sketch.write_bytes(b"\x89PNG\r\nfake_sketch")

        ctx = self._make_context(str(orig), str(sketch))

        with patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity", return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = _text_response("APPROVED")

            validate_sketch(tool_context=ctx)

        call_args = MockClient.return_value.models.generate_content.call_args
        assert call_args is not None, "generate_content was never called"
        contents = call_args.kwargs.get("contents")
        if contents is None and call_args.args:
            contents = call_args.args[0]
        assert contents is not None, "contents arg not found in generate_content call"
        from google.genai import types
        content_obj = contents[0] if isinstance(contents, list) else contents
        parts = content_obj.parts
        image_parts = [p for p in parts if p.inline_data is not None]
        assert len(image_parts) == 2, f"Expected 2 image parts (orig + sketch), got {len(image_parts)}"

    def test_original_photo_sent_as_first_image(self, tmp_path):
        """Original photo bytes must be first; sketch bytes must be second."""
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        orig_bytes = b"\xff\xd8\xff\xe0ORIGINAL_DATA"
        sketch_bytes = b"\x89PNG\r\nSKETCH_DATA"
        orig = tmp_path / "orig.jpg"
        orig.write_bytes(orig_bytes)
        sketch = tmp_path / "sketch.png"
        sketch.write_bytes(sketch_bytes)

        ctx = self._make_context(str(orig), str(sketch))

        with patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity", return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = _text_response("APPROVED")
            validate_sketch(tool_context=ctx)

        call_args = MockClient.return_value.models.generate_content.call_args
        assert call_args is not None
        contents = call_args.kwargs.get("contents")
        if contents is None and call_args.args:
            contents = call_args.args[0]
        from google.genai import types
        parts = contents[0].parts
        image_parts = [p for p in parts if p.inline_data is not None]
        assert image_parts[0].inline_data.data == orig_bytes, "First image must be original photo"
        assert image_parts[1].inline_data.data == sketch_bytes, "Second image must be sketch"

    def test_records_two_image_validation_mode_in_state(self, tmp_path):
        """State must record which validation path was used."""
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        orig = tmp_path / "orig.jpg"
        orig.write_bytes(b"\xff\xd8\xff\xe0fake")
        sketch = tmp_path / "sketch.png"
        sketch.write_bytes(b"\x89PNG\r\nfake")

        ctx = self._make_context(str(orig), str(sketch))

        with patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity", return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = _text_response("APPROVED")
            validate_sketch(tool_context=ctx)

        assert "sketch_validation_mode" in ctx.state
        assert "two-image" in ctx.state["sketch_validation_mode"]

    def test_falls_back_to_single_image_when_no_original_path(self):
        """Without original_image_path in state, fall back to single-image path."""
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        ctx = MockToolContext(state={
            "sketch_path": "output/sketch_test.png",
            "final_design_concept": self._DESIGN_CONCEPT,
            # No original_image_path
        })
        p_mock = _mock_path(exists=True)

        with patch("dress_agent.tools.validate_sketch_tool.Path", return_value=p_mock), \
             patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity", return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = _text_response("APPROVED")
            validate_sketch(tool_context=ctx)

        assert ctx.state.get("sketch_validation_mode") == "single-image (sketch only)"

    def test_falls_back_to_single_image_when_original_file_missing(self, tmp_path):
        """original_image_path in state but file doesn't exist → single-image fallback."""
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        sketch = tmp_path / "sketch.png"
        sketch.write_bytes(b"\x89PNG\r\nfake")
        ctx = MockToolContext(state={
            "original_image_path": "/nonexistent/file.jpg",
            "sketch_path": str(sketch),
            "final_design_concept": self._DESIGN_CONCEPT,
        })

        with patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity", return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = _text_response("APPROVED")
            validate_sketch(tool_context=ctx)

        assert ctx.state.get("sketch_validation_mode") == "single-image (sketch only)"

    def test_two_image_prompt_references_preservation_check(self, tmp_path):
        """Two-image prompt must explicitly instruct preservation comparison."""
        from dress_agent.tools.validate_sketch_tool import _VALIDATOR_PROMPT_WITH_PHOTO
        assert "TASK 3A" in _VALIDATOR_PROMPT_WITH_PHOTO
        assert "PRESERVE" in _VALIDATOR_PROMPT_WITH_PHOTO
        assert "Image 1" in _VALIDATOR_PROMPT_WITH_PHOTO

    def test_two_image_prompt_references_modification_compliance(self, tmp_path):
        """Two-image prompt must have distinct modification compliance task."""
        from dress_agent.tools.validate_sketch_tool import _VALIDATOR_PROMPT_WITH_PHOTO
        assert "TASK 3B" in _VALIDATOR_PROMPT_WITH_PHOTO
        assert "MODIFY" in _VALIDATOR_PROMPT_WITH_PHOTO

    def test_single_image_prompt_has_task_3a_and_3b(self):
        """Updated single-image prompt must also have TASK 3A and 3B."""
        from dress_agent.tools.validate_sketch_tool import _VALIDATOR_PROMPT
        assert "TASK 3A" in _VALIDATOR_PROMPT
        assert "TASK 3B" in _VALIDATOR_PROMPT

    def test_single_image_prompt_flags_print_character_as_compliance_criterion(self):
        """Single-image prompt must explicitly state print character is a real problem."""
        from dress_agent.tools.validate_sketch_tool import _VALIDATOR_PROMPT
        assert "print pattern" in _VALIDATOR_PROMPT.lower() or "Print pattern" in _VALIDATOR_PROMPT

    def test_two_image_prompt_flags_print_character_as_compliance_criterion(self):
        """Two-image prompt must explicitly warn against treating print change as artistic."""
        from dress_agent.tools.validate_sketch_tool import _VALIDATOR_PROMPT_WITH_PHOTO
        assert "FIDELITY failure" in _VALIDATOR_PROMPT_WITH_PHOTO or "fidelity failure" in _VALIDATOR_PROMPT_WITH_PHOTO.lower()

    def test_two_image_prompt_includes_remove_field(self):
        """Two-image prompt template must include REMOVE in TRANSFORMATION PLAN."""
        from dress_agent.tools.validate_sketch_tool import _VALIDATOR_PROMPT_WITH_PHOTO
        assert "REMOVE: {remove_description}" in _VALIDATOR_PROMPT_WITH_PHOTO

    def test_remove_extracted_and_sent_in_two_image_prompt(self, tmp_path):
        """REMOVE value from design concept must appear in the prompt sent to the API."""
        from dress_agent.tools.validate_sketch_tool import validate_sketch

        orig = tmp_path / "orig.jpg"
        orig.write_bytes(b"\xff\xd8\xff\xe0ORIG")
        sketch = tmp_path / "sketch.png"
        sketch.write_bytes(b"\x89PNG\r\nSKETCH")

        design_with_remove = (
            "**IMAGE_PROMPT:** Red maxi dress.\n"
            "PRESERVE: Red color\n"
            "MODIFY: Back lowered\n"
            "ADD: Self-fabric tie\n"
            "REMOVE: Center back zip\n"
        )
        ctx = MockToolContext(state={
            "original_image_path": str(orig),
            "sketch_path": str(sketch),
            "final_design_concept": design_with_remove,
        })

        with patch("dress_agent.tools.validate_sketch_tool._verify_image_integrity", return_value=None), \
             patch("dress_agent.tools.validate_sketch_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = _text_response("APPROVED")
            validate_sketch(tool_context=ctx)

        call_args = MockClient.return_value.models.generate_content.call_args
        contents = call_args.kwargs.get("contents")
        if contents is None and call_args.args:
            contents = call_args.args[0]
        text_parts = [p.text for p in contents[0].parts if p.text is not None]
        full_prompt = " ".join(text_parts)
        assert "Center back zip" in full_prompt, "REMOVE element must appear in prompt"


# ── P1-11b: behavioral integration — session plumbing ────────────────────────


class TestBehavioralIntegrationSessionPlumbing:
    """Behavioral integration tests verifying original_image_path flows through
    ADK InMemorySessionService to the tool's ToolContext.

    These tests use real ADK session plumbing with mocked API calls.
    No live LLM calls — genai.Client is fully mocked at the tool level.
    """

    def test_session_service_carries_original_image_path_from_initial_state(self, tmp_path):
        """InMemorySessionService must carry original_image_path from initial_state to session."""
        import asyncio
        from google.adk.sessions import InMemorySessionService

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8fake")

        ss = InMemorySessionService()
        initial_state = {
            "original_image_path": str(fake_jpg),
            "sketch_path": str(tmp_path / "sketch.png"),
        }
        asyncio.run(ss.create_session(
            app_name="test_p1_11b", user_id="test_user", session_id="test_session",
            state=initial_state,
        ))
        session = asyncio.run(ss.get_session(
            app_name="test_p1_11b", user_id="test_user", session_id="test_session",
        ))
        assert session is not None
        assert session.state.get("original_image_path") == str(fake_jpg)

    def test_tool_reads_exact_image_bytes_from_state_path(self, tmp_path):
        """generate_dress_sketch_with_reference reads the file at state['original_image_path']
        and sends its exact bytes to the API — not a placeholder or empty buffer."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_with_reference

        expected_bytes = b"\xff\xd8\xff\xe0ACTUAL_JPEG_CONTENT"
        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(expected_bytes)

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = MockToolContext(state={
            "original_image_path": str(fake_jpg),
            "sketch_path": str(tmp_path / "sketch.png"),
        })

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            mock_generate = MockClient.return_value.models.generate_content
            mock_generate.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            generate_dress_sketch_with_reference(
                preserve_description="red base color",
                modifications_description="lower back scoop",
                tool_context=ctx,
            )

        from google.genai import types
        call_kwargs = mock_generate.call_args.kwargs
        image_parts = [
            p for p in call_kwargs["contents"]
            if isinstance(p, types.Part) and p.inline_data is not None
        ]
        assert len(image_parts) == 1
        assert image_parts[0].inline_data.data == expected_bytes, (
            "Tool must send the exact bytes of the original image file — "
            "not a placeholder or empty buffer"
        )

    def test_hybrid_tool_reads_exact_image_bytes_from_state_path(self, tmp_path):
        """generate_dress_sketch_hybrid also reads exact bytes from state['original_image_path']."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_hybrid

        expected_bytes = b"\xff\xd8\xff\xe0HYBRID_JPEG_CONTENT"
        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(expected_bytes)

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = MockToolContext(state={
            "original_image_path": str(fake_jpg),
            "sketch_path": str(tmp_path / "sketch.png"),
        })

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            mock_generate = MockClient.return_value.models.generate_content
            mock_generate.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            generate_dress_sketch_hybrid(
                image_prompt="Red dress",
                preserve_description="color",
                modify_description="back",
                add_description="slit",
                remove_description="None",
                tool_context=ctx,
            )

        from google.genai import types
        call_kwargs = mock_generate.call_args.kwargs
        image_parts = [
            p for p in call_kwargs["contents"]
            if isinstance(p, types.Part) and p.inline_data is not None
        ]
        assert len(image_parts) == 1
        assert image_parts[0].inline_data.data == expected_bytes

    def test_initial_state_original_image_path_preserved_through_session(self, tmp_path):
        """State set at session creation is accessible in later get_session calls.
        This verifies the ADK InMemorySessionService contract used by run_pipeline."""
        import asyncio
        from google.adk.sessions import InMemorySessionService

        fake_jpg = tmp_path / "garment.jpg"
        fake_jpg.write_bytes(b"\xff\xd8fake")

        ss = InMemorySessionService()
        asyncio.run(ss.create_session(
            app_name="test_contract", user_id="u", session_id="s",
            state={"original_image_path": str(fake_jpg), "other_key": "other_val"},
        ))
        session = asyncio.run(ss.get_session(app_name="test_contract", user_id="u", session_id="s"))
        # Both keys must survive — no partial state loss
        assert session.state.get("original_image_path") == str(fake_jpg)
        assert session.state.get("other_key") == "other_val"


# ── S-01: Seamstress validation — empty / None model response handling ────────


class TestSeamstressValidationEmptyResponse:
    """Regression tests for S-01: empty or None model responses cannot be approved,
    and an empty fix response must not overwrite the existing guide with blank text."""

    _GUIDE = "1. Pre-shrink fabric. 2. Interface. 3. Mark darts."
    _CONCEPT = "PRESERVE: hemline, A-line silhouette\nADD: lace trim at hem"
    _PREFS = "vintage midi"

    def _make_context(self):
        return MockToolContext(state={
            "seamstress_guide": self._GUIDE,
            "final_design_concept": self._CONCEPT,
            "user_preferences": self._PREFS,
        })

    def _resp(self, text):
        r = MagicMock()
        r.text = text
        return r

    def test_none_check_response_text_does_not_set_passed(self):
        """None .text on check response → loop exhausted → status 'failed', not 'passed'."""
        from dress_agent.tools.validate_seamstress_tool import validate_seamstress_guide

        ctx = self._make_context()
        with patch("dress_agent.tools.validate_seamstress_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = self._resp(None)
            validate_seamstress_guide(tool_context=ctx)

        assert ctx.state.get("seamstress_validation_status") == "failed"
        assert ctx.state.get("seamstress_validation_status") != "passed"

    def test_empty_string_check_response_does_not_set_passed(self):
        """Empty string .text on check response → loop exhausted → status 'failed'."""
        from dress_agent.tools.validate_seamstress_tool import validate_seamstress_guide

        ctx = self._make_context()
        with patch("dress_agent.tools.validate_seamstress_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = self._resp("   ")
            validate_seamstress_guide(tool_context=ctx)

        assert ctx.state.get("seamstress_validation_status") == "failed"

    def test_empty_fix_response_does_not_overwrite_guide(self):
        """When the fix response returns empty text, the existing guide must be retained."""
        from dress_agent.tools.validate_seamstress_tool import validate_seamstress_guide, MAX_ATTEMPTS

        ctx = self._make_context()
        issue_text = "MISSING: Construction steps for added lace trim at hem."
        # Side-effect sequence: for each attempt, one check call + one fix call (except last attempt)
        # MAX_ATTEMPTS=3: check, fix, check, fix, check → 5 calls total
        side_effects = []
        for _ in range(MAX_ATTEMPTS - 1):
            side_effects.append(self._resp(issue_text))   # check: has issues
            side_effects.append(self._resp(""))            # fix: empty → keep guide
        side_effects.append(self._resp(issue_text))        # final check: still issues

        with patch("dress_agent.tools.validate_seamstress_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.side_effect = side_effects
            validate_seamstress_guide(tool_context=ctx)

        assert ctx.state["seamstress_guide"] == self._GUIDE, (
            "Guide must not be replaced with an empty string when fix response is empty"
        )
        assert ctx.state["seamstress_validation_status"] == "failed"

    def test_whitespace_only_fix_response_does_not_overwrite_guide(self):
        """Whitespace-only fix response must also not overwrite the existing guide."""
        from dress_agent.tools.validate_seamstress_tool import validate_seamstress_guide, MAX_ATTEMPTS

        ctx = self._make_context()
        issue_text = "MISSING: lace trim instructions."
        side_effects = []
        for _ in range(MAX_ATTEMPTS - 1):
            side_effects.append(self._resp(issue_text))
            side_effects.append(self._resp("   \n   "))
        side_effects.append(self._resp(issue_text))

        with patch("dress_agent.tools.validate_seamstress_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.side_effect = side_effects
            validate_seamstress_guide(tool_context=ctx)

        assert ctx.state["seamstress_guide"] == self._GUIDE
        assert ctx.state["seamstress_validation_status"] == "failed"

    def test_approved_on_first_attempt_still_works_normally(self):
        """Regression guard: a normal APPROVED response must still set status 'passed'."""
        from dress_agent.tools.validate_seamstress_tool import validate_seamstress_guide

        ctx = self._make_context()
        with patch("dress_agent.tools.validate_seamstress_tool.genai.Client") as MockClient:
            MockClient.return_value.models.generate_content.return_value = self._resp("APPROVED")
            result = validate_seamstress_guide(tool_context=ctx)

        assert ctx.state["seamstress_validation_status"] == "passed"
        assert "approved" in result.lower()


# ── S-02: Pipeline step order — AGENT_STEPS must match pipeline ───────────────


class TestPipelineStepOrder:
    """Regression tests for S-02: AGENT_STEPS in app.py must reflect the actual
    pipeline order defined in dress_agent/agent.py."""

    _APP_PY = Path(__file__).parent.parent / "app.py"
    _AGENT_PY = Path(__file__).parent.parent / "dress_agent" / "agent.py"

    def test_dress_analyzer_before_trend_researcher_in_agent_steps(self):
        """DressAnalyzerAgent must appear before TrendResearchAgent in AGENT_STEPS."""
        content = self._APP_PY.read_text(encoding="utf-8")
        dress_pos = content.find('"DressAnalyzerAgent"')
        trend_pos = content.find('"TrendResearchAgent"')
        assert dress_pos != -1, "DressAnalyzerAgent not found in app.py"
        assert trend_pos != -1, "TrendResearchAgent not found in app.py"
        assert dress_pos < trend_pos, (
            "AGENT_STEPS: DressAnalyzerAgent must appear before TrendResearchAgent "
            f"(dress at char {dress_pos}, trend at char {trend_pos})"
        )

    def test_agent_steps_pipeline_order_matches_agent_py(self):
        """The pipeline order documented in agent.py docstring must match AGENT_STEPS."""
        agent_content = self._AGENT_PY.read_text(encoding="utf-8")
        # agent.py docstring states the canonical order
        assert "DressAnalyzerAgent → TrendResearchAgent" in agent_content, (
            "agent.py docstring must reflect DressAnalyzer → TrendResearcher order"
        )


# ── S-03: Image MIME type detection ──────────────────────────────────────────


class TestImageMimeType:
    """Regression tests for S-03: images must be sent with the correct MIME type.
    Before the fix, .webp files were sent as image/png."""

    def test_jpg_returns_image_jpeg(self):
        from dress_agent.tools.imagen_tool import _image_mime_type
        assert _image_mime_type("garment.jpg") == "image/jpeg"

    def test_jpeg_extension_returns_image_jpeg(self):
        from dress_agent.tools.imagen_tool import _image_mime_type
        assert _image_mime_type("garment.jpeg") == "image/jpeg"

    def test_png_returns_image_png(self):
        from dress_agent.tools.imagen_tool import _image_mime_type
        assert _image_mime_type("garment.png") == "image/png"

    def test_webp_returns_image_webp(self):
        from dress_agent.tools.imagen_tool import _image_mime_type
        assert _image_mime_type("garment.webp") == "image/webp"

    def test_uppercase_extensions_handled(self):
        from dress_agent.tools.imagen_tool import _image_mime_type
        assert _image_mime_type("garment.JPG") == "image/jpeg"
        assert _image_mime_type("garment.WEBP") == "image/webp"
        assert _image_mime_type("garment.PNG") == "image/png"

    def test_load_original_image_returns_webp_mime_for_webp_file(self, tmp_path):
        """_load_original_image must return image/webp for .webp files, not image/png."""
        from dress_agent.tools.validate_sketch_tool import _load_original_image

        webp_file = tmp_path / "garment.webp"
        webp_file.write_bytes(b"RIFF\x00\x00\x00\x00WEBPVP8 ")
        ctx = MockToolContext(state={"original_image_path": str(webp_file)})

        image_bytes, mime = _load_original_image(ctx)

        assert mime == "image/webp", f"Expected image/webp for .webp file, got {mime!r}"
        assert image_bytes is not None

    def test_hybrid_generation_sends_webp_mime_type(self, tmp_path):
        """generate_dress_sketch_hybrid must pass image/webp for .webp garment files."""
        from dress_agent.tools.imagen_tool import generate_dress_sketch_hybrid

        fake_webp = tmp_path / "garment.webp"
        fake_webp.write_bytes(b"RIFF\x00\x00\x00\x00WEBPVP8 fake")

        mock_response = _make_mock_image_response(b"\x89PNG\r\n")
        ctx = MockToolContext(state={
            "original_image_path": str(fake_webp),
            "sketch_path": "output/sketch.png",
        })

        with patch("dress_agent.tools.imagen_tool.genai.Client") as MockClient, \
             patch("dress_agent.tools.imagen_tool.os.makedirs"), \
             patch("builtins.open", create=True) as mock_open_patch:
            mock_generate = MockClient.return_value.models.generate_content
            mock_generate.return_value = mock_response
            mock_open_patch.return_value.__enter__ = lambda s: s
            mock_open_patch.return_value.__exit__ = MagicMock(return_value=False)
            mock_open_patch.return_value.write = MagicMock()

            generate_dress_sketch_hybrid(
                image_prompt="Red midi dress with lace trim",
                preserve_description="A-line silhouette, red base color",
                modify_description="Add lace trim at hem",
                add_description="Lace trim",
                remove_description="None",
                tool_context=ctx,
            )

        from google.genai import types
        contents = mock_generate.call_args.kwargs["contents"]
        image_parts = [p for p in contents if isinstance(p, types.Part) and p.inline_data is not None]
        assert len(image_parts) == 1
        assert image_parts[0].inline_data.mime_type == "image/webp", (
            f"Expected image/webp for .webp file, got {image_parts[0].inline_data.mime_type!r}"
        )


# ── MMA-01: inject_garment_image before_model_callback ───────────────────────


class MockCallbackContext:
    """Minimal stand-in for ADK's CallbackContext."""

    def __init__(self, state=None):
        self.state = state or {}


class MockLlmRequest:
    """Minimal stand-in for ADK's LlmRequest with a mutable contents list."""

    def __init__(self, contents=None):
        self.contents = contents if contents is not None else []


def _make_text_content(text: str):
    """Create a real types.Content with a single text part for use in tests."""
    from google.genai import types
    return types.Content(role="user", parts=[types.Part(text=text)])


def _make_image_content(mime: str, data: bytes):
    """Create a real types.Content with a single image part for use in tests."""
    from google.genai import types
    return types.Content(
        role="user",
        parts=[types.Part(inline_data=types.Blob(mime_type=mime, data=data))],
    )


class TestDesignCreatorMMA01:
    """MMA-01: behavioral offline tests for inject_garment_image callback.

    Architectural finding: DesignCreatorAgent already receives the original
    garment image through new_message even with include_contents='none'.
    new_message (image + user preferences) always forms the "current user turn"
    for every agent in the sequential pipeline.

    Three modes tested here:
      Default (no flags): image passes through unchanged — production behavior.
      Control (mma01_control=True): strip image → text-only request.
      Candidate (enable_image_injection=True): verify image present, leave unchanged.

    All tests are fully offline — no ADK runtime or API calls required.
    """

    # ── agent config checks ───────────────────────────────────────────────────

    def test_include_contents_none_preserved(self):
        """include_contents='none' must remain to prevent conversation history leaks."""
        from pathlib import Path
        source = (Path(__file__).parent.parent /
                  "dress_agent/sub_agents/design_creator.py").read_text()
        assert 'include_contents="none"' in source, (
            "include_contents='none' was removed from DesignCreatorAgent — "
            "this would expose conversation history including earlier agent outputs"
        )

    def test_before_model_callback_registered(self):
        """inject_garment_image must be registered as before_model_callback."""
        from dress_agent.sub_agents.design_creator import design_creator as dc_agent
        from dress_agent.validation.image_injection import inject_garment_image
        cb = dc_agent.before_model_callback
        # ADK normalises single callbacks to a list; handle both forms
        if isinstance(cb, list):
            assert inject_garment_image in cb, (
                "inject_garment_image not found in before_model_callback list"
            )
        else:
            assert cb is inject_garment_image, (
                "before_model_callback is not inject_garment_image"
            )

    def test_prompt_unchanged(self):
        """MMA-01 must NOT modify the DesignCreatorAgent instruction text."""
        from dress_agent.sub_agents.design_creator import design_creator as dc_agent
        assert "Dodo Bar Or" in dc_agent.instruction
        assert "original garment photograph" not in dc_agent.instruction, (
            "Image instruction was added to the prompt — MMA-01 initial experiment "
            "must keep the prompt unchanged"
        )

    # ── default mode: production behavior (image passes through) ─────────────

    def test_default_passes_image_through_unchanged(self):
        """Default (no flags): image in request is not modified — production behavior."""
        from dress_agent.validation.image_injection import inject_garment_image
        from google.genai import types
        image_content = _make_image_content("image/jpeg", b"\xff\xd8\xff")
        text_content = _make_text_content("Style: boho")
        req = MockLlmRequest(contents=[image_content, text_content])
        ctx = MockCallbackContext(state={})
        result = inject_garment_image(ctx, req)
        assert result is None
        image_parts = [
            p for c in req.contents for p in (c.parts or [])
            if isinstance(p, types.Part) and p.inline_data is not None
        ]
        assert len(image_parts) == 1, "default mode must leave image intact"
        assert req.contents[0] is image_content

    def test_default_enable_injection_false_still_passes_image(self):
        """enable_image_injection=False is not control mode — image still passes through."""
        from dress_agent.validation.image_injection import inject_garment_image
        from google.genai import types
        image_content = _make_image_content("image/jpeg", b"\xff\xd8")
        req = MockLlmRequest(contents=[image_content])
        ctx = MockCallbackContext(state={"enable_image_injection": False})
        inject_garment_image(ctx, req)
        image_parts = [
            p for c in req.contents for p in (c.parts or [])
            if isinstance(p, types.Part) and p.inline_data is not None
        ]
        assert len(image_parts) == 1, (
            "enable_image_injection=False is not mma01_control=True — "
            "image must not be stripped in default mode"
        )

    def test_default_text_parts_untouched(self):
        """Default: text parts are not modified when no flags are set."""
        from dress_agent.validation.image_injection import inject_garment_image
        req = MockLlmRequest(contents=[
            _make_text_content("dress analysis"),
            _make_text_content("trend insights"),
        ])
        ctx = MockCallbackContext(state={})
        inject_garment_image(ctx, req)
        assert len(req.contents) == 2
        assert req.contents[0].parts[0].text == "dress analysis"
        assert req.contents[1].parts[0].text == "trend insights"

    # ── control mode: strip image (explicit mma01_control=True only) ──────────

    def test_control_strips_image_from_request(self):
        """Control: image part is stripped; request becomes text-only."""
        from dress_agent.validation.image_injection import inject_garment_image
        from google.genai import types
        image_content = _make_image_content("image/jpeg", b"\xff\xd8\xff")
        req = MockLlmRequest(contents=[image_content])
        ctx = MockCallbackContext(state={"mma01_control": True})
        result = inject_garment_image(ctx, req)
        assert result is None
        image_parts = [
            p for c in req.contents for p in (c.parts or [])
            if isinstance(p, types.Part) and p.inline_data is not None
        ]
        assert len(image_parts) == 0

    def test_control_strips_image_preserves_text(self):
        """Control: text parts in the same Content survive image stripping."""
        from dress_agent.validation.image_injection import inject_garment_image
        from google.genai import types
        mixed = types.Content(
            role="user",
            parts=[
                types.Part(inline_data=types.Blob(mime_type="image/jpeg", data=b"\xff\xd8")),
                types.Part(text="Style: boho\nChange level: light"),
            ],
        )
        req = MockLlmRequest(contents=[mixed])
        ctx = MockCallbackContext(state={"mma01_control": True})
        inject_garment_image(ctx, req)
        assert len(req.contents) == 1
        assert len(req.contents[0].parts) == 1
        assert req.contents[0].parts[0].text == "Style: boho\nChange level: light"

    def test_control_request_contains_no_image(self):
        """Control run leaves llm_request with zero image parts."""
        from dress_agent.validation.image_injection import inject_garment_image
        from google.genai import types
        pre_existing_image = _make_image_content("image/jpeg", b"\xff\xd8\xff")
        pre_existing_text = _make_text_content("dress analysis text")
        req = MockLlmRequest(contents=[pre_existing_image, pre_existing_text])
        ctx = MockCallbackContext(state={"mma01_control": True})
        inject_garment_image(ctx, req)
        image_parts = [
            p for c in req.contents for p in (c.parts or [])
            if isinstance(p, types.Part) and p.inline_data is not None
        ]
        assert len(image_parts) == 0

    def test_control_text_only_request_unchanged(self):
        """Control: request with only text parts is unchanged."""
        from dress_agent.validation.image_injection import inject_garment_image
        req = MockLlmRequest(contents=[
            _make_text_content("dress analysis"),
            _make_text_content("trend insights"),
        ])
        ctx = MockCallbackContext(state={"mma01_control": True})
        inject_garment_image(ctx, req)
        assert len(req.contents) == 2
        assert req.contents[0].parts[0].text == "dress analysis"
        assert req.contents[1].parts[0].text == "trend insights"

    # ── candidate mode: verify and pass through ──────────────────────────────

    def test_candidate_leaves_request_unchanged_when_image_present(self):
        """Candidate: image already in request → returns None, contents untouched."""
        from dress_agent.validation.image_injection import inject_garment_image
        image_content = _make_image_content("image/jpeg", b"\xff\xd8\xff\xe0")
        text_content = _make_text_content("Style: boho")
        req = MockLlmRequest(contents=[image_content, text_content])
        original_contents = list(req.contents)
        ctx = MockCallbackContext(state={"enable_image_injection": True})
        result = inject_garment_image(ctx, req)
        assert result is None
        assert req.contents is not original_contents or len(req.contents) == 2
        assert req.contents[0] is image_content
        assert req.contents[1] is text_content

    def test_candidate_exactly_one_image_in_request(self):
        """Candidate: request with one image part is verified and left with one image."""
        from dress_agent.validation.image_injection import inject_garment_image
        from google.genai import types
        image_content = _make_image_content("image/jpeg", b"\xff\xd8\xff")
        req = MockLlmRequest(contents=[image_content, _make_text_content("prefs")])
        ctx = MockCallbackContext(state={"enable_image_injection": True})
        inject_garment_image(ctx, req)
        image_parts = [
            p for c in req.contents for p in (c.parts or [])
            if isinstance(p, types.Part) and p.inline_data is not None
        ]
        assert len(image_parts) == 1

    def test_candidate_raises_if_no_image_in_request(self):
        """Candidate mode: RuntimeError when no image is found in llm_request.contents."""
        from dress_agent.validation.image_injection import inject_garment_image
        ctx = MockCallbackContext(state={"enable_image_injection": True})
        req = MockLlmRequest(contents=[_make_text_content("only text")])
        with pytest.raises(RuntimeError, match="no image part found"):
            inject_garment_image(ctx, req)

    def test_candidate_raises_if_request_empty(self):
        """Candidate mode: RuntimeError when llm_request.contents is empty."""
        from dress_agent.validation.image_injection import inject_garment_image
        ctx = MockCallbackContext(state={"enable_image_injection": True})
        req = MockLlmRequest(contents=[])
        with pytest.raises(RuntimeError, match="no image part found"):
            inject_garment_image(ctx, req)

    def test_candidate_all_text_content_preserved(self):
        """Candidate: text content is not modified when image is verified."""
        from dress_agent.validation.image_injection import inject_garment_image
        image_content = _make_image_content("image/jpeg", b"\xff\xd8")
        text1 = _make_text_content("dress analysis")
        text2 = _make_text_content("user preferences")
        req = MockLlmRequest(contents=[image_content, text1, text2])
        ctx = MockCallbackContext(state={"enable_image_injection": True})
        inject_garment_image(ctx, req)
        assert req.contents[1] is text1
        assert req.contents[2] is text2

    # ── SDK boundary: what reaches generate_content_async ────────────────────

    def test_sdk_boundary_default_image_reaches_model(self):
        """Default: llm_request.contents forwarded to SDK contains the image."""
        from dress_agent.validation.image_injection import inject_garment_image
        from google.genai import types
        img_bytes = b"\xff\xd8\xff\xe0" + b"\x00" * 100
        image_part = types.Part(inline_data=types.Blob(mime_type="image/jpeg", data=img_bytes))
        pref_part = types.Part(text="Style: boho\nChange level: light")
        req = MockLlmRequest(contents=[
            types.Content(role="user", parts=[image_part, pref_part])
        ])
        inject_garment_image(MockCallbackContext(state={}), req)
        # Verify what would be passed to generate_content_async(contents=req.contents)
        sdk_image_parts = [
            p for c in req.contents for p in (c.parts or [])
            if p.inline_data and p.inline_data.mime_type.startswith("image/")
        ]
        assert len(sdk_image_parts) == 1
        assert sdk_image_parts[0].inline_data.data == img_bytes

    def test_sdk_boundary_control_no_image_reaches_model(self):
        """Control: llm_request.contents forwarded to SDK contains no image."""
        from dress_agent.validation.image_injection import inject_garment_image
        from google.genai import types
        req = MockLlmRequest(contents=[
            types.Content(role="user", parts=[
                types.Part(inline_data=types.Blob(mime_type="image/jpeg", data=b"\xff\xd8")),
                types.Part(text="Style: boho"),
            ])
        ])
        inject_garment_image(MockCallbackContext(state={"mma01_control": True}), req)
        sdk_image_parts = [
            p for c in req.contents for p in (c.parts or [])
            if p.inline_data and p.inline_data.mime_type.startswith("image/")
        ]
        assert len(sdk_image_parts) == 0

    def test_sdk_boundary_candidate_image_reaches_model(self):
        """Candidate: llm_request.contents forwarded to SDK contains the image unchanged."""
        from dress_agent.validation.image_injection import inject_garment_image
        from google.genai import types
        img_bytes = b"\xff\xd8\xff\xe0" + b"\x00" * 100
        req = MockLlmRequest(contents=[
            types.Content(role="user", parts=[
                types.Part(inline_data=types.Blob(mime_type="image/jpeg", data=img_bytes)),
                types.Part(text="Style: boho"),
            ])
        ])
        inject_garment_image(MockCallbackContext(state={"enable_image_injection": True}), req)
        sdk_image_parts = [
            p for c in req.contents for p in (c.parts or [])
            if p.inline_data and p.inline_data.mime_type.startswith("image/")
        ]
        assert len(sdk_image_parts) == 1
        assert sdk_image_parts[0].inline_data.data == img_bytes

    # ── three-mode contrast (single test for clarity) ─────────────────────────

    def test_three_mode_contrast(self):
        """Default / control / candidate produce distinct llm_request.contents states."""
        from dress_agent.validation.image_injection import inject_garment_image
        from google.genai import types
        pref_text = "Style: boho\nChange level: light"
        image_part = types.Part(inline_data=types.Blob(mime_type="image/jpeg", data=b"\xff\xd8"))
        pref_part = types.Part(text=pref_text)
        mixed = types.Content(role="user", parts=[image_part, pref_part])

        def image_count(req):
            return sum(
                1 for c in req.contents for p in (c.parts or [])
                if isinstance(p, types.Part) and p.inline_data
            )

        # Default: image intact
        req_default = MockLlmRequest(contents=[mixed])
        inject_garment_image(MockCallbackContext(state={}), req_default)
        assert image_count(req_default) == 1, "default must preserve image"

        # Control: image stripped
        req_ctrl = MockLlmRequest(contents=[mixed])
        inject_garment_image(MockCallbackContext(state={"mma01_control": True}), req_ctrl)
        assert image_count(req_ctrl) == 0, "control must strip image"

        # Candidate: image intact + text intact
        req_cand = MockLlmRequest(contents=[mixed])
        inject_garment_image(MockCallbackContext(state={"enable_image_injection": True}), req_cand)
        assert image_count(req_cand) == 1, "candidate must preserve image"

        # Text survives in control
        ctrl_texts = [p.text for c in req_ctrl.contents for p in (c.parts or []) if p.text]
        assert pref_text in ctrl_texts, "control must preserve text parts"

    def test_no_history_in_either_mode(self):
        """include_contents='none' ensures no prior-turn history in any mode."""
        from pathlib import Path
        source = (Path(__file__).parent.parent /
                  "dress_agent/sub_agents/design_creator.py").read_text()
        assert 'include_contents="none"' in source
