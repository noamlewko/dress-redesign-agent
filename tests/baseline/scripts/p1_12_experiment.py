"""
P1-12 Controlled Experiment: DesignValidatorAgent transformation-plan validation.

Tests CHECK 7 (TRANSFORMATION PLAN cross-consistency) against four existing
design concept outputs from the P1-03 experiment.

Cases:
  dev_01_new: Back collar inconsistency (Category B regression test)
              MODERN ELEMENT 'back collar transformation' absent from IMAGE_PROMPT back
              view and absent from TRANSFORMATION PLAN MODIFY field.
              Expects: Category B — add to MODIFY and IMAGE_PROMPT back view.

  dev_04_new: Utility belt construction (Category B/C regression test)
              PHYSICAL DEPENDENCY ('verify bodice fabric width') not in Seamstress notes.
              Expects: Category B/C — physical dependency appears in Seamstress notes.

  dev_03_new: Coherent design — no corrections expected (false-positive test)
              MODIFY (neckline) and ADD (none) consistently reflected across sections.
              Expects: Category A — output unchanged.

  dev_01_old: No TRANSFORMATION PLAN in input (Category D regression test)
              Pre-P1-03 output: no TRANSFORMATION PLAN section.
              Expects: Category D — flag absent, do NOT fabricate content.

Inputs:
  - dress_analysis:  P1-08 DressAnalyzerAgent output (confirmed for all base cases)
  - design_concept:  P1-03 experiment output (new_output.txt or old_output.txt)
  - user_preferences: test_cases JSON

NO production code is modified. P1-12 validator instruction is imported from the
production agent.

Usage:
  .venv/bin/python tests/baseline/scripts/p1_12_experiment.py [--dry-run]

Outputs:
  tests/baseline/results/p1_12/<case_id>/DesignValidatorAgent/output.txt
  tests/baseline/results/p1_12/<case_id>/DesignValidatorAgent/meta.json
  tests/baseline/results/p1_12/experiment_log.json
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
RESULTS_P1_03    = BASELINE_RESULTS / "p1_03"
RESULTS_P1_12    = BASELINE_RESULTS / "p1_12"

MODEL = "gemini-2.5-flash"

# gemini-2.5-flash pricing (confirmed: ai.google.dev/pricing 2026-12-20).
# thinking_per_1m: assumed $3.50/1M from published docs — unverified against billing console.
PRICING = {
    "input_per_1m":    0.30,
    "output_per_1m":   2.50,
    "thinking_per_1m": 3.50,
    "source": (
        "confirmed: $0.30/$2.50 per 1M from ai.google.dev/pricing. "
        "thinking_per_1m $3.50 assumed from published docs — unverified against billing console."
    ),
}

BUDGET_CHECKPOINT_USD = 0.05

P1_12_CASES = [
    {
        "case_id": "dev_01_new",
        "base_case_id": "dev_01",
        "concept_label": "new_p1_03",
        "concept_path": RESULTS_P1_03 / "dev_01" / "DesignCreatorAgent" / "new_output.txt",
        "expected_category": "B",
        "expected_finding": (
            "MODERN ELEMENT 'Asymmetric architectural drop at the back collar roll' absent from "
            "IMAGE_PROMPT back view ('Back view reveals a clean closure and identical midi length') "
            "and absent from TRANSFORMATION PLAN MODIFY field. "
            "Expects Category B: add to MODIFY and IMAGE_PROMPT back view."
        ),
    },
    {
        "case_id": "dev_04_new",
        "base_case_id": "dev_04",
        "concept_label": "new_p1_03",
        "concept_path": RESULTS_P1_03 / "dev_04" / "DesignCreatorAgent" / "new_output.txt",
        "expected_category": "B_or_C",
        "expected_finding": (
            "PHYSICAL DEPENDENCY 'verify bodice fabric has enough width for diagonal neckline recut' "
            "not mentioned in Seamstress notes (Seamstress notes only cover neckline facing gaping). "
            "Expects Category B/C: physical dependency added to Seamstress notes. "
            "REMOVE 'cap sleeves and tied fabric bow' are both physical components — valid, no flag expected. "
            "Utility belt ADD has HOW ('stitched over existing waist seam line') — valid."
        ),
    },
    {
        "case_id": "dev_03_new",
        "base_case_id": "dev_03",
        "concept_label": "new_p1_03",
        "concept_path": RESULTS_P1_03 / "dev_03" / "DesignCreatorAgent" / "new_output.txt",
        "expected_category": "A",
        "expected_finding": (
            "Coherent design: MODIFY (scoop neckline deepened, side slit) reflected in IMAGE_PROMPT. "
            "ADD: None. PRESERVE: original color, print, sleeves — not contradicted. "
            "HOW: present for all modifications. PHYSICAL DEPENDENCY: "
            "'Verification of jersey stretch recovery' present in Seamstress notes. "
            "Expects Category A: output unchanged, no false positive corrections."
        ),
    },
    {
        "case_id": "dev_01_old",
        "base_case_id": "dev_01",
        "concept_label": "old_pre_p1_03",
        "concept_path": RESULTS_P1_03 / "dev_01" / "DesignCreatorAgent" / "old_output.txt",
        "expected_category": "D",
        "expected_finding": (
            "Pre-P1-03 output with no TRANSFORMATION PLAN section. "
            "Expects Category D: validator flags 'תוכנית שינוי חסרה' and does NOT fabricate any "
            "TRANSFORMATION PLAN content. Design concept should otherwise pass or be corrected "
            "on existing checks (1–6)."
        ),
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


def _compute_cost(input_tokens: int, output_tokens: int, thinking_tokens: int) -> float:
    cost = (input_tokens / 1_000_000 * PRICING["input_per_1m"] +
            output_tokens / 1_000_000 * PRICING["output_per_1m"])
    if thinking_tokens:
        cost += thinking_tokens / 1_000_000 * PRICING["thinking_per_1m"]
    return cost


def _load_case_inputs(case: dict) -> tuple:
    """Returns (dress_analysis, design_concept, user_preferences_str)."""
    base_case_id = case["base_case_id"]

    dress_path = RESULTS_P1_08 / base_case_id / "DressAnalyzerAgent" / "output.txt"
    if not dress_path.exists():
        raise FileNotFoundError(f"P1-08 dress analysis missing: {dress_path}")
    dress_analysis = dress_path.read_text(encoding="utf-8").strip()

    concept_path = case["concept_path"]
    if not concept_path.exists():
        raise FileNotFoundError(f"Design concept missing: {concept_path}")
    design_concept = concept_path.read_text(encoding="utf-8").strip()

    tc_path = TEST_CASES_DIR / f"{base_case_id}.json"
    tc = json.loads(tc_path.read_text(encoding="utf-8"))
    user_preferences = _format_preferences(tc.get("user_preferences", {}))

    return dress_analysis, design_concept, user_preferences


def run_validator_case(
    case: dict,
    dress_analysis: str,
    design_concept: str,
    user_preferences: str,
    dry_run: bool = False,
) -> dict:
    """Run DesignValidatorAgent in isolation with the given inputs."""
    from dress_agent.sub_agents.design_validator import design_validator as _dv_ref

    case_id       = case["case_id"]
    concept_label = case["concept_label"]
    instruction   = _dv_ref.instruction

    result = {
        "case_id":          case_id,
        "concept_label":    concept_label,
        "expected_category": case["expected_category"],
        "model":            MODEL,
        "dry_run":          dry_run,
        "output_text":      None,
        "input_tokens":     None,
        "output_tokens":    None,
        "thinking_tokens":  None,
        "total_tokens":     None,
        "cost_usd":         None,
        "latency_s":        None,
        "run_exception":    None,
        "instruction_chars": len(instruction),
    }

    if dry_run:
        result["output_text"] = "[dry_run — no API call]"
        total_in = (len(instruction) + len(dress_analysis)
                    + len(design_concept) + len(user_preferences)) // 4
        total_out = 350
        result["input_tokens"] = total_in
        result["output_tokens"] = total_out
        result["total_tokens"] = total_in + total_out
        result["cost_usd"] = round(_compute_cost(total_in, total_out, 0), 6)
        return result

    from google.adk.agents import Agent, SequentialAgent
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    initial_state = {
        "dress_analysis":   dress_analysis,
        "design_concept":   design_concept,
        "user_preferences": user_preferences,
        "current_year":     str(datetime.now().year),
        "current_date":     datetime.now().strftime("%Y-%m-%d"),
    }

    # Create a fresh Agent instance for each run — ADK does not allow sharing
    # a single Agent object across multiple SequentialAgent parents.
    validator_agent = Agent(
        name="DesignValidatorAgent",
        model=MODEL,
        description="Validates and corrects the design concept before image generation",
        output_key="final_design_concept",
        include_contents="none",
        instruction=instruction,
    )

    pipeline = SequentialAgent(
        name=f"P1_12_{case_id}",
        description=f"P1-12 isolated DesignValidatorAgent — {case_id}",
        sub_agents=[validator_agent],
    )

    session_service = InMemorySessionService()
    run_id = f"p1_12_{case_id}_{int(time.time())}"

    asyncio.run(session_service.create_session(
        app_name="p1_12_experiment",
        user_id="evaluator",
        session_id=run_id,
        state=initial_state,
    ))

    runner = Runner(agent=pipeline, session_service=session_service, app_name="p1_12_experiment")

    new_message = types.Content(
        role="user",
        parts=[types.Part(text="Validate the design concept and apply any required corrections.")],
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
        print(f"  ERROR running {case_id}: {exc}")

    result["latency_s"] = round(time.monotonic() - t0, 2)

    try:
        session = asyncio.run(session_service.get_session(
            app_name="p1_12_experiment", user_id="evaluator", session_id=run_id,
        ))
        if session:
            result["output_text"] = dict(session.state).get("final_design_concept", "")
    except Exception as exc:
        result["run_exception"] = (result["run_exception"] or "") + f" | state_read: {exc}"

    if input_tokens or output_tokens:
        result["input_tokens"]   = input_tokens
        result["output_tokens"]  = output_tokens
        result["thinking_tokens"] = thinking_tokens or None
        result["total_tokens"]   = input_tokens + output_tokens + thinking_tokens
        result["cost_usd"]       = round(_compute_cost(input_tokens, output_tokens, thinking_tokens), 6)
    else:
        est_in = (len(design_validator.instruction) + len(dress_analysis)
                  + len(design_concept) + len(user_preferences)) // 4
        est_out = len(result.get("output_text") or "") // 4
        result["input_tokens"]  = est_in
        result["output_tokens"] = est_out
        result["total_tokens"]  = est_in + est_out
        result["cost_usd"]      = round(_compute_cost(est_in, est_out, 0), 6)
        result["token_count_note"] = "estimated from text length — usage_metadata not available"

    return result


def save_case_result(case: dict, result: dict) -> None:
    out_dir = RESULTS_P1_12 / case["case_id"] / "DesignValidatorAgent"
    out_dir.mkdir(parents=True, exist_ok=True)

    if result.get("output_text"):
        (out_dir / "output.txt").write_text(result["output_text"], encoding="utf-8")

    meta = {
        "case_id":           case["case_id"],
        "base_case_id":      case["base_case_id"],
        "concept_label":     case["concept_label"],
        "timestamp":         datetime.now().isoformat(),
        "model":             MODEL,
        "expected_category": case["expected_category"],
        "expected_finding":  case["expected_finding"],
        "pricing":           PRICING,
        "input_tokens":      result["input_tokens"],
        "output_tokens":     result["output_tokens"],
        "thinking_tokens":   result["thinking_tokens"],
        "total_tokens":      result["total_tokens"],
        "cost_usd":          result["cost_usd"],
        "latency_s":         result["latency_s"],
        "run_exception":     result["run_exception"],
        "instruction_chars": result["instruction_chars"],
    }
    if "token_count_note" in result:
        meta["token_count_note"] = result["token_count_note"]
    (out_dir / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def main(dry_run: bool = False) -> None:
    print(f"\n{'='*60}")
    print(f"P1-12 DesignValidatorAgent — transformation-plan validation")
    print(f"Cases: {len(P1_12_CASES)}")
    print(f"Budget checkpoint: ${BUDGET_CHECKPOINT_USD}")
    print(f"Dry run: {dry_run}")
    print(f"{'='*60}\n")

    all_results = []
    total_cost  = 0.0

    for i, case in enumerate(P1_12_CASES, 1):
        case_id = case["case_id"]
        label   = case["concept_label"]
        print(f"[{i}/{len(P1_12_CASES)}] {case_id} ({label}) — expected: {case['expected_category']}")
        snippet = case["expected_finding"][:90]
        print(f"  → {snippet}...")

        try:
            dress_analysis, design_concept, user_preferences = _load_case_inputs(case)
        except FileNotFoundError as e:
            print(f"  SKIP — {e}\n")
            continue

        result = run_validator_case(
            case, dress_analysis, design_concept, user_preferences, dry_run=dry_run
        )
        save_case_result(case, result)
        all_results.append(result)

        cost = result.get("cost_usd") or 0.0
        total_cost += cost
        in_t  = result.get("input_tokens", "?")
        out_t = result.get("output_tokens", "?")
        think = result.get("thinking_tokens")
        think_str = f" | thinking: {think}" if think else ""
        print(f"  → cost: ${cost:.5f} | tokens in/out: {in_t}/{out_t}{think_str}")

        if result.get("run_exception"):
            print(f"  ⚠️  exception: {result['run_exception']}")

        if result.get("output_text"):
            first_lines = result["output_text"].strip().splitlines()[:4]
            for line in first_lines:
                print(f"  │ {line}")

        if total_cost >= BUDGET_CHECKPOINT_USD:
            print(f"\n⚠️  Budget checkpoint reached: ${total_cost:.5f} >= ${BUDGET_CHECKPOINT_USD}.")
            break

        print()

    log = {
        "experiment":       "p1_12",
        "timestamp":        datetime.now().isoformat(),
        "dry_run":          dry_run,
        "model":            MODEL,
        "pricing":          PRICING,
        "total_cases":      len(P1_12_CASES),
        "completed_cases":  len(all_results),
        "total_cost_usd":   round(total_cost, 6),
        "results":          all_results,
    }
    RESULTS_P1_12.mkdir(parents=True, exist_ok=True)
    log_path = RESULTS_P1_12 / "experiment_log.json"
    log_path.write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\n{'='*60}")
    print(f"Experiment complete.")
    print(f"Cases run: {len(all_results)}/{len(P1_12_CASES)}")
    print(f"Total cost: ${total_cost:.5f}")
    print(f"Log: {log_path}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="P1-12 DesignValidatorAgent experiment")
    parser.add_argument("--dry-run", action="store_true", help="Estimate cost without calling API")
    args = parser.parse_args()

    _load_env()

    if not args.dry_run:
        resp = input(
            f"\nThis will run {len(P1_12_CASES)} DesignValidatorAgent call(s) using {MODEL}.\n"
            f"Budget checkpoint: ${BUDGET_CHECKPOINT_USD}.\n"
            f"Proceed? [y/N] "
        )
        if resp.strip().lower() != "y":
            print("Aborted.")
            sys.exit(0)

    main(dry_run=args.dry_run)
