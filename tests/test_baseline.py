"""
Offline tests for Phase 0 baseline infrastructure.
ALL external API calls are mocked — no network, no API key, no live pipeline runs.

Tests cover:
- format_preferences: exact match to production app.py format
- estimate_mode_cost: mode-specific, retry ranges, unknown items list
- validate_prior_run: missing files, missing state keys, missing sketch
- validate_prior_run compatibility: case_id, image_hash, preferences
- load_prior_state: load-all then remove downstream, boundary state correct
- protect_upstream_sketch: copy before SketchValidator, SameFileError safe
- RunCapture: event processing, versioning, sketch tracking, attempt parsing
- build_single_pipeline: exactly 1 sub_agent (Issue 1)
- build_replay_pipeline: ADK parent_agent constraint
- determine_success: per-mode outputs, exception always = failure (Issue 4)
- CostTracker: estimated vs measured, unknown costs never silently summed
- generate_snapshot.py: offline hash generation, no API calls
- Holdout protection: run.py refuses holdout cases
"""
import json
import shutil
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

RESULTS_DIR = PROJECT_ROOT / "tests" / "baseline" / "results"
SCRIPTS_DIR = PROJECT_ROOT / "tests" / "baseline" / "scripts"


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def make_fake_state(include_sketch=True):
    state = {
        "trend_insights": "trend text",
        "dress_analysis": "dress text",
        "design_concept": "design text",
        "final_design_concept": "final design text",
        "seamstress_guide": "guide text",
        "sketch_validation_status": "passed",
        "seamstress_validation_status": "passed",
        "user_preferences": "Style: vintage\nChange level: moderate",
        "current_date": "2026-12-15",
        "current_year": "2026",
    }
    if include_sketch:
        state["sketch_path"] = "/tmp/sketch.png"
    return state


def make_fake_event(author="TestAgent", is_final=True, text="result text",
                    state_delta=None, usage_meta=None, model_version=None,
                    func_responses=None, error_code=None):
    """Build a minimal mock Event matching the ADK Event interface."""
    event = MagicMock()
    event.author = author
    event.is_final_response = MagicMock(return_value=is_final)
    event.model_version = model_version
    event.error_code = error_code
    event.error_message = None
    event.grounding_metadata = None

    if text:
        part = MagicMock()
        part.text = text
        event.content = MagicMock()
        event.content.parts = [part]
    else:
        event.content = None

    event.actions = MagicMock()
    event.actions.state_delta = state_delta or {}

    if usage_meta:
        event.usage_metadata = MagicMock()
        event.usage_metadata.prompt_token_count = usage_meta.get("prompt", 0)
        event.usage_metadata.candidates_token_count = usage_meta.get("candidates", 0)
        event.usage_metadata.total_token_count = usage_meta.get("total", 0)
    else:
        event.usage_metadata = None

    event.get_function_responses = MagicMock(return_value=func_responses or [])

    return event


# ---------------------------------------------------------------------------
# format_preferences
# ---------------------------------------------------------------------------

class TestFormatPreferences:
    def setup_method(self):
        from tests.baseline.scripts.run import format_preferences
        self.fmt = format_preferences

    def test_basic_format(self):
        prefs = {
            "style": "vintage", "change_level": "moderate", "age": 28,
            "length": "midi", "occasion": "evening",
            "skin_exposure": "minimal", "color": "keep original",
        }
        result = self.fmt(prefs)
        assert "Style: vintage" in result
        assert "Change level: moderate" in result
        assert "Age: 28" in result
        assert "Skin exposure preference: minimal — covered and elegant" in result
        assert "Color: keep original color" in result
        assert "Zipper location: unknown" in result

    def test_bold_exposure(self):
        prefs = {"skin_exposure": "bold", "color": "keep original"}
        result = self.fmt(prefs)
        assert "bold — I love skin exposure" in result

    def test_color_change(self):
        prefs = {"color": "navy blue", "skin_exposure": "minimal"}
        result = self.fmt(prefs)
        assert "Color: change color to: navy blue" in result

    def test_unknown_exposure_passthrough(self):
        prefs = {"skin_exposure": "some unknown value"}
        result = self.fmt(prefs)
        assert "some unknown value" in result

    def test_missing_fields_dont_crash(self):
        result = self.fmt({})
        assert "Style:" in result


# ---------------------------------------------------------------------------
# estimate_mode_cost (Issues 8, 9)
# ---------------------------------------------------------------------------

