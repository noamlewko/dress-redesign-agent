"""
P1-08 and P1-06 Controlled Experiment.

Phase 1 (P1-08) — DressAnalyzerAgent with improved observation/inference instruction:
  Runs DressAnalyzerAgent (gemini-3.5-flash-lite, P1-08 instruction) on 3 cases.
  Compares with baseline run_01 dress_analysis outputs.

Phase 2 (P1-06) — TrendResearchAgent with garment context:
  Runs TrendResearchAgent (gemini-3.5-flash-lite, P1-06 instruction) on 2 cases.
  Uses P1-08 dress_analysis outputs as state input (falls back to run_01 if P1-08 not run).
  Captures google_search grounding queries and sources from events.
  Compares with baseline run_01 trend_insights outputs.

NO production code is modified. Agent objects are created in-memory using the same
instruction strings as production. Only the session state input changes.

Usage:
    python tests/baseline/scripts/p1_08_p1_06_experiment.py [--dry-run] [--phase1-only]

Outputs:
    tests/baseline/results/p1_08/<case_id>/DressAnalyzerAgent/output.txt
    tests/baseline/results/p1_08/<case_id>/DressAnalyzerAgent/meta.json
    tests/baseline/results/p1_08/<case_id>/DressAnalyzerAgent/baseline_output.txt
    tests/baseline/results/p1_06/<case_id>/TrendResearchAgent/output.txt
    tests/baseline/results/p1_06/<case_id>/TrendResearchAgent/meta.json
    tests/baseline/results/p1_06/<case_id>/TrendResearchAgent/baseline_output.txt
    tests/baseline/results/p1_06/<case_id>/TrendResearchAgent/grounding.json
    tests/baseline/results/p1_08/experiment_log.json
    tests/baseline/results/p1_06/experiment_log.json
"""
import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))


# ---------------------------------------------------------------------------
# Experiment configuration
# ---------------------------------------------------------------------------

PRICING = {
    "gemini-3.5-flash-lite": {
        "input_per_1m": 0.30,
        "output_per_1m": 2.50,
        "source": "confirmed from cost_tracker.py — upper bound",
    },
}

# P1-08: DressAnalyzerAgent on 3 cases
P1_08_CASES = [
    {"case_id": "dev_04", "image": "dev_04.jpg",
     "note": "primary target — baseline reports 'midi' (from preferences) + 'A-line' (confirmed error)"},
    {"case_id": "dev_01", "image": "dev_01.jpg",
     "note": "control case — vintage/lace Formula A; check distinctive features section"},
    {"case_id": "dev_03", "image": "dev_03.jpg",
     "note": "jersey knit maxi with geometric print — test distinctive features and fabric uncertainty"},
]

# P1-06: TrendResearchAgent on 2 cases (uses P1-08 dress_analysis outputs)
P1_06_CASES = [
    {"case_id": "dev_03",
     "note": "primary target — jersey knit; baseline trend research is style-generic boho"},
    {"case_id": "dev_04",
     "note": "structured sheath; baseline trend research is style-generic minimalist"},
]

BUDGET_CEILING_P1_08 = 0.03
BUDGET_CEILING_COMBINED = 0.43

RESULTS_P1_08 = PROJECT_ROOT / "tests" / "baseline" / "results" / "p1_08"
RESULTS_P1_06 = PROJECT_ROOT / "tests" / "baseline" / "results" / "p1_06"
BASELINE_RESULTS = PROJECT_ROOT / "tests" / "baseline" / "results"
IMAGES_DIR = PROJECT_ROOT / "tests" / "baseline" / "images"
TEST_CASES_DIR = PROJECT_ROOT / "tests" / "baseline" / "test_cases"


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


def _make_id_safe(s: str) -> str:
    return s.replace("/", "_").replace(".", "_").replace(":", "_").replace("-", "_")


def _compute_cost(input_tokens: int, output_tokens: int, model: str) -> Optional[float]:
    p = PRICING.get(model)
    if not p:
        return None
    return (input_tokens / 1_000_000 * p["input_per_1m"] +
            output_tokens / 1_000_000 * p["output_per_1m"])


def _load_prior_state(case_id: str) -> dict:
    path = BASELINE_RESULTS / case_id / "run_01" / "final_session_state.json"
    if not path.exists():
        raise FileNotFoundError(f"Prior state not found: {path}")
    return json.loads(path.read_text())


def _load_test_case(case_id: str) -> dict:
    path = TEST_CASES_DIR / f"{case_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Test case not found: {path}")
    return json.loads(path.read_text())


def _format_preferences(prefs: dict) -> str:
    """Format preferences the same way production app.py does."""
    EXPOSURE_FULL = {
        "minimal":  "minimal — covered and elegant",
        "moderate": "moderate — some skin",
        "bold":     "bold — I love skin exposure",
    }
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


