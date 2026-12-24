"""
DS-01 — Independent Design Selection Evaluator.

Sends a blind, randomized version of a run's EXPLORATION block (3 candidate
directions, stripped of SELECTED and rationale) to an independent evaluator
model.  Evaluates across 5 dimensions, then makes an independent selection.

LIMITATION: The evaluator is text-only and does not receive the garment image.
Both the original DesignCreatorAgent (MMA-01 control mode) and this evaluator
share this limitation, but the evaluator also lacks the creator's full reasoning
context.  Evaluator disagreement is a *signal for human assessment*, not proof
that the alternative direction is aesthetically superior.

Usage:
    python tests/baseline/scripts/evaluate_exploration.py \\
        --results-run tests/baseline/results/dev_03/run_22 \\
        --case tests/baseline/test_cases/dev_03.json \\
        --prior-run tests/baseline/results/dev_03/run_05 \\
        --no-confirm

Output files (written to --results-run directory):
    ds01_evaluation.txt       — structured evaluator output
    ds01_metadata.json        — model version, seed, agreement, timing
    ds01_randomization_map.json — Dir1/Dir2/Dir3 → original A/B/C mapping

Incomplete sets (missing EXPLORATION or SELECTED) are reported to:
    tests/baseline/results/ds01_incomplete_sets.txt
"""
import argparse
import hashlib
import json
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

EVALUATOR_MODEL = "gemini-2.5-flash"

# ---------------------------------------------------------------------------
# EXPLORATION parsing
# ---------------------------------------------------------------------------

def parse_exploration_block(text: str) -> dict | None:
    """
    Extract the three direction descriptions and the SELECTED label from a
    design concept file.  Returns None if the block is absent or incomplete.

    Returns:
        {
            "directions": {"A": "...", "B": "...", "C": "..."},
            "selected_label": "B",          # just the letter
            "selected_full": "Direction B"  # as written
        }
    """
    # Locate [EXPLORATION] block
    block_match = re.search(
        r'\[EXPLORATION\](.*?)(?:\[END EXPLORATION\]|$)',
        text,
        re.DOTALL,
    )
    if not block_match:
        return None

    block = block_match.group(1)

    # Extract direction descriptions (everything between "Direction X — " and
    # the next "Direction " or "SELECTED")
    directions = {}
    dir_pattern = re.compile(
        r'^Direction ([ABC]) —\s*(.+?)(?=^Direction [ABC] —|^SELECTED:|$)',
        re.MULTILINE | re.DOTALL,
    )
    for m in dir_pattern.finditer(block):
        label = m.group(1)
        desc = m.group(2).strip()
        directions[label] = desc

    if len(directions) != 3:
        return None

    # Extract SELECTED label (just the letter)
    sel_match = re.search(r'^SELECTED:\s*Direction\s*([ABC])', block, re.MULTILINE)
    if not sel_match:
        return None

    selected_label = sel_match.group(1)
    return {
        "directions": directions,
        "selected_label": selected_label,
        "selected_full": f"Direction {selected_label}",
    }


# ---------------------------------------------------------------------------
# Randomization (deterministic per case+run seed)
# ---------------------------------------------------------------------------

def randomize_directions(directions: dict, seed_str: str) -> tuple[list, dict]:
    """
    Shuffle A/B/C into Dir1/Dir2/Dir3 deterministically.

    Returns:
        randomized_list: [{"label": "Dir1", "description": "..."}, ...]
        mapping: {"Dir1": "A", "Dir2": "C", "Dir3": "B"}  (Dir → original)
    """
    seed = int(hashlib.md5(seed_str.encode()).hexdigest(), 16) % (2**32)
    rng = random.Random(seed)
    keys = list(directions.keys())   # ["A", "B", "C"]
    rng.shuffle(keys)

    randomized = []
    mapping = {}
    for i, orig_key in enumerate(keys):
        dir_label = f"Dir{i + 1}"
        randomized.append({"label": dir_label, "description": directions[orig_key]})
        mapping[dir_label] = orig_key

    return randomized, mapping


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