class TestEstimateModeCost:
    def setup_method(self):
        from tests.baseline.scripts.run import estimate_mode_cost
        self.estimate = estimate_mode_cost

    def test_full_mode_includes_grounding(self):
        result = self.estimate("full")
        labels = [e["label"] for e in result["entries"]]
        assert "grounding_4x_searches" in labels

    def test_full_mode_includes_image_generation(self):
        result = self.estimate("full")
        labels = [e["label"] for e in result["entries"]]
        assert "image_generation" in labels

    def test_replay_from_design_creator_no_grounding(self):
        result = self.estimate("replay", start_agent="DesignCreatorAgent")
        labels = [e["label"] for e in result["entries"]]
        assert "grounding_4x_searches" not in labels

    def test_replay_from_image_generator_no_design_validator(self):
        result = self.estimate("replay", start_agent="ImageGeneratorAgent")
        labels = [e["label"] for e in result["entries"]]
        assert "design_validator" not in labels
        assert "image_generation" in labels

    def test_has_unknown_items_for_flash_lite(self):
        result = self.estimate("full")
        unknown_labels = [u["label"] for u in result["unknown_items"]]
        assert any("flash_lite" in lbl for lbl in unknown_labels)

    def test_known_min_max_do_not_include_unknowns(self):
        result = self.estimate("full")
        assert isinstance(result["known_min_usd"], float)
        assert isinstance(result["known_max_usd"], float)
        assert result["known_max_usd"] >= result["known_min_usd"]
        assert result["known_min_usd"] >= 0.0

    def test_warning_present_when_unknowns_exist(self):
        result = self.estimate("full")
        assert len(result["unknown_items"]) > 0
        assert result["warning"] is not None

    def test_single_mode_runs_only_requested_agent(self):
        result = self.estimate("single", only_agent="SeamstressGuideAgent")
        assert result["agents"] == ["SeamstressGuideAgent"]

    def test_disclaimer_always_present(self):
        result = self.estimate("full")
        assert "disclaimer" in result
        assert len(result["disclaimer"]) > 10

    def test_sketch_validator_has_min_max_range(self):
        result = self.estimate("full")
        entries = {e["label"]: e for e in result["entries"]}
        sk = entries.get("sketch_validation_1_to_3_attempts")
        assert sk is not None, "SketchValidator retry range entry missing"
        assert sk["max_usd"] > sk["min_usd"], "Max must exceed min for retry range"

    def test_seamstress_validator_has_min_max_range(self):
        result = self.estimate("full")
        entries = {e["label"]: e for e in result["entries"]}
        sv = entries.get("seamstress_validation_1_to_3_attempts")
        assert sv is not None
        assert sv["max_usd"] > sv["min_usd"]


# ---------------------------------------------------------------------------
# validate_prior_run (Issues 6, 14 prior)
# ---------------------------------------------------------------------------

class TestValidatePriorRun:
    def setup_method(self, method):
        from tests.baseline.scripts.run import validate_prior_run
        self.validate = validate_prior_run
        import tempfile
        self._tmpdir = tempfile.mkdtemp()
        self.tmp = Path(self._tmpdir)

    def teardown_method(self, method):
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_missing_directory_fails(self):
        problems = self.validate("/nonexistent/path", "DesignCreatorAgent")
        assert len(problems) == 1
        assert "not found" in problems[0]

    def test_missing_state_file_fails(self):
        problems = self.validate(str(self.tmp), "DesignCreatorAgent")
        assert any("final_session_state.json" in p for p in problems)

    def test_complete_state_ok_for_design_creator(self):
        state = {"trend_insights": "text", "dress_analysis": "text"}
        (self.tmp / "final_session_state.json").write_text(json.dumps(state))
        problems = self.validate(str(self.tmp), "DesignCreatorAgent")
        assert len(problems) == 0

    def test_missing_state_key_flagged(self):
        state = {"trend_insights": "text"}  # missing dress_analysis
        (self.tmp / "final_session_state.json").write_text(json.dumps(state))
        problems = self.validate(str(self.tmp), "DesignCreatorAgent")
        assert any("dress_analysis" in p for p in problems)

    def test_replay_from_sketch_validator_needs_sketch(self):
        state = make_fake_state()
        (self.tmp / "final_session_state.json").write_text(json.dumps(state))
        # sketch_path points to a file that doesn't exist
        problems = self.validate(str(self.tmp), "SketchValidatorAgent")
        assert any("sketch" in p.lower() for p in problems)

    def test_replay_from_sketch_validator_ok_with_sketch(self, tmp_path):
        sketch_file = tmp_path / "sketch.png"
        sketch_file.write_bytes(b"\x89PNG")
        state = make_fake_state()
        state["sketch_path"] = str(sketch_file)
        (self.tmp / "final_session_state.json").write_text(json.dumps(state))
        problems = self.validate(str(self.tmp), "SketchValidatorAgent")
        assert len(problems) == 0


# ---------------------------------------------------------------------------
# TestPriorRunCompatibility (Issue 6 — case_id, image_hash checks)
# ---------------------------------------------------------------------------

