"""
Baseline pipeline runner — Phase 0 evaluation only.
Runs the dress redesign pipeline and saves outputs for human evaluation.
Never modifies agent code, prompts, models, tools, or pipeline configuration.

Modes:
  full    — run all 8 agents from scratch
  replay  — replay from a specific agent using state from a prior run
  single  — run exactly one agent in isolation using state from a prior run

Usage:
    python tests/baseline/scripts/run.py full \
        --case tests/baseline/test_cases/dev_01.json \
        --image tests/baseline/images/dev_01.jpg [--dry-run]

    python tests/baseline/scripts/run.py replay \
        --case tests/baseline/test_cases/dev_01.json \
        --image tests/baseline/images/dev_01.jpg \
        --from DesignCreatorAgent \
        --prior-run tests/baseline/results/dev_01/run_01

    python tests/baseline/scripts/run.py single \
        --case tests/baseline/test_cases/dev_01.json \
        --image tests/baseline/images/dev_01.jpg \
        --agent SeamstressGuideAgent \
        --prior-run tests/baseline/results/dev_01/run_01

OBSERVABILITY LIMITATIONS (not fixable in Phase 0 without modifying production):
  - validate_sketch, validate_seamstress_guide, and generate_dress_sketch make
    direct genai API calls outside ADK. Their token counts are unobservable.
  - SketchValidator overwrites the same sketch path on regeneration. Only v1
    (pre-validation) and vfinal (post-validation) are preserved. See BUG-004.
  - Calculated costs ≠ actual billed amounts (caching, grounding billing via
    Google Cloud console, pricing tier adjustments).
  - SequentialAgent is deprecated in ADK 2.3.0. It is used by the production
    pipeline and cannot be changed in Phase 0.
"""
import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

from dress_agent.tools.imagen_tool import GENERATION_APPROACH_KEY, DEFAULT_GENERATION_APPROACH

# ---------------------------------------------------------------------------
# Pipeline constants
# ---------------------------------------------------------------------------

AGENT_ORDER = [
    "DressAnalyzerAgent", "TrendResearchAgent", "DesignCreatorAgent",
    "DesignValidatorAgent", "ImageGeneratorAgent", "SketchValidatorAgent",
    "SeamstressGuideAgent", "SeamstressValidatorAgent",
]

# State keys each agent sets (used to determine boundary state for replay/single)
AGENT_STATE_WRITES = {
    "TrendResearchAgent":      ["trend_insights"],
    "DressAnalyzerAgent":      ["dress_analysis"],
    "DesignCreatorAgent":      ["design_concept"],
    "DesignValidatorAgent":    ["final_design_concept"],
    "ImageGeneratorAgent":     ["sketch_path", "image_generation_status",
                                "generation_approach_used", "back_view_status"],
    "SketchValidatorAgent":    ["sketch_validation", "sketch_validation_status",
                                "sketch_validation_mode"],
    "SeamstressGuideAgent":    ["seamstress_guide"],
    "SeamstressValidatorAgent": ["seamstress_validation", "seamstress_validation_status"],
}

AGENT_FILE_PREFIXES = {
    "TrendResearchAgent":      "01_trend_insights",
    "DressAnalyzerAgent":      "02_dress_analysis",
    "DesignCreatorAgent":      "03_design_concept",
    "DesignValidatorAgent":    "04_final_design_concept",
    "ImageGeneratorAgent":     "05_sketch",
    "SketchValidatorAgent":    "06_sketch_validation",
    "SeamstressGuideAgent":    "07_seamstress_guide",
    "SeamstressValidatorAgent": "08_seamstress_validation",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_env():
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip())


def _hash_file(path: str) -> str:
    return "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


EXPOSURE_FULL = {
    "minimal":  "minimal — covered and elegant",
    "moderate": "moderate — some skin",
    "bold":     "bold — I love skin exposure",
}

def format_preferences(prefs: dict) -> str:
    """Format user preferences exactly as production app.py does (Issue 9 prior)."""
    skin = prefs.get("skin_exposure", "")
    color = prefs.get("color", "keep original")
    return (
        f"Style: {prefs.get('style', '')}\n"
        f"Change level: {prefs.get('change_level', '')}\n"
        f"Age: {prefs.get('age', '')}\n"
        f"Length: {prefs.get('length', '')}\n"
        f"Occasion: {prefs.get('occasion', '')}\n"
        f"Skin exposure preference: {EXPOSURE_FULL.get(skin, skin)}\n"
        f"Zipper location: {prefs.get('zipper_location', 'unknown')}\n"
        f"Color: {'keep original color' if color == 'keep original' else f'change color to: {color}'}"
    )


def build_full_initial_state(case_data: dict, now=None) -> dict:
    """Build the initial ADK session state for a full pipeline run.

    Extracted for testability — tests can call this directly to verify that
    generation_approach and other keys are set correctly before the pipeline starts.
    """
    if now is None:
        now = datetime.now()
    return {
        "user_preferences": format_preferences(case_data.get("user_preferences", {})),
        "current_date": now.strftime("%B %Y"),
        "current_year": str(now.year),
        GENERATION_APPROACH_KEY: case_data.get(GENERATION_APPROACH_KEY, DEFAULT_GENERATION_APPROACH),
    }


# ---------------------------------------------------------------------------
# Environment check and prior-run compatibility (Issues 6, 14 prior)
# ---------------------------------------------------------------------------

