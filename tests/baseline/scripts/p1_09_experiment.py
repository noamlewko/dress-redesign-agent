"""
P1-09 Controlled Experiment: Lightweight multi-direction concept exploration.

Runs production DesignCreatorAgent (P1-05 + P1-04 + P1-09 exploration step)
on 3 cases. No validator (budget = 21 total executions, 3 remain).

Evaluates:
1. Are 3 directions present, with [EXPLORATION] / [END EXPLORATION] markers?
2. Do the 3 directions genuinely differ in design strategy?
3. Does the canonical output contain zero references to Directions A/B/C?
4. Is the selected direction well-reasoned?

Control: P1-04 DesignCreatorAgent outputs (without exploration).

Usage:
  .venv/bin/python tests/baseline/scripts/p1_09_experiment.py [--dry-run]
"""
import argparse
import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

TEST_CASES_DIR   = PROJECT_ROOT / "tests" / "baseline" / "test_cases"
BASELINE_RESULTS = PROJECT_ROOT / "tests" / "baseline" / "results"
RESULTS_P1_08    = BASELINE_RESULTS / "p1_08"
RESULTS_P1_06    = BASELINE_RESULTS / "p1_06"
RESULTS_P1_09    = BASELINE_RESULTS / "p1_09"

MODEL = "gemini-2.5-flash"
PRICING = {
    "input_per_1m": 0.30, "output_per_1m": 2.50, "thinking_per_1m": 3.50,
    "source": "confirmed: $0.30/$2.50 per 1M from ai.google.dev/pricing.",
}
BUDGET_CHECKPOINT_USD = 0.15

P1_09_CASES = [
    {"case_id": "dev_01", "trend_source": "phase0_baseline"},
    {"case_id": "dev_03", "trend_source": "p1_06"},
    {"case_id": "dev_04", "trend_source": "p1_06"},
]


def _load_env() -> None:
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        import os
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip())


def _compute_cost(inp, out, think=0):
    return inp / 1e6 * PRICING["input_per_1m"] + out / 1e6 * PRICING["output_per_1m"] + think / 1e6 * PRICING["thinking_per_1m"]


def _format_prefs(prefs: dict) -> str:
    EXPOSURE = {"minimal": "minimal — covered and elegant", "moderate": "moderate — some skin", "bold": "bold — I love skin exposure"}
    skin, color = prefs.get("skin_exposure", ""), prefs.get("color", "keep original")
    return (f"Style: {prefs.get('style', '')}\nChange level: {prefs.get('change_level', '')}\n"
            f"Age: {prefs.get('age', '')}\nLength: {prefs.get('length', '')}\n"
            f"Occasion: {prefs.get('occasion', '')}\nSkin exposure preference: {EXPOSURE.get(skin, skin)}\n"
            f"Zipper location: {prefs.get('zipper_location', 'unknown')}\n"
            f"Color: {'keep original color' if color == 'keep original' else f'change color to: {color}'}")


def _load_upstream(case: dict) -> tuple:
    cid = case["case_id"]
    dress = (RESULTS_P1_08 / cid / "DressAnalyzerAgent" / "output.txt").read_text(encoding="utf-8").strip()
    if case["trend_source"] == "p1_06":
        trend = (RESULTS_P1_06 / cid / "TrendResearchAgent" / "output.txt").read_text(encoding="utf-8").strip()
    else:
        trend = (BASELINE_RESULTS / cid / "run_01" / "01_trend_insights_v1.txt").read_text(encoding="utf-8").strip()
    tc = json.loads((TEST_CASES_DIR / f"{cid}.json").read_text(encoding="utf-8"))
    prefs = _format_prefs(tc.get("user_preferences", {}))
    return dress, trend, prefs