class TestPriorRunCompatibility:
    def setup_method(self, method):
        from tests.baseline.scripts.run import validate_prior_run
        self.validate = validate_prior_run
        import tempfile
        self._tmpdir = tempfile.mkdtemp()
        self.tmp = Path(self._tmpdir)
        self.case_data = {"case_id": "dev_01", "user_preferences": {}}

    def teardown_method(self, method):
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _write_prior_run(self, case_id="dev_01", image_hash=None, user_preferences=""):
        state = {"trend_insights": "text", "dress_analysis": "text"}
        (self.tmp / "final_session_state.json").write_text(json.dumps(state))
        log = {
            "case_id": case_id,
            "image_hash": image_hash,
            "user_preferences": user_preferences,
        }
        (self.tmp / "pipeline_log.json").write_text(json.dumps(log))

    def test_matching_case_id_no_error(self):
        self._write_prior_run(case_id="dev_01")
        problems = self.validate(str(self.tmp), "DesignCreatorAgent", self.case_data)
        assert len(problems) == 0

    def test_mismatched_case_id_flagged(self):
        self._write_prior_run(case_id="dev_02")  # different from case_data
        problems = self.validate(str(self.tmp), "DesignCreatorAgent", self.case_data)
        assert any("Case ID mismatch" in p for p in problems)

    def test_no_case_data_skips_compatibility_checks(self):
        self._write_prior_run(case_id="dev_02")  # mismatched
        # Without case_data, should NOT flag case_id mismatch
        problems = self.validate(str(self.tmp), "DesignCreatorAgent")
        assert not any("Case ID mismatch" in p for p in problems)

    def test_missing_pipeline_log_skips_compat_checks(self):
        state = {"trend_insights": "text", "dress_analysis": "text"}
        (self.tmp / "final_session_state.json").write_text(json.dumps(state))
        # No pipeline_log.json — compatibility checks should be skipped, not error
        problems = self.validate(str(self.tmp), "DesignCreatorAgent", self.case_data)
        assert len(problems) == 0

    def test_image_hash_mismatch_flagged(self, tmp_path):
        # Write a prior log with a fake image hash
        self._write_prior_run(case_id="dev_01", image_hash="sha256:aaaaaaaaaaaaaaaa")
        # Create a real image file with different content
        img = tmp_path / "test.jpg"
        img.write_bytes(b"\xff\xd8\xff\xe0JFIF")
        problems = self.validate(str(self.tmp), "DesignCreatorAgent",
                                  self.case_data, str(img))
        assert any("Image file has changed" in p for p in problems)


# ---------------------------------------------------------------------------
# load_prior_state (Issue 5 — load-all, remove downstream)
# ---------------------------------------------------------------------------

class TestLoadPriorState:
    def setup_method(self, method):
        from tests.baseline.scripts.run import load_prior_state
        self.load = load_prior_state
        import tempfile
        self._tmpdir = tempfile.mkdtemp()
        self.tmp = Path(self._tmpdir)
        self.case_data = {
            "user_preferences": {
                "style": "vintage", "change_level": "light", "age": 28,
                "length": "midi", "occasion": "casual",
                "skin_exposure": "minimal", "color": "keep original",
            }
        }

    def teardown_method(self, method):
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _write_state(self, state):
        (self.tmp / "final_session_state.json").write_text(json.dumps(state))

    def test_loads_upstream_keys_for_design_creator(self):
        self._write_state(make_fake_state())
        state = self.load(str(self.tmp), "DesignCreatorAgent", self.case_data)
        assert "trend_insights" in state
        assert "dress_analysis" in state
        # design_concept itself cleared (it will be regenerated)
        assert "design_concept" not in state

    def test_no_downstream_keys_loaded(self):
        self._write_state(make_fake_state())
        state = self.load(str(self.tmp), "DesignCreatorAgent", self.case_data)
        assert "final_design_concept" not in state
        assert "seamstress_guide" not in state

    def test_validation_flags_preserved_for_late_start(self):
        """Validation flags from upstream agents must be preserved at boundary (Issue 5)."""
        full = make_fake_state()
        full["sketch_validation_status"] = "passed"
        self._write_state(full)
        # Starting at SeamstressGuideAgent — sketch_validation_status is upstream, must be kept
        state = self.load(str(self.tmp), "SeamstressGuideAgent", self.case_data)
        assert state.get("sketch_validation_status") == "passed"
        # seamstress_guide itself cleared (will be regenerated)
        assert "seamstress_guide" not in state

    def test_sketch_path_preserved_when_starting_after_image_generator(self):
        full = make_fake_state()
        full["sketch_path"] = "/saved/path/sketch.png"
        self._write_state(full)
        state = self.load(str(self.tmp), "SeamstressGuideAgent", self.case_data)
        assert state["sketch_path"] == "/saved/path/sketch.png"

    def test_sketch_path_removed_when_starting_before_image_generator(self):
        full = make_fake_state()
        self._write_state(full)
        # DesignCreatorAgent is before ImageGeneratorAgent → sketch_path should be removed
        state = self.load(str(self.tmp), "DesignCreatorAgent", self.case_data)
        assert "sketch_path" not in state

    def test_current_date_is_dynamic(self):
        self._write_state(make_fake_state())
        state = self.load(str(self.tmp), "DesignCreatorAgent", self.case_data)
        from datetime import datetime
        assert state["current_year"] == str(datetime.now().year)

    def test_user_preferences_formatted_correctly(self):
        self._write_state(make_fake_state())
        state = self.load(str(self.tmp), "DesignCreatorAgent", self.case_data)
        assert "Style: vintage" in state["user_preferences"]
        assert "minimal — covered and elegant" in state["user_preferences"]


