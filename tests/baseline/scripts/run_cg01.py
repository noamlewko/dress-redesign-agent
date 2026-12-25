"""
CG-01 — Independent Candidate Generation Experiment.

Research question: does independent per-direction generation produce more diverse,
creative, fashionable, and garment-specific design alternatives than single-call exploration?

Control:  standard DesignCreatorAgent via run.py (1 call → EXPLORATION block with 3 directions)
Candidate: 3 independent API calls, one direction each, no cross-call context, no retries

Usage:
    # Run candidate only (3 independent direction calls):
    python3 tests/baseline/scripts/run_cg01.py \\
        --case tests/baseline/test_cases/dev_03.json \\
        --prior-run tests/baseline/results/dev_03/run_05 \\
        --mode candidate --no-confirm

    # Run control only (DesignCreatorAgent via run.py):
    python3 tests/baseline/scripts/run_cg01.py \\
        --case tests/baseline/test_cases/dev_03.json \\
        --prior-run tests/baseline/results/dev_03/run_05 \\
        --mode control --no-confirm

    # Run both and build anonymized comparison:
    python3 tests/baseline/scripts/run_cg01.py \\
        --case tests/baseline/test_cases/dev_03.json \\
        --prior-run tests/baseline/results/dev_03/run_05 \\
        --mode both --no-confirm
"""
import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from google import genai
    from google.genai import types as genai_types
except ImportError:
    genai = None
    genai_types = None

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
RESULTS_ROOT = PROJECT_ROOT / "tests" / "baseline" / "results"
CG01_ROOT = RESULTS_ROOT / "cg01"

DIRECTION_MODEL = "gemini-2.5-flash"

EXPOSURE_FULL = {
    "minimal":  "minimal — covered and elegant",
    "moderate": "moderate — some skin",
    "bold":     "bold — I love skin exposure",
}


# ---------------------------------------------------------------------------
# User preferences formatting (matches production format_preferences in run.py)
# ---------------------------------------------------------------------------

def format_preferences(prefs: dict) -> str:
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
# Single-direction prompt
# ---------------------------------------------------------------------------

_SINGLE_DIRECTION_TEMPLATE = """\
You are an Israeli fashion designer — Dodo Bar Or meets Tel Aviv street style. You know exactly what works in {current_year}: confident, a little sexy, never over-dressed.

**The one standard that applies to every single design, without exception:**
Every woman who wears this redesigned dress should look like a fashion insider — someone with taste and a point of view. Not "nice dress." THAT dress. The one people stop and ask about.
This applies to casual, work, evening, wedding — all of it. Even the most understated design must have one detail that makes it feel intentional and special. If a design could have come off any high-street rack without thought, it has failed. There must always be something — a proportion, a fabric moment, a structural choice — that signals: this person knows fashion.

---

**INPUTS:**

DRESS ANALYSIS:
{dress_analysis}

TREND INSIGHTS:
{trend_insights}

USER PREFERENCES:
{user_preferences}

---

**DESIGN PROCESS:**

**1. Read the original garment first**

Before writing the direction, extract from the dress analysis:
- **Silhouette:** what structural transformation does it allow or prevent?
- **Fabric type and properties:** stretch (jersey, knit), structured (crepe, poplin, tweed), or fluid (chiffon, georgette)? What can it physically support?
- **Distinctive features (Section 9):** what makes THIS garment specific. The direction must engage at least one of these explicitly — preserve, emphasize, or deliberately transform it.
- **Unknown properties (Section 10):** do not design around assumed properties.
- **Open questions (Section 11):** are there constructive or visual properties of this garment that suggest an unexplored design direction?

---

**CONSTRAINTS:**

**Change level — read from user preferences and follow strictly:**

- **Light:** Work WITH the existing dress. Do NOT replace fabric, do NOT rebuild the bodice, do NOT create a new pattern. Only ADD or SUBTRACT: trim at hem, open back cut, side slit, minor neckline adjustment, or a fabric insert at an existing seam line. Maximum 2 changes. The original dress must still be clearly recognizable.
  ⚠️ Light means limited physical intervention, not an invisible result. The redesigned garment must look meaningfully different — a viewer must immediately notice at least one clear exterior visual change. An interior-only intervention with zero exterior visual effect does not qualify as a light redesign. Prioritize surface over structure when both achieve the same visible result.

- **Moderate:** Can modify the silhouette modestly (e.g. add volume to the skirt, convert waistline, reshape the back significantly). Can add fabric inserts at existing seam lines. Cannot completely rebuild the bodice from scratch. Cannot replace the main fabric — additions only.

- **Radical:** Major structural reconstruction — but the original dress is still the physical base. May completely change the silhouette, add large sections of new fabric, change the neckline entirely, rework the waistline dramatically. May NOT replace the entire original fabric or build a new dress from scratch.

**Skin exposure — read from user preferences and follow strictly:**
- **Minimal:** No open back, no cutouts, no deep necklines, no slits. Elegance through structure and fabric — not skin.
- **Moderate:** One skin-baring element only. Not multiple at once.
- **Bold:** Multiple skin-baring elements are allowed.

**Occasion:**
- **Casual:** effortless and wearable — but still has that one fashion detail
- **Work:** professional and structured — never boring, always intentional
- **Evening:** statement-worthy, amplify the design's best quality
- **Wedding:** highest stakes — memorable and moment-worthy, still true to her style

**Age:**
- **Under 25:** "Where did you get that" energy. Avoid costume, bridal, or overly formal.
- **25–33:** Intentional and cool. Avoid try-hard or overly trend-chasing.
- **34–44:** Quality over novelty. A twist on a classic reads better than a full statement piece.
- **45+:** Sophistication with character. Not trying to look younger — not disappearing into conservatism.

**Fabric:**
- Read the original fabric from the dress analysis before proposing any addition.
- For stretch fabrics (jersey, knit): additions at existing seam edges avoid distortion; cutting into the body causes puckering. State the attachment point.
- For structured fabrics (crepe, poplin, tweed): additions can be inset at any seam; weight matching is critical.
- For fluid fabrics (chiffon, georgette): heavy embellishment anchors and kills drape. Same or lighter-weight additions layer well.
- If the fabric is inferred rather than confirmed: state the assumption explicitly.

---

**TASK:**

Generate exactly ONE creative design direction for this specific garment.

This direction is one of three that will be generated independently for a selection exercise. It must:
1. Use a genuinely distinct design mechanism for THIS garment — not a generic alteration that would apply to any dress.
2. Engage at least one distinctive feature from Section 9 of the dress analysis in a non-trivial way.
3. Be physically achievable on this specific garment given its fabric and construction.
4. Meet the stated change_level, skin exposure, occasion, and age requirements.
5. Produce a visually distinctive redesign that someone would notice and ask about.

Do NOT generate alternatives, comparisons, or explanations of what you chose not to do.
Do NOT reference "Direction A/B/C" or any other direction.
Do NOT generate a full design concept (heritage silhouette, transformation plan, IMAGE_PROMPT) — a direction description only.

---

**OUTPUT:**

```
[DIRECTION]
[Memorable Direction Name]: 2-3 sentences covering what the central design move is, what makes it specific to this garment, and that it is physically achievable on this fabric.
[END DIRECTION]
```

Replace "Memorable Direction Name" with a 2-5 word label for the direction (e.g. "Keyhole Tie-Back", "Geometric Open Back", "Metallic Waist Insert").
"""