def run_isolated(agent_name, model, instruction, output_key, state, label, dry_run=False):
    result = {"agent_name": agent_name, "label": label, "model": model, "dry_run": dry_run,
              "output_text": None, "input_tokens": None, "output_tokens": None,
              "thinking_tokens": None, "cost_usd": None, "latency_s": None, "run_exception": None}
    if dry_run:
        est_in = sum(len(str(v)) for v in state.values()) // 4 + len(instruction) // 4
        result.update(input_tokens=est_in, output_tokens=600, cost_usd=round(_compute_cost(est_in, 600), 6),
                      output_text=f"[dry_run: {agent_name}/{label}]")
        return result

    from google.adk.agents import Agent, SequentialAgent
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    agent = Agent(name=agent_name, model=model, instruction=instruction,
                  output_key=output_key, include_contents="none")
    pipeline = SequentialAgent(name=f"P1_09_{label}", description=f"P1-09 {label}", sub_agents=[agent])
    ss = InMemorySessionService()
    run_id = f"p1_09_{label}_{int(time.time())}"
    asyncio.run(ss.create_session(app_name="p1_09_experiment", user_id="evaluator", session_id=run_id, state=state))
    runner = Runner(agent=pipeline, session_service=ss, app_name="p1_09_experiment")
    msg = types.Content(role="user", parts=[types.Part(text="Process the design based on available inputs.")])

    inp = out = think = 0
    t0 = time.monotonic()
    try:
        for event in runner.run(user_id="evaluator", session_id=run_id, new_message=msg):
            if event.usage_metadata is not None:
                um = event.usage_metadata
                inp   += (getattr(um, "prompt_token_count", None)    or 0)
                out   += (getattr(um, "candidates_token_count", None) or 0)
                think += (getattr(um, "thoughts_token_count", None)   or 0)
    except Exception as exc:
        result["run_exception"] = str(exc)
        print(f"  ERROR {label}: {exc}")

    result["latency_s"] = round(time.monotonic() - t0, 2)
    try:
        session = asyncio.run(ss.get_session(app_name="p1_09_experiment", user_id="evaluator", session_id=run_id))
        if session:
            result["output_text"] = dict(session.state).get(output_key, "")
    except Exception as exc:
        result["run_exception"] = (result["run_exception"] or "") + f" | {exc}"

    if inp or out:
        result.update(input_tokens=inp, output_tokens=out, thinking_tokens=think or None,
                      cost_usd=round(_compute_cost(inp, out, think), 6))
    else:
        est_in = sum(len(str(v)) for v in state.values()) // 4 + len(instruction) // 4
        est_out = len(result.get("output_text") or "") // 4
        result.update(input_tokens=est_in, output_tokens=est_out,
                      cost_usd=round(_compute_cost(est_in, est_out), 6),
                      token_count_note="estimated from text length")
    return result