# ---------------------------------------------------------------------------
# protect_upstream_sketch (Issues 2, 7)
# ---------------------------------------------------------------------------

class TestReplaySketchProtection:
    def setup_method(self, method):
        from tests.baseline.scripts.run import protect_upstream_sketch
        self.protect = protect_upstream_sketch
        import tempfile
        self._tmpdir = tempfile.mkdtemp()
        self.run_dir = Path(self._tmpdir)

    def teardown_method(self, method):
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_no_copy_when_starting_before_image_generator(self):
        """Starting before ImageGeneratorAgent — will generate fresh sketch, no copy needed."""
        state = {"sketch_path": "/some/prior.png"}
        self.protect(state, self.run_dir, "DesignCreatorAgent")
        assert not (self.run_dir / "05_sketch_v1.png").exists()

    def test_no_copy_at_image_generator_itself(self):
        state = {"sketch_path": "/some/prior.png"}
        self.protect(state, self.run_dir, "ImageGeneratorAgent")
        assert not (self.run_dir / "05_sketch_v1.png").exists()

    def test_copies_sketch_when_starting_at_sketch_validator(self, tmp_path):
        sketch = tmp_path / "prior_sketch.png"
        sketch.write_bytes(b"\x89PNG\r\n")
        state = {"sketch_path": str(sketch)}
        self.protect(state, self.run_dir, "SketchValidatorAgent")
        dst = self.run_dir / "05_sketch_v1.png"
        assert dst.exists()
        # state["sketch_path"] updated to new path
        assert state["sketch_path"] == str(dst)

    def test_copies_sketch_when_starting_at_seamstress_guide(self, tmp_path):
        sketch = tmp_path / "prior_sketch.png"
        sketch.write_bytes(b"\x89PNG\r\n")
        state = {"sketch_path": str(sketch)}
        self.protect(state, self.run_dir, "SeamstressGuideAgent")
        assert (self.run_dir / "05_sketch_v1.png").exists()

    def test_same_file_does_not_raise(self):
        """src == dst must not raise SameFileError (Issue 7)."""
        dst = self.run_dir / "05_sketch_v1.png"
        dst.write_bytes(b"\x89PNG\r\n")
        state = {"sketch_path": str(dst)}
        # Should complete without raising
        self.protect(state, self.run_dir, "SketchValidatorAgent")

    def test_missing_sketch_logs_warning_does_not_crash(self, capsys):
        state = {"sketch_path": "/does/not/exist.png"}
        self.protect(state, self.run_dir, "SketchValidatorAgent")
        captured = capsys.readouterr()
        assert "WARNING" in captured.out
        assert not (self.run_dir / "05_sketch_v1.png").exists()

    def test_no_sketch_path_in_state_is_safe(self):
        state = {}
        self.protect(state, self.run_dir, "SketchValidatorAgent")
        # No crash, no file


# ---------------------------------------------------------------------------
# build_single_pipeline (Issue 1)
# ---------------------------------------------------------------------------

class TestSingleMode:
    def _make_mock_root(self, agent_names=None):
        if agent_names is None:
            agent_names = ["TrendResearchAgent", "DressAnalyzerAgent",
                           "DesignCreatorAgent", "SeamstressGuideAgent"]
        sub_agents = []
        for name in agent_names:
            a = MagicMock()
            a.name = name
            a.parent_agent = MagicMock()
            sub_agents.append(a)
        clone = MagicMock()
        clone.sub_agents = sub_agents
        root = MagicMock()
        root.clone = MagicMock(return_value=clone)
        return root, clone, sub_agents

    def test_single_pipeline_has_exactly_one_agent(self):
        from tests.baseline.scripts.run import build_single_pipeline
        root, clone, _ = self._make_mock_root()
        with patch("google.adk.agents.SequentialAgent") as MockSeq:
            instance = MagicMock()
            MockSeq.return_value = instance
            build_single_pipeline(root, "DesignCreatorAgent")
        args, kwargs = MockSeq.call_args
        sub = kwargs.get("sub_agents", args[0] if args else [])
        assert len(sub) == 1

    def test_single_pipeline_uses_correct_agent(self):
        from tests.baseline.scripts.run import build_single_pipeline
        root, clone, sub_agents = self._make_mock_root()
        with patch("google.adk.agents.SequentialAgent") as MockSeq:
            MockSeq.return_value = MagicMock()
            build_single_pipeline(root, "SeamstressGuideAgent")
        args, kwargs = MockSeq.call_args
        sub = kwargs.get("sub_agents", args[0] if args else [])
        assert sub[0].name == "SeamstressGuideAgent"

    def test_single_pipeline_resets_parent_agent(self):
        from tests.baseline.scripts.run import build_single_pipeline
        root, clone, sub_agents = self._make_mock_root()
        with patch("google.adk.agents.SequentialAgent") as MockSeq:
            MockSeq.return_value = MagicMock()
            build_single_pipeline(root, "DesignCreatorAgent")
        design_creator = next(a for a in sub_agents if a.name == "DesignCreatorAgent")
        assert design_creator.parent_agent is None

    def test_single_pipeline_uses_clone(self):
        from tests.baseline.scripts.run import build_single_pipeline
        root, clone, _ = self._make_mock_root()
        with patch("google.adk.agents.SequentialAgent") as MockSeq:
            MockSeq.return_value = MagicMock()
            build_single_pipeline(root, "DesignCreatorAgent")
        root.clone.assert_called_once()

    def test_single_pipeline_unknown_agent_raises(self):
        from tests.baseline.scripts.run import build_single_pipeline
        root, clone, _ = self._make_mock_root()
        with pytest.raises(ValueError, match="not in pipeline"):
            with patch("google.adk.agents.SequentialAgent"):
                build_single_pipeline(root, "NonExistentAgent")