def check_environment() -> list[str]:
    problems = []
    expected_venv = (PROJECT_ROOT / ".venv").resolve()
    if Path(sys.executable).parents[1].resolve() != expected_venv:
        problems.append(
            f"Not running in project venv. Run: source .venv/bin/activate"
        )
    try:
        import importlib.metadata
        v = importlib.metadata.version("google-adk")
        if v != "2.3.0":
            problems.append(f"ADK version: expected 2.3.0, found {v}")
    except Exception:
        problems.append("google-adk not installed in current environment")
    _load_env()
    if not (os.environ.get("GOOGLE_API_KEY") or os.environ.get("GOOGLE_GENAI_API_KEY")):
        problems.append("GOOGLE_API_KEY or GOOGLE_GENAI_API_KEY not set")
    return problems


def validate_prior_run(prior_run_dir: str, start_agent: str,
                       case_data: Optional[dict] = None,
                       image_path: Optional[str] = None) -> list[str]:
    """Check prior-run directory is complete and optionally compatible with this case/image.

    case_data is optional. When provided and pipeline_log.json exists, also checks
    case_id, image_hash, and preferences for compatibility (Issue 6).
    """
    prior = Path(prior_run_dir)
    if not prior.exists():
        return [f"Prior run directory not found: {prior_run_dir}"]

    problems = []

    state_file = prior / "final_session_state.json"
    if not state_file.exists():
        problems.append(
            f"final_session_state.json missing in {prior_run_dir}. "
            "Run the full pipeline first to generate this file."
        )
        return problems  # Can't validate further

    prior_state = json.loads(state_file.read_text())

    # Compatibility checks — only when case_data provided and pipeline_log.json exists
    if case_data is not None:
        log_file = prior / "pipeline_log.json"
        if log_file.exists():
            prior_log = json.loads(log_file.read_text())

            if prior_log.get("case_id") != case_data.get("case_id"):
                problems.append(
                    f"Case ID mismatch: prior run was for '{prior_log.get('case_id')}', "
                    f"current case is '{case_data.get('case_id')}'"
                )

            if image_path and prior_log.get("image_hash") and Path(image_path).exists():
                current_hash = _hash_file(image_path)
                if current_hash != prior_log["image_hash"]:
                    problems.append(
                        f"Image file has changed since prior run. "
                        f"Prior hash: {prior_log['image_hash']}, current: {current_hash}. "
                        f"Replay on a different image invalidates upstream analysis."
                    )

            current_prefs = format_preferences(case_data.get("user_preferences", {}))
            if prior_log.get("user_preferences") and prior_log["user_preferences"] != current_prefs:
                problems.append(
                    "User preferences changed since prior run. "
                    "Replaying with different preferences may produce inconsistent results."
                )

    # Required upstream state keys (always check)
    start_idx = AGENT_ORDER.index(start_agent)
    for agent_name in AGENT_ORDER[:start_idx]:
        for key in AGENT_STATE_WRITES.get(agent_name, []):
            if key not in prior_state or not prior_state[key]:
                if key not in ("sketch_path", "image_generation_status",
                               "sketch_validation", "sketch_validation_status",
                               "generation_approach_used", "back_view_status",
                               "sketch_validation_mode"):
                    problems.append(
                        f"State key '{key}' (from {agent_name}) missing in prior run. "
                        "Prior run may have been incomplete."
                    )

    # Require prior sketch file for replays starting at or after SketchValidatorAgent
    sketch_start_idx = AGENT_ORDER.index("SketchValidatorAgent")
    if start_idx >= sketch_start_idx:
        prior_sketch = prior_state.get("sketch_path")
        if not prior_sketch or not Path(prior_sketch).exists():
            problems.append(
                f"No sketch found in prior run (sketch_path='{prior_sketch}'). "
                f"Required for replay from {start_agent}."
            )

    return problems


# ---------------------------------------------------------------------------
# State loading — load-all, remove downstream keys (Issue 5)
# ---------------------------------------------------------------------------

def load_prior_state(prior_run_dir: str, start_agent: str, case_data: dict) -> dict:
    """Load all state from prior run, then remove keys that will be regenerated.

    This preserves upstream validation flags and corrected outputs while
    ensuring the selected agent and all downstream agents start fresh.
    """
    state_file = Path(prior_run_dir) / "final_session_state.json"
    full_state = json.loads(state_file.read_text())

    # Remove all keys set by start_agent and every agent after it
    start_idx = AGENT_ORDER.index(start_agent)
    keys_to_remove: set = set()
    for agent in AGENT_ORDER[start_idx:]:
        keys_to_remove.update(AGENT_STATE_WRITES.get(agent, []))

    state = {k: v for k, v in full_state.items() if k not in keys_to_remove}

    # Gate state from prior runs must not carry over — gates recompute fresh each run
    from dress_agent.validation.callbacks import GATE_STATE_KEYS
    state = {k: v for k, v in state.items() if k not in GATE_STATE_KEYS}

    # Runtime state (always dynamic)
    now = datetime.now()
    state["current_date"] = now.strftime("%Y-%m-%d")
    state["current_year"] = str(now.year)
    state["user_preferences"] = format_preferences(case_data.get("user_preferences", {}))

    removed = [k for k in keys_to_remove if k in full_state]
    kept = [k for k in state if k not in ("current_date", "current_year", "user_preferences")]
    print(f"  State loaded: kept {kept}, cleared {removed}")
    return state