def build_single_direction_prompt(case_data: dict, dress_analysis: str, trend_insights: str) -> str:
    """Build the prompt for one independent direction call, matching production context."""
    user_prefs = format_preferences(case_data.get("user_preferences", {}))
    current_year = str(datetime.now().year)
    return _SINGLE_DIRECTION_TEMPLATE.format(
        current_year=current_year,
        dress_analysis=dress_analysis,
        trend_insights=trend_insights,
        user_preferences=user_prefs,
    )


# ---------------------------------------------------------------------------
# Matched comparison prompts
# (Both control and candidate use: same system_instruction, same image,
#  same garment context + constraints. Only the generation task differs.)
# ---------------------------------------------------------------------------

# Shared persona placed in system_instruction for both control and candidate
_MATCHED_PERSONA = """\
You are an Israeli fashion designer — Dodo Bar Or meets Tel Aviv street style. You know exactly what works in {current_year}: confident, a little sexy, never over-dressed.

**The one standard that applies to every single design, without exception:**
Every woman who wears this redesigned dress should look like a fashion insider — someone with taste and a point of view. Not "nice dress." THAT dress. The one people stop and ask about.
This applies to casual, work, evening, wedding — all of it. Even the most understated design must have one detail that makes it feel intentional and special. If a design could have come off any high-street rack without thought, it has failed. There must always be something — a proportion, a fabric moment, a structural choice — that signals: this person knows fashion.\
"""

# Shared garment context + constraints placed in the user message for both
_MATCHED_GARMENT_CONTEXT_TEMPLATE = """\
**INPUTS:**

DRESS ANALYSIS:
{dress_analysis}

TREND INSIGHTS:
{trend_insights}

USER PREFERENCES:
{user_preferences}

---

**CONSTRAINTS:**

**Change level — read from user preferences and follow strictly:**

- **Light:** Work WITH the existing dress. Do NOT replace fabric, do NOT rebuild the bodice, do NOT create a new pattern. Only ADD or SUBTRACT: trim at hem, open back cut, side slit, minor neckline adjustment, or a fabric insert at an existing seam line. Maximum 2 changes. The original dress must still be clearly recognizable.
  ⚠️ Light means limited physical intervention, not an invisible result. Even at light level, the redesigned garment must look meaningfully different — a viewer must immediately notice at least one clear exterior visual change.

- **Moderate:** Can modify the silhouette modestly (add volume to the skirt, convert waistline, reshape the back significantly). Can add fabric inserts at existing seam lines. Cannot completely rebuild the bodice from scratch. Cannot replace the main fabric — additions only.

- **Radical:** Major structural reconstruction — but the original dress is still the physical base. May completely change the silhouette, add large sections of new fabric, change the neckline entirely, rework the waistline dramatically. May NOT replace the entire original fabric or build a new dress from scratch.

**Skin exposure — read from user preferences and follow strictly:**
- **Minimal:** No open back, no cutouts, no deep necklines, no slits. Elegance through structure and fabric — not skin.
- **Moderate:** One skin-baring element only. Not multiple at once.
- **Bold:** Multiple skin-baring elements are allowed.

**Occasion:**
- **Casual:** effortless and wearable — but still has that one fashion detail
- **Work:** professional and structured — never boring, always intentional
- **Evening:** statement-worthy, amplify the design's best quality
- **Wedding:** highest stakes — memorable and moment-worthy, still true to her style

**Age:**
- **Under 25:** "Where did you get that" energy. Avoid costume, bridal, or overly formal.
- **25–33:** Intentional and cool. Avoid try-hard or overly trend-chasing.
- **34–44:** Quality over novelty. A twist on a classic reads better than a full statement piece.
- **45+:** Sophistication with character. Not trying to look younger — not disappearing into conservatism.

**Fabric:**
- Read the original fabric from the dress analysis before proposing any addition.
- For stretch fabrics (jersey, knit): additions at existing seam edges avoid distortion; cutting into the body causes puckering. State the attachment point.
- For structured fabrics (crepe, poplin, tweed): additions can be inset at any seam; weight matching is critical.
- For fluid fabrics (chiffon, georgette): heavy embellishment anchors and kills drape. Same or lighter-weight additions layer well.
- If the fabric is inferred rather than confirmed: state the assumption explicitly.\
"""

