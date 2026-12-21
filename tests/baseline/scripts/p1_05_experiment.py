"""
P1-05 Controlled Experiment: Material compatibility intelligence.

Stage A — Validator A/B: Run OLD validator (7 checks) vs NEW validator (8 checks)
  on P1-03 design concepts. Observes what CHECK 8 adds to real design concepts.
  3 cases × 2 runs = 6 agent executions.

Stage B — Creator + Validator: Run NEW DesignCreatorAgent (enhanced material section)
  through NEW validator. Compares P1-05b creator vs P1-03 control.
  3 cases × (1 creator + 1 validator) = 6 agent executions.

Total: 12 agent executions.

Control basis:
  - Stage A control:  P1-03 new_output.txt (design_concept before CHECK 8)
  - Stage B control:  P1-05a new validator output on P1-03 concepts (computed in Stage A)

Usage:
  .venv/bin/python tests/baseline/scripts/p1_05_experiment.py [--dry-run]
  .venv/bin/python tests/baseline/scripts/p1_05_experiment.py --stage a [--dry-run]
  .venv/bin/python tests/baseline/scripts/p1_05_experiment.py --stage b [--dry-run]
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

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TEST_CASES_DIR   = PROJECT_ROOT / "tests" / "baseline" / "test_cases"
BASELINE_RESULTS = PROJECT_ROOT / "tests" / "baseline" / "results"
RESULTS_P1_08    = BASELINE_RESULTS / "p1_08"
RESULTS_P1_06    = BASELINE_RESULTS / "p1_06"
RESULTS_P1_03    = BASELINE_RESULTS / "p1_03"
RESULTS_P1_05    = BASELINE_RESULTS / "p1_05"

MODEL = "gemini-2.5-flash"

PRICING = {
    "input_per_1m":    0.30,
    "output_per_1m":   2.50,
    "thinking_per_1m": 3.50,
    "source": (
        "confirmed: $0.30/$2.50 per 1M from ai.google.dev/pricing. "
        "thinking_per_1m $3.50 assumed from published docs — unverified against billing console."
    ),
}

BUDGET_CHECKPOINT_USD = 0.15

P1_05_CASES = [
    {
        "case_id": "dev_01",
        "trend_source": "phase0_baseline",
        "fabric_status": "inferred — 'visually consistent with pleated wool' (unverified from photo alone)",
    },
    {
        "case_id": "dev_03",
        "trend_source": "p1_06",
        "fabric_status": "inferred — 'visual observation suggests jersey knit' (not laboratory verified)",
    },
    {
        "case_id": "dev_04",
        "trend_source": "p1_06",
        "fabric_status": "inferred — 'beige crepe per museum metadata' (not independently verified from photo)",
    },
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


def _compute_cost(input_tokens: int, output_tokens: int, thinking_tokens: int = 0) -> float:
    cost = (input_tokens / 1_000_000 * PRICING["input_per_1m"] +
            output_tokens / 1_000_000 * PRICING["output_per_1m"])
    if thinking_tokens:
        cost += thinking_tokens / 1_000_000 * PRICING["thinking_per_1m"]
    return cost


def _format_preferences(prefs: dict) -> str:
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


# ---------------------------------------------------------------------------
# Upstream input loaders
# ---------------------------------------------------------------------------

def _load_upstream(case: dict) -> tuple:
    """Returns (dress_analysis, trend_insights, user_preferences_str, design_concept)."""
    cid = case["case_id"]

    dress_path = RESULTS_P1_08 / cid / "DressAnalyzerAgent" / "output.txt"
    if not dress_path.exists():
        raise FileNotFoundError(f"P1-08 dress analysis missing: {dress_path}")
    dress_analysis = dress_path.read_text(encoding="utf-8").strip()

    if case["trend_source"] == "p1_06":
        trend_path = RESULTS_P1_06 / cid / "TrendResearchAgent" / "output.txt"
    else:
        trend_path = BASELINE_RESULTS / cid / "run_01" / "01_trend_insights_v1.txt"
    if not trend_path.exists():
        raise FileNotFoundError(f"Trend insights missing: {trend_path}")
    trend_insights = trend_path.read_text(encoding="utf-8").strip()

    tc = json.loads((TEST_CASES_DIR / f"{cid}.json").read_text(encoding="utf-8"))
    user_preferences = _format_preferences(tc.get("user_preferences", {}))

    # P1-03 design concept (control for Stage A; control creator for Stage B)
    p103_path = RESULTS_P1_03 / cid / "DesignCreatorAgent" / "new_output.txt"
    if not p103_path.exists():
        raise FileNotFoundError(f"P1-03 design concept missing: {p103_path}")
    p103_design_concept = p103_path.read_text(encoding="utf-8").strip()

    return dress_analysis, trend_insights, user_preferences, p103_design_concept


# ---------------------------------------------------------------------------
# OLD validator instruction (pre-P1-05 / 7 checks only)
# Extracted from production design_validator.py before CHECK 8 was added.
# ---------------------------------------------------------------------------

def _get_old_validator_instruction() -> str:
    """Return the validator instruction without CHECK 8.
    Strips the CHECK 8 block from the current production instruction."""
    from dress_agent.sub_agents.design_validator import design_validator as _prod_validator
    instr = _prod_validator.instruction
    # Remove CHECK 8 block: everything between "**CHECK 8 — Material and alteration"
    # and the closing "---\n\n**OUTPUT FORMAT:**"
    # The old instruction had "7 checks" and went straight to OUTPUT FORMAT after CHECK 7.
    check8_start = "\n---\n\n**CHECK 8 — Material and alteration compatibility:**"
    output_format_marker = "\n---\n\n**OUTPUT FORMAT:**"
    if check8_start in instr and output_format_marker in instr:
        before_check8 = instr[:instr.index(check8_start)]
        output_format_part = instr[instr.index(output_format_marker):]
        old_instr = (before_check8 + output_format_part)
        # Also update the check count references
        old_instr = old_instr.replace("8 checks (change level,", "7 checks (change level,")
        old_instr = old_instr.replace(
            "structural feasibility, sewing achievability, form compliance, image-prompt\n"
            "consistency, cross-section coherence, transformation-plan consistency, and\n"
            "material/alteration compatibility)",
            "structural feasibility, sewing achievability, form compliance, image-prompt\nconsistency, "
            "cross-section coherence, and transformation-plan consistency)"
        )
        old_instr = old_instr.replace("Run all 8 checks below.", "Run all 7 checks below.")
        return old_instr
    raise RuntimeError("Could not extract old validator instruction — CHECK 8 markers not found")


# ---------------------------------------------------------------------------
# Core runner — single agent in isolation
# ---------------------------------------------------------------------------

def run_agent_isolated(
    agent_name: str,
    model: str,
    instruction: str,
    output_key: str,
    initial_state: dict,
    label: str,
    dry_run: bool = False,
) -> dict:
    """Run a single agent in isolation and return result dict."""
    result = {
        "agent_name": agent_name,
        "label": label,
        "model": model,
        "dry_run": dry_run,
        "output_text": None,
        "input_tokens": None,
        "output_tokens": None,
        "thinking_tokens": None,
        "cost_usd": None,
        "latency_s": None,
        "run_exception": None,
    }

    if dry_run:
        total_chars = sum(len(str(v)) for v in initial_state.values()) + len(instruction)
        est_in = total_chars // 4
        est_out = 500
        result["input_tokens"] = est_in
        result["output_tokens"] = est_out
        result["cost_usd"] = round(_compute_cost(est_in, est_out), 6)
        result["output_text"] = f"[dry_run — no API call: {agent_name}/{label}]"
        return result

    from google.adk.agents import Agent, SequentialAgent
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    test_agent = Agent(
        name=agent_name,
        model=model,
        instruction=instruction,
        output_key=output_key,
        include_contents="none",
    )
    pipeline = SequentialAgent(
        name=f"P1_05_{agent_name}_{label}",
        description=f"P1-05 isolated {agent_name} — {label}",
        sub_agents=[test_agent],
    )

    session_service = InMemorySessionService()
    run_id = f"p1_05_{agent_name}_{label}_{int(time.time())}"

    asyncio.run(session_service.create_session(
        app_name="p1_05_experiment",
        user_id="evaluator",
        session_id=run_id,
        state=initial_state,
    ))

    runner = Runner(agent=pipeline, session_service=session_service, app_name="p1_05_experiment")
    new_message = types.Content(
        role="user",
        parts=[types.Part(text="Process the design based on available inputs.")],
    )

    input_tokens = output_tokens = thinking_tokens = 0
    t0 = time.monotonic()

    try:
        for event in runner.run(user_id="evaluator", session_id=run_id, new_message=new_message):
            if event.usage_metadata is not None:
                um = event.usage_metadata
                input_tokens   += (getattr(um, "prompt_token_count", None)    or 0)
                output_tokens  += (getattr(um, "candidates_token_count", None) or 0)
                thinking_tokens += (getattr(um, "thoughts_token_count", None) or 0)
    except Exception as exc:
        result["run_exception"] = str(exc)
        print(f"  ERROR {agent_name}/{label}: {exc}")

    result["latency_s"] = round(time.monotonic() - t0, 2)

    try:
        session = asyncio.run(session_service.get_session(
            app_name="p1_05_experiment", user_id="evaluator", session_id=run_id,
        ))
        if session:
            result["output_text"] = dict(session.state).get(output_key, "")
    except Exception as exc:
        result["run_exception"] = (result["run_exception"] or "") + f" | state_read: {exc}"

    if input_tokens or output_tokens:
        result["input_tokens"]    = input_tokens
        result["output_tokens"]   = output_tokens
        result["thinking_tokens"] = thinking_tokens or None
        result["cost_usd"]        = round(_compute_cost(input_tokens, output_tokens, thinking_tokens), 6)
    else:
        est_in = sum(len(str(v)) for v in initial_state.values()) // 4 + len(instruction) // 4
        est_out = len(result.get("output_text") or "") // 4
        result["input_tokens"]  = est_in
        result["output_tokens"] = est_out
        result["cost_usd"]      = round(_compute_cost(est_in, est_out), 6)
        result["token_count_note"] = "estimated from text length — usage_metadata not available"

    return result


# ---------------------------------------------------------------------------
# Save helpers
# ---------------------------------------------------------------------------

def _save_stage_a(case_id: str, old_result: dict, new_result: dict) -> None:
    out_dir = RESULTS_P1_05 / case_id / "DesignValidatorAgent"
    out_dir.mkdir(parents=True, exist_ok=True)
    if old_result.get("output_text"):
        (out_dir / "old_output.txt").write_text(old_result["output_text"], encoding="utf-8")
    if new_result.get("output_text"):
        (out_dir / "new_output_stage_a.txt").write_text(new_result["output_text"], encoding="utf-8")
    meta = {
        "stage": "a",
        "case_id": case_id,
        "timestamp": datetime.now().isoformat(),
        "model": MODEL,
        "pricing": PRICING,
        "old": {k: v for k, v in old_result.items() if k != "output_text"},
        "new": {k: v for k, v in new_result.items() if k != "output_text"},
    }
    (out_dir / "meta_stage_a.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def _save_stage_b(case_id: str, creator_result: dict, validator_result: dict) -> None:
    out_dir = RESULTS_P1_05 / case_id
    out_dir.mkdir(parents=True, exist_ok=True)

    creator_dir = out_dir / "DesignCreatorAgent"
    creator_dir.mkdir(exist_ok=True)
    if creator_result.get("output_text"):
        (creator_dir / "new_output.txt").write_text(creator_result["output_text"], encoding="utf-8")
    creator_meta = {
        "stage": "b_creator",
        "case_id": case_id,
        "timestamp": datetime.now().isoformat(),
        **{k: v for k, v in creator_result.items() if k != "output_text"},
    }
    (creator_dir / "meta.json").write_text(
        json.dumps(creator_meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    validator_dir = out_dir / "DesignValidatorAgent"
    validator_dir.mkdir(exist_ok=True)
    if validator_result.get("output_text"):
        (validator_dir / "new_output_stage_b.txt").write_text(
            validator_result["output_text"], encoding="utf-8"
        )
    validator_meta = {
        "stage": "b_validator",
        "case_id": case_id,
        "timestamp": datetime.now().isoformat(),
        **{k: v for k, v in validator_result.items() if k != "output_text"},
    }
    (validator_dir / "meta_stage_b.json").write_text(
        json.dumps(validator_meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="P1-05 material compatibility experiment")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--stage", choices=["a", "b", "both"], default="both",
                        help="Stage A: validator A/B; Stage B: new creator + validator")
    args = parser.parse_args()

    _load_env()

    from dress_agent.sub_agents.design_creator import design_creator as _prod_creator
    from dress_agent.sub_agents.design_validator import design_validator as _prod_validator

    new_creator_instruction   = _prod_creator.instruction
    new_validator_instruction = _prod_validator.instruction
    old_validator_instruction = _get_old_validator_instruction()

    print("=" * 72)
    print("P1-05 Material Compatibility Experiment")
    print("=" * 72)
    print(f"Model:  {MODEL}")
    print(f"Mode:   {'DRY RUN' if args.dry_run else 'LIVE'}")
    print(f"Stage:  {args.stage}")
    print(f"Budget checkpoint: ${BUDGET_CHECKPOINT_USD:.2f}")
    print()

    # Verify upstream inputs
    print("── Verifying upstream inputs ──")
    for case in P1_05_CASES:
        cid = case["case_id"]
        p08_ok  = (RESULTS_P1_08 / cid / "DressAnalyzerAgent" / "output.txt").exists()
        p103_ok = (RESULTS_P1_03 / cid / "DesignCreatorAgent" / "new_output.txt").exists()
        if case["trend_source"] == "p1_06":
            tr_ok = (RESULTS_P1_06 / cid / "TrendResearchAgent" / "output.txt").exists()
        else:
            tr_ok = (BASELINE_RESULTS / cid / "run_01" / "01_trend_insights_v1.txt").exists()
        print(f"  {cid}: dress_analysis={'✅ P1-08' if p08_ok else '❌ MISSING'} | "
              f"trend={'✅' if tr_ok else '❌'} | "
              f"P1-03_concept={'✅' if p103_ok else '❌'} | "
              f"fabric: {case['fabric_status'][:55]}...")
        if not (p08_ok and tr_ok and p103_ok):
            print("  ABORT: missing upstream inputs"); sys.exit(1)
    print()

    # Pre-run cost estimate
    runs_a = len(P1_05_CASES) * 2 if args.stage in ("a", "both") else 0
    runs_b = len(P1_05_CASES) * 2 if args.stage in ("b", "both") else 0
    validator_in_chars  = len(new_validator_instruction) + 3500 + 1200 + 300
    creator_in_chars    = len(new_creator_instruction)   + 3500 + 2800 + 300
    est_input_tokens  = (runs_a * validator_in_chars + runs_b * (creator_in_chars + validator_in_chars)) // 4
    est_output_tokens = (runs_a * 800 + runs_b * 1200)
    est_cost_low  = _compute_cost(est_input_tokens, est_output_tokens, 0)
    est_cost_high = _compute_cost(est_input_tokens, est_output_tokens, (runs_a + runs_b) * 1500)
    print(f"── Pre-run cost estimate ──")
    print(f"  Stage A runs: {runs_a}  Stage B runs: {runs_b}  Total agent executions: {runs_a + runs_b}")
    print(f"  Est. input tokens:   ~{est_input_tokens:,}")
    print(f"  Est. output tokens:  ~{est_output_tokens:,}")
    print(f"  Est. cost range:     ${est_cost_low:.4f} – ${est_cost_high:.4f}")
    print(f"  Budget checkpoint:   ${BUDGET_CHECKPOINT_USD:.2f}")
    print()

    if not args.dry_run:
        confirm = input("Proceed with LIVE experiment? (y/N): ").strip().lower()
        if confirm != "y":
            print("Aborted."); sys.exit(0)

    total_cost = 0.0
    experiment_log = {
        "experiment": "P1-05",
        "timestamp": datetime.now().isoformat(),
        "mode": "dry_run" if args.dry_run else "live",
        "model": MODEL,
        "pricing": PRICING,
        "total_cost_usd": 0.0,
        "budget_checkpoint_usd": BUDGET_CHECKPOINT_USD,
        "cases": [],
        "fabric_status_notes": {c["case_id"]: c["fabric_status"] for c in P1_05_CASES},
    }

    # =========================================================================
    # STAGE A — Validator A/B on P1-03 design concepts
    # =========================================================================
    if args.stage in ("a", "both"):
        print("\n" + "=" * 72)
        print("STAGE A — Validator A/B: OLD (7 checks) vs NEW (8 checks with CHECK 8)")
        print("=" * 72)

        for case in P1_05_CASES:
            cid = case["case_id"]
            print(f"\n── Case: {cid} ──")
            dress_analysis, trend_insights, user_preferences, p103_design = _load_upstream(case)
            print(f"  P1-03 design concept: {len(p103_design)} chars")

            if total_cost >= BUDGET_CHECKPOINT_USD:
                print(f"  BUDGET CHECKPOINT REACHED (${total_cost:.5f}). Stopping."); break

            # Initial state for the validator
            validator_state = {
                "dress_analysis": dress_analysis,
                "design_concept": p103_design,
                "user_preferences": user_preferences,
                "current_year": str(datetime.now().year),
                "current_date": datetime.now().strftime("%Y-%m-%d"),
            }

            # Run OLD validator (7 checks)
            print("  Running OLD validator (7 checks)...")
            old_result = run_agent_isolated(
                agent_name="DesignValidatorAgent",
                model=MODEL,
                instruction=old_validator_instruction,
                output_key="final_design_concept",
                initial_state=dict(validator_state),
                label=f"old_{cid}",
                dry_run=args.dry_run,
            )
            cost = old_result.get("cost_usd") or 0.0
            total_cost += cost
            print(f"    tokens: {old_result.get('input_tokens')}in + {old_result.get('output_tokens')}out | "
                  f"cost: ${cost:.5f} | latency: {old_result.get('latency_s')}s | cumul: ${total_cost:.5f}")

            if total_cost >= BUDGET_CHECKPOINT_USD:
                print(f"  BUDGET CHECKPOINT after old validator ({cid}). Stopping."); break

            # Run NEW validator (8 checks)
            print("  Running NEW validator (8 checks with CHECK 8)...")
            new_result = run_agent_isolated(
                agent_name="DesignValidatorAgent",
                model=MODEL,
                instruction=new_validator_instruction,
                output_key="final_design_concept",
                initial_state=dict(validator_state),
                label=f"new_{cid}",
                dry_run=args.dry_run,
            )
            cost = new_result.get("cost_usd") or 0.0
            total_cost += cost
            print(f"    tokens: {new_result.get('input_tokens')}in + {new_result.get('output_tokens')}out | "
                  f"cost: ${cost:.5f} | latency: {new_result.get('latency_s')}s | cumul: ${total_cost:.5f}")

            _save_stage_a(cid, old_result, new_result)
            experiment_log["cases"].append({
                "case_id": cid, "stage": "a",
                "old_validator": {k: v for k, v in old_result.items() if k != "output_text"},
                "new_validator": {k: v for k, v in new_result.items() if k != "output_text"},
            })

    # =========================================================================
    # STAGE B — New creator (enhanced material section) → new validator
    # =========================================================================
    if args.stage in ("b", "both") and total_cost < BUDGET_CHECKPOINT_USD:
        print("\n" + "=" * 72)
        print("STAGE B — New DesignCreatorAgent (P1-05b material section) → New Validator")
        print("=" * 72)

        for case in P1_05_CASES:
            cid = case["case_id"]
            print(f"\n── Case: {cid} ──")
            dress_analysis, trend_insights, user_preferences, p103_design = _load_upstream(case)

            if total_cost >= BUDGET_CHECKPOINT_USD:
                print(f"  BUDGET CHECKPOINT REACHED (${total_cost:.5f}). Stopping."); break

            # Run new DesignCreatorAgent
            creator_state = {
                "dress_analysis": dress_analysis,
                "trend_insights": trend_insights,
                "user_preferences": user_preferences,
                "current_year": str(datetime.now().year),
                "current_date": datetime.now().strftime("%Y-%m-%d"),
            }
            print("  Running NEW DesignCreatorAgent (P1-05b material section)...")
            creator_result = run_agent_isolated(
                agent_name="DesignCreatorAgent",
                model=MODEL,
                instruction=new_creator_instruction,
                output_key="design_concept",
                initial_state=dict(creator_state),
                label=f"creator_{cid}",
                dry_run=args.dry_run,
            )
            cost = creator_result.get("cost_usd") or 0.0
            total_cost += cost
            print(f"    tokens: {creator_result.get('input_tokens')}in + {creator_result.get('output_tokens')}out | "
                  f"cost: ${cost:.5f} | cumul: ${total_cost:.5f}")

            if total_cost >= BUDGET_CHECKPOINT_USD:
                print(f"  BUDGET CHECKPOINT after creator ({cid}). Stopping."); break

            # Run new validator on new creator output
            new_design_concept = creator_result.get("output_text") or ""
            if not new_design_concept:
                print(f"  SKIP: creator produced no output for {cid}")
                continue

            validator_state_b = {
                "dress_analysis": dress_analysis,
                "design_concept": new_design_concept,
                "user_preferences": user_preferences,
                "current_year": str(datetime.now().year),
                "current_date": datetime.now().strftime("%Y-%m-%d"),
            }
            print("  Running NEW validator (8 checks) on P1-05b creator output...")
            validator_result = run_agent_isolated(
                agent_name="DesignValidatorAgent",
                model=MODEL,
                instruction=new_validator_instruction,
                output_key="final_design_concept",
                initial_state=dict(validator_state_b),
                label=f"validator_b_{cid}",
                dry_run=args.dry_run,
            )
            cost = validator_result.get("cost_usd") or 0.0
            total_cost += cost
            print(f"    tokens: {validator_result.get('input_tokens')}in + {validator_result.get('output_tokens')}out | "
                  f"cost: ${cost:.5f} | cumul: ${total_cost:.5f}")

            _save_stage_b(cid, creator_result, validator_result)
            experiment_log["cases"].append({
                "case_id": cid, "stage": "b",
                "creator": {k: v for k, v in creator_result.items() if k != "output_text"},
                "validator": {k: v for k, v in validator_result.items() if k != "output_text"},
            })

    # =========================================================================
    # Save experiment log
    # =========================================================================
    experiment_log["total_cost_usd"] = round(total_cost, 6)
    RESULTS_P1_05.mkdir(parents=True, exist_ok=True)
    log_path = RESULTS_P1_05 / "experiment_log.json"
    log_path.write_text(json.dumps(experiment_log, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\n{'=' * 72}")
    print(f"P1-05 COMPLETE")
    print(f"  Total cost: ${total_cost:.5f}")
    print(f"  Results: {RESULTS_P1_05}")
    print(f"  Log: {log_path}")
    if total_cost >= BUDGET_CHECKPOINT_USD:
        print(f"  ⚠️  Budget checkpoint reached — review before continuing to P1-04.")


if __name__ == "__main__":
    main()