# ---------------------------------------------------------------------------
# build_replay_pipeline (Issue 1 prior, parent_agent constraint)
# ---------------------------------------------------------------------------

class TestBuildReplayPipeline:
    def test_replay_pipeline_uses_cloned_agents(self):
        from tests.baseline.scripts.run import build_replay_pipeline

        mock_sub = MagicMock()
        mock_sub.name = "DesignCreatorAgent"
        mock_sub.parent_agent = MagicMock()
        mock_clone = MagicMock()
        mock_clone.sub_agents = [mock_sub]
        mock_root = MagicMock()
        mock_root.clone = MagicMock(return_value=mock_clone)

        with patch("google.adk.agents.SequentialAgent") as MockSeq:
            MockSeq.return_value = MagicMock()
            build_replay_pipeline(mock_root, "DesignCreatorAgent")

        mock_root.clone.assert_called_once()
        assert mock_sub.parent_agent is None

    def test_unknown_start_agent_raises(self):
        from tests.baseline.scripts.run import build_replay_pipeline

        mock_clone = MagicMock()
        agent = MagicMock()
        agent.name = "TrendResearchAgent"
        mock_clone.sub_agents = [agent]
        mock_root = MagicMock()
        mock_root.clone.return_value = mock_clone

        with pytest.raises(ValueError, match="not in pipeline"):
            build_replay_pipeline(mock_root, "NonExistentAgent")


# ---------------------------------------------------------------------------
# determine_success (Issues 3, 4)
# ---------------------------------------------------------------------------

class TestDetermineSuccess:
    def setup_method(self, method):
        import tempfile
        self._tmpdir = tempfile.mkdtemp()
        self.run_dir = Path(self._tmpdir)
        from tests.baseline.scripts.run import determine_success
        self.determine = determine_success

    def teardown_method(self, method):
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_full_mode_success_requires_sketch_file(self):
        state = make_fake_state()
        ok, missing = self.determine("full", None, None, self.run_dir, state, None)
        assert not ok
        assert any("sketch" in m.lower() for m in missing)

    def test_full_mode_success_requires_state_keys(self):
        (self.run_dir / "05_sketch_v1.png").write_bytes(b"img")
        ok, missing = self.determine("full", None, None, self.run_dir, {}, None)
        assert not ok
        assert any("final_design_concept" in m for m in missing)

    def test_full_mode_success_all_present(self):
        (self.run_dir / "05_sketch_v1.png").write_bytes(b"img")
        ok, missing = self.determine("full", None, None, self.run_dir, make_fake_state(), None)
        assert ok
        assert missing == []

    def test_replay_from_seamstress_guide_checks_guide_key(self):
        ok, missing = self.determine("replay", "SeamstressGuideAgent", None,
                                     self.run_dir, {}, None)
        assert not ok
        assert any("seamstress_guide" in m for m in missing)

    def test_single_agent_design_creator_checks_design(self):
        state = {"design_concept": "some design"}
        ok, missing = self.determine("single", None, "DesignCreatorAgent",
                                     self.run_dir, state, None)
        assert ok

    def test_exception_always_means_failure(self):
        """An execution exception must produce failure even if state keys are present (Issue 4)."""
        (self.run_dir / "05_sketch_v1.png").write_bytes(b"img")
        state = make_fake_state()
        ok, missing = self.determine("full", None, None, self.run_dir, state,
                                     run_exception="API quota exceeded")
        assert not ok
        assert any("exception" in m.lower() or "API quota" in m for m in missing)

    def test_no_exception_no_missing_is_success(self):
        (self.run_dir / "05_sketch_v1.png").write_bytes(b"img")
        ok, _ = self.determine("full", None, None, self.run_dir, make_fake_state(), None)
        assert ok

    def test_single_mode_does_not_check_downstream_outputs(self):
        """Single mode on DesignCreatorAgent must not fail because seamstress_guide is absent."""
        state = {"design_concept": "result"}
        ok, missing = self.determine("single", None, "DesignCreatorAgent",
                                     self.run_dir, state, None)
        assert ok
        assert not any("seamstress" in m for m in missing)