# Matched control task: joint generation (3 directions + SELECTED in one call)
_MATCHED_CONTROL_TASK_TEMPLATE = """\

---

**TASK (MATCHED CONTROL — EXPLORATION ONLY):**

Explore three genuinely different design directions for this specific garment. Write them in a clearly marked [EXPLORATION] block.

Differ in design **strategy** — not in fabric color, trim detail, or neckline variant. A direction is a different answer to the question "what is the central design move?" — not a variation on the same move.

What "different strategy" means — examples, not mandatory formulas:
- **Feature-led:** take the garment's most distinctive structural element and amplify or deliberately transform it
- **Material-led:** let a material contrast or unexpected addition define the concept, without structural change
- **Silhouette-led:** shift the garment's silhouette relationship (proportion, volume, length) as the primary move

If two of your directions feel like variants of the same idea, replace one.

Each direction: 1–2 sentences covering what the central design move is, what makes it specific to THIS garment, and that it is physically achievable on this fabric. Engage at least one distinctive feature from Section 9 of the dress analysis.

```
[EXPLORATION]
Direction A — [label]: [1–2 sentences]
Direction B — [label]: [1–2 sentences]
Direction C — [label]: [1–2 sentences]

SELECTED: Direction [X] — Reason: [brief rationale covering:
(1) CHANGE_LEVEL FIT — does the visual impact match the stated change_level?
(2) GARMENT ASSET — does it engage at least one property from Section 9 (Distinctive features) in a non-trivial way?
(3) AESTHETIC DESIRABILITY — why is this the most wearable and sophisticated result for this specific person?
(4) FEASIBILITY — is the core intervention achievable on this specific fabric?]
[END EXPLORATION]
```

Do NOT generate a full design concept (heritage silhouette, transformation plan, IMAGE_PROMPT) — exploration and selection only.\
"""

# Matched candidate task: independent generation (1 direction per call)
_MATCHED_CANDIDATE_TASK_TEMPLATE = """\

---

**TASK (MATCHED CANDIDATE — ONE DIRECTION):**

Generate exactly ONE creative design direction for this specific garment.

This direction is one of three that will be generated independently. It must:
1. Use a genuinely distinct design mechanism for THIS garment — not a generic alteration that would apply to any dress.
2. Engage at least one distinctive feature from Section 9 of the dress analysis in a non-trivial way.
3. Be physically achievable on this specific garment given its fabric and construction.
4. Meet the stated change_level, skin exposure, occasion, and age requirements.
5. Produce a visually distinctive redesign that someone would notice and ask about.

Do NOT generate alternatives, comparisons, or explanations of what you chose not to do.
Do NOT reference "Direction A/B/C" or any other direction.
Do NOT generate a full design concept (heritage silhouette, transformation plan, IMAGE_PROMPT) — a direction description only.

```
[DIRECTION]
[Memorable Direction Name]: 2-3 sentences covering what the central design move is, what makes it specific to this garment, and that it is physically achievable on this fabric.
[END DIRECTION]
```

Replace "Memorable Direction Name" with a 2-5 word label for the direction (e.g. "Keyhole Tie-Back", "Geometric Open Back", "Metallic Waist Insert").\
"""


def build_matched_persona(current_year: str) -> str:
    """Build the shared system instruction (persona) for matched mode."""
    return _MATCHED_PERSONA.format(current_year=current_year)


def build_matched_control_prompt(
    case_data: dict,
    dress_analysis: str,
    trend_insights: str,
) -> str:
    """
    Build the user-message prompt for the matched control (joint EXPLORATION call).
    Pairs with build_matched_persona() as the system_instruction.
    """
    user_prefs = format_preferences(case_data.get("user_preferences", {}))
    garment_ctx = _MATCHED_GARMENT_CONTEXT_TEMPLATE.format(
        dress_analysis=dress_analysis,
        trend_insights=trend_insights,
        user_preferences=user_prefs,
    )
    return garment_ctx + _MATCHED_CONTROL_TASK_TEMPLATE


def build_matched_candidate_prompt(
    case_data: dict,
    dress_analysis: str,
    trend_insights: str,
) -> str:
    """
    Build the user-message prompt for one matched candidate call (single direction).
    Pairs with build_matched_persona() as the system_instruction.
    """
    user_prefs = format_preferences(case_data.get("user_preferences", {}))
    garment_ctx = _MATCHED_GARMENT_CONTEXT_TEMPLATE.format(
        dress_analysis=dress_analysis,
        trend_insights=trend_insights,
        user_preferences=user_prefs,
    )
    return garment_ctx + _MATCHED_CANDIDATE_TASK_TEMPLATE


# ---------------------------------------------------------------------------
# API call
# ---------------------------------------------------------------------------