# ---------------------------------------------------------------------------
# Sketch protection — copy prior sketch into new run dir (Issues 2, 7)
# ---------------------------------------------------------------------------

def protect_upstream_sketch(initial_state: dict, run_dir: Path, start_agent: str) -> None:
    """Copy the prior sketch into the new run dir to prevent overwriting prior artifacts.

    If start_agent is at or after SketchValidatorAgent, the sketch must be copied
    so that regeneration writes to the new run dir instead of the prior run dir.
    If source == destination (same file), skip the copy to avoid SameFileError (Issue 7).
    """
    sketch_start_idx = AGENT_ORDER.index("ImageGeneratorAgent")
    start_idx = AGENT_ORDER.index(start_agent)
    if start_idx <= sketch_start_idx:
        return  # Will generate a new sketch; no copy needed

    prior_sketch = initial_state.get("sketch_path")
    if not prior_sketch:
        return

    prior_path = Path(prior_sketch)
    if not prior_path.exists():
        print(f"  WARNING: Prior sketch not found at {prior_sketch}")
        return

    new_path = run_dir / "05_sketch_v1.png"

    # Avoid SameFileError when paths resolve to the same file (Issue 7)
    if prior_path.resolve() == new_path.resolve():
        return

    shutil.copy2(prior_path, new_path)
    initial_state["sketch_path"] = str(new_path)
    print(f"  Copied upstream sketch: {prior_path.name} → {new_path.name}")


# ---------------------------------------------------------------------------
# Cost estimation — mode-specific with retry ranges (Issues 8, 9)
# ---------------------------------------------------------------------------

def estimate_mode_cost(mode: str, start_agent: Optional[str] = None,
                       only_agent: Optional[str] = None) -> dict:
    """Return mode-specific cost estimate with min/max retry ranges and explicit unknowns."""
    from tests.baseline.scripts.cost_tracker import PRICE_TABLE, GOOGLE_SEARCH_GROUNDING

    flash_pricing = PRICE_TABLE["gemini-2.5-flash"]

    def flash_cost(input_k: float, output_k: float) -> float:
        return (input_k / 1000) * flash_pricing["input_per_1m"] + \
               (output_k / 1000) * flash_pricing["output_per_1m"]

    # Which agents run in this mode
    if mode == "full":
        agents = AGENT_ORDER[:]
    elif mode == "replay" and start_agent:
        agents = AGENT_ORDER[AGENT_ORDER.index(start_agent):]
    elif mode == "single" and only_agent:
        agents = [only_agent]
    else:
        agents = AGENT_ORDER[:]

    known_min = 0.0
    known_max = 0.0
    entries: list[dict] = []
    unknown_items: list[dict] = []

    def add_known(label, min_usd, max_usd, note=""):
        nonlocal known_min, known_max
        known_min += min_usd
        known_max += max_usd
        entries.append({"label": label, "min_usd": round(min_usd, 6),
                        "max_usd": round(max_usd, 6), "note": note})

    # Google Search grounding (TrendResearchAgent, 4 searches)
    if "TrendResearchAgent" in agents:
        cost = 4 * GOOGLE_SEARCH_GROUNDING["cost_per_request"]
        add_known("grounding_4x_searches", cost, cost,
                  "estimated $0.035/request — verify against billing")

    # Image generation (ImageGeneratorAgent, 1 call)
    if "ImageGeneratorAgent" in agents:
        img_cost = PRICE_TABLE["gemini-3.1-flash-image"]["cost_per_image"]
        add_known("image_generation", img_cost, img_cost, "confirmed gemini-3.1-flash-image pricing")

    # DesignValidatorAgent — single LLM call, gemini-2.5-flash
    if "DesignValidatorAgent" in agents:
        cost = flash_cost(5, 1)
        add_known("design_validator", cost, cost, "estimated ~5K in + 1K out, gemini-2.5-flash")

    # SketchValidatorAgent tool: 1–3 vision checks + 0–2 image regenerations
    # Min: 1 check approved immediately. Max: 3 checks + 2 regenerations.
    if "SketchValidatorAgent" in agents:
        min_cost = flash_cost(3, 0.5)  # 1 vision check
        img_cost = PRICE_TABLE["gemini-3.1-flash-image"]["cost_per_image"]
        max_cost = flash_cost(3, 0.5) * 3 + img_cost * 2  # 3 checks + 2 regenerations
        add_known("sketch_validation_1_to_3_attempts", min_cost, max_cost,
                  "direct genai calls — cost unobservable from ADK events; range shown")

    # SeamstressValidatorAgent tool: 1–3 check+fix pairs (up to 5 gemini-2.5-flash calls)
    # Min: 1 check, approved. Max: 3 checks + 2 fixes.
    if "SeamstressValidatorAgent" in agents:
        min_cost = flash_cost(10, 1)  # 1 check
        max_cost = flash_cost(10, 1) * 3 + flash_cost(10, 10) * 2  # 3 checks + 2 fixes
        add_known("seamstress_validation_1_to_3_attempts", min_cost, max_cost,
                  "direct genai calls — cost unobservable from ADK events; range shown")

    # Flash-lite agents: alias routing unknown — cannot compute cost
    flash_lite_agents = [
        a for a in agents
        if a not in ("DesignValidatorAgent", "SketchValidatorAgent", "SeamstressValidatorAgent")
    ]
    if flash_lite_agents:
        unknown_items.append({
            "label": "gemini_flash_lite_latest_agents",
            "agents": flash_lite_agents,
            "reason": (
                "Moving alias. At snapshot time, routes to 2.5-flash-lite "
                "($0.10/$0.40 per 1M) OR 3.5-flash-lite ($0.30/$2.50 per 1M). "
                "Actual cost is 1×–3× of a ~$0.004 estimate. See BUG-001."
            ),
        })

    has_unknowns = len(unknown_items) > 0
    return {
        "mode": mode,
        "agents": agents,
        "entries": entries,
        "known_min_usd": round(known_min, 6),
        "known_max_usd": round(known_max, 6),
        "unknown_items": unknown_items,
        "warning": (
            f"Estimate is INCOMPLETE — {len(unknown_items)} unknown cost(s). "
            "Treat known_min/max as a partial lower/upper bound only."
        ) if has_unknowns else None,
        "disclaimer": (
            "Calculated costs ≠ actual billed amounts. "
            "Grounding is billed via Google Cloud console, not token metadata. "
            "Context caching and pricing tier adjustments are not reflected here."
        ),
    }


