"""
DR-01 — Design Refinement Experiment Runner

Isolated runner for the DR-01 experiment. Tests whether an explicit creative
critique-and-development stage between EXPLORATION and SELECTED improves final
design quality.

The runner takes a saved EXPLORATION block from a historical run and runs two
conditions using the same input:

  control   — direct selection from the 3 existing directions (no refinement)
  candidate — critique + development phase, then selection

Both conditions receive exactly the same:
  - 3 directions from the saved EXPLORATION block (SELECTED stripped)
  - dress_analysis and trend_insights from the source run's state
  - user_preferences from the case JSON
  - constraints (change_level, skin_exposure, occasion, age)
  - model: gemini-2.5-flash
  - temperature: default

Historical SELECTED is hidden from both groups.

Usage:
    python tests/baseline/scripts/run_dr01.py \\
        --source-run tests/baseline/results/dev_01/run_18 \\
        --case tests/baseline/test_cases/dev_01.json \\
        --mode control \\
        --output-run tests/baseline/results/dev_01/run_20 \\
        [--no-confirm] [--dry-run]

    python tests/baseline/scripts/run_dr01.py \\
        --source-run tests/baseline/results/dev_01/run_18 \\
        --case tests/baseline/test_cases/dev_01.json \\
        --mode candidate \\
        --output-run tests/baseline/results/dev_01/run_21 \\
        [--no-confirm] [--dry-run]

Output:
    {output-run}/dr01_result.txt       — model output (SELECTED + rationale, or critique+SELECTED)
    {output-run}/dr01_metadata.json    — mode, model, tokens, cost, timing, source_run
    {output-run}/dr01_input.txt        — the full prompt sent (for reproducibility audit)
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

GEMINI_MODEL = "gemini-2.5-flash"

# Cost per 1M tokens (gemini-3.5-flash-lite, the actual model served)
PRICE_INPUT_PER_M = 0.30
PRICE_OUTPUT_PER_M = 2.50


# ---------------------------------------------------------------------------
# EXPLORATION parsing
# ---------------------------------------------------------------------------

def parse_exploration_block(text: str) -> dict:
    """Extract 3 directions from an EXPLORATION block, stripping SELECTED.

    Returns:
        {
            "directions": ["Direction A — label: desc", "Direction B — ...", "Direction C — ..."],
            "original_selected": "A"  # the stripped historical selection
        }

    Raises:
        ValueError if fewer than 3 directions found or block is malformed.
    """
    match = re.search(r"\[EXPLORATION\](.*?)\[END EXPLORATION\]", text, re.DOTALL)
    if not match:
        raise ValueError("No complete [EXPLORATION]...[END EXPLORATION] block found")

    block = match.group(1).strip()

    # Extract original SELECTED before stripping
    selected_match = re.search(r"^SELECTED:\s*Direction\s+([A-C])", block, re.MULTILINE)
    original_selected = selected_match.group(1) if selected_match else None

    # Extract direction lines (each starts at column 0 with "Direction X —")
    # A direction runs from its header line until the next direction header or SELECTED
    dir_pattern = re.compile(r"^(Direction [A-C] —[^\n]*(?:\n(?!Direction [A-C] —|SELECTED:)[^\n]*)*)", re.MULTILINE)
    raw_dirs = dir_pattern.findall(block)
    directions = [d.strip() for d in raw_dirs]

    if len(directions) != 3:
        raise ValueError(
            f"Expected 3 directions in EXPLORATION block, found {len(directions)}. "
            f"Block preview: {block[:200]!r}"
        )

    return {
        "directions": directions,
        "original_selected": original_selected,
    }


# ---------------------------------------------------------------------------
# Constraint extraction
# ---------------------------------------------------------------------------

def extract_constraints(case_data: dict) -> dict:
    """Extract constraint fields from case JSON."""
    prefs = case_data.get("user_preferences", {})
    return {
        "change_level": prefs.get("change_level", "light"),
        "skin_exposure": prefs.get("skin_exposure", "minimal"),
        "occasion": prefs.get("occasion", "casual"),
        "age": prefs.get("age", 30),
        "style": prefs.get("style", ""),
        "length": prefs.get("length", ""),
    }


def format_preferences(prefs: dict) -> str:
    skin = prefs.get("skin_exposure", "")
    skin_map = {
        "minimal":  "minimal — covered and elegant",
        "moderate": "moderate — some skin",
        "bold":     "bold — I love skin exposure",
    }
    color = prefs.get("color", "keep original")
    return (
        f"Style: {prefs.get('style', '')}\n"
        f"Change level: {prefs.get('change_level', '')}\n"
        f"Age: {prefs.get('age', '')}\n"
        f"Length: {prefs.get('length', '')}\n"
        f"Occasion: {prefs.get('occasion', '')}\n"
        f"Skin exposure preference: {skin_map.get(skin, skin)}\n"
        f"Zipper location: {prefs.get('zipper_location', 'unknown')}\n"
        f"Color: {'keep original color' if color == 'keep original' else f'change color to: {color}'}"
    )


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

CHANGE_LEVEL_CONSTRAINTS = """\
**Change level — read from user preferences and follow strictly:**