def call_model(
    prompt: str,
    system_instruction: str = None,
    image_path: str = None,
) -> tuple:
    """
    Direct Gemini API call. Returns (text, model_version, usage).
    usage = {"input_tokens": int, "output_tokens": int}

    Args:
        prompt: The user message text.
        system_instruction: If provided, sets system_instruction in GenerateContentConfig.
        image_path: If provided, prepends inline image bytes to the user message.
    """
    if genai is None:
        raise ImportError("google-genai package not available. Install it with: pip install google-genai")

    api_key = os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError(
            "GOOGLE_API_KEY not set. Export it first:\n"
            "  export GOOGLE_API_KEY=$(grep GOOGLE_API_KEY .env | cut -d= -f2)"
        )

    client = genai.Client(api_key=api_key)

    config = genai_types.GenerateContentConfig(temperature=1.0)
    if system_instruction:
        config.system_instruction = system_instruction

    # Build contents: image (optional) + text
    if image_path:
        img_path = Path(image_path)
        suffix = img_path.suffix.lower()
        mime = "image/jpeg"
        if suffix == ".png":
            mime = "image/png"
        elif suffix == ".webp":
            mime = "image/webp"
        image_bytes = img_path.read_bytes()
        contents = genai_types.Content(
            role="user",
            parts=[
                genai_types.Part(inline_data=genai_types.Blob(mime_type=mime, data=image_bytes)),
                genai_types.Part(text=prompt),
            ],
        )
    else:
        contents = prompt

    response = client.models.generate_content(
        model=DIRECTION_MODEL,
        contents=contents,
        config=config,
    )

    text = response.text or ""
    model_version = getattr(response, "model_version", DIRECTION_MODEL) or DIRECTION_MODEL

    usage: dict = {}
    if hasattr(response, "usage_metadata") and response.usage_metadata:
        usage = {
            "input_tokens": getattr(response.usage_metadata, "prompt_token_count", 0) or 0,
            "output_tokens": getattr(response.usage_metadata, "candidates_token_count", 0) or 0,
        }

    return text, model_version, usage


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def parse_direction_block(text: str):
    """
    Parse a [DIRECTION]...[END DIRECTION] block.
    Returns {"name": str, "description": str} or None if not parseable.

    Handles two formats:
      Format A (key-value): [Name]: <name>\n[Description]: <description>
      Format B (original):  [<Direction Name>]: <description text>
    """
    import re

    match = re.search(r"\[DIRECTION\](.*?)\[END DIRECTION\]", text, re.DOTALL | re.IGNORECASE)
    if not match:
        return None

    content = match.group(1).strip()
    if not content:
        return None

    # Format A: model outputs [Name]: X\n[Description]: Y
    name_key = re.search(r'\[Name\]:\s*([^\n]+)', content, re.IGNORECASE)
    desc_key = re.search(r'\[Description\]:\s*(.+)', content, re.DOTALL | re.IGNORECASE)
    if name_key and desc_key:
        return {
            "name": name_key.group(1).strip(),
            "description": desc_key.group(1).strip(),
        }

    # Format B: [<Direction Name>]: <description>
    name_match = re.match(r"\[([^\]:\n]{2,80})\]\s*:\s*(.+)", content, re.DOTALL)
    if name_match:
        return {
            "name": name_match.group(1).strip(),
            "description": name_match.group(2).strip(),
        }

    # Format C: Name: description (no brackets around name, ≤6 words before the colon)
    plain_match = re.match(r"([^:\n]{2,60})\s*:\s*(.+)", content, re.DOTALL)
    if plain_match:
        candidate_name = plain_match.group(1).strip()
        if len(candidate_name.split()) <= 6:
            return {
                "name": candidate_name,
                "description": plain_match.group(2).strip(),
            }

    return {"name": "Unnamed Direction", "description": content}


def parse_exploration_block_from_control(design_concept_text: str) -> list:
    """
    Extract the 3 directions from a control run's EXPLORATION block.
    Returns list of 3 items [{"name": str, "description": str} | None, ...].
    """
    import re

    match = re.search(
        r"\[EXPLORATION\](.*?)(?:\[END EXPLORATION\]|SELECTED:)",
        design_concept_text,
        re.DOTALL | re.IGNORECASE,
    )
    if not match:
        return [None, None, None]

    block = match.group(1)

    result: dict = {}
    for m in re.finditer(
        r"Direction\s+([A-C])\s*[—\-]\s*([^:\n]+):\s*(.+?)(?=Direction\s+[A-C]\s*[—\-]|$)",
        block,
        re.DOTALL | re.IGNORECASE,
    ):
        label = m.group(1).upper()
        name = m.group(2).strip()
        description = re.sub(r"\s+", " ", m.group(3).strip())
        # Strip surrounding [brackets] the model sometimes adds to descriptions
        description = re.sub(r"^\[(.+)\]$", r"\1", description, flags=re.DOTALL).strip()
        result[label] = {"name": name, "description": description}

    return [result.get("A"), result.get("B"), result.get("C")]


# ---------------------------------------------------------------------------
# Anonymized comparison
# ---------------------------------------------------------------------------

def build_anonymized_comparison(
    control_dirs: list,
    candidate_dirs: list,
    seed_str: str,
) -> tuple:
    """
    Build an anonymized comparison document for human assessment.
    Returns (comparison_text: str, mapping_dict: dict).
    mapping_dict = {"set_A": "control|candidate", "set_B": "candidate|control"}
    The mapping is saved separately — comparison text contains no method labels.
    """
    rng = random.Random(hashlib.md5(seed_str.encode()).hexdigest())

    if rng.random() < 0.5:
        set_a_dirs, set_a_source = control_dirs, "control"
        set_b_dirs, set_b_source = candidate_dirs, "candidate"
    else:
        set_a_dirs, set_a_source = candidate_dirs, "candidate"
        set_b_dirs, set_b_source = control_dirs, "control"

    mapping = {"set_A": set_a_source, "set_B": set_b_source}

    sep = "=" * 56

    lines = [
        "CG-01 — Anonymized Design Direction Comparison",
        sep,
        "",
        "Human assessment instructions:",
        "  Evaluate each set on the dimensions below.",
        "  Which set performed better — Set A or Set B?",
        "  Method labels are hidden in comparison_map.json.",
        "  Do NOT open comparison_map.json until assessment is complete.",
        "",
        sep,
        "SET A",
        sep,
        "",
    ]

    for i, d in enumerate(set_a_dirs, 1):
        if d:
            lines.append(f"Direction {i} — {d.get('name', 'Unnamed')}:")
            lines.append(d.get("description", "(no description)"))
        else:
            lines.append(f"Direction {i} — [PARSE FAILURE: see raw output file]")
        lines.append("")

    lines += [
        sep,
        "SET B",
        sep,
        "",
    ]

    for i, d in enumerate(set_b_dirs, 1):
        if d:
            lines.append(f"Direction {i} — {d.get('name', 'Unnamed')}:")
            lines.append(d.get("description", "(no description)"))
        else:
            lines.append(f"Direction {i} — [PARSE FAILURE: see raw output file]")
        lines.append("")

    lines += [
        sep,
        "Assessment dimensions:",
        "",
        "1. MECHANISM DIVERSITY",
        "   Do the 3 directions use genuinely different design mechanisms",
        "   (structural / material / silhouette / feature-led)?",
        "   Set A / Set B / Equal",
        "",
        "2. FASHION & AESTHETIC VALUE",
        "   Which set has higher aesthetic potential for a fashion-forward redesign?",
        "   Set A / Set B / Equal",
        "",
        "3. GARMENT SPECIFICITY",
        "   Which set more clearly engages THIS garment's distinctive features",
        "   rather than applying generic alterations?",
        "   Set A / Set B / Equal",
        "",
        "4. PERSONALIZATION",
        "   Which set better reflects the user's style, occasion, and preferences?",
        "   Set A / Set B / Equal",
        "",
        "5. PHYSICAL FEASIBILITY",
        "   Which set has more physically feasible directions?",
        "   Set A / Set B / Equal",
        "",
        "6. PREFERRED SET for a human design review:",
        "   Set A / Set B / No preference",
        "",
        "7. FREE NOTES:",
        "",
    ]

    return "\n".join(lines), mapping