def print_cost_estimate(estimate: dict) -> None:
    print(f"\n=== COST ESTIMATE ({estimate['mode'].upper()}) ===")
    print(f"Agents: {estimate['agents']}")
    for e in estimate["entries"]:
        rng = f"${e['min_usd']:.4f}" if e["min_usd"] == e["max_usd"] \
              else f"${e['min_usd']:.4f}–${e['max_usd']:.4f}"
        print(f"  [known] {e['label']:45s} {rng}  {e.get('note', '')}")
    for u in estimate["unknown_items"]:
        print(f"  [UNKNOWN] {u['label']}: {u['reason'][:80]}")
    print(f"  Known subtotal: ${estimate['known_min_usd']:.4f}–${estimate['known_max_usd']:.4f}")
    print(f"  Unknown items: {len(estimate['unknown_items'])}")
    if estimate.get("warning"):
        print(f"  ⚠️  {estimate['warning']}")
    print(f"  Note: {estimate['disclaimer']}")
    print("=" * 55 + "\n")


# ---------------------------------------------------------------------------
# Pipeline building — using clone() to avoid parent_agent conflicts (Issues 1, 8 prior)
# ---------------------------------------------------------------------------

def build_replay_pipeline(root_agent, start_agent: str):
    """Create a replay pipeline starting from start_agent.
    Uses root_agent.clone() so original sub_agents are not modified."""
    from google.adk.agents import SequentialAgent
    clone = root_agent.clone()
    names = [a.name for a in clone.sub_agents]
    if start_agent not in names:
        raise ValueError(f"Agent '{start_agent}' not in pipeline. Available: {names}")
    idx = names.index(start_agent)
    sub = clone.sub_agents[idx:]
    for a in sub:
        a.parent_agent = None  # Allow new SequentialAgent to claim them
    return SequentialAgent(
        name="DressRedesignPipeline_Replay",
        description=f"Replay from {start_agent}",
        sub_agents=sub,
    )


def build_single_pipeline(root_agent, agent_name: str):
    """Create a pipeline with exactly one agent in isolation (Issue 1).
    Uses root_agent.clone() to get an independent copy of the agent."""
    from google.adk.agents import SequentialAgent
    clone = root_agent.clone()
    names = [a.name for a in clone.sub_agents]
    if agent_name not in names:
        raise ValueError(f"Agent '{agent_name}' not in pipeline. Available: {names}")
    agent = clone.sub_agents[names.index(agent_name)]
    agent.parent_agent = None
    return SequentialAgent(
        name="DressRedesignPipeline_Single",
        description=f"Single agent: {agent_name}",
        sub_agents=[agent],
    )


def _build_model_map(agent) -> dict:
    """Recursively extract {agent_name: configured_model_string} from an agent hierarchy."""
    result = {}
    if hasattr(agent, 'name') and hasattr(agent, 'model') and agent.model:
        m = agent.model
        result[agent.name] = m if isinstance(m, str) else str(m)
    if hasattr(agent, 'sub_agents'):
        for sub in agent.sub_agents:
            result.update(_build_model_map(sub))
    return result


# ---------------------------------------------------------------------------
# Event capture during run
# ---------------------------------------------------------------------------