EVALUATOR_PROMPT_TEMPLATE = """\
You are an independent fashion design evaluator assessing redesign proposals \
for a garment.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
IMPORTANT LIMITATIONS YOU MUST ACKNOWLEDGE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
• You are evaluating from TEXT ONLY. You do not have access to the garment \
photograph. Your assessment is based on textual descriptions.
• Do NOT infer fabric properties (weight, drape, sheen) beyond what the \
dress analysis states.
• Do NOT suggest new candidates or combinations. Evaluate only the three \
directions given.
• Hard user constraints below are non-negotiable. Any direction that violates \
them is physically or preference-infeasible.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
GARMENT INFORMATION
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{garment_info}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
USER PREFERENCES
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Style: {style}
Change level: {change_level}
Occasion: {occasion}
Skin exposure: {skin_exposure}
Age: {age}
Length: {length}
Color: {color}

HARD CONSTRAINTS (non-negotiable):
{hard_constraints}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
DRESS ANALYSIS (Sections 1–11)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{dress_analysis}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
TREND INSIGHTS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{trend_insights}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
REDESIGN CANDIDATES (order randomized — do not infer significance from order)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{candidates}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
EVALUATION INSTRUCTIONS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Evaluate each candidate on FIVE SEPARATE DIMENSIONS, then provide a \
SET_QUALITY rating and your SELECTION.

Treat PERSONALIZATION and GARMENT_CREATIVITY as distinct dimensions:
  PERSONALIZATION: Does the direction address this specific user's style, \
age, occasion, and preferences — not a generic redesign?
  GARMENT_CREATIVITY: Does it actively engage a unique feature of THIS \
garment (from dress_analysis Section 9 Distinctive Features or \
Section 11 Open Questions) — not a generic intervention that could apply \
to any dress of this type?

Do NOT rewrite, improve, or combine candidates.
Cite direct evidence from the dress analysis for every PERSONALIZATION and \
GARMENT_CREATIVITY claim.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
OUTPUT FORMAT (copy exactly — no extra text outside this structure)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
AESTHETIC_QUALITY:
  Dir1: [1-5] — [one line]
  Dir2: [1-5] — [one line]
  Dir3: [1-5] — [one line]

STYLE_OCCASION_FIT:
  Dir1: [aligned/partial/misaligned] — [one line]
  Dir2: [aligned/partial/misaligned] — [one line]
  Dir3: [aligned/partial/misaligned] — [one line]

PERSONALIZATION:
  Dir1: [specific/generic] — [cite garment property or user constraint from dress_analysis]
  Dir2: [specific/generic] — [cite garment property or user constraint from dress_analysis]
  Dir3: [specific/generic] — [cite garment property or user constraint from dress_analysis]

GARMENT_CREATIVITY:
  Dir1: [unique/conventional] — [cite distinctive feature from Section 9 or 11, or state "none engaged"]
  Dir2: [unique/conventional] — [cite distinctive feature from Section 9 or 11, or state "none engaged"]
  Dir3: [unique/conventional] — [cite distinctive feature from Section 9 or 11, or state "none engaged"]

PHYSICAL_FEASIBILITY:
  Dir1: [✅ / ⚠️ / ❌] — [reason if not ✅, citing specific constraint]
  Dir2: [✅ / ⚠️ / ❌] — [reason if not ✅, citing specific constraint]
  Dir3: [✅ / ⚠️ / ❌] — [reason if not ✅, citing specific constraint]

SET_QUALITY: [strong / moderate / weak / reject_set]
  — [one sentence: what distinguishes this set, or why it is weak/reject_set]

SELECTION:
  → [DirN]
  Rationale: [2-3 sentences: (1) aesthetic, (2) garment-specific or personalization, \
(3) feasibility note]
  OR
  → REJECT_SET
  Reason: [all candidates share the same mechanism / none meets minimum visual \
impact / feasibility concerns across all / other — be specific]
"""


def build_garment_info_text(case_data: dict) -> str:
    vp = case_data.get("verified_properties", {})
    up = case_data.get("unverified_properties", {})
    lines = ["Verified properties:"]
    for k, v in vp.items():
        lines.append(f"  {k}: {v}")
    if up:
        lines.append("Unverified / inferred properties:")
        for k, v in up.items():
            lines.append(f"  {k}: {v}")
    return "\n".join(lines)


