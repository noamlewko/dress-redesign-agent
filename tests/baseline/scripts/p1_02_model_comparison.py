"""
P1-02 Controlled Model Comparison Experiment.

Compares gemini-3.5-flash-lite (baseline/production) against gemini-2.5-flash (candidate)
on three agents in isolated single-agent runs using identical inputs and prompts.

NO production code is modified. Agent objects are created in-memory using
the same instruction strings as production, with only the model parameter swapped.

Test inputs (7 total):
  DressAnalyzerAgent:   dev_01, dev_04
  DesignCreatorAgent:   dev_01, dev_03, dev_04
  SeamstressGuideAgent: dev_05b, dev_06

Each input is run with both models → 14 API calls total.

Usage:
    python tests/baseline/scripts/p1_02_model_comparison.py [--dry-run]

Outputs:
    tests/baseline/results/p1_02/<case_id>/<agent>/<model>/output.txt
    tests/baseline/results/p1_02/experiment_log.json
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

BASELINE_MODEL = "gemini-3.5-flash-lite"
CANDIDATE_MODEL = "gemini-2.5-flash"
PRICING = {
    "gemini-3.5-flash-lite": {"input_per_1m": 0.30, "output_per_1m": 2.50,
                               "source": "confirmed upper-bound from cost_tracker.py"},
    "gemini-2.5-flash":       {"input_per_1m": 0.30, "output_per_1m": 2.50,
                               "source": "confirmed — ai.google.dev/pricing"},
}

TEST_CASES = [
    # DressAnalyzerAgent — vision model, needs image in user message
    # dev_04: confirmed sheath/column misidentified as A-line in baseline
    # dev_01: control case with known Formula A result
    {"agent": "DressAnalyzerAgent", "case_id": "dev_04", "image": "dev_04.jpg",
     "note": "confirmed analysis error — sheath/column vs A-line"},
    {"agent": "DressAnalyzerAgent", "case_id": "dev_01", "image": "dev_01.jpg",
     "note": "control case — Formula A vintage/lace"},

    # DesignCreatorAgent — text-only, uses baseline dress_analysis + trend_insights
    # dev_01: vintage formula rigidity case
    # dev_03: geometric print disappears case
    # dev_04: minimalist + radical creative tension
    {"agent": "DesignCreatorAgent", "case_id": "dev_01",
     "note": "vintage formula rigidity — baseline applies Formula A"},
    {"agent": "DesignCreatorAgent", "case_id": "dev_03",
     "note": "baseline loses geometric print — garment-specific reasoning test"},
    {"agent": "DesignCreatorAgent", "case_id": "dev_04",
     "note": "minimalist + radical — creative tension"},

    # SeamstressGuideAgent — text-only, scope explosion cases
    # dev_05b: light change → 19.5h reconstruction in baseline
    # dev_06: light change → 39h new-build in baseline
    {"agent": "SeamstressGuideAgent", "case_id": "dev_05b", "image": "dev_05ab.jpg",
     "note": "scope explosion: light change → 19.5h in baseline"},
    {"agent": "SeamstressGuideAgent", "case_id": "dev_06", "image": "dev_06.jpg",
     "note": "scope explosion: light change → 39h in baseline"},
]

# State keys each agent reads from session state
AGENT_STATE_KEYS = {
    "DressAnalyzerAgent":   ["user_preferences", "current_date", "current_year"],
    "DesignCreatorAgent":   ["current_year", "dress_analysis", "trend_insights", "user_preferences"],
    "SeamstressGuideAgent": ["dress_analysis", "final_design_concept",
                             "sketch_validation_status", "user_preferences"],
}

# Output key written by each agent to session state
AGENT_OUTPUT_KEY = {
    "DressAnalyzerAgent":   "dress_analysis",
    "DesignCreatorAgent":   "design_concept",
    "SeamstressGuideAgent": "seamstress_guide",
}

RESULTS_DIR = PROJECT_ROOT / "tests" / "baseline" / "results" / "p1_02"
BASELINE_RESULTS = PROJECT_ROOT / "tests" / "baseline" / "results"
IMAGES_DIR = PROJECT_ROOT / "tests" / "baseline" / "images"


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


def _approx_tokens(text: str) -> int:
    return len(text) // 4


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


def _make_model_safe_name(model: str) -> str:
    return model.replace("/", "_").replace(".", "_").replace(":", "_").replace("-", "_")


# ---------------------------------------------------------------------------
# Model availability verification (free metadata call, no tokens consumed)
# ---------------------------------------------------------------------------

def verify_models(dry_run: bool = False) -> dict:
    """Check both models are listed in the genai API. Returns verification report."""
    if dry_run:
        return {"verified": True, "note": "dry_run — skipped API verification", "models": {}}

    _load_env()
    from google import genai

    client = genai.Client()
    available = {}
    errors = {}

    for model_id in [BASELINE_MODEL, CANDIDATE_MODEL]:
        try:
            # get_model is a free metadata call — no tokens consumed
            info = client.models.get(model=f"models/{model_id}")
            available[model_id] = {
                "found": True,
                "name": getattr(info, "name", model_id),
                "display_name": getattr(info, "display_name", ""),
            }
        except Exception as exc:
            errors[model_id] = str(exc)
            available[model_id] = {"found": False, "error": str(exc)}

    return {
        "verified": all(v.get("found") for v in available.values()),
        "models": available,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Single-agent runner
# ---------------------------------------------------------------------------

def run_single_agent(agent_name: str, model: str, case_id: str,
                     dry_run: bool = False) -> dict:
    """Run one agent with one model on one case. Returns result dict."""
    from google.adk.agents import Agent, SequentialAgent
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google import genai
    from google.genai import types

    # -- Load prior state ---------------------------------------------------
    prior_state = _load_prior_state(case_id)

    # -- Build initial state: only keys this agent reads from state ----------
    needed_keys = AGENT_STATE_KEYS[agent_name]
    initial_state = {k: prior_state[k] for k in needed_keys if k in prior_state}

    # Inject fallback for sketch_validation_status if missing
    if agent_name == "SeamstressGuideAgent" and "sketch_validation_status" not in initial_state:
        initial_state["sketch_validation_status"] = prior_state.get("sketch_validation_status", "passed")

    # Ensure current_year is present for DesignCreatorAgent
    if "current_year" in needed_keys and "current_year" not in initial_state:
        initial_state["current_year"] = str(datetime.now().year)

    output_key = AGENT_OUTPUT_KEY[agent_name]

    # -- Get production instruction string (no model change to production) --
    if agent_name == "DressAnalyzerAgent":
        from dress_agent.sub_agents.dress_analyzer import dress_analyzer as _prod
        instruction = _prod.instruction
        include_contents = _prod.include_contents  # 'default' — receives full conv history
        tools = getattr(_prod, "tools", None) or []
    elif agent_name == "DesignCreatorAgent":
        from dress_agent.sub_agents.design_creator import design_creator as _prod
        instruction = _prod.instruction
        include_contents = "none"
        tools = []
    elif agent_name == "SeamstressGuideAgent":
        from dress_agent.sub_agents.seamstress_guide import seamstress_guide as _prod
        instruction = _prod.instruction
        include_contents = "none"
        tools = []
    else:
        raise ValueError(f"Unknown agent: {agent_name}")

    result = {
        "agent": agent_name,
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
    }

    if dry_run:
        result["output_text"] = "[dry_run — no API call]"
        return result

    # -- Build new Agent with the specified model (does NOT modify production) --
    # Agent is created fresh in memory; production files unchanged.
    agent_kwargs = dict(
        name=agent_name,
        model=model,
        description=f"P1-02 experiment: {agent_name} with {model}",
        output_key=output_key,
        instruction=instruction,
        include_contents=include_contents,
    )
    if tools:
        agent_kwargs["tools"] = tools

    test_agent = Agent(**agent_kwargs)
    pipeline = SequentialAgent(
        name=f"P1_02_{agent_name}_{_make_model_safe_name(model)}",
        description="P1-02 isolated single-agent run",
        sub_agents=[test_agent],
    )

    # -- Build user message -------------------------------------------------
    # DressAnalyzerAgent: image + preferences (include_contents='default')
    # Others: preferences text only (include_contents='none' ignores it anyway)
    test_case = next((tc for tc in TEST_CASES if tc["agent"] == agent_name and tc["case_id"] == case_id), {})
    image_filename = test_case.get("image")

    if image_filename:
        image_path = IMAGES_DIR / image_filename
        image_bytes = image_path.read_bytes()
        mime = "image/jpeg"
        if image_filename.endswith(".png"): mime = "image/png"
        elif image_filename.endswith(".webp"): mime = "image/webp"
        new_message = types.Content(
            role="user",
            parts=[
                types.Part(inline_data=types.Blob(mime_type=mime, data=image_bytes)),
                types.Part(text=initial_state.get("user_preferences", "")),
            ],
        )
    else:
        new_message = types.Content(
            role="user",
            parts=[types.Part(text=initial_state.get("user_preferences", ""))],
        )

    # -- Run ----------------------------------------------------------------
    session_service = InMemorySessionService()
    run_id = f"p1_02_{agent_name}_{case_id}_{_make_model_safe_name(model)}"

    asyncio.run(session_service.create_session(
        app_name="p1_02_experiment",
        user_id="evaluator",
        session_id=run_id,
        state=initial_state,
    ))

    runner = Runner(agent=pipeline, session_service=session_service, app_name="p1_02_experiment")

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

    # -- Read output from session state ------------------------------------
    try:
        session = asyncio.run(session_service.get_session(
            app_name="p1_02_experiment", user_id="evaluator", session_id=run_id,
        ))
        if session:
            final_state = dict(session.state)
            result["output_text"] = final_state.get(output_key, "")
    except Exception as exc:
        result["run_exception"] = (result["run_exception"] or "") + f" | state_read: {exc}"

    # -- Token counts and cost --------------------------------------------
    if input_tokens or output_tokens:
        result["input_tokens"] = input_tokens
        result["output_tokens"] = output_tokens
        result["total_tokens"] = input_tokens + output_tokens
        result["cost_usd"] = _compute_cost(input_tokens, output_tokens, model)
    else:
        # Fallback: estimate from output length
        estimated_input = sum(_approx_tokens(str(v)) for v in initial_state.values()) + \
                          _approx_tokens(instruction)
        estimated_output = _approx_tokens(result["output_text"] or "")
        result["input_tokens"] = estimated_input
        result["output_tokens"] = estimated_output
        result["total_tokens"] = estimated_input + estimated_output
        result["cost_usd"] = _compute_cost(estimated_input, estimated_output, model)
        result["token_count_note"] = "estimated from text length — usage_metadata not available from ADK events"

    return result


# ---------------------------------------------------------------------------
# Save outputs
# ---------------------------------------------------------------------------

def save_result(result: dict) -> None:
    agent = result["agent"]
    case_id = result["case_id"]
    model_safe = _make_model_safe_name(result["model"])

    out_dir = RESULTS_DIR / case_id / agent / model_safe
    out_dir.mkdir(parents=True, exist_ok=True)

    if result["output_text"]:
        (out_dir / "output.txt").write_text(result["output_text"], encoding="utf-8")

    meta = {k: v for k, v in result.items() if k != "output_text"}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="P1-02 controlled model comparison experiment.",
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="Print plan without making API calls.")
    parser.add_argument("--no-confirm", action="store_true",
                        help="Skip confirmation prompt.")
    args = parser.parse_args()

    _load_env()

    print("\n╔══════════════════════════════════════════════════════════════╗")
    print("║           P1-02 — Model Comparison Experiment                ║")
    print("╚══════════════════════════════════════════════════════════════╝\n")
    print(f"  Baseline model : {BASELINE_MODEL}  (${PRICING[BASELINE_MODEL]['input_per_1m']:.2f}/${PRICING[BASELINE_MODEL]['output_per_1m']:.2f} per 1M in/out)")
    print(f"  Candidate model: {CANDIDATE_MODEL}  (${PRICING[CANDIDATE_MODEL]['input_per_1m']:.2f}/${PRICING[CANDIDATE_MODEL]['output_per_1m']:.2f} per 1M in/out)")
    print(f"  Test cases     : {len(TEST_CASES)} inputs × 2 models = {len(TEST_CASES) * 2} API calls")
    print(f"  Budget ceiling : $0.10")
    print(f"  Estimated cost : ~$0.035")
    print(f"  Results dir    : {RESULTS_DIR}")
    print()

    # Print plan
    print("  Test plan:")
    for tc in TEST_CASES:
        print(f"    {tc['agent'][:20]:20s}  {tc['case_id']:8s}  {tc['note'][:55]}")

    print()

    # Model verification
    if not args.dry_run:
        print("  Verifying model availability...")
        verification = verify_models(dry_run=False)
        for model_id, info in verification["models"].items():
            status = "✓" if info.get("found") else "✗"
            detail = info.get("display_name") or info.get("error", "")
            print(f"    {status} {model_id}: {detail}")
        if not verification["verified"]:
            print("\n  ERROR: One or more models not available. Cannot proceed.")
            for model_id, info in verification["models"].items():
                if not info.get("found"):
                    print(f"    Missing: {model_id} — {info.get('error')}")
            sys.exit(1)
        print()

    if args.dry_run:
        print("  DRY RUN — no API calls will be made.")
        for tc in TEST_CASES:
            for model in [BASELINE_MODEL, CANDIDATE_MODEL]:
                result = run_single_agent(tc["agent"], model, tc["case_id"], dry_run=True)
                print(f"    [dry_run] {result['agent']} / {result['case_id']} / {result['model']}")
        print("\n  Dry run complete. Exiting.")
        return

    if not args.no_confirm:
        confirm = input("  Proceed with live API calls (~$0.035)? [y/N] ").strip().lower()
        if confirm != "y":
            print("  Aborted.")
            return

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    all_results = []
    total_cost = 0.0
    budget_ceiling = 0.10

    print(f"\n  Running {len(TEST_CASES) * 2} agent calls...\n")

    for tc in TEST_CASES:
        for model in [BASELINE_MODEL, CANDIDATE_MODEL]:
            label = f"{tc['agent'][:22]:22s} / {tc['case_id']:8s} / {model}"
            print(f"  → {label}", end="", flush=True)

            # Budget checkpoint
            if total_cost >= budget_ceiling:
                print(f"\n\n  BUDGET CEILING REACHED (${total_cost:.4f} ≥ ${budget_ceiling}). Stopping.")
                break

            result = run_single_agent(tc["agent"], model, tc["case_id"], dry_run=False)
            save_result(result)
            all_results.append(result)

            cost = result["cost_usd"] or 0
            total_cost += cost
            status = "✓" if not result["run_exception"] else "✗"
            output_len = len(result["output_text"] or "") // 4
            print(f"  {status}  {result['latency_s']}s  in={result['input_tokens']} out={result['output_tokens']}  ${cost:.5f}  cumul=${total_cost:.4f}")

            if result["run_exception"]:
                print(f"      EXCEPTION: {result['run_exception']}")

            if total_cost >= budget_ceiling:
                print(f"\n  BUDGET CEILING REACHED (${total_cost:.4f}). Stopping.")
                break

    # -- Experiment log ---------------------------------------------------
    experiment_log = {
        "experiment": "P1-02 model comparison",
        "run_date": datetime.now().isoformat(),
        "baseline_model": BASELINE_MODEL,
        "candidate_model": CANDIDATE_MODEL,
        "pricing": PRICING,
        "total_api_calls": len(all_results),
        "total_cost_usd": round(total_cost, 6),
        "budget_ceiling_usd": budget_ceiling,
        "results": [
            {k: v for k, v in r.items() if k != "output_text"}
            for r in all_results
        ],
    }
    log_path = RESULTS_DIR / "experiment_log.json"
    log_path.write_text(json.dumps(experiment_log, indent=2, ensure_ascii=False))

    print(f"\n  ══ Summary ══")
    print(f"  Total calls completed : {len(all_results)}")
    print(f"  Total cost            : ${total_cost:.5f}")
    print(f"  Budget ceiling        : ${budget_ceiling:.2f}")
    print(f"  Results saved to      : {RESULTS_DIR}")
    print(f"  Experiment log        : {log_path.name}")
    print()
    print("  Outputs per agent/case/model saved to:")
    print("    tests/baseline/results/p1_02/<case_id>/<agent>/<model>/output.txt")
    print()
    print("  Next step: review output files and prepare comparative evaluation.")


if __name__ == "__main__":
    main()