class RunCapture:
    """
    Processes ADK event stream: saves outputs, tracks versions, collects costs.

    LIMITATIONS (documented, not fixable without production changes):
    - Tool direct API call costs are unobservable from ADK events.
    - SketchValidator overwrites the same sketch path; only v1 and vfinal preserved.
    - usage_metadata is absent on partial/function_call events.
    """

    def __init__(self, run_dir: Path, case_id: str, model_map: Optional[dict] = None):
        self.run_dir = run_dir
        self.case_id = case_id
        self._model_map: dict = model_map or {}
        self._text_versions: dict[str, int] = {}
        self._sketch_v1_saved = False
        self._sketch_initial_path: Optional[str] = None
        self._seamstress_correction_count = 0
        self.validation_attempts = {"sketch": None, "seamstress": None}
        self.agents_completed: list[str] = []
        self.errors: list[dict] = []
        # Cost: usage_metadata events only (not tool direct calls)
        self._measured: list[dict] = []
        self._events_without_usage = 0
        self._events_with_grounding = 0
        self._tool_costs_unobservable: list[str] = []

    def _copy_sketch_v1(self) -> None:
        """Copy pre-validation sketch to run_dir/05_sketch_v1.png (Issue 2, 7)."""
        if not self._sketch_initial_path:
            return
        src = Path(self._sketch_initial_path)
        dst = self.run_dir / "05_sketch_v1.png"
        if not src.exists():
            print(f"  WARNING: Sketch not found at {self._sketch_initial_path}")
            return
        if src.resolve() == dst.resolve():
            return  # already in place, no SameFileError (Issue 7)
        shutil.copy2(src, dst)

    def process_event(self, event) -> None:
        author = event.author or ""

        # State delta — sketch_path tracking + seamstress corrections
        delta = event.actions.state_delta or {}

        # Track sketch_path from state_delta (set by ImageGeneratorAgent or tools)
        if "sketch_path" in delta:
            self._sketch_initial_path = delta["sketch_path"]

        # Copy sketch v1 before SketchValidatorAgent can overwrite it (Issue 2)
        if author == "SketchValidatorAgent" and not self._sketch_v1_saved:
            self._copy_sketch_v1()
            self._sketch_v1_saved = True

        if "seamstress_guide" in delta and author == "SeamstressValidatorAgent":
            self._seamstress_correction_count += 1
            prefix = AGENT_FILE_PREFIXES["SeamstressGuideAgent"]
            v = self._seamstress_correction_count + 1
            path = self.run_dir / f"{prefix}_v{v}.txt"
            path.write_text(delta["seamstress_guide"], encoding="utf-8")
            print(f"    Saved seamstress correction v{v}: {path.name}")

        # Usage metadata (ADK LLM events only — tool direct calls not captured here)
        if event.usage_metadata is not None:
            um = event.usage_metadata
            entry = {
                "author": author,
                "configured_model": self._model_map.get(author, "unknown"),
                "model_version": getattr(event, "model_version", None) or "unknown",
                "input_tokens": um.prompt_token_count,
                "output_tokens": um.candidates_token_count,
                "total_tokens": um.total_token_count,
            }
            thoughts = getattr(um, "thoughts_token_count", None)
            if thoughts is not None:
                entry["thoughts_token_count"] = thoughts
            self._measured.append(entry)
        else:
            self._events_without_usage += 1

        # Grounding metadata count (indicates grounding was used)
        if getattr(event, "grounding_metadata", None) is not None:
            self._events_with_grounding += 1

        # Errors
        if getattr(event, "error_code", None) or getattr(event, "error_message", None):
            self.errors.append({
                "author": author,
                "error_code": getattr(event, "error_code", None),
                "error_message": getattr(event, "error_message", None),
            })

        # Function responses — parse validation attempt counts
        for fr in (event.get_function_responses() if hasattr(event, "get_function_responses") else []):
            fn_name = getattr(fr, "name", "") or ""
            resp = getattr(fr, "response", {}) or {}
            text = str(resp.get("result", "")) if isinstance(resp, dict) else str(resp)
            m = re.search(r"(?:approved|failed)[^0-9]*(\d+)\s*attempt", text, re.I)
            if "validate_sketch" in fn_name:
                if m:
                    self.validation_attempts["sketch"] = int(m.group(1))
                self._tool_costs_unobservable.append(
                    f"validate_sketch ({m.group(1) if m else '?'} attempts × "
                    f"gemini-2.5-flash vision + 0–{(int(m.group(1))-1) if m else '?'} "
                    f"gemini-3.1-flash-image regenerations)"
                )
            elif "validate_seamstress_guide" in fn_name:
                if m:
                    self.validation_attempts["seamstress"] = int(m.group(1))
                self._tool_costs_unobservable.append(
                    f"validate_seamstress_guide ({m.group(1) if m else '?'} attempts × "
                    f"up to 2 gemini-2.5-flash calls each)"
                )

        # Save final response text (is_final_response() is a METHOD — not a property)
        if not author or not event.is_final_response():
            return

        text = ""
        if event.content and event.content.parts:
            for part in event.content.parts:
                if hasattr(part, "text") and part.text:
                    text += part.text
        if not text:
            return

        prefix = AGENT_FILE_PREFIXES.get(author)
        if not prefix:
            return

        v = self._text_versions.get(prefix, 0) + 1
        self._text_versions[prefix] = v
        saved = self.run_dir / f"{prefix}_v{v}.txt"
        saved.write_text(text, encoding="utf-8")
        print(f"    Saved {author}: {saved.name}")
        self.agents_completed.append(author)

    def copy_final_sketch(self, sketch_path: str) -> None:
        """Copy post-validation sketch. Skips if source == destination (Issue 7)."""
        src = Path(sketch_path)
        dst = self.run_dir / "05_sketch_vfinal.png"
        if not src.exists():
            return
        if src.resolve() == dst.resolve():
            return
        shutil.copy2(src, dst)
        print(f"    Saved post-validation sketch: {dst.name}")

    def build_cost_report(self) -> dict:
        """Structured cost report with clear known/unknown distinction (Issue 8)."""
        has_unknowns = len(self._tool_costs_unobservable) > 0
        return {
            "measured_entries": self._measured,
            "events_without_usage_metadata": self._events_without_usage,
            "events_with_grounding": self._events_with_grounding,
            "tool_costs_unobservable": self._tool_costs_unobservable,
            "has_unknowns": has_unknowns,
            "warning": (
                "Direct API calls from tools (validate_sketch, validate_seamstress_guide, "
                "generate_dress_sketch) are unobservable from ADK events. "
                "Calculated cost is a lower bound."
            ) if has_unknowns else None,
            "disclaimer": (
                "Only LLM calls routed through ADK's model layer appear here. "
                "Grounding is billed separately via Google Cloud console."
            ),
        }