# ---------------------------------------------------------------------------
# Control mode — pilot: delegate to run.py (ADK, image via new_message)
# Control mode — matched: direct API, same path as candidate
# ---------------------------------------------------------------------------

def run_control_direct(
    case_data: dict,
    dress_analysis: str,
    trend_insights: str,
    image_path,
    output_dir: Path,
    case_id: str,
) -> tuple:
    """
    Run matched-mode control via direct Gemini API (not ADK).
    Single call with EXPLORATION format, same system_instruction and image as candidate.
    Returns (metadata: dict, parsed_directions: list[dict|None]).
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    current_year = str(datetime.now().year)
    system_instr = build_matched_persona(current_year)
    prompt = build_matched_control_prompt(case_data, dress_analysis, trend_insights)

    metadata: dict = {
        "case_id": case_id,
        "mode": "matched_control",
        "execution": "direct_api",
        "model_configured": DIRECTION_MODEL,
        "has_image": image_path is not None and Path(str(image_path)).exists() if image_path else False,
        "system_instruction_hash": hashlib.md5(system_instr.encode()).hexdigest()[:16],
        "prompt_hash": hashlib.md5(prompt.encode()).hexdigest()[:16],
        "timestamp": datetime.now().isoformat(),
    }

    print(f"\n[CG-01 MATCHED CONTROL] Single EXPLORATION call …")
    t0 = time.time()

    try:
        text, model_version, usage = call_model(
            prompt,
            system_instruction=system_instr,
            image_path=str(image_path) if image_path else None,
        )
        elapsed = round(time.time() - t0, 2)

        (output_dir / "matched_control_raw.txt").write_text(text, encoding="utf-8")

        parsed_dirs = parse_exploration_block_from_control(text)

        input_tok = usage.get("input_tokens", 0)
        output_tok = usage.get("output_tokens", 0)
        estimated_cost = round(input_tok * 0.30e-6 + output_tok * 2.50e-6, 6)

        metadata.update({
            "model_version": model_version,
            "elapsed_s": elapsed,
            "usage": usage,
            "estimated_cost_usd": estimated_cost,
            "parsed": [d is not None for d in parsed_dirs],
        })

        n_parsed = sum(1 for d in parsed_dirs if d)
        print(f"  → {model_version} | {elapsed}s | {input_tok}/{output_tok} tok | ${estimated_cost:.6f} | {n_parsed}/3 parsed")

    except Exception as exc:
        elapsed = round(time.time() - t0, 2)
        print(f"  → ❌ matched control call failed: {exc}")
        parsed_dirs = [None, None, None]
        metadata["error"] = str(exc)
        metadata["elapsed_s"] = elapsed

    (output_dir / "matched_control_metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    return metadata, parsed_dirs


def run_control(
    case_path: Path,
    image_path,
    prior_run_path: Path,
    no_confirm: bool,
) -> Path:
    """
    Run DesignCreatorAgent via run.py (single-agent mode).
    Returns the path to the created run directory, or None on failure.
    """
    run_script = PROJECT_ROOT / "tests" / "baseline" / "scripts" / "run.py"

    cmd = [
        sys.executable, str(run_script),
        "single",
        "--case", str(case_path),
        "--agent", "DesignCreatorAgent",
        "--prior-run", str(prior_run_path),
    ]

    if image_path and Path(image_path).exists():
        cmd += ["--image", str(image_path)]

    if no_confirm:
        cmd.append("--no-confirm")

    print(f"\n[CG-01 CONTROL] {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=False, text=True)

    if result.returncode != 0:
        print(f"[CG-01 CONTROL] run.py exited with code {result.returncode}")
        return None

    # Find the most recently created run directory for this case
    case_id = case_path.stem
    case_results = RESULTS_ROOT / case_id
    if not case_results.exists():
        return None

    run_dirs = sorted(
        [d for d in case_results.iterdir() if d.is_dir() and d.name.startswith("run_")],
        key=lambda d: d.stat().st_mtime,
        reverse=True,
    )
    return run_dirs[0] if run_dirs else None


# ---------------------------------------------------------------------------
# Candidate mode: 3 independent direction calls
# ---------------------------------------------------------------------------

def run_candidate(
    case_data: dict,
    dress_analysis: str,
    trend_insights: str,
    output_dir: Path,
    case_id: str,
    image_path=None,
    execution: str = "pilot",
) -> tuple:
    """
    Make 3 independent direction API calls and save results to output_dir.
    Returns (metadata: dict, parsed_directions: list[dict|None]).

    Args:
        execution: "pilot" = text-only (original CG-01 pilot);
                   "matched" = same system_instruction + image as matched control.
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    if execution == "matched":
        current_year = str(datetime.now().year)
        system_instr = build_matched_persona(current_year)
        prompt = build_matched_candidate_prompt(case_data, dress_analysis, trend_insights)
        effective_image = str(image_path) if image_path and Path(str(image_path)).exists() else None
    else:
        system_instr = None
        prompt = build_single_direction_prompt(case_data, dress_analysis, trend_insights)
        effective_image = None

    metadata: dict = {
        "case_id": case_id,
        "mode": "candidate",
        "execution": execution,
        "model_configured": DIRECTION_MODEL,
        "has_image": effective_image is not None,
        "prompt_hash": hashlib.md5(prompt.encode()).hexdigest()[:16],
        "calls": [],
        "timestamp": datetime.now().isoformat(),
    }

    parsed_directions = []

    for call_num in range(1, 4):
        print(f"\n[CG-01 CANDIDATE] Direction call {call_num}/3 …")
        t0 = time.time()

        try:
            text, model_version, usage = call_model(
                prompt,
                system_instruction=system_instr,
                image_path=effective_image,
            )
            elapsed = round(time.time() - t0, 2)

            raw_file = output_dir / f"direction_{call_num}_raw.txt"
            raw_file.write_text(text, encoding="utf-8")

            parsed = parse_direction_block(text)
            parsed_directions.append(parsed)

            input_tok = usage.get("input_tokens", 0)
            output_tok = usage.get("output_tokens", 0)
            estimated_cost = round(input_tok * 0.30e-6 + output_tok * 2.50e-6, 6)

            call_meta: dict = {
                "call_num": call_num,
                "model_version": model_version,
                "elapsed_s": elapsed,
                "usage": usage,
                "estimated_cost_usd": estimated_cost,
                "parsed": parsed is not None,
                "parsed_name": parsed.get("name") if parsed else None,
            }
            metadata["calls"].append(call_meta)

            status = f"parsed: {parsed['name']}" if parsed else "⚠️  PARSE FAILURE"
            print(f"  → {model_version} | {elapsed}s | {input_tok}/{output_tok} tok | ${estimated_cost:.6f} | {status}")

        except Exception as exc:
            elapsed = round(time.time() - t0, 2)
            print(f"  → ❌ call {call_num} failed: {exc}")
            parsed_directions.append(None)
            metadata["calls"].append({
                "call_num": call_num,
                "error": str(exc),
                "elapsed_s": elapsed,
                "parsed": False,
            })

    # Save combined directions (EXPLORATION-like layout, no SELECTED line)
    combined_lines = ["[EXPLORATION-CG01]"]
    for label, parsed in zip(["A", "B", "C"], parsed_directions):
        num = ord(label) - ord("A") + 1
        if parsed:
            combined_lines.append(
                f"Direction {label} — {parsed['name']}: {parsed['description']}"
            )
        else:
            combined_lines.append(
                f"Direction {label} — [PARSE FAILURE: see direction_{num}_raw.txt]"
            )
    combined_lines.append("[END EXPLORATION-CG01]")

    (output_dir / "cg01_candidate.txt").write_text(
        "\n".join(combined_lines), encoding="utf-8"
    )

    total_cost = round(sum(c.get("estimated_cost_usd", 0) for c in metadata["calls"]), 6)
    metadata["total_estimated_cost_usd"] = total_cost
    metadata["total_elapsed_s"] = round(
        sum(c.get("elapsed_s", 0) for c in metadata["calls"]), 2
    )

    (output_dir / "cg01_metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    n_parsed = sum(1 for d in parsed_directions if d)
    print(f"\n[CG-01 CANDIDATE] Done — {n_parsed}/3 parsed | ${total_cost:.6f}")
    return metadata, parsed_directions


# ---------------------------------------------------------------------------
# Prior-state loader
# ---------------------------------------------------------------------------

def load_prior_state_texts(prior_run_path: Path) -> tuple:
    """Load dress_analysis and trend_insights from a prior run's final_session_state.json."""
    state_file = prior_run_path / "final_session_state.json"
    if not state_file.exists():
        raise FileNotFoundError(f"final_session_state.json not found in {prior_run_path}")

    state = json.loads(state_file.read_text(encoding="utf-8"))
    dress_analysis = state.get("dress_analysis", "")
    trend_insights = state.get("trend_insights", "")

    if not dress_analysis:
        raise ValueError(f"dress_analysis missing or empty in {state_file}")
    if not trend_insights:
        raise ValueError(f"trend_insights missing or empty in {state_file}")

    return dress_analysis, trend_insights


# ---------------------------------------------------------------------------
# Direction expansion: single direction → full design concept
# ---------------------------------------------------------------------------

_EXPANSION_PROMPT_TEMPLATE = """\
{persona}

**GARMENT CONTEXT:**
{garment_context}

**TASK — EXPAND A PRE-SELECTED DESIGN DIRECTION:**

The following design direction has been chosen for development.
Your task is to expand it into a full design concept in the exact format below.

CRITICAL RULES:
- Do NOT change, simplify, or reinterpret the direction's core mechanism.
- Do NOT add new mechanisms not implied by the direction.
- Preserve the direction's creative intent exactly as described.
- {expansion_note}

**PRE-SELECTED DIRECTION:**
{direction_text}

Produce the full design concept using this exact structure:

**⚠️ HERITAGE SILHOUETTE:** [Era + style name] — [why this silhouette fits this garment and direction, 1 sentence]
**⚠️ STYLE FABRIC/MATERIAL:** [which original fabric is retained / what is added]
**MODERN ELEMENT:** [the specific intervention from the direction, in 1 sentence]

**TRANSFORMATION PLAN:**
PRESERVE: [list of original elements that remain completely unchanged]
MODIFY: [specific changes — reference the direction's mechanism directly]
ADD: [any new materials, hardware, or structural elements]
REMOVE: [anything physically removed]
HOW: [step-by-step construction guidance, minimum 2 steps]
PHYSICAL DEPENDENCY: [specific construction verification required, including any feasibility concerns identified in the direction. If the change_level compliance is borderline, state your reasoning here.]

**IMAGE_PROMPT:** [Full garment description integrating original features + the modification, in one flowing paragraph]

Neckline: [description]
Sleeves: [description]
Length: [description]
Silhouette: [description]
Fabric combination: [description]
Color: [description]
Key design details:
  1. [most prominent visual detail]
  2. [secondary visual detail]
Seamstress notes: [one specific construction safety note]
Overall vision: [1–2 sentences capturing the design intent]
"""


def build_expansion_prompt(
    direction_text: str,
    case_data: dict,
    dress_analysis: str,
    trend_insights: str,
    expansion_note: str = "Proceed with the direction as given.",
) -> str:
    prefs = case_data.get("user_preferences", {})
    current_year = str(datetime.now().year)
    persona = build_matched_persona(current_year)
    garment_context = _MATCHED_GARMENT_CONTEXT_TEMPLATE.format(
        dress_analysis=dress_analysis,
        trend_insights=trend_insights,
        user_preferences=format_preferences(prefs),
        change_level=prefs.get("change_level", ""),
        skin_exposure=prefs.get("skin_exposure", ""),
        occasion=prefs.get("occasion", ""),
        style=prefs.get("style", ""),
        age=prefs.get("age", ""),
    )
    return _EXPANSION_PROMPT_TEMPLATE.format(
        persona=persona,
        garment_context=garment_context,
        direction_text=direction_text.strip(),
        expansion_note=expansion_note,
    )


def expand_direction(
    direction_text: str,
    case_data: dict,
    dress_analysis: str,
    trend_insights: str,
    output_dir: Path,
    label: str,
    image_path: str = None,
    expansion_note: str = "Proceed with the direction as given.",
) -> dict:
    """
    Expand a single direction into a full design concept.
    Returns metadata dict with text output + token/cost info.
    Does NOT write state — call prepare_expansion_state() next.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    prompt = build_expansion_prompt(
        direction_text, case_data, dress_analysis, trend_insights, expansion_note
    )
    print(f"\n[EXPAND] Expanding direction '{label}' …")
    t0 = time.time()
    text, model_version, usage = call_model(
        prompt, system_instruction=None, image_path=image_path
    )
    elapsed = round(time.time() - t0, 2)
    if not text:
        print(f"  → ❌ expansion failed")
        return {}

    cost = round(usage.get("input_tokens", 0) * 0.30e-6 + usage.get("output_tokens", 0) * 2.50e-6, 6)
    print(
        f"  → {model_version} | {elapsed:.1f}s | "
        f"{usage.get('input_tokens', 0)}/{usage.get('output_tokens', 0)} tok | "
        f"${cost:.6f}"
    )

    out_file = output_dir / f"{label}_concept_raw.txt"
    out_file.write_text(text, encoding="utf-8")

    meta = {
        "label": label,
        "model_version": model_version,
        "elapsed_s": elapsed,
        "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "estimated_cost_usd": cost,
        "output_file": str(out_file),
    }
    (output_dir / f"{label}_concept_metadata.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return meta


def prepare_expansion_state(
    expanded_concept_text: str,
    prior_run_path: Path,
    output_run_dir: Path,
) -> Path:
    """
    Create a new state directory for downstream validation/image-gen.
    Copies prior_run_path state and injects expanded_concept as design_concept.
    Returns output_run_dir.
    """
    output_run_dir = Path(output_run_dir)
    output_run_dir.mkdir(parents=True, exist_ok=True)

    prior_state_file = prior_run_path / "final_session_state.json"
    state = json.loads(prior_state_file.read_text(encoding="utf-8"))

    # Clear downstream keys so validator/image-gen start fresh
    for k in ("final_design_concept", "sketch_path", "sketch_validation",
              "seamstress_guide", "seamstress_validation",
              "image_gate_blocked", "image_gate_reason",
              "sketch_validation_status", "seamstress_validation_status"):
        state.pop(k, None)

    state["design_concept"] = expanded_concept_text
    state["design_concept_with_exploration"] = expanded_concept_text

    out_state = output_run_dir / "final_session_state.json"
    out_state.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return output_run_dir


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="CG-01 — Independent Candidate Generation Experiment",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--case", required=True, help="Path to test case JSON")
    parser.add_argument(
        "--prior-run", required=True,
        help="Path to prior run directory containing final_session_state.json"
    )
    parser.add_argument(
        "--mode", choices=["control", "candidate", "both"], default="both",
        help="Which part of the experiment to run (default: both)"
    )
    parser.add_argument(
        "--execution",
        choices=["pilot", "matched"],
        default="pilot",
        help=(
            "pilot: original CG-01 pilot — ADK control (image via new_message) + text-only candidate. "
            "matched: same execution path, image, system_instruction, and generation settings for both. "
            "(default: pilot)"
        ),
    )
    parser.add_argument(
        "--results-dir", default=str(CG01_ROOT),
        help="Root directory for CG-01 output (default: tests/baseline/results/cg01)"
    )
    parser.add_argument("--no-confirm", action="store_true", help="Skip confirmation prompt")
    args = parser.parse_args()

    case_path = Path(args.case)
    prior_run_path = Path(args.prior_run)
    results_root = Path(args.results_dir)

    if not case_path.exists():
        print(f"❌ Case file not found: {case_path}")
        sys.exit(1)
    if not prior_run_path.exists():
        print(f"❌ Prior run not found: {prior_run_path}")
        sys.exit(1)

    case_data = json.loads(case_path.read_text(encoding="utf-8"))
    case_id = case_path.stem

    # Locate garment image
    images_dir = PROJECT_ROOT / "tests" / "baseline" / "images"
    image_path = next(
        (images_dir / f"{case_id}{ext}" for ext in (".jpg", ".jpeg", ".png")
         if (images_dir / f"{case_id}{ext}").exists()),
        None,
    )

    dress_analysis, trend_insights = load_prior_state_texts(prior_run_path)

    case_cg01_dir = results_root / case_id
    if args.execution == "matched":
        candidate_dir = case_cg01_dir / "matched_candidate"
        control_dir = case_cg01_dir / "matched_control"
    else:
        candidate_dir = case_cg01_dir / "candidate"
        control_dir = None  # pilot control uses run.py output

    sep = "=" * 60
    print(f"\n{sep}")
    print(f"CG-01 Experiment — {case_id}")
    print(f"Mode        : {args.mode}")
    print(f"Execution   : {args.execution}")
    print(f"Prior run   : {prior_run_path}")
    print(f"Output root : {case_cg01_dir}")
    if image_path:
        print(f"Image       : {image_path}")
    print(sep)

    if not args.no_confirm:
        answer = input("\nProceed? [y/N] ").strip().lower()
        if answer != "y":
            print("Aborted.")
            sys.exit(0)

    control_run_dir = None
    control_matched_dirs = None
    candidate_metadata = None
    candidate_parsed: list = []

    # ── Control ────────────────────────────────────────────────────────────
    if args.mode in ("control", "both"):
        if args.execution == "matched":
            print(f"\n{'─'*40}\nCONTROL — direct API EXPLORATION (matched)\n{'─'*40}")
            ctrl_meta, control_matched_dirs = run_control_direct(
                case_data, dress_analysis, trend_insights,
                image_path, control_dir, case_id,
            )
            case_cg01_dir.mkdir(parents=True, exist_ok=True)
            print(f"✅ Matched control: {control_dir}")
        else:
            print(f"\n{'─'*40}\nCONTROL — DesignCreatorAgent via run.py\n{'─'*40}")
            control_run_dir = run_control(case_path, image_path, prior_run_path, no_confirm=True)
            if control_run_dir:
                case_cg01_dir.mkdir(parents=True, exist_ok=True)
                (case_cg01_dir / "control_ref.json").write_text(
                    json.dumps({
                        "case_id": case_id,
                        "run_dir": str(control_run_dir),
                        "run_name": control_run_dir.name,
                        "prior_run": str(prior_run_path),
                        "timestamp": datetime.now().isoformat(),
                    }, indent=2),
                    encoding="utf-8",
                )
                print(f"✅ Control: {control_run_dir}")
            else:
                print("❌ Control run failed")

    # ── Candidate ──────────────────────────────────────────────────────────
    if args.mode in ("candidate", "both"):
        print(f"\n{'─'*40}\nCANDIDATE — 3 independent direction calls ({args.execution})\n{'─'*40}")
        candidate_metadata, candidate_parsed = run_candidate(
            case_data, dress_analysis, trend_insights,
            candidate_dir, case_id,
            image_path=image_path,
            execution=args.execution,
        )

    # ── Anonymized comparison ──────────────────────────────────────────────
    if args.mode == "both" and candidate_parsed:
        # Collect control directions depending on execution mode
        if args.execution == "matched" and control_matched_dirs:
            control_dirs = control_matched_dirs
            comp_suffix = "_matched"
        elif args.execution == "pilot" and control_run_dir:
            # Locate design_concept file from ADK control run
            concept_file = None
            for suffix in ("_v2.txt", "_v1.txt"):
                cf = control_run_dir / f"03_design_concept{suffix}"
                if cf.exists():
                    concept_file = cf
                    break
            if concept_file:
                control_dirs = parse_exploration_block_from_control(
                    concept_file.read_text(encoding="utf-8")
                )
            else:
                print("⚠️  design_concept file not found in control run — comparison will have placeholders")
                control_dirs = [None, None, None]
            comp_suffix = ""
        else:
            control_dirs = None
            comp_suffix = ""

        if control_dirs is not None:
            print(f"\n{'─'*40}\nBuilding anonymized comparison\n{'─'*40}")
            seed_str = f"{case_id}_cg01_{args.execution}_comparison"
            comparison_text, comparison_map = build_anonymized_comparison(
                control_dirs, candidate_parsed, seed_str
            )

            comp_file = case_cg01_dir / f"comparison{comp_suffix}.txt"
            map_file = case_cg01_dir / f"comparison{comp_suffix}_map.json"
            comp_file.write_text(comparison_text, encoding="utf-8")
            map_file.write_text(json.dumps(comparison_map, indent=2), encoding="utf-8")
            print(f"✅ {comp_file.name} saved to {case_cg01_dir}")
            print(f"   (mapping hidden in {map_file.name} — open only after assessment)")

    print(f"\n{sep}")
    print("CG-01 complete.")
    if control_run_dir:
        print(f"  Control  : {control_run_dir}")
    elif control_dir and control_dir.exists():
        print(f"  Control  : {control_dir}")
    if candidate_metadata:
        print(f"  Candidate: {candidate_dir}")
        cost = candidate_metadata.get("total_estimated_cost_usd", 0)
        print(f"  Cost     : ${cost:.6f}")
    print(sep)


if __name__ == "__main__":
    main()