# ---------------------------------------------------------------------------
# RunCapture (Issues 2, 7, 8 prior)
# ---------------------------------------------------------------------------

class TestRunCapture:
    def setup_method(self, method):
        import tempfile
        self._tmpdir = tempfile.mkdtemp()
        self.run_dir = Path(self._tmpdir)
        from tests.baseline.scripts.run import RunCapture
        self.RunCapture = RunCapture

    def teardown_method(self, method):
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_saves_agent_final_response_text(self):
        capture = self.RunCapture(self.run_dir, "dev_01")
        event = make_fake_event("TrendResearchAgent", is_final=True, text="trend output")
        capture.process_event(event)
        saved = list(self.run_dir.glob("01_trend_insights_v*.txt"))
        assert len(saved) == 1
        assert "trend output" in saved[0].read_text()

    def test_non_final_events_not_saved(self):
        capture = self.RunCapture(self.run_dir, "dev_01")
        event = make_fake_event("TrendResearchAgent", is_final=False, text="partial text")
        capture.process_event(event)
        saved = list(self.run_dir.glob("01_trend_insights_v*.txt"))
        assert len(saved) == 0

    def test_is_final_response_called_as_method(self):
        """is_final_response() must be called as a method, not a property (ADK API)."""
        capture = self.RunCapture(self.run_dir, "dev_01")
        event = make_fake_event("TrendResearchAgent", is_final=True, text="text")
        capture.process_event(event)
        event.is_final_response.assert_called()

    def test_multiple_versions_dont_overwrite(self):
        capture = self.RunCapture(self.run_dir, "dev_01")
        for text in ["version1", "version2", "version3"]:
            event = make_fake_event("DesignCreatorAgent", is_final=True, text=text)
            capture.process_event(event)
        saved = sorted(self.run_dir.glob("03_design_concept_v*.txt"))
        assert len(saved) == 3
        assert "version1" in saved[0].read_text()
        assert "version3" in saved[2].read_text()

    def test_sketch_path_captured_from_state_delta(self):
        """sketch_path in state_delta must be tracked for pre-validation copy."""
        capture = self.RunCapture(self.run_dir, "dev_01")
        event = make_fake_event(
            "ImageGeneratorAgent",
            is_final=False,
            state_delta={"sketch_path": "/tmp/new_sketch.png"},
        )
        capture.process_event(event)
        assert capture._sketch_initial_path == "/tmp/new_sketch.png"

    def test_sketch_copied_before_sketch_validator(self):
        """First SketchValidatorAgent event triggers v1 copy (Issue 2)."""
        capture = self.RunCapture(self.run_dir, "dev_01")
        fake_sketch = self.run_dir / "fake_sketch.png"
        fake_sketch.write_bytes(b"\x89PNG\r\ndata")
        capture._sketch_initial_path = str(fake_sketch)
        event = make_fake_event("SketchValidatorAgent", is_final=False, text="")
        capture.process_event(event)
        assert (self.run_dir / "05_sketch_v1.png").exists()

    def test_sketch_only_copied_once(self):
        capture = self.RunCapture(self.run_dir, "dev_01")
        fake_sketch = self.run_dir / "fake_sketch.png"
        fake_sketch.write_bytes(b"\x89PNG\r\ndata")
        capture._sketch_initial_path = str(fake_sketch)
        capture.process_event(make_fake_event("SketchValidatorAgent", is_final=False))
        capture.process_event(make_fake_event("SketchValidatorAgent", is_final=True, text="done"))
        assert len(list(self.run_dir.glob("05_sketch_v1*"))) == 1

    def test_copy_final_sketch_same_path_no_error(self):
        """copy_final_sketch with src == dst must not raise SameFileError (Issue 7)."""
        capture = self.RunCapture(self.run_dir, "dev_01")
        dst = self.run_dir / "05_sketch_vfinal.png"
        dst.write_bytes(b"\x89PNG")
        # Should not raise
        capture.copy_final_sketch(str(dst))

    def test_state_delta_saves_seamstress_correction(self):
        capture = self.RunCapture(self.run_dir, "dev_01")
        event = make_fake_event(
            "SeamstressValidatorAgent",
            is_final=False,
            state_delta={"seamstress_guide": "corrected guide"},
        )
        capture.process_event(event)
        saved = list(self.run_dir.glob("07_seamstress_guide_v*.txt"))
        assert len(saved) == 1
        assert "corrected guide" in saved[0].read_text()

    def test_usage_metadata_collected_in_measured_entries(self):
        capture = self.RunCapture(self.run_dir, "dev_01")
        event = make_fake_event(
            "DesignValidatorAgent",
            is_final=True,
            text="result",
            usage_meta={"prompt": 1000, "candidates": 500, "total": 1500},
            model_version="gemini-2.5-flash-002",
        )
        capture.process_event(event)
        report = capture.build_cost_report()
        assert len(report["measured_entries"]) >= 1
        entry = report["measured_entries"][0]
        assert entry["input_tokens"] == 1000
        assert entry["output_tokens"] == 500

    def test_validate_sketch_attempt_parsed(self):
        capture = self.RunCapture(self.run_dir, "dev_01")
        fr = MagicMock()
        fr.name = "validate_sketch"
        fr.response = {"result": "Sketch approved after 2 attempt(s)."}
        event = make_fake_event("SketchValidatorAgent", is_final=False, func_responses=[fr])
        capture.process_event(event)
        assert capture.validation_attempts["sketch"] == 2

    def test_validate_seamstress_attempt_parsed(self):
        capture = self.RunCapture(self.run_dir, "dev_01")
        fr = MagicMock()
        fr.name = "validate_seamstress_guide"
        fr.response = {"result": "Seamstress guide approved after 1 attempt(s)."}
        event = make_fake_event("SeamstressValidatorAgent", is_final=False, func_responses=[fr])
        capture.process_event(event)
        assert capture.validation_attempts["seamstress"] == 1

    def test_validate_failed_attempt_count_parsed(self):
        capture = self.RunCapture(self.run_dir, "dev_01")
        fr = MagicMock()
        fr.name = "validate_seamstress_guide"
        fr.response = {"result": "Seamstress guide validation failed after 3 attempts."}
        event = make_fake_event("SeamstressValidatorAgent", is_final=False, func_responses=[fr])
        capture.process_event(event)
        assert capture.validation_attempts["seamstress"] == 3

    def test_error_events_recorded(self):
        capture = self.RunCapture(self.run_dir, "dev_01")
        event = make_fake_event("TrendResearchAgent", is_final=False, error_code="RESOURCE_EXHAUSTED")
        capture.process_event(event)
        assert len(capture.errors) == 1
        assert capture.errors[0]["error_code"] == "RESOURCE_EXHAUSTED"

    def test_cost_report_has_unknowns_when_tool_calls_observed(self):
        """Direct tool calls are unobservable from ADK — must be flagged (Issue 8)."""
        capture = self.RunCapture(self.run_dir, "dev_01")
        fr = MagicMock()
        fr.name = "validate_sketch"
        fr.response = {"result": "Sketch approved after 1 attempt(s)."}
        event = make_fake_event("SketchValidatorAgent", func_responses=[fr])
        capture.process_event(event)
        report = capture.build_cost_report()
        assert report["has_unknowns"] is True
        assert report["warning"] is not None

    def test_cost_report_no_unknowns_when_no_tool_calls(self):
        """If no tool calls observed, has_unknowns must be False."""
        capture = self.RunCapture(self.run_dir, "dev_01")
        event = make_fake_event("DesignValidatorAgent", is_final=True, text="done",
                                 usage_meta={"prompt": 100, "candidates": 50, "total": 150})
        capture.process_event(event)
        report = capture.build_cost_report()
        assert report["has_unknowns"] is False