# ---------------------------------------------------------------------------
# Success determination — per-mode, exception-aware (Issue 4)
# ---------------------------------------------------------------------------

def determine_success(mode: str, start_agent: Optional[str], only_agent: Optional[str],
                      run_dir: Path, final_state: dict,
                      run_exception: Optional[str]) -> tuple[bool, list[str]]:
    """Determine success from expected outputs for this mode only.
    An execution exception always means failure, regardless of residual state."""
    if run_exception:
        return False, [f"Run terminated with exception: {run_exception}"]

    if mode == "full":
        agents = AGENT_ORDER[:]
    elif mode == "replay" and start_agent:
        agents = AGENT_ORDER[AGENT_ORDER.index(start_agent):]
    elif mode == "single" and only_agent:
        agents = [only_agent]
    else:
        return False, ["Unknown mode or missing agent name"]

    missing = []
    for agent in agents:
        for key in AGENT_STATE_WRITES.get(agent, []):
            # Only check the primary output key (first one is the main output)
            if key in ("sketch_path", "image_generation_status",
                       "sketch_validation", "seamstress_validation",
                       "generation_approach_used", "back_view_status",
                       "sketch_validation_mode"):
                continue  # these are auxiliary/observability — check the status key instead
            if not final_state.get(key):
                missing.append(f"'{key}' missing in final state (expected from {agent})")
        if agent == "ImageGeneratorAgent":
            if not list(run_dir.glob("05_sketch_v*.png")):
                missing.append(f"No sketch file in run dir (expected from ImageGeneratorAgent)")

    return len(missing) == 0, missing


# ---------------------------------------------------------------------------
# Pipeline runner (Issues 3, 4, 7)
# ---------------------------------------------------------------------------