def _capture_grounding_events(event) -> dict:
    """Extract grounding data from an ADK Event (google.adk.events.event.Event).

    google_search is a model built-in tool: no function_call events are emitted.
    Grounding results live at event.grounding_metadata (direct field on LlmResponse),
    not inside event.content. See google/adk/models/llm_response.py line 69.

    tool_use_prompt_token_count in usage_metadata is the billing signal for
    grounding: non-zero means the model consumed grounding results.
    """
    grounding = {
        "web_search_queries": [],
        "grounding_chunks": [],
        "search_entry_point": None,
        "tool_use_prompt_tokens": None,
        "grounding_metadata_present": False,
        "raw_repr": None,
    }
    try:
        # Primary path: event.grounding_metadata (direct field on LlmResponse/Event)
        gm = getattr(event, "grounding_metadata", None)
        if gm is not None:
            grounding["grounding_metadata_present"] = True
            grounding["raw_repr"] = str(gm)[:500]
            wsq = getattr(gm, "web_search_queries", None)
            if wsq:
                grounding["web_search_queries"].extend(list(wsq))
            chunks = getattr(gm, "grounding_chunks", None)
            if chunks:
                for chunk in chunks:
                    web = getattr(chunk, "web", None)
                    if web:
                        grounding["grounding_chunks"].append({
                            "uri": str(getattr(web, "uri", "")),
                            "title": str(getattr(web, "title", "")),
                            "domain": str(getattr(web, "domain", "")),
                        })
            sep = getattr(gm, "search_entry_point", None)
            if sep:
                rendered = getattr(sep, "rendered_content", None)
                if rendered:
                    grounding["search_entry_point"] = str(rendered)[:500]

            # grounding_supports: maps response segments to source chunks (strong grounding evidence)
            supports = getattr(gm, "grounding_supports", None)
            if supports:
                grounding["grounding_supports"] = []
                for s in supports:
                    seg = getattr(s, "segment", None)
                    grounding["grounding_supports"].append({
                        "text": str(getattr(seg, "text", ""))[:120] if seg else "",
                        "chunk_indices": list(getattr(s, "grounding_chunk_indices", None) or []),
                        "confidence_scores": list(getattr(s, "confidence_scores", None) or []),
                    })

        # tool_use_prompt_token_count: billing evidence of grounding call
        # NOTE: grounding results are NOT counted in prompt_token_count per official docs.
        # tool_use_prompt_token_count is the definitive indicator that grounding tokens were consumed.
        um = getattr(event, "usage_metadata", None)
        if um is not None:
            tupt = getattr(um, "tool_use_prompt_token_count", None)
            if tupt:
                grounding["tool_use_prompt_tokens"] = tupt

    except Exception as exc:
        grounding["capture_error"] = str(exc)
    return grounding


# ---------------------------------------------------------------------------
# P1-08: Run DressAnalyzerAgent
# ---------------------------------------------------------------------------

def run_p1_08_case(case_id: str, image_filename: str, dry_run: bool = False) -> dict:
    """Run DressAnalyzerAgent (P1-08 instruction) on one case. Returns result dict."""
    from google.adk.agents import Agent, SequentialAgent
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    # -- Load production agent (P1-08 instruction already applied) --
    from dress_agent.sub_agents.dress_analyzer import dress_analyzer as _prod
    instruction = _prod.instruction
    model = _prod.model  # gemini-3.5-flash-lite — unchanged by P1-08
    output_key = _prod.output_key  # "dress_analysis"
    include_contents = getattr(_prod, "include_contents", None)  # None = default (sees full conv)

    # -- Load prior state and format preferences --
    prior_state = _load_prior_state(case_id)
    test_case = _load_test_case(case_id)
    user_preferences = _format_preferences(test_case.get("user_preferences", {}))

    initial_state = {
        "user_preferences": user_preferences,
        "current_date": datetime.now().strftime("%Y-%m-%d"),
        "current_year": str(datetime.now().year),
    }

    result = {
        "phase": "P1-08",
        "agent": "DressAnalyzerAgent",
        "model": model,
        "case_id": case_id,
        "dry_run": dry_run,
        "output_key": output_key,
        "output_text": None,
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
        "latency_s": None,
        "cost_usd": None,
        "run_exception": None,
        "initial_state_keys": list(initial_state.keys()),
        "instruction_tokens_approx": len(instruction) // 4,
    }

    if dry_run:
        result["output_text"] = "[dry_run — no API call]"
        return result

    # -- Build agent (new in-memory, NOT production object) --
    agent_kwargs = dict(
        name="DressAnalyzerAgent",
        model=model,
        description="P1-08 experiment: DressAnalyzerAgent with observation/inference instruction",
        output_key=output_key,
        instruction=instruction,
    )
    if include_contents is not None:
        agent_kwargs["include_contents"] = include_contents

    test_agent = Agent(**agent_kwargs)
    pipeline = SequentialAgent(
        name=f"P1_08_DressAnalyzerAgent_{_make_id_safe(case_id)}",
        description="P1-08 isolated single-agent run",
        sub_agents=[test_agent],
    )

    # -- Build user message: image + preferences --
    image_path = IMAGES_DIR / image_filename
    image_bytes = image_path.read_bytes()
    mime = "image/jpeg"
    if image_filename.endswith(".png"): mime = "image/png"
    elif image_filename.endswith(".webp"): mime = "image/webp"

    new_message = types.Content(
        role="user",
        parts=[
            types.Part(inline_data=types.Blob(mime_type=mime, data=image_bytes)),
            types.Part(text=user_preferences),
        ],
    )

    # -- Run --
    session_service = InMemorySessionService()
    run_id = f"p1_08_{case_id}"

    asyncio.run(session_service.create_session(
        app_name="p1_08_experiment",
        user_id="evaluator",
        session_id=run_id,
        state=initial_state,
    ))

    runner = Runner(agent=pipeline, session_service=session_service, app_name="p1_08_experiment")

    input_tokens = 0
    output_tokens = 0
    t0 = time.monotonic()

    try:
        for event in runner.run(user_id="evaluator", session_id=run_id, new_message=new_message):
            if event.usage_metadata is not None:
                um = event.usage_metadata
                input_tokens += (um.prompt_token_count or 0)
                output_tokens += (um.candidates_token_count or 0)
    except Exception as exc:
        result["run_exception"] = str(exc)

    result["latency_s"] = round(time.monotonic() - t0, 2)

    # -- Read output --
    try:
        session = asyncio.run(session_service.get_session(
            app_name="p1_08_experiment", user_id="evaluator", session_id=run_id,
        ))
        if session:
            result["output_text"] = dict(session.state).get(output_key, "")
    except Exception as exc:
        result["run_exception"] = (result["run_exception"] or "") + f" | state_read: {exc}"

    # -- Token counts and cost --
    if input_tokens or output_tokens:
        result["input_tokens"] = input_tokens
        result["output_tokens"] = output_tokens
        result["total_tokens"] = input_tokens + output_tokens
        result["cost_usd"] = _compute_cost(input_tokens, output_tokens, model)
    else:
        est_in = len(instruction) // 4 + len(user_preferences) // 4 + (len(image_bytes) // 1000)
        est_out = len(result["output_text"] or "") // 4
        result["input_tokens"] = est_in
        result["output_tokens"] = est_out
        result["total_tokens"] = est_in + est_out
        result["cost_usd"] = _compute_cost(est_in, est_out, model)
        result["token_count_note"] = "estimated from text/image length — usage_metadata not available"

    return result


