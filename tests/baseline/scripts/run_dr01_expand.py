"""
DR-01 Expansion Runner

Takes a DR-01 result (SELECTED direction + rationale) and expands it into a full
design concept (HERITAGE SILHOUETTE + TRANSFORMATION PLAN + IMAGE_PROMPT) that
the production DesignValidatorAgent and ImageGeneratorAgent can consume.

Preserves the creative intent of the DR-01 selection exactly — does not alter,
improve, or add new creative elements.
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
PRICE_INPUT_PER_M = 0.30
PRICE_OUTPUT_PER_M = 2.50


# ---------------------------------------------------------------------------
# Shared helpers (duplicated from run_dr01.py to avoid import complexity)
# ---------------------------------------------------------------------------

def _load_env():
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip())


def parse_exploration_block(text: str) -> dict:
    """Extract 3 directions from [EXPLORATION]...[END EXPLORATION] block."""
    block = re.search(r"\[EXPLORATION\](.*?)\[END EXPLORATION\]", text, re.DOTALL)
    if not block:
        return {"directions": [], "original_selected": None, "exploration_raw": ""}
    content = block.group(1).strip()
    lines = [l.strip() for l in content.split("\n") if l.strip()]
    directions = []
    original_selected = None
    for line in lines:
        if line.startswith("SELECTED:"):
            m = re.search(r"Direction ([A-C])", line)
            if m:
                original_selected = m.group(1)
        elif re.match(r"Direction [A-C]\s*[—\-]", line):
            directions.append(line)
    return {
        "directions": directions,
        "original_selected": original_selected,
        "exploration_raw": content,
    }


def format_preferences(prefs: dict) -> str:
    if not prefs:
        return ""
    parts = []
    for k, v in prefs.items():
        parts.append(f"{k}: {v}")
    return "\n".join(parts)


def extract_constraints(case_data: dict) -> dict:
    prefs = case_data.get("user_preferences", {})
    return {
        "change_level": prefs.get("change_level", "moderate"),
        "skin_exposure": prefs.get("skin_exposure", "moderate"),
        "occasion": prefs.get("occasion", "evening"),
        "age": prefs.get("age", 30),
        "style": prefs.get("style", ""),
        "length": prefs.get("length", ""),
    }


# ---------------------------------------------------------------------------
# Expansion prompt
# ---------------------------------------------------------------------------

_EXPANSION_PROMPT_TEMPLATE = """\
The image above shows the original garment.

You are an Israeli fashion designer — Dodo Bar Or meets Tel Aviv street style. You know exactly what works in 2026: confident, a little sexy, never over-dressed.

**The one standard that applies to every single design, without exception:**
Every woman who wears this redesigned dress should look like a fashion insider — someone with taste and a point of view. Not "nice dress." THAT dress. The one people stop and ask about.

---

A design direction has already been selected by a separate creative process. Your task is to develop it into a complete TRANSFORMATION PLAN and IMAGE_PROMPT, faithful to the selected direction. Do NOT alter, improve, or substitute the selected direction's creative intent. If the original direction is a combination, preserve the combination exactly as described.

**GARMENT ANALYSIS:**
{dress_analysis}

**USER PREFERENCES:**
{user_preferences_str}

**CONSTRAINTS:**
- Change level: **{change_level}** — apply strictly.
- Skin exposure: **{skin_exposure}** — apply strictly (minimal = no open back, no cutouts, no deep necklines, no slits).
- Occasion: **{occasion}** — highest stakes, memorable and moment-worthy, still true to her style.
- Age: **{age}** — she knows exactly what works for her. Sophistication with character. Does not want to look younger — but also not conservative.

**Light change level (applies if change_level is light):**
Work WITH the existing dress. Only ADD or SUBTRACT: trim at hem, open back cut, side slit, minor neckline adjustment, or a fabric insert at an existing seam line. Maximum 2 changes. The original dress must still be clearly recognizable.

---

**SELECTED DIRECTION (do not change):**

{selected_dr01_output}

---

**YOUR TASK:**
Based solely on the selected direction above, generate:
1. HERITAGE SILHOUETTE — the historical silhouette this design references and why it fits this garment
2. TRANSFORMATION PLAN — the specific construction steps (PRESERVE / MODIFY / ADD / REMOVE / HOW / PHYSICAL DEPENDENCY)
3. IMAGE_PROMPT — the visual description for Imagen 3

**Output format (in English):**

**⚠️ HERITAGE SILHOUETTE:** [name + decade + why it fits THIS garment's structure and the user's style — 1920s–1980s references only]
**MODERN ELEMENT:** [the one forward element, referencing which distinctive garment feature it uses]