def run_pipeline(agent_or_pipeline, initial_state: dict, image_path: str,
                 run_dir: Path, case_id: str, mode: str,
                 start_agent: str, model_map: Optional[dict] = None,
                 model_override: Optional[str] = None) -> dict:
    """Run pipeline and save all outputs. Mode is passed in and used for success check."""
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    session_service = InMemorySessionService()
    run_id = f"{case_id}_{run_dir.name}"
    capture = RunCapture(run_dir, case_id, model_map=model_map)

    # Set sketch output path only if not already protected from prior run (Issues 2, 7)
    if "sketch_path" not in initial_state:
        initial_state["sketch_path"] = str(run_dir / "05_sketch_v1.png")

    # Store original image path in state so validate_sketch_tool can reference it
    # for garment fidelity checks (image bytes are in the user message, not state,
    # but the path is available for downstream logging and future use)
    initial_state["original_image_path"] = image_path

    mime = "image/jpeg"
    if image_path.endswith(".png"): mime = "image/png"
    elif image_path.endswith(".webp"): mime = "image/webp"

    image_bytes = Path(image_path).read_bytes()
    new_message = types.Content(
        role="user",
        parts=[
            types.Part(inline_data=types.Blob(mime_type=mime, data=image_bytes)),
            types.Part(text=initial_state.get("user_preferences", "")),
        ],
    )

    asyncio.run(session_service.create_session(
        app_name="dress_agent",
        user_id="evaluator",
        session_id=run_id,
        state=initial_state,
    ))

    runner = Runner(agent=agent_or_pipeline, session_service=session_service,
                    app_name="dress_agent")

    log: dict = {
        "case_id": case_id,
        "run_id": run_dir.name,
        "mode": mode,
        "start_agent": start_agent,
        "run_date": datetime.now().isoformat(),
        "adk_version": "2.3.0",
        "image_hash": _hash_file(image_path),
        "user_preferences": initial_state.get("user_preferences", ""),
        "agents_completed": [],
        "validation_attempts": {},
        "errors": [],
        "run_success": False,
        "missing_expected_outputs": [],
        "cost_summary": None,
        "total_latency_s": None,
        "run_exception": None,
        "model_override": model_override,
    }

    t0 = time.monotonic()
    try:
        for event in runner.run(user_id="evaluator", session_id=run_id,
                                new_message=new_message):
            capture.process_event(event)
    except Exception as e:
        log["run_exception"] = str(e)
        print(f"\n  Pipeline exception: {e}")

    log["total_latency_s"] = round(time.monotonic() - t0, 1)
    log["agents_completed"] = capture.agents_completed
    log["validation_attempts"] = capture.validation_attempts
    log["errors"] = capture.errors

    # Read back final session state
    final_state: dict = {}
    try:
        session = asyncio.run(session_service.get_session(
            app_name="dress_agent", user_id="evaluator", session_id=run_id,
        ))
        if session:
            final_state = dict(session.state)
    except Exception as e:
        print(f"  WARNING: Could not read back session state: {e}")

    # Save serializable state
    serializable = {}
    for k, v in final_state.items():
        try:
            json.dumps(v)
            serializable[k] = v
        except (TypeError, ValueError):
            serializable[k] = f"<non-serializable: {type(v).__name__}>"
    (run_dir / "final_session_state.json").write_text(
        json.dumps(serializable, indent=2, ensure_ascii=False)
    )

    # Copy post-validation sketch
    if final_state.get("sketch_path"):
        capture.copy_final_sketch(final_state["sketch_path"])

    # Determine success (Issue 4) — uses actual mode, checks only this run's outputs
    only_agent = start_agent if mode == "single" else None
    success, missing = determine_success(
        mode, start_agent if mode != "single" else None,
        only_agent, run_dir, final_state, log["run_exception"]
    )
    log["run_success"] = success
    log["missing_expected_outputs"] = missing
    log["cost_summary"] = capture.build_cost_report()

    # Propagate sketch validation status explicitly — distinct from run_success.
    # run_success=True means the pipeline executed to completion.
    # sketch_validation_success=True means the sketch was reviewed and found compliant.
    # These are independent: a pipeline can run_success=True with sketch_validation_success=False.
    sketch_status = final_state.get("sketch_validation_status", "unknown")
    log["sketch_validation_status"] = sketch_status
    log["sketch_validation_success"] = (sketch_status == "passed")
    log["generation_approach_used"] = final_state.get("generation_approach_used", "unknown")
    log["generation_approach_configured"] = initial_state.get(GENERATION_APPROACH_KEY, "not_set")
    log["back_view_status"] = final_state.get("back_view_status", "not set")
    log["sketch_validation_mode"] = final_state.get("sketch_validation_mode", "unknown")

    seamstress_status = final_state.get("seamstress_validation_status", "unknown")
    log["seamstress_validation_status"] = seamstress_status
    log["seamstress_validation_success"] = (seamstress_status == "passed")

    # ── Deterministic design validation ────────────────────────────────────
    # Runs plan_checks on both DesignCreatorAgent output and DesignValidatorAgent
    # output. Blocking failures cannot silently proceed as approved designs.
    # Distinguishes: structural validity / semantic validity /
    # unresolved physical dependencies / technical execution success.
    design_concept_text = final_state.get("design_concept", "")
    final_design_concept_text = final_state.get("final_design_concept", "")
    if design_concept_text:
        try:
            from dress_agent.validation.pipeline_integration import validate_design_outputs
            plan_validation = validate_design_outputs(
                design_concept_text,
                final_design_concept_text or None,
            )
            plan_validation["technical_execution_success"] = not bool(log.get("run_exception"))
            log["plan_validation"] = plan_validation
            log["design_approved"] = plan_validation["design_approved"]
            log["design_conditionally_approved"] = plan_validation["design_conditionally_approved"]
            log["design_eligible"] = plan_validation["design_eligible"]
            serializable["plan_validation_report"] = plan_validation

            _pv = plan_validation
            (run_dir / "04b_plan_validation.txt").write_text(
                f"Plan Validation\n{'='*40}\n"
                f"design_eligible:                      {_pv['design_eligible']}\n"
                f"design_approved:                      {_pv['design_approved']}\n"
                f"design_conditionally_approved:        {_pv['design_conditionally_approved']}\n"
                f"structural_validity:                  {_pv['structural_validity']}\n"
                f"semantic_validity:                    {_pv['semantic_validity']}  "
                f"# None=AI did not run; True=no detected failures; False=failure detected\n"
                f"has_unresolved_physical_dependencies: {_pv['has_unresolved_physical_dependencies']}\n"
                f"status_inconsistency_detected:        {_pv['status_inconsistency_detected']}\n"
                f"fabrication_detected:                 {_pv['fabrication_detected']}\n"
                f"technical_execution_success:          {_pv['technical_execution_success']}\n"
                f"\nSummary: {_pv['summary']}\n"
                f"\nPre-check (design_concept):  {_pv['pre_check_summary']}\n"
                f"Post-check (final_concept):  {_pv['post_check_summary']}\n",
                encoding="utf-8",
            )
        except Exception as e:
            log["plan_validation_error"] = str(e)
            print(f"  WARNING: Plan validation failed: {e}")

    (run_dir / "pipeline_log.json").write_text(json.dumps(log, indent=2, ensure_ascii=False))

    # Copy evaluation template for human reviewer
    tmpl = PROJECT_ROOT / "tests/baseline/rubric/evaluation_template.json"
    if tmpl.exists():
        shutil.copy2(tmpl, run_dir / "human_evaluation.json")

    status = "SUCCESS" if success else f"INCOMPLETE ({missing[0] if missing else '?'})"
    print(f"\n  Completed in {log['total_latency_s']}s — {status}")
    return log


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def _next_run_dir(case_id: str, results_root: Path) -> Path:
    base = results_root / case_id
    base.mkdir(parents=True, exist_ok=True)
    n = 1
    while (base / f"run_{n:02d}").exists():
        n += 1
    d = base / f"run_{n:02d}"
    d.mkdir()
    return d