def _check_exploration(text: str) -> dict:
    """Structural check: exploration block present and separated from canonical output."""
    has_start  = "[EXPLORATION]" in text
    has_end    = "[END EXPLORATION]" in text
    has_a      = "Direction A" in text
    has_b      = "Direction B" in text
    has_c      = "Direction C" in text
    has_select = "SELECTED:" in text

    # Check canonical output (after [END EXPLORATION]) is clean
    canonical = ""
    if has_end:
        canonical = text.split("[END EXPLORATION]", 1)[-1]

    canon_leak = any(x in canonical for x in ["Direction A", "Direction B", "Direction C", "[EXPLORATION]"])
    return {
        "has_exploration_block": has_start and has_end,
        "has_three_directions": has_a and has_b and has_c,
        "has_selection_rationale": has_select,
        "canonical_output_clean": not canon_leak,
        "exploration_block_char_count": (text.find("[END EXPLORATION]") - text.find("[EXPLORATION]")) if has_start and has_end else 0,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    _load_env()

    from dress_agent.sub_agents.design_creator import design_creator as _creator
    creator_instr = _creator.instruction

    print("=" * 72)
    print("P1-09 Concept Exploration Experiment")
    print("=" * 72)
    print(f"Model: {MODEL}  |  Mode: {'DRY RUN' if args.dry_run else 'LIVE'}")
    print(f"Budget checkpoint: ${BUDGET_CHECKPOINT_USD:.2f}")
    print(f"Creator instruction: {len(creator_instr):,} chars (~{len(creator_instr)//4:,} tokens)")
    print(f"Cases: {', '.join(c['case_id'] for c in P1_09_CASES)}")
    print()

    for case in P1_09_CASES:
        cid = case["case_id"]
        p08 = (RESULTS_P1_08 / cid / "DressAnalyzerAgent" / "output.txt").exists()
        if case["trend_source"] == "p1_06":
            tr = (RESULTS_P1_06 / cid / "TrendResearchAgent" / "output.txt").exists()
        else:
            tr = (BASELINE_RESULTS / cid / "run_01" / "01_trend_insights_v1.txt").exists()
        print(f"  {cid}: dress_analysis={'✅' if p08 else '❌'} | trend={'✅' if tr else '❌'}")
        if not (p08 and tr):
            print("  ABORT: missing upstream inputs"); sys.exit(1)
    print()

    if not args.dry_run:
        confirm = input("Proceed with LIVE P1-09 experiment? (y/N): ").strip().lower()
        if confirm != "y":
            print("Aborted."); sys.exit(0)

    total_cost = 0.0
    log = {"experiment": "P1-09", "timestamp": datetime.now().isoformat(),
           "mode": "dry_run" if args.dry_run else "live", "model": MODEL, "pricing": PRICING,
           "total_cost_usd": 0.0, "budget_checkpoint_usd": BUDGET_CHECKPOINT_USD, "cases": []}

    for case in P1_09_CASES:
        cid = case["case_id"]
        print(f"\n── Case: {cid} ──")
        dress, trend, prefs = _load_upstream(case)

        if total_cost >= BUDGET_CHECKPOINT_USD:
            print(f"  BUDGET CHECKPOINT (${total_cost:.5f}). Stopping."); break

        creator_state = {"dress_analysis": dress, "trend_insights": trend, "user_preferences": prefs,
                         "current_year": str(datetime.now().year), "current_date": datetime.now().strftime("%Y-%m-%d")}

        print("  Running DesignCreatorAgent (P1-09 with exploration)...")
        cr = run_isolated("DesignCreatorAgent", MODEL, creator_instr, "design_concept",
                          dict(creator_state), f"creator_{cid}", dry_run=args.dry_run)
        total_cost += cr.get("cost_usd") or 0.0
        print(f"    {cr.get('input_tokens')}in + {cr.get('output_tokens')}out | ${cr.get('cost_usd'):.5f} | cumul: ${total_cost:.5f}")

        exploration_check = _check_exploration(cr.get("output_text") or "")
        print(f"    exploration_block={'✅' if exploration_check['has_exploration_block'] else '❌'} | "
              f"3_directions={'✅' if exploration_check['has_three_directions'] else '❌'} | "
              f"selection={'✅' if exploration_check['has_selection_rationale'] else '❌'} | "
              f"canonical_clean={'✅' if exploration_check['canonical_output_clean'] else '❌ LEAK'}")

        out_dir = RESULTS_P1_09 / cid
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "creator_output.txt").write_text(cr.get("output_text") or "", encoding="utf-8")
        (out_dir / "meta.json").write_text(json.dumps({
            "case_id": cid, "timestamp": datetime.now().isoformat(),
            "creator": {k: v for k, v in cr.items() if k != "output_text"},
            "exploration_check": exploration_check,
        }, indent=2, ensure_ascii=False), encoding="utf-8")
        log["cases"].append({"case_id": cid,
                             "creator": {k: v for k, v in cr.items() if k != "output_text"},
                             "exploration_check": exploration_check})

    log["total_cost_usd"] = round(total_cost, 6)
    RESULTS_P1_09.mkdir(parents=True, exist_ok=True)
    (RESULTS_P1_09 / "experiment_log.json").write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n{'=' * 72}")
    print(f"P1-09 COMPLETE  |  total cost: ${total_cost:.5f}")
    print(f"Results: {RESULTS_P1_09}")


if __name__ == "__main__":
    main()