**TRANSFORMATION PLAN:**
PRESERVE: [specific elements unchanged]
MODIFY: [element → what it becomes, with location]
ADD: [new material or component + attachment point]
REMOVE: [elements eliminated, or "None"]
HOW: [one construction sentence per ADD or MODIFY item]
PHYSICAL DEPENDENCY: [measurements or material properties that must be verified; include Section 10 uncertainties that affect the plan]

**IMAGE_PROMPT:** [English only. Only describe the CHANGES — not what is unchanged. For unchanged parts, one word: "sleeveless", "mock neck", "maxi length". For changed parts: exact location, appearance, how it sits relative to surrounding fabric. Name every fabric WITH its color and visual behavior. Under 110 words. No photography or construction terms. Only what the eye sees.]

**Neckline:** [unchanged or exact change]
**Sleeves:** [unchanged or exact change]
**Length:** [specific]
**Silhouette:** [precise]
**Fabric combination:** [what + where + how seam is handled]
**Color:** [specific]
**Key design details:**
  1. [first detail — where, how, dimensions]
  2. [second detail]
**Seamstress notes:** [structural challenges only]
**Overall vision:** [2–3 sentences]
"""


def build_expansion_prompt(
    dress_analysis: str,
    user_preferences_str: str,
    constraints: dict,
    selected_dr01_output: str,
) -> str:
    return _EXPANSION_PROMPT_TEMPLATE.format(
        dress_analysis=dress_analysis,
        user_preferences_str=user_preferences_str,
        change_level=constraints["change_level"],
        skin_exposure=constraints["skin_exposure"],
        occasion=constraints["occasion"],
        age=constraints["age"],
        selected_dr01_output=selected_dr01_output,
    )


# ---------------------------------------------------------------------------
# API call
# ---------------------------------------------------------------------------

def call_gemini(prompt: str, image_bytes: bytes, image_mime: str) -> dict:
    """Call Gemini API with image + text, return result dict."""
    _load_env()
    from google import genai
    from google.genai import types

    client = genai.Client()
    t0 = time.time()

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

def run(args):
    _load_env()

    dr01_run = Path(args.dr01_run)
    source_run = Path(args.source_run)
    case_path = Path(args.case)

    # --- Load DR-01 result ---
    dr01_result_path = dr01_run / "dr01_result.txt"
    dr01_meta_path = dr01_run / "dr01_metadata.json"
    if not dr01_result_path.exists():
        print(f"ERROR: {dr01_result_path} not found")
        sys.exit(1)

    dr01_result = dr01_result_path.read_text()
    dr01_meta = json.loads(dr01_meta_path.read_text())
    mode = dr01_meta["mode"]

    # --- Load source run state ---
    state_file = source_run / "final_session_state.json"
    if not state_file.exists():
        print(f"ERROR: {state_file} not found")
        sys.exit(1)
    source_state = json.loads(state_file.read_text())

    # --- Load case ---
    case_data = json.loads(case_path.read_text())
    user_preferences_str = format_preferences(case_data.get("user_preferences", {}))
    constraints = extract_constraints(case_data)

    dress_analysis = source_state.get("dress_analysis", "")
    trend_insights = source_state.get("trend_insights", "")

    if not dress_analysis:
        print("ERROR: dress_analysis missing from source state")
        sys.exit(1)

    # --- Load image ---
    image_path_str = case_data.get("image_path")
    image_path = Path(image_path_str)
    image_bytes = image_path.read_bytes()
    image_mime = "image/jpeg"

    # --- Load EXPLORATION from source run (for design_concept_with_exploration) ---
    source_concept_file = source_run / "03_design_concept_v1.txt"
    source_concept_text = source_concept_file.read_text() if source_concept_file.exists() else ""
    parsed = parse_exploration_block(source_concept_text)

    # --- Build expansion prompt ---
    prompt = build_expansion_prompt(
        dress_analysis=dress_analysis,
        user_preferences_str=user_preferences_str,
        constraints=constraints,
        selected_dr01_output=dr01_result,
    )

    # --- Output path ---
    if args.output_run:
        output_dir = Path(args.output_run)
    else:
        results_dir = dr01_run.parent
        existing = sorted([
            int(d.name.replace("run_", ""))
            for d in results_dir.iterdir()
            if d.is_dir() and re.match(r"run_\d+$", d.name)
        ])
        next_num = (existing[-1] + 1) if existing else 1
        output_dir = results_dir / f"run_{next_num}"

    # --- Show setup ---
    print(f"\n{'='*60}")
    print(f"DR-01 Expansion — Mode: {mode.upper()}")
    print(f"DR-01 source: {dr01_run.name}")
    print(f"State source: {source_run.name}")
    print(f"Case: {case_data.get('case_id','?')} | change_level={constraints['change_level']}")
    print(f"Output dir: {output_dir}")
    print(f"Image: {image_path.name} | {len(image_bytes)/1024:.0f}KB")
    print(f"Prompt length: {len(prompt)} chars / ~{len(prompt)//4} tokens (est.)")
    est_cost = (len(prompt)//4 * PRICE_INPUT_PER_M + 600 * PRICE_OUTPUT_PER_M) / 1_000_000
    print(f"Estimated cost: ~${est_cost:.4f}")
    print(f"{'='*60}")

    if args.dry_run:
        print("\nDRY RUN — no API call made.")
        print("\n--- PROMPT PREVIEW (first 400 chars) ---")
        print(prompt[:400])
        return

    if not args.no_confirm:
        answer = input(f"\nProceed with API call? [y/N] ").strip().lower()
        if answer != "y":
            print("Aborted.")
            sys.exit(0)

    # --- API call ---
    print(f"\nCalling {GEMINI_MODEL} for expansion...")
    result = call_gemini(prompt, image_bytes, image_mime)

    # --- Construct design_concept (without EXPLORATION block) ---
    # The expanded text IS the design_concept
    design_concept = result["text"].strip()

    # --- Construct design_concept_with_exploration ---
    # Rebuild EXPLORATION block with the DR-01 SELECTED decision
    dirs_block = "\n\n".join(parsed["directions"]) if parsed["directions"] else ""
    # Find the SELECTED line from DR-01 result
    selected_match = re.search(r"SELECTED: Direction [A-C][^\n]*", dr01_result)
    dr01_selected_line = selected_match.group(0) if selected_match else f"SELECTED: Direction {dr01_meta.get('original_selected', '?')}"
    exploration_block = f"[EXPLORATION]\n{dirs_block}\n\n{dr01_selected_line}\n[END EXPLORATION]"
    design_concept_with_exploration = f"{exploration_block}\n\n---\n\n{dr01_result}\n\n---\n\n{design_concept}"

    # --- Create output state ---
    output_dir.mkdir(parents=True, exist_ok=True)

    # Build final_session_state.json (all keys needed by validator + image gen)
    new_state = {
        "user_preferences": user_preferences_str,
        "current_date": datetime.now().strftime("%Y-%m-%d"),
        "current_year": str(datetime.now().year),
        "original_image_path": str(image_path),
        "dress_analysis": dress_analysis,
        "trend_insights": trend_insights,
        "design_concept": design_concept,
        "design_concept_with_exploration": design_concept_with_exploration,
        "generation_approach": source_state.get("generation_approach", "hybrid"),
    }
    (output_dir / "final_session_state.json").write_text(json.dumps(new_state, indent=2))

    # Write design_concept as text file (convention for run.py reports)
    (output_dir / "03_design_concept_v1.txt").write_text(design_concept_with_exploration)

    # Save expansion metadata
    metadata = {
        "experiment": "DR-01-expand",
        "mode": mode,
        "dr01_run": str(dr01_run),
        "source_run": str(source_run),
        "case_id": case_data.get("case_id"),
        "configured_model": result["configured_model"],
        "model_version": result["model_version"],
        "input_tokens": result["input_tokens"],
        "output_tokens": result["output_tokens"],
        "cost_usd": result["cost_usd"],
        "latency_s": result["latency_s"],
        "run_date": datetime.now().isoformat(),
    }
    (output_dir / "dr01_expand_metadata.json").write_text(json.dumps(metadata, indent=2))

    print(f"\n✓ Done in {result['latency_s']}s")
    print(f"  model_version: {result['model_version']}")
    print(f"  tokens: {result['input_tokens']} in / {result['output_tokens']} out")
    print(f"  cost: ${result['cost_usd']:.5f}")
    print(f"  output: {output_dir}")

    print(f"\n{'='*60}")
    print("EXPANDED DESIGN CONCEPT (first 1200 chars):")
    print(f"{'='*60}")
    print(design_concept[:1200])


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Expand a DR-01 SELECTED into a full design concept")
    parser.add_argument("--dr01-run", required=True, help="Path to DR-01 run dir (run_12 or run_13)")
    parser.add_argument("--source-run", required=True, help="Original source run for dress_analysis + trend_insights")
    parser.add_argument("--case", required=True, help="Path to test case JSON")
    parser.add_argument("--output-run", help="Output run directory (auto-computed if omitted)")
    parser.add_argument("--no-confirm", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