def build_hard_constraints(case_data: dict) -> str:
    ec = case_data.get("expected_constraints", [])
    return "\n".join(f"• {c}" for c in ec) if ec else "(none specified)"


def build_prompt(
    case_data: dict,
    dress_analysis: str,
    trend_insights: str,
    randomized_dirs: list,
) -> str:
    prefs = case_data.get("user_preferences", {})
    candidates_block = "\n\n".join(
        f"{d['label']}:\n{d['description']}" for d in randomized_dirs
    )
    return EVALUATOR_PROMPT_TEMPLATE.format(
        garment_info=build_garment_info_text(case_data),
        style=prefs.get("style", ""),
        change_level=prefs.get("change_level", ""),
        occasion=prefs.get("occasion", ""),
        skin_exposure=prefs.get("skin_exposure", ""),
        age=prefs.get("age", ""),
        length=prefs.get("length", ""),
        color=prefs.get("color", ""),
        hard_constraints=build_hard_constraints(case_data),
        dress_analysis=dress_analysis.strip(),
        trend_insights=trend_insights.strip(),
        candidates=candidates_block,
    )


# ---------------------------------------------------------------------------
# Gemini API call
# ---------------------------------------------------------------------------

def call_evaluator(prompt: str) -> tuple[str, str, dict]:
    """
    Returns (response_text, model_version_reported, usage).
    usage = {"input_tokens": int, "output_tokens": int}
    """
    from google import genai

    client = genai.Client()
    response = client.models.generate_content(
        model=EVALUATOR_MODEL,
        contents=prompt,
    )
    text = response.text or ""

    model_version = "unknown"
    try:
        model_version = response.model_version
    except AttributeError:
        pass
    if model_version == "unknown":
        try:
            model_version = getattr(response, "_model", "unknown")
        except Exception:
            pass

    usage = {"input_tokens": 0, "output_tokens": 0}
    try:
        meta = response.usage_metadata
        usage["input_tokens"] = getattr(meta, "prompt_token_count", 0) or 0
        usage["output_tokens"] = getattr(meta, "candidates_token_count", 0) or 0
    except Exception:
        pass

    return text.strip(), str(model_version), usage


# ---------------------------------------------------------------------------
# Agreement detection
# ---------------------------------------------------------------------------