# ---------------------------------------------------------------------------
# P1-06: Run TrendResearchAgent with garment context
# ---------------------------------------------------------------------------

def run_p1_06_case(case_id: str, dress_analysis_text: str, dry_run: bool = False) -> dict:
    """Run TrendResearchAgent (P1-06 instruction) on one case. Returns result dict."""
    from google.adk.agents import Agent, SequentialAgent
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.adk.tools import google_search
    from google.genai import types

    # -- Load production agent (P1-06 instruction already applied) --
    from dress_agent.sub_agents.trend_researcher import trend_researcher as _prod
    instruction = _prod.instruction
    model = _prod.model  # gemini-3.5-flash-lite
    output_key = _prod.output_key  # "trend_insights"
    include_contents = getattr(_prod, "include_contents", "none")

    # -- Build initial state: include dress_analysis from P1-08 --
    prior_state = _load_prior_state(case_id)
    test_case = _load_test_case(case_id)
    user_preferences = _format_preferences(test_case.get("user_preferences", {}))

    initial_state = {
        "user_preferences": user_preferences,
        "current_date": datetime.now().strftime("%Y-%m-%d"),
        "current_year": str(datetime.now().year),
        "dress_analysis": dress_analysis_text,
    }

    result = {
        "phase": "P1-06",
        "agent": "TrendResearchAgent",
        "model": model,
        "case_id": case_id,
        "dry_run": dry_run,
        "output_key": output_key,
        "output_text": None,
        "dress_analysis_source": "P1-08" if dress_analysis_text != prior_state.get("dress_analysis", "") else "run_01_fallback",
        "dress_analysis_tokens_approx": len(dress_analysis_text) // 4,
        "input_tokens": None,
        "output_tokens": None,
        "tool_use_prompt_tokens": None,
        "total_tokens": None,
        "latency_s": None,
        "cost_usd": None,
        "run_exception": None,
        "initial_state_keys": list(initial_state.keys()),
        "grounding_data": {
            "web_search_queries": [],
            "grounding_chunks": [],
            "search_entry_point": None,
            "tool_use_prompt_tokens_total": 0,
            "grounding_metadata_present_count": 0,
            "raw_repr": [],
        },
    }

    if dry_run:
        result["output_text"] = "[dry_run — no API call]"
        return result

    # -- Build agent (new in-memory, NOT production object) --
    test_agent = Agent(
        name="TrendResearchAgent",
        model=model,
        description="P1-06 experiment: TrendResearchAgent with garment context",
        output_key=output_key,
        instruction=instruction,
        include_contents=include_contents,
        tools=[google_search],
    )
    pipeline = SequentialAgent(
        name=f"P1_06_TrendResearchAgent_{_make_id_safe(case_id)}",
        description="P1-06 isolated single-agent run",
        sub_agents=[test_agent],
    )

    # -- User message: preferences text (agent uses include_contents="none") --
    new_message = types.Content(
        role="user",
        parts=[types.Part(text=user_preferences)],
    )

    # -- Run --
    session_service = InMemorySessionService()
    run_id = f"p1_06_{case_id}"

    asyncio.run(session_service.create_session(
        app_name="p1_06_experiment",
        user_id="evaluator",
        session_id=run_id,
        state=initial_state,
    ))

    runner = Runner(agent=pipeline, session_service=session_service, app_name="p1_06_experiment")

    input_tokens = 0
    output_tokens = 0
    tool_use_prompt_tokens = 0
    t0 = time.monotonic()

    try:
        for event in runner.run(user_id="evaluator", session_id=run_id, new_message=new_message):
            if event.usage_metadata is not None:
                um = event.usage_metadata
                input_tokens += (um.prompt_token_count or 0)
                output_tokens += (um.candidates_token_count or 0)
                tool_use_prompt_tokens += (getattr(um, "tool_use_prompt_token_count", None) or 0)
            # Capture grounding from event.grounding_metadata (direct field on LlmResponse)
            gdata = _capture_grounding_events(event)
            if gdata["web_search_queries"]:
                result["grounding_data"]["web_search_queries"].extend(gdata["web_search_queries"])
            if gdata["grounding_chunks"]:
                result["grounding_data"]["grounding_chunks"].extend(gdata["grounding_chunks"])
            if gdata["search_entry_point"]:
                result["grounding_data"]["search_entry_point"] = gdata["search_entry_point"]
            if gdata["tool_use_prompt_tokens"]:
                result["grounding_data"]["tool_use_prompt_tokens_total"] += gdata["tool_use_prompt_tokens"]
            if gdata["grounding_metadata_present"]:
                result["grounding_data"]["grounding_metadata_present_count"] += 1
            if gdata.get("raw_repr"):
                result["grounding_data"]["raw_repr"].append(gdata["raw_repr"])
    except Exception as exc:
        result["run_exception"] = str(exc)

    result["tool_use_prompt_tokens"] = tool_use_prompt_tokens or None

    result["latency_s"] = round(time.monotonic() - t0, 2)

    # -- Read output --
    try:
        session = asyncio.run(session_service.get_session(
            app_name="p1_06_experiment", user_id="evaluator", session_id=run_id,
        ))
        if session:
            result["output_text"] = dict(session.state).get(output_key, "")
    except Exception as exc:
        result["run_exception"] = (result["run_exception"] or "") + f" | state_read: {exc}"

    # -- Token counts and cost --
    if input_tokens or output_tokens:
        result["input_tokens"] = input_tokens
        result["output_tokens"] = output_tokens
        result["total_tokens"] = input_tokens + output_tokens
        result["cost_usd"] = _compute_cost(input_tokens, output_tokens, model)
    else:
        est_in = len(instruction) // 4 + len(user_preferences) // 4 + len(dress_analysis_text) // 4
        est_out = len(result["output_text"] or "") // 4
        result["input_tokens"] = est_in
        result["output_tokens"] = est_out
        result["total_tokens"] = est_in + est_out
        result["cost_usd"] = _compute_cost(est_in, est_out, model)
        result["token_count_note"] = "estimated from text length — usage_metadata not available"

    return result