- **Light:** Work WITH the existing dress. Do NOT replace fabric, do NOT rebuild the bodice, do NOT create a new pattern. Only ADD or SUBTRACT: trim at hem, open back cut, side slit, minor neckline adjustment, or a fabric insert at an existing seam line. Maximum 2 changes. The original dress must still be clearly recognizable.

- **Moderate:** Can modify the silhouette modestly. Can add fabric inserts at existing seam lines. Can open or reshape the back significantly. Cannot completely rebuild the bodice from scratch. Cannot replace the main fabric — additions only.

- **Radical:** Major structural reconstruction using the original dress as the physical base. You may completely change the silhouette, add large sections of new fabric, change the neckline entirely. You may NOT replace the entire original fabric or build a new dress from scratch.

**Skin exposure — follow strictly:**
- **Minimal:** No open back, no cutouts, no deep necklines, no slits. Elegance through structure and fabric — not skin.
- **Moderate:** One skin-baring element only. Not multiple at once.
- **Bold:** Multiple skin-baring elements are allowed.

**Occasion** (energy dial, not recipe): casual = effortless wearable | work = professional never boring | evening = statement-worthy | wedding = highest stakes memorable

**Age:** Under 25: interesting not perfect. 25–33: intentional and cool. 34–44: quality over novelty. 45+: sophistication with character.\
"""

_SELECTION_FORMAT = """\
SELECTED: Direction [X] — Reason:
(1) CHANGE_LEVEL FIT — does the visual impact of this direction match the stated change_level? If more conservative than change_level permits, state explicitly why a bolder alternative was not chosen.
(2) GARMENT ASSET — does it engage at least one property from Section 9 (Distinctive features) in a non-trivial way?
(3) AESTHETIC DESIRABILITY — why is this the most wearable and sophisticated result for this specific person?
(4) FEASIBILITY — is the core intervention achievable on this specific fabric?\
"""


def build_control_prompt(
    directions: list[str],
    dress_analysis: str,
    trend_insights: str,
    user_preferences_str: str,
    constraints: dict,
) -> str:
    """Build the control prompt: select the best direction from 3, no refinement."""
    dirs_block = "\n\n".join(directions)
    return f"""\
The image above shows the original garment.

You are an Israeli fashion designer — Dodo Bar Or meets Tel Aviv street style. You know exactly what works in 2026: confident, a little sexy, never over-dressed.

**The one standard that applies to every single design, without exception:**
Every woman who wears this redesigned dress should look like a fashion insider — someone with taste and a point of view. Not "nice dress." THAT dress. The one people stop and ask about.

**GARMENT ANALYSIS:**
{dress_analysis}

**TREND RESEARCH:**
{trend_insights}

**USER PREFERENCES:**
{user_preferences_str}

---

{CHANGE_LEVEL_CONSTRAINTS}

---

Three design directions have been proposed for this garment. Select the best one.

**PROPOSED DIRECTIONS:**
{dirs_block}

---

Select the direction that best serves this garment and this user. Apply all four criteria honestly — do not let feasibility alone override aesthetic quality.

{_SELECTION_FORMAT}
"""


def build_candidate_prompt(
    directions: list[str],
    dress_analysis: str,
    trend_insights: str,
    user_preferences_str: str,
    constraints: dict,
) -> str:
    """Build the candidate prompt: critique + develop + select."""
    dirs_block = "\n\n".join(directions)
    return f"""\
The image above shows the original garment.

You are an Israeli fashion designer — Dodo Bar Or meets Tel Aviv street style. You know exactly what works in 2026: confident, a little sexy, never over-dressed.

**The one standard that applies to every single design, without exception:**
Every woman who wears this redesigned dress should look like a fashion insider — someone with taste and a point of view. Not "nice dress." THAT dress. The one people stop and ask about.

**GARMENT ANALYSIS:**
{dress_analysis}

**TREND RESEARCH:**
{trend_insights}

**USER PREFERENCES:**
{user_preferences_str}

---

{CHANGE_LEVEL_CONSTRAINTS}

---

Three design directions have been proposed for this garment.

**PROPOSED DIRECTIONS:**
{dirs_block}

---

**STAGE 1 — CRITIQUE AND DEVELOPMENT**