def detect_agreement(evaluation_text: str, mapping: dict, selected_label: str) -> str:
    """
    Returns "agree", "disagree", "reject_set", or "unknown".
    Maps the evaluator's DirN choice back to original A/B/C.
    """
    sel_match = re.search(r'→\s*(Dir\d|REJECT_SET)', evaluation_text)
    if not sel_match:
        return "unknown"
    evaluator_choice = sel_match.group(1).strip()
    if evaluator_choice == "REJECT_SET":
        return "reject_set"
    original = mapping.get(evaluator_choice)
    if original is None:
        return "unknown"
    return "agree" if original == selected_label else "disagree"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="DS-01 independent design evaluator")
    parser.add_argument("--results-run", required=True,
                        help="Path to the run directory containing 03_design_concept_v1.txt")
    parser.add_argument("--case", required=True,
                        help="Path to the test case JSON file")
    parser.add_argument("--prior-run", required=True,
                        help="Path to the prior run containing dress_analysis and trend_insights")
    parser.add_argument("--no-confirm", action="store_true",
                        help="Skip confirmation prompt before calling the API")
    args = parser.parse_args()

    results_run = Path(args.results_run)
    prior_run = Path(args.prior_run)
    case_path = Path(args.case)

    # --- Resolve IDs from paths ---
    case_id = results_run.parts[-2]   # e.g. "dev_03"
    run_id = results_run.parts[-1]    # e.g. "run_22"
    seed_str = f"{case_id}_{run_id}"

    # --- Load files ---
    concept_path = results_run / "03_design_concept_v1.txt"
    analysis_path = prior_run / "02_dress_analysis_v1.txt"
    trend_path = prior_run / "01_trend_insights_v1.txt"
    incomplete_log = Path(__file__).resolve().parents[2] / "results" / "ds01_incomplete_sets.txt"

    def report_incomplete(reason: str):
        incomplete_log.parent.mkdir(parents=True, exist_ok=True)
        with incomplete_log.open("a") as f:
            f.write(f"{datetime.now().isoformat()} | {case_id}/{run_id} | {reason}\n")
        print(f"[DS-01] Incomplete set: {case_id}/{run_id} — {reason}")
        sys.exit(0)

    if not concept_path.exists():
        report_incomplete("03_design_concept_v1.txt not found")
    if not analysis_path.exists():
        report_incomplete("02_dress_analysis_v1.txt not found in prior-run")
    if not trend_path.exists():
        report_incomplete("01_trend_insights_v1.txt not found in prior-run")

    # --- Parse EXPLORATION block ---
    concept_text = concept_path.read_text()
    parsed = parse_exploration_block(concept_text)
    if parsed is None:
        report_incomplete("EXPLORATION block missing or incomplete (need 3 directions + SELECTED)")

    # --- Load context ---
    dress_analysis = analysis_path.read_text()
    trend_insights = trend_path.read_text()
    case_data = json.loads(case_path.read_text())

    # --- Randomize ---
    randomized_dirs, mapping = randomize_directions(parsed["directions"], seed_str)

    # --- Build prompt ---
    prompt = build_prompt(case_data, dress_analysis, trend_insights, randomized_dirs)

    # --- Confirm ---
    if not args.no_confirm:
        print(f"\n[DS-01] About to evaluate: {case_id}/{run_id}")
        print(f"  Model: {EVALUATOR_MODEL}")
        print(f"  Directions: {list(parsed['directions'].keys())} → randomized as Dir1/Dir2/Dir3")
        print(f"  Original SELECTED: Direction {parsed['selected_label']}")
        answer = input("  Proceed? [y/N]: ").strip().lower()
        if answer != "y":
            print("Aborted.")
            sys.exit(0)

    # --- Call API ---
    print(f"[DS-01] Calling {EVALUATOR_MODEL} for {case_id}/{run_id}...")
    t0 = time.time()
    evaluation_text, model_version, usage = call_evaluator(prompt)
    elapsed = time.time() - t0

    if not evaluation_text:
        report_incomplete("Evaluator returned empty response")

    # --- Detect agreement ---
    agreement = detect_agreement(evaluation_text, mapping, parsed["selected_label"])

    # --- Save outputs ---
    results_run.mkdir(parents=True, exist_ok=True)

    eval_out = results_run / "ds01_evaluation.txt"
    eval_out.write_text(evaluation_text)

    map_out = results_run / "ds01_randomization_map.json"
    map_out.write_text(json.dumps({
        "seed": seed_str,
        "mapping": mapping,
        "original_directions": parsed["directions"],
        "original_selected": parsed["selected_label"],
    }, indent=2, ensure_ascii=False))

    # Estimate cost: gemini-3.5-flash-lite rates ($0.30/$2.50 per 1M in/out)
    input_tok = usage["input_tokens"]
    output_tok = usage["output_tokens"]
    estimated_cost_usd = round(input_tok * 0.30e-6 + output_tok * 2.50e-6, 6)

    metadata = {
        "case_id": case_id,
        "run_id": run_id,
        "evaluator_model_configured": EVALUATOR_MODEL,
        "evaluator_model_reported": model_version,
        "original_selected": parsed["selected_label"],
        "agreement": agreement,
        "randomization_seed": seed_str,
        "elapsed_s": round(elapsed, 2),
        "timestamp": datetime.now().isoformat(),
        "usage": usage,
        "estimated_cost_usd": estimated_cost_usd,
        "limitation": (
            "text-only evaluator; no access to garment image; "
            "evaluator disagreement is a signal for human assessment, "
            "not proof that the alternative is aesthetically superior"
        ),
    }
    meta_out = results_run / "ds01_metadata.json"
    meta_out.write_text(json.dumps(metadata, indent=2, ensure_ascii=False))

    print(f"[DS-01] Done in {elapsed:.1f}s")
    print(f"  Agreement: {agreement}")
    print(f"  Model reported: {model_version}")
    if input_tok:
        print(f"  Tokens: {input_tok} in / {output_tok} out | est. cost: ${estimated_cost_usd:.5f}")
    print(f"  → {eval_out}")


if __name__ == "__main__":
    main()