# ---------------------------------------------------------------------------
# Save outputs
# ---------------------------------------------------------------------------

def save_p1_08_result(result: dict) -> Path:
    case_id = result["case_id"]
    out_dir = RESULTS_P1_08 / case_id / "DressAnalyzerAgent"
    out_dir.mkdir(parents=True, exist_ok=True)

    if result["output_text"]:
        (out_dir / "output.txt").write_text(result["output_text"], encoding="utf-8")

    # Save baseline for direct comparison
    try:
        prior_state = _load_prior_state(case_id)
        baseline_text = prior_state.get("dress_analysis", "")
        (out_dir / "baseline_output.txt").write_text(baseline_text, encoding="utf-8")
    except Exception:
        pass

    meta = {k: v for k, v in result.items() if k != "output_text"}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))

    return out_dir


def save_p1_06_result(result: dict) -> Path:
    case_id = result["case_id"]
    out_dir = RESULTS_P1_06 / case_id / "TrendResearchAgent"
    out_dir.mkdir(parents=True, exist_ok=True)

    if result["output_text"]:
        (out_dir / "output.txt").write_text(result["output_text"], encoding="utf-8")

    # Save baseline for direct comparison
    try:
        prior_state = _load_prior_state(case_id)
        baseline_text = prior_state.get("trend_insights", "")
        (out_dir / "baseline_output.txt").write_text(baseline_text, encoding="utf-8")
    except Exception:
        pass

    # Save grounding data separately
    grounding = result.get("grounding_data", {})
    (out_dir / "grounding.json").write_text(
        json.dumps(grounding, indent=2, ensure_ascii=False)
    )

    meta = {k: v for k, v in result.items() if k not in ("output_text", "grounding_data")}
    meta["grounding_summary"] = {
        "web_search_query_count": len(grounding.get("web_search_queries", [])),
        "grounding_chunk_count": len(grounding.get("grounding_chunks", [])),
        "grounding_metadata_present_count": grounding.get("grounding_metadata_present_count", 0),
        "tool_use_prompt_tokens_total": grounding.get("tool_use_prompt_tokens_total", 0),
        "search_entry_point_present": grounding.get("search_entry_point") is not None,
        "grounding_fired": (
            len(grounding.get("web_search_queries", [])) > 0
            or grounding.get("grounding_metadata_present_count", 0) > 0
            or grounding.get("tool_use_prompt_tokens_total", 0) > 0
        ),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))

    return out_dir


# ---------------------------------------------------------------------------
# Grounding verification run (--grounding-verify)
# ---------------------------------------------------------------------------

RESULTS_P1_06_VERIFY = PROJECT_ROOT / "tests" / "baseline" / "results" / "p1_06_verify"

# Pricing constants (corrected from ai.google.dev/pricing, 2026-12-20)
GROUNDING_PRICE_PER_REQUEST = 0.014   # $14/1,000 requests (paid tier)
GROUNDING_FREE_TIER_PER_MONTH = 5000  # 5,000 requests/month free
LLM_INPUT_PER_1M = 0.30               # gemini-3.5-flash-lite
LLM_OUTPUT_PER_1M = 2.50