def main():
    parser = argparse.ArgumentParser(
        description="Baseline pipeline runner (Phase 0). Makes live API calls.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("mode", choices=["full", "replay", "single"])
    parser.add_argument("--case", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--from", dest="start_agent")
    parser.add_argument("--agent", dest="only_agent")
    parser.add_argument("--prior-run")
    parser.add_argument("--results-dir", default="tests/baseline/results")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-confirm", action="store_true")
    parser.add_argument(
        "--model-override",
        default=None,
        metavar="MODEL",
        help=(
            "Temporarily override the model for the target agent at runtime only. "
            "Single mode: applies to --agent. Does not modify source files. "
            "Example: --model-override gemini-2.5-flash"
        ),
    )
    args = parser.parse_args()

    _load_env()

    env_problems = check_environment()
    if env_problems and not args.dry_run:
        print("ENVIRONMENT PROBLEMS:")
        for p in env_problems: print(f"  - {p}")
        sys.exit(1)

    case_path = Path(args.case)
    image_path = Path(args.image)
    if not case_path.exists():
        print(f"ERROR: Case file not found: {case_path}"); sys.exit(1)
    if not image_path.exists() and not args.dry_run:
        print(f"ERROR: Image not found: {image_path}"); sys.exit(1)

    case_data = json.loads(case_path.read_text())
    case_id = case_data["case_id"]

    # Holdout protection
    if case_data.get("split") == "holdout":
        print(f"ERROR: '{case_id}' is a holdout case. Reserved for Phase 1+ comparison.")
        sys.exit(1)

    # Mode-specific argument validation
    if args.mode == "replay":
        if not args.start_agent or args.start_agent not in AGENT_ORDER:
            print(f"ERROR: --from AGENT_NAME required for replay mode. Valid: {AGENT_ORDER}")
            sys.exit(1)
        if not args.prior_run:
            print("ERROR: --prior-run required for replay mode"); sys.exit(1)
    elif args.mode == "single":
        if not args.only_agent or args.only_agent not in AGENT_ORDER:
            print(f"ERROR: --agent AGENT_NAME required for single mode. Valid: {AGENT_ORDER}")
            sys.exit(1)
        if not args.prior_run:
            print("ERROR: --prior-run required for single mode"); sys.exit(1)

    start_agent = args.start_agent or args.only_agent or AGENT_ORDER[0]

    # Prior-run compatibility check (must pass before any API call)
    if args.mode in ("replay", "single") and not args.dry_run:
        problems = validate_prior_run(
            args.prior_run, start_agent, case_data,
            str(image_path) if image_path.exists() else None,
        )
        if problems:
            print("PRIOR-RUN COMPATIBILITY PROBLEMS (resolve before proceeding):")
            for p in problems: print(f"  - {p}")
            sys.exit(1)

    print(f"\nCase:  {case_id}")
    print(f"Mode:  {args.mode}" + (f" from {start_agent}" if args.mode != "full" else ""))
    print(f"Image: {image_path}")

    estimate = estimate_mode_cost(args.mode, start_agent=args.start_agent,
                                  only_agent=args.only_agent)
    print_cost_estimate(estimate)

    if args.dry_run:
        print("DRY RUN — no API calls made.")
        return

    if not args.no_confirm:
        confirm = input("Proceed with live API calls? This charges your API account. [y/N] ").strip().lower()
        if confirm != "y":
            print("Aborted."); return

    # Build initial state
    now = datetime.now()
    if args.mode == "full":
        initial_state = build_full_initial_state(case_data, now)
    else:
        initial_state = load_prior_state(args.prior_run, start_agent, case_data)
        # Prior runs may predate generation_approach support — inject the default
        # so replay runs don't silently fall back to text_only.
        if GENERATION_APPROACH_KEY not in initial_state:
            initial_state[GENERATION_APPROACH_KEY] = case_data.get(
                GENERATION_APPROACH_KEY, DEFAULT_GENERATION_APPROACH
            )

    # Create run directory
    run_dir = _next_run_dir(case_id, PROJECT_ROOT / args.results_dir)
    print(f"\nResults directory: {run_dir}")

    # Protect upstream sketch from modification (Issues 2, 7)
    protect_upstream_sketch(initial_state, run_dir, start_agent)

    # Build pipeline — single mode uses exactly one agent (Issue 1)
    from dress_agent.agent import root_agent
    model_map = _build_model_map(root_agent)
    if args.mode == "full":
        pipeline = root_agent
    elif args.mode == "replay":
        pipeline = build_replay_pipeline(root_agent, start_agent)
        print(f"  Replay: {len(pipeline.sub_agents)} agent(s) from {start_agent}")
    elif args.mode == "single":
        pipeline = build_single_pipeline(root_agent, start_agent)
        print(f"  Single: 1 agent ({start_agent})")

    # Apply experiment-only model override (single mode only; does not modify source files)
    model_override = getattr(args, "model_override", None)
    if model_override:
        if args.mode != "single":
            print("WARNING: --model-override is only supported in single mode. Ignoring.")
            model_override = None
        elif pipeline.sub_agents:
            pipeline.sub_agents[0].model = model_override
            model_map[start_agent] = model_override
            print(f"  Model override (experiment only): {start_agent} → {model_override}")
            print(f"  Source file model is unchanged.")

    log = run_pipeline(
        pipeline, initial_state, str(image_path),
        run_dir, case_id, args.mode, start_agent,
        model_map=model_map,
        model_override=model_override,
    )

    print(f"\nResults: {run_dir}")
    print(f"Success: {log['run_success']}")
    if log.get("run_exception"):
        print(f"Exception: {log['run_exception']}")


if __name__ == "__main__":
    main()