Before selecting, examine each direction with an honest critical eye. For each direction, consider:
- What is genuinely strong about this direction for this specific garment and user?
- What is weak, underdeveloped, or misses a distinctive property of this garment?
- Is the user's requested style authentically expressed through design decisions, or only through terminology?
- Is there creative potential the initial description leaves unexplored?
- Could the direction be developed to better use the garment's distinctive features, its silhouette, its material properties, or its construction?
- Is the proposed transformation physically feasible at the stated change level?

After this examination, independently decide how to proceed. You may:
- Preserve a strong direction unchanged if it already achieves the highest possible result
- Refine or develop an existing direction to unlock its creative potential
- Reconsider a direction that may have been undervalued on first reading
- Combine complementary ideas from two directions, only when the combination is aesthetically coherent and physically achievable at the stated change level
- Propose a Direction D when none of A, B, or C is suitable
- Reject the existing set entirely if none meets a minimum standard of fashion quality and garment engagement

Do not introduce specific design elements from outside these directions unless proposing a Direction D or making a combination. Do not prescribe outcomes. Do not exceed the stated change level to achieve greater visual impact. A new direction is not inherently superior. Keeping an existing direction unchanged is a valid outcome.

Format for Stage 1:

[CRITIQUE AND DEVELOPMENT]
Direction A — [strength / weakness / development decision in 2–3 sentences]
Direction B — [strength / weakness / development decision in 2–3 sentences]
Direction C — [strength / weakness / development decision in 2–3 sentences]
[Direction D — [name]: [description and justification] — ONLY if proposing a genuinely new direction]
[END CRITIQUE AND DEVELOPMENT]

---

**STAGE 2 — SELECTION**

Select from the available directions (A, B, C, and D if you proposed one in Stage 1). Apply all four criteria honestly.