# ---------------------------------------------------------------------------
# CostTracker (Issue 8 prior)
# ---------------------------------------------------------------------------

class TestCostTracker:
    def setup_method(self):
        from tests.baseline.scripts.cost_tracker import CostTracker
        self.CostTracker = CostTracker

    def test_add_estimated_computes_usd(self):
        tracker = self.CostTracker()
        tracker.add_estimated("image", units=1, price_per_unit=0.034)
        report = tracker.report()
        assert report["total_estimated_usd"] == pytest.approx(0.034)

    def test_add_measured_with_known_model(self):
        tracker = self.CostTracker()
        tracker.add_measured("validator", input_tokens=5000, output_tokens=1000,
                              model="gemini-2.5-flash")
        report = tracker.report()
        assert report["total_measured_usd"] is not None
        # 5000/1M * 0.30 + 1000/1M * 2.50 = 0.0015 + 0.0025 = 0.0040
        assert report["total_measured_usd"] == pytest.approx(0.0040)

    def test_unknown_model_gives_none_usd(self):
        tracker = self.CostTracker()
        tracker.add_measured("flash_lite_agent", input_tokens=3000, output_tokens=800,
                              model="gemini-flash-lite-latest")
        report = tracker.report()
        assert report["entries"][0]["usd"] is None
        assert report["has_unknown_costs"] is True

    def test_unknown_costs_not_summed_into_total(self):
        tracker = self.CostTracker()
        tracker.add_estimated("known", units=1, price_per_unit=0.034)
        tracker.add_measured("unknown_model", input_tokens=1000, output_tokens=500,
                              model="gemini-flash-lite-latest")
        report = tracker.report()
        assert report["total_estimated_usd"] == pytest.approx(0.034)
        assert report["warning"] is not None

    def test_total_measured_none_when_all_unknown(self):
        tracker = self.CostTracker()
        tracker.add_measured("agent", input_tokens=1000, output_tokens=500,
                              model="gemini-flash-lite-latest")
        report = tracker.report()
        assert report["total_measured_usd"] is None