def _run_grounding_verify(args) -> None:
    """Run one TrendResearchAgent verification for dev_03 only.

    Saves to p1_06_verify/ — does NOT overwrite p1_06/.
    Loads P1-08 dress_analysis from disk (p1_08/dev_03/DressAnalyzerAgent/output.txt).
    Restores cumulative cost from both P1-08 and P1-06 saved logs.
    """
    RESULTS_P1_06_VERIFY.mkdir(parents=True, exist_ok=True)

    verify_case = "dev_03"
    # LLM cost (measured from prior run): ~$0.003
    # Grounding (4 req × $0.014): $0.056 paid tier upper bound; $0.00 if free tier
    # Free tier: 5,000 req/month — this experiment has ~16 total req so far
    llm_est = 0.003
    grounding_paid_upper = 4 * GROUNDING_PRICE_PER_REQUEST  # $0.056
    this_run_max = llm_est + grounding_paid_upper

    print("\n╔══════════════════════════════════════════════════════════════════╗")
    print("║     P1-06 Grounding Verification — dev_03 only                  ║")
    print("╚══════════════════════════════════════════════════════════════════╝\n")
    print(f"  Case         : {verify_case}")
    print(f"  Output dir   : p1_06_verify/ (does NOT overwrite p1_06/)")
    print(f"  Pricing      : $0.014/grounding request (paid tier); 5,000/month free")
    print(f"  Est. this run: LLM ~${llm_est:.3f} + grounding paid-upper ~${grounding_paid_upper:.3f} = max ~${this_run_max:.3f}")

    # Restore cumulative costs from previous logs
    prior_total = 0.0
    for log_path, label in [
        (RESULTS_P1_08 / "experiment_log.json", "P1-08"),
        (RESULTS_P1_06 / "experiment_log.json", "P1-06"),
    ]:
        if log_path.exists():
            try:
                data = json.loads(log_path.read_text())
                c = data.get("total_cost_usd", 0.0)
                prior_total += c
                print(f"  Prior {label} cost: ${c:.5f}")
            except Exception:
                pass
    print(f"  Prior cumulative : ${prior_total:.5f}")
    print(f"  Projected total  : ~${prior_total + this_run_max:.5f}  ceiling: $0.145\n")

    if args.dry_run:
        print("\n  DRY RUN — no API calls. Exiting.")
        return

    if not args.no_confirm:
        confirm = input(
            f"  Proceed? max ~${this_run_max:.3f} this run, ~${prior_total + this_run_max:.3f} cumulative [y/N] "
        ).strip().lower()
        if confirm != "y":
            print("  Aborted.")
            return

    # Load P1-08 dress_analysis from disk
    p1_08_output_path = RESULTS_P1_08 / verify_case / "DressAnalyzerAgent" / "output.txt"
    if not p1_08_output_path.exists():
        print(f"  ERROR: P1-08 output not found at {p1_08_output_path}")
        return
    dress_analysis = p1_08_output_path.read_text(encoding="utf-8")
    print(f"  Loaded P1-08 dress_analysis: {len(dress_analysis)} chars (~{len(dress_analysis)//4} tokens)")

    print(f"\n  → TrendResearchAgent / {verify_case}")

    result = run_p1_06_case(verify_case, dress_analysis)

    cost = result["cost_usd"] or 0
    total_cost = prior_total + cost
    status = "✓" if not result["run_exception"] else "✗"
    gsum = result.get("grounding_data", {})
    wsq = gsum.get("web_search_queries", [])
    chunks = gsum.get("grounding_chunks", [])
    supports = gsum.get("grounding_supports", [])
    gm_count = gsum.get("grounding_metadata_present_count", 0)
    tupt = gsum.get("tool_use_prompt_tokens_total", 0)
    grounding_fired = wsq or gm_count > 0 or tupt > 0

    print(f"  {status}  {result['latency_s']}s  in={result['input_tokens']}  tool_use_tokens={result.get('tool_use_prompt_tokens') or 0}  out={result['output_tokens']}  ${cost:.5f}  cumul=${total_cost:.5f}")
    print()
    print(f"  ── Grounding Signal ──────────────────────────────────────────────")
    print(f"  grounding_fired              : {grounding_fired}")
    print(f"  grounding_metadata_present   : {gm_count} event(s)")
    print(f"  tool_use_prompt_tokens_total : {tupt}")
    print(f"  web_search_queries           : {len(wsq)}")
    print(f"  grounding_chunks             : {len(chunks)}")
    print(f"  grounding_supports           : {len(supports)}")

    if wsq:
        print(f"\n  Search queries issued:")
        for q in wsq:
            print(f"    • {q}")
    if chunks:
        print(f"\n  Grounding sources retrieved:")
        for ch in chunks[:8]:
            print(f"    • [{ch.get('domain','?')}] {ch.get('title','')[:60]}  {ch.get('uri','')[:80]}")
    if supports:
        print(f"\n  Grounding supports (response ↔ sources):")
        for s in supports[:5]:
            print(f"    text: \"{s.get('text','')[:70]}…\"")
            print(f"    chunks: {s.get('chunk_indices',[])}  confidence: {[round(c,2) for c in s.get('confidence_scores',[])]}")

    if result["run_exception"]:
        print(f"\n  EXCEPTION: {result['run_exception']}")

    # Save to p1_06_verify/ (does NOT overwrite p1_06/)
    verify_dir = RESULTS_P1_06_VERIFY / verify_case / "TrendResearchAgent"
    verify_dir.mkdir(parents=True, exist_ok=True)

    if result["output_text"]:
        (verify_dir / "output.txt").write_text(result["output_text"], encoding="utf-8")
        print(f"\n  Output preview: {result['output_text'][:300].replace(chr(10), ' ')}…")

    try:
        prior_state = _load_prior_state(verify_case)
        baseline_text = prior_state.get("trend_insights", "")
        (verify_dir / "baseline_output.txt").write_text(baseline_text, encoding="utf-8")
    except Exception:
        pass

    (verify_dir / "grounding.json").write_text(
        json.dumps(gsum, indent=2, ensure_ascii=False)
    )

    verify_log = {
        "experiment": "P1-06 grounding verification",
        "run_date": datetime.now().isoformat(),
        "case": verify_case,
        "agent": "TrendResearchAgent",
        "model": "gemini-3.5-flash-lite",
        "grounding_pricing_note": f"$0.014/request paid tier; {GROUNDING_FREE_TIER_PER_MONTH}/month free; source: ai.google.dev/pricing 2026-12-20",
        "result": {k: v for k, v in result.items() if k not in ("output_text", "grounding_data")},
        "grounding_summary": {
            "grounding_fired": grounding_fired,
            "grounding_metadata_present_count": gm_count,
            "tool_use_prompt_tokens_total": tupt,
            "web_search_query_count": len(wsq),
            "grounding_chunk_count": len(chunks),
            "grounding_support_count": len(supports),
        },
        "cost_breakdown": {
            "this_run_llm_usd": cost,
            "prior_p1_08_p1_06_usd": round(prior_total, 6),
            "cumulative_usd": round(total_cost, 6),
            "ceiling_usd": 0.145,
        },
    }
    (RESULTS_P1_06_VERIFY / "verify_log.json").write_text(
        json.dumps(verify_log, indent=2, ensure_ascii=False)
    )

    print(f"\n  Results saved to: tests/baseline/results/p1_06_verify/")
    print(f"  Cumulative total: ${total_cost:.5f} / $0.145 ceiling")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="P1-08 and P1-06 controlled experiment.",
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="Print plan without making API calls.")
    parser.add_argument("--phase1-only", action="store_true",
                        help="Run P1-08 only; skip P1-06.")
    parser.add_argument("--skip-phase1", action="store_true",
                        help="Skip P1-08; load saved P1-08 outputs from disk for P1-06.")
    parser.add_argument("--grounding-verify", action="store_true",
                        help="Run one TrendResearchAgent verification for dev_03 only. "
                             "Saves to p1_06_verify/ — does not overwrite p1_06/. "
                             "Implies --skip-phase1.")
    parser.add_argument("--no-confirm", action="store_true",
                        help="Skip confirmation prompt.")
    args = parser.parse_args()

    # --grounding-verify implies --skip-phase1
    if args.grounding_verify:
        args.skip_phase1 = True

    _load_env()

    # ── Grounding verification mode ─────────────────────────────────────────
    if args.grounding_verify:
        _run_grounding_verify(args)
        return

    print("\n╔══════════════════════════════════════════════════════════════════╗")
    print("║          P1-08 and P1-06 — Controlled Experiment                ║")
    print("╚══════════════════════════════════════════════════════════════════╝\n")

    p1_08_cost_est = len(P1_08_CASES) * 0.004
    # Corrected: $0.014/request (not $0.035). 4 req × $0.014 = $0.056/case
    # Free tier: 5,000 req/month — likely $0.00 for small experiments
    p1_06_llm_est = len(P1_06_CASES) * 0.003
    p1_06_grounding_est = len(P1_06_CASES) * 4 * 0.014  # paid tier upper bound
    p1_06_cost_est = p1_06_llm_est + p1_06_grounding_est
    combined_est = p1_08_cost_est + p1_06_cost_est

    print(f"  Phase 1 (P1-08) — DressAnalyzerAgent")
    print(f"    Cases   : {', '.join(c['case_id'] for c in P1_08_CASES)}")
    print(f"    Model   : gemini-3.5-flash-lite (unchanged)")
    print(f"    API calls: {len(P1_08_CASES)}")
    print(f"    Est. cost: ~${p1_08_cost_est:.3f}  ceiling: ${BUDGET_CEILING_P1_08:.2f}")
    print()
    if not args.phase1_only:
        print(f"  Phase 2 (P1-06) — TrendResearchAgent")
        print(f"    Cases   : {', '.join(c['case_id'] for c in P1_06_CASES)}")
        print(f"    Model   : gemini-3.5-flash-lite (unchanged)")
        print(f"    Uses P1-08 dress_analysis outputs as state input")
        print(f"    API calls: {len(P1_06_CASES)} (each = 4 Google Search grounding requests)")
        print(f"    Est. cost: ~${p1_06_cost_est:.3f}  (LLM ~${p1_06_llm_est:.3f} + grounding paid-tier upper ~${p1_06_grounding_est:.3f})")
        print(f"    Grounding note: $0.014/request; free tier 5,000 req/month (not 1,500/day)")
        print()
    print(f"  Combined ceiling : ${BUDGET_CEILING_COMBINED:.2f}")
    print(f"  Combined estimate: ~${combined_est:.3f}")
    print()

    if args.dry_run:
        print("  DRY RUN — no API calls.\n")
        print("  P1-08 plan:")
        for c in P1_08_CASES:
            print(f"    DressAnalyzerAgent / {c['case_id']} — {c['note'][:60]}")
        if not args.phase1_only:
            print("\n  P1-06 plan:")
            for c in P1_06_CASES:
                print(f"    TrendResearchAgent / {c['case_id']} — {c['note'][:60]}")
        print("\n  Dry run complete. Exiting.")
        return

    if not args.no_confirm:
        confirm = input(
            f"  Proceed? Phase 1: ~${p1_08_cost_est:.3f}"
            + ("" if args.phase1_only else f"  Phase 2: ~${p1_06_cost_est:.3f}")
            + f"  Total ceiling: ${BUDGET_CEILING_COMBINED:.2f} [y/N] "
        ).strip().lower()
        if confirm != "y":
            print("  Aborted.")
            return

    RESULTS_P1_08.mkdir(parents=True, exist_ok=True)
    if not args.phase1_only:
        RESULTS_P1_06.mkdir(parents=True, exist_ok=True)

    total_cost = 0.0
    p1_08_results = []
    p1_08_outputs = {}  # case_id → dress_analysis text (for P1-06 input)

    # ── Phase 1: P1-08 DressAnalyzerAgent ────────────────────────────────────
    if args.skip_phase1:
        print(f"\n  ── Phase 1 (P1-08): SKIPPED — loading saved outputs from disk  ──")
        for c in P1_06_CASES:
            saved_path = RESULTS_P1_08 / c["case_id"] / "DressAnalyzerAgent" / "output.txt"
            if saved_path.exists():
                p1_08_outputs[c["case_id"]] = saved_path.read_text(encoding="utf-8")
                print(f"    Loaded {c['case_id']}: {len(p1_08_outputs[c['case_id']])} chars (~{len(p1_08_outputs[c['case_id']]) // 4} tokens)")
            else:
                print(f"    WARNING: saved output not found for {c['case_id']}: {saved_path}")
        # Restore P1-08 cost from saved experiment_log to maintain correct cumulative budget
        p1_08_log_path = RESULTS_P1_08 / "experiment_log.json"
        if p1_08_log_path.exists():
            try:
                saved_log = json.loads(p1_08_log_path.read_text())
                prior_p1_08_cost = saved_log.get("total_cost_usd", 0.0)
                total_cost += prior_p1_08_cost
                print(f"  Restored P1-08 cost from log: ${prior_p1_08_cost:.5f}  cumul=${total_cost:.5f}")
            except Exception as e:
                print(f"  WARNING: could not restore P1-08 cost: {e}")
        print(f"  Loaded {len(p1_08_outputs)}/{len(P1_06_CASES)} P1-08 outputs from disk.")
    else:
        print(f"\n  ── Phase 1 (P1-08): DressAnalyzerAgent  ───────────────────────")

        for c in P1_08_CASES:
            label = f"DressAnalyzerAgent / {c['case_id']}"
            print(f"\n  → {label}")
            print(f"    {c['note']}")

            if total_cost >= BUDGET_CEILING_COMBINED:
                print(f"    BUDGET CEILING REACHED (${total_cost:.4f}). Stopping before this case.")
                break

            result = run_p1_08_case(c["case_id"], c["image"])
            save_p1_08_result(result)
            p1_08_results.append(result)

            cost = result["cost_usd"] or 0
            total_cost += cost
            status = "✓" if not result["run_exception"] else "✗"
            print(f"    {status}  {result['latency_s']}s  in={result['input_tokens']} out={result['output_tokens']}  ${cost:.5f}  cumul=${total_cost:.4f}")

            if result["run_exception"]:
                print(f"    EXCEPTION: {result['run_exception']}")
            elif result["output_text"]:
                p1_08_outputs[c["case_id"]] = result["output_text"]
                preview = result["output_text"][:200].replace("\n", " ")
                print(f"    Output preview: {preview}…")

            if total_cost > BUDGET_CEILING_P1_08 and len(p1_08_results) == len(P1_08_CASES):
                print(f"\n  P1-08 budget ceiling exceeded (${total_cost:.4f} > ${BUDGET_CEILING_P1_08:.2f})")
                print(f"  This was expected if outputs are longer than estimated.")

        # Save P1-08 experiment log
        p1_08_log = {
            "experiment": "P1-08 DressAnalyzerAgent observation/inference instruction",
            "run_date": datetime.now().isoformat(),
            "agent": "DressAnalyzerAgent",
            "model": "gemini-3.5-flash-lite",
            "instruction_change": "P1-08: added OBSERVED/INFERRED labeling, uncertainty markers, distinctive features section, explicit preference separation",
            "pricing": PRICING,
            "total_api_calls": len(p1_08_results),
            "total_cost_usd": round(sum((r["cost_usd"] or 0) for r in p1_08_results), 6),
            "budget_ceiling_usd": BUDGET_CEILING_P1_08,
            "results": [{k: v for k, v in r.items() if k != "output_text"} for r in p1_08_results],
        }
        (RESULTS_P1_08 / "experiment_log.json").write_text(
            json.dumps(p1_08_log, indent=2, ensure_ascii=False)
        )

        p1_08_total = p1_08_log["total_cost_usd"]
        print(f"\n  Phase 1 complete — {len(p1_08_results)}/{len(P1_08_CASES)} cases  ${p1_08_total:.5f}")
        print(f"  Results saved to: {RESULTS_P1_08}")

        if args.phase1_only:
            print("\n  --phase1-only flag set. Stopping before Phase 2.")
            _print_final_summary(p1_08_results, [], total_cost)
            return

        if total_cost >= BUDGET_CEILING_COMBINED:
            print(f"\n  BUDGET CEILING REACHED (${total_cost:.4f} ≥ ${BUDGET_CEILING_COMBINED:.2f}).")
            print("  Stopping before Phase 2.")
            _print_final_summary(p1_08_results, [], total_cost)
            return

    # ── Phase 2: P1-06 TrendResearchAgent ────────────────────────────────────
    print(f"\n  ── Phase 2 (P1-06): TrendResearchAgent  ───────────────────────")
    print(f"  Using P1-08 dress_analysis for: {list(p1_08_outputs.keys())}")

    p1_06_results = []

    for c in P1_06_CASES:
        label = f"TrendResearchAgent / {c['case_id']}"
        print(f"\n  → {label}")
        print(f"    {c['note']}")

        if total_cost >= BUDGET_CEILING_COMBINED:
            print(f"    BUDGET CEILING REACHED (${total_cost:.4f}). Stopping before this case.")
            break

        # Use P1-08 output if available; fall back to run_01 baseline
        if c["case_id"] in p1_08_outputs:
            dress_analysis = p1_08_outputs[c["case_id"]]
            source_note = "P1-08 output"
        else:
            prior_state = _load_prior_state(c["case_id"])
            dress_analysis = prior_state.get("dress_analysis", "")
            source_note = "run_01 fallback (P1-08 did not run this case)"

        print(f"    dress_analysis source: {source_note}")
        print(f"    dress_analysis tokens (approx): {len(dress_analysis) // 4}")

        result = run_p1_06_case(c["case_id"], dress_analysis)
        save_p1_06_result(result)
        p1_06_results.append(result)

        cost = result["cost_usd"] or 0
        total_cost += cost
        status = "✓" if not result["run_exception"] else "✗"
        gsum = result.get("grounding_data", {})
        wsq_count = len(gsum.get("web_search_queries", []))
        gc_count = len(gsum.get("grounding_chunks", []))
        gm_count = gsum.get("grounding_metadata_present_count", 0)
        tupt = gsum.get("tool_use_prompt_tokens_total", 0)
        grounding_fired = wsq_count > 0 or gm_count > 0 or tupt > 0

        print(f"    {status}  {result['latency_s']}s  in={result['input_tokens']} tool_use={result.get('tool_use_prompt_tokens') or 0} out={result['output_tokens']}  ${cost:.5f}  cumul=${total_cost:.4f}")
        print(f"    Grounding: fired={grounding_fired}  wsq={wsq_count}  chunks={gc_count}  gm_events={gm_count}  tool_tokens={tupt}")

        if result["run_exception"]:
            print(f"    EXCEPTION: {result['run_exception']}")
        elif result["output_text"]:
            preview = result["output_text"][:200].replace("\n", " ")
            print(f"    Output preview: {preview}…")

    # Save P1-06 experiment log
    p1_06_log = {
        "experiment": "P1-06 TrendResearchAgent with garment context",
        "run_date": datetime.now().isoformat(),
        "agent": "TrendResearchAgent",
        "model": "gemini-3.5-flash-lite",
        "instruction_change": "P1-06: added {dress_analysis} input, garment-context paragraph, compatibility section in output",
        "dress_analysis_source": "P1-08 outputs (or run_01 fallback)",
        "pricing": PRICING,
        "total_api_calls": len(p1_06_results),
        "total_cost_usd": round(sum((r["cost_usd"] or 0) for r in p1_06_results), 6),
        "budget_ceiling_usd": BUDGET_CEILING_COMBINED,
        "results": [
            {k: v for k, v in r.items() if k not in ("output_text", "grounding_data")}
            for r in p1_06_results
        ],
    }
    (RESULTS_P1_06 / "experiment_log.json").write_text(
        json.dumps(p1_06_log, indent=2, ensure_ascii=False)
    )

    p1_06_total = p1_06_log["total_cost_usd"]
    print(f"\n  Phase 2 complete — {len(p1_06_results)}/{len(P1_06_CASES)} cases  ${p1_06_total:.5f}")
    print(f"  Results saved to: {RESULTS_P1_06}")

    _print_final_summary(p1_08_results, p1_06_results, total_cost)


def _print_final_summary(p1_08_results, p1_06_results, total_cost):
    print(f"\n  ══ Experiment Summary ══")
    print(f"  P1-08 calls completed : {len(p1_08_results)}/{len(P1_08_CASES)}")
    print(f"  P1-06 calls completed : {len(p1_06_results)}/{len(P1_06_CASES)}")
    print(f"  Total cost            : ${total_cost:.5f}")
    print(f"  Combined ceiling      : ${BUDGET_CEILING_COMBINED:.2f}")
    print()
    print("  Outputs:")
    print(f"    P1-08 results : tests/baseline/results/p1_08/")
    print(f"    P1-06 results : tests/baseline/results/p1_06/")
    print()
    print("  For each case, compare:")
    print("    output.txt          ← new P1-08/P1-06 output")
    print("    baseline_output.txt ← run_01 baseline")
    print("    grounding.json      ← P1-06 search queries and sources")


if __name__ == "__main__":
    main()