{_SELECTION_FORMAT}
"""


# ---------------------------------------------------------------------------
# API call
# ---------------------------------------------------------------------------

def call_gemini(prompt: str, image_bytes: bytes, image_mime: str) -> dict:
    """Call Gemini API with image + text, return result dict with text, tokens, cost, timing."""
    from google import genai
    from google.genai import types

    client = genai.Client()
    t0 = time.time()

    # Build contents: image part first, then text prompt
    contents = types.Content(
        role="user",
        parts=[
            types.Part(inline_data=types.Blob(mime_type=image_mime, data=image_bytes)),
            types.Part(text=prompt),
        ]
    )

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
    )

    elapsed = time.time() - t0
    text = response.text or ""

    usage = response.usage_metadata
    input_tokens = getattr(usage, "prompt_token_count", 0) or 0
    output_tokens = getattr(usage, "candidates_token_count", 0) or 0
    model_version = getattr(response, "model_version", GEMINI_MODEL)

    cost = (input_tokens / 1_000_000 * PRICE_INPUT_PER_M +
            output_tokens / 1_000_000 * PRICE_OUTPUT_PER_M)

    return {
        "text": text,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": round(cost, 6),
        "latency_s": round(elapsed, 2),
        "model_version": model_version,
        "configured_model": GEMINI_MODEL,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _load_env():
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip())


def run(args):
    _load_env()

    source_run = Path(args.source_run)
    case_path = Path(args.case)
    mode = args.mode

    # --- Load inputs ---
    concept_file = source_run / "03_design_concept_v1.txt"
    if not concept_file.exists():
        print(f"ERROR: {concept_file} not found")
        sys.exit(1)

    state_file = source_run / "final_session_state.json"
    if not state_file.exists():
        print(f"ERROR: {state_file} not found")
        sys.exit(1)

    case_data = json.loads(case_path.read_text())
    state = json.loads(state_file.read_text())

    # Parse EXPLORATION
    exploration = parse_exploration_block(concept_file.read_text())
    directions = exploration["directions"]
    original_selected = exploration["original_selected"]

    dress_analysis = state.get("dress_analysis", "")
    trend_insights = state.get("trend_insights", "")
    user_preferences_str = format_preferences(case_data.get("user_preferences", {}))
    constraints = extract_constraints(case_data)

    if not dress_analysis:
        print("ERROR: dress_analysis missing from state")
        sys.exit(1)
    if not trend_insights:
        print("ERROR: trend_insights missing from state")
        sys.exit(1)

    # --- Load garment image (identical for both groups) ---
    image_path_str = case_data.get("image_path")
    if not image_path_str:
        print("ERROR: image_path missing from case JSON")
        sys.exit(1)
    image_path = Path(image_path_str)
    if not image_path.exists():
        print(f"ERROR: image not found at {image_path}")
        sys.exit(1)
    image_bytes = image_path.read_bytes()
    suffix = image_path.suffix.lower()
    image_mime = ("image/jpeg" if suffix in (".jpg", ".jpeg") else
                  "image/png" if suffix == ".png" else f"image/{suffix[1:]}")

    # --- Build prompt ---
    if mode == "control":
        prompt = build_control_prompt(directions, dress_analysis, trend_insights, user_preferences_str, constraints)
    elif mode == "candidate":
        prompt = build_candidate_prompt(directions, dress_analysis, trend_insights, user_preferences_str, constraints)
    else:
        print(f"ERROR: mode must be 'control' or 'candidate', got {mode!r}")
        sys.exit(1)

    # --- Output path ---
    if args.output_run:
        output_dir = Path(args.output_run)
    else:
        # Auto-compute next available run number
        results_dir = source_run.parent
        existing = sorted([
            int(d.name.replace("run_", ""))
            for d in results_dir.iterdir()
            if d.is_dir() and re.match(r"run_\d+$", d.name)
        ])
        next_num = (existing[-1] + 1) if existing else 1
        output_dir = results_dir / f"run_{next_num}"

    # --- Show setup ---
    print(f"\n{'='*60}")
    print(f"DR-01 Experiment — Mode: {mode.upper()}")
    print(f"Source run: {source_run}")
    print(f"Case: {case_data.get('case_id', '?')} | change_level={constraints['change_level']} | style={constraints['style']}")
    print(f"Output dir: {output_dir}")
    print(f"Original SELECTED: Direction {original_selected} (HIDDEN from both groups)")
    print(f"\nDirections loaded:")
    for d in directions:
        print(f"  {d[:90]}{'...' if len(d) > 90 else ''}")
    print(f"\nImage: {image_path.name} | {image_mime} | {len(image_bytes)/1024:.0f}KB (identical for both groups)")
    print(f"Prompt length: {len(prompt)} chars / ~{len(prompt)//4} tokens (est.)")
    print(f"Estimated cost: ~${(len(prompt)//4 * PRICE_INPUT_PER_M / 1_000_000):.4f} input + output")
    print(f"{'='*60}")

    if args.dry_run:
        print("\nDRY RUN — no API call made.")
        print("\n--- PROMPT PREVIEW (first 500 chars) ---")
        print(prompt[:500])
        return

    if not args.no_confirm:
        answer = input(f"\nProceed with API call? [y/N] ").strip().lower()
        if answer != "y":
            print("Aborted.")
            sys.exit(0)

    # --- API call ---
    print(f"\nCalling {GEMINI_MODEL}...")
    result = call_gemini(prompt, image_bytes, image_mime)

    # --- Save outputs ---
    output_dir.mkdir(parents=True, exist_ok=True)

    result_path = output_dir / "dr01_result.txt"
    result_path.write_text(result["text"])

    input_path = output_dir / "dr01_input.txt"
    input_path.write_text(prompt)

    metadata = {
        "experiment": "DR-01",
        "mode": mode,
        "source_run": str(source_run),
        "case_id": case_data.get("case_id"),
        "original_selected": original_selected,
        "configured_model": result["configured_model"],
        "model_version": result["model_version"],
        "input_tokens": result["input_tokens"],
        "output_tokens": result["output_tokens"],
        "cost_usd": result["cost_usd"],
        "latency_s": result["latency_s"],
        "run_date": datetime.now().isoformat(),
        "constraints": constraints,
        "image_path": str(image_path),
        "image_mime": image_mime,
        "image_bytes": len(image_bytes),
        "generation_settings": {
            "temperature": "api_default",
            "configured_model": GEMINI_MODEL,
        },
    }
    meta_path = output_dir / "dr01_metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2))

    print(f"\n✓ Done in {result['latency_s']}s")
    print(f"  model_version: {result['model_version']}")
    print(f"  tokens: {result['input_tokens']} in / {result['output_tokens']} out")
    print(f"  cost: ${result['cost_usd']:.5f}")
    print(f"  output: {result_path}")

    # Print result
    print(f"\n{'='*60}")
    print("RESULT:")
    print(f"{'='*60}")
    print(result["text"][:2000])
    if len(result["text"]) > 2000:
        print(f"... [{len(result['text'])-2000} more chars]")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DR-01 Design Refinement Experiment Runner")
    parser.add_argument("--source-run", required=True,
                        help="Path to run with saved EXPLORATION block (03_design_concept_v1.txt)")
    parser.add_argument("--case", required=True,
                        help="Path to test case JSON")
    parser.add_argument("--mode", required=True, choices=["control", "candidate"],
                        help="Experiment mode: control (direct selection) or candidate (critique+develop+select)")
    parser.add_argument("--output-run", default=None,
                        help="Output run directory (auto-computed from source-run if omitted)")
    parser.add_argument("--no-confirm", action="store_true",
                        help="Skip confirmation prompt before API call")
    parser.add_argument("--dry-run", action="store_true",
                        help="Build prompt and show setup without making API call")
    args = parser.parse_args()
    run(args)