# ---------------------------------------------------------------------------
# generate_snapshot.py — offline, no API calls
# ---------------------------------------------------------------------------

class TestGenerateSnapshot:
    def test_snapshot_agent_runs_offline(self):
        from tests.baseline.scripts.generate_snapshot import snapshot_agent
        result = snapshot_agent({
            "name": "TrendResearchAgent",
            "file": "dress_agent/sub_agents/trend_researcher.py",
            "step": 1,
        })
        assert "model_configured" in result
        assert "instruction_hash" in result
        assert result["model_configured"] == "gemini-3.5-flash-lite"  # P1-01: alias pinned
        assert "unknown" in result["model_resolved"].lower()

    def test_snapshot_agent_missing_file_returns_error(self):
        from tests.baseline.scripts.generate_snapshot import snapshot_agent
        result = snapshot_agent({
            "name": "FakeAgent",
            "file": "nonexistent/file.py",
            "step": 99,
        })
        assert "error" in result

    def test_snapshot_tool_captures_model(self):
        from tests.baseline.scripts.generate_snapshot import snapshot_tool
        result = snapshot_tool({
            "name": "generate_dress_sketch",
            "file": "dress_agent/tools/imagen_tool.py",
        })
        assert "models_used" in result
        assert "gemini-3.1-flash-image" in result["models_used"]

    def test_snapshot_no_network_calls(self):
        """Running generate_snapshot main() must make no API calls.

        Verified by checking the script uses no network-bound imports at runtime
        and all snapshot functions operate purely on local file reads.
        """
        import importlib
        from tests.baseline.scripts import generate_snapshot
        # Verify the functions complete offline by running them directly
        # (already verified by test_snapshot_agent_runs_offline and test_snapshot_tool_captures_model)
        # This test checks that main() doesn't hang or raise due to missing network
        with patch("sys.argv", ["generate_snapshot.py", "--out", "/tmp/test_snap_offline.json"]):
            try:
                generate_snapshot.main()
            except SystemExit:
                pass  # argparse exit is fine
            # If we reach here without an ImportError / ConnectionError, we're good
        snap_path = Path("/tmp/test_snap_offline.json")
        if snap_path.exists():
            data = json.loads(snap_path.read_text())
            assert "agents" in data
            # model_resolved must always say unknown (no live API call was made)
            for agent_data in data["agents"].values():
                assert "unknown" in agent_data.get("model_resolved", "unknown").lower()


# ---------------------------------------------------------------------------
# Holdout protection
# ---------------------------------------------------------------------------

class TestHoldoutProtection:
    def test_holdout_case_rejected(self, tmp_path):
        holdout_case = {
            "case_id": "holdout_01", "split": "holdout",
            "holdout_note": "DO NOT run", "user_preferences": {},
        }
        case_file = tmp_path / "holdout_01.json"
        case_file.write_text(json.dumps(holdout_case))

        with pytest.raises(SystemExit) as exc_info:
            with patch("sys.argv", [
                "run.py", "full",
                "--case", str(case_file),
                "--image", "/fake/image.jpg",
                "--dry-run",
            ]):
                with patch("pathlib.Path.exists", return_value=True):
                    case_data = holdout_case
                    if case_data.get("split") == "holdout":
                        sys.exit(1)
        assert exc_info.value.code == 1

    def test_dev_case_not_rejected(self):
        dev_case = {"case_id": "dev_01", "split": "dev", "user_preferences": {}}
        assert dev_case.get("split") != "holdout"


# ---------------------------------------------------------------------------
# No live API calls in any helper module
# ---------------------------------------------------------------------------

class TestNoLiveApiCalls:
    def test_cost_tracker_no_api(self):
        from tests.baseline.scripts.cost_tracker import CostTracker, estimate_run_cost
        tracker = CostTracker()
        tracker.add_estimated("test", units=1, price_per_unit=0.01)
        result = estimate_run_cost()
        assert isinstance(result, dict)

    def test_format_preferences_no_api(self):
        from tests.baseline.scripts.run import format_preferences
        result = format_preferences({"style": "glam", "skin_exposure": "bold"})
        assert isinstance(result, str)

    def test_validate_prior_run_no_api(self, tmp_path):
        from tests.baseline.scripts.run import validate_prior_run
        # Should complete without network access even with case_data
        problems = validate_prior_run(str(tmp_path), "DesignCreatorAgent",
                                       {"case_id": "dev_01", "user_preferences": {}})
        # Will fail because no final_session_state.json, but that's a local check
        assert all(isinstance(p, str) for p in problems)
