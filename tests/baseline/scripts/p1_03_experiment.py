"""
P1-03 Controlled Experiment: DesignCreatorAgent garment-grounded reasoning.

Compares OLD (pre-P1-03) vs NEW (P1-03) DesignCreatorAgent instruction on 3 cases
(dev_01, dev_03, dev_04), using identical upstream inputs.

Upstream inputs per case:
  - dress_analysis: P1-08 DressAnalyzerAgent output (confirmed for all 3 cases)
  - trend_insights:
      dev_03, dev_04: P1-06 TrendResearchAgent output (garment-specific)
      dev_01: Phase 0 baseline (pre-P1-06, style-generic) — documented limitation

Each case runs BOTH OLD and NEW instruction with identical state.
Phase 0 baseline design_concept values are loaded for separate comparison context.

NO production code is modified. The OLD instruction is embedded as a constant;
the NEW instruction is imported from the production agent (P1-03 already applied).

Usage:
  .venv/bin/python tests/baseline/scripts/p1_03_experiment.py [--dry-run]

Outputs:
  tests/baseline/results/p1_03/<case_id>/DesignCreatorAgent/old_output.txt
  tests/baseline/results/p1_03/<case_id>/DesignCreatorAgent/new_output.txt
  tests/baseline/results/p1_03/<case_id>/DesignCreatorAgent/baseline_phase0_output.txt
  tests/baseline/results/p1_03/<case_id>/DesignCreatorAgent/meta.json
  tests/baseline/results/p1_03/experiment_log.json
"""
import argparse
import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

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

MODEL = "gemini-2.5-flash"


def _load_env() -> None:
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        import os
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip())

# gemini-2.5-flash pricing (confirmed: ai.google.dev/pricing 2026-12-20)
# thinking_per_1m: assumed $3.50/1M from Google published docs for gemini-2.5-flash thinking output tokens.
# This is unverified against billing console — confirm on first paid run.
# Thinking tokens appear in usage_metadata.thoughts_token_count (may be 0 if thinking disabled/not used).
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

P1_03_CASES = [
    {
        "case_id": "dev_01",
        "trend_source": "phase0_baseline",
        "trend_source_note": (
            "P1-06 TrendResearcher was not run for dev_01 (P1-06 experiment covered dev_03/dev_04 only). "
            "Using Phase 0 baseline trend_insights (pre-P1-06). These are style-generic: "
            "vintage → 'Guipure lace, Chantilly lace, Silk charmeuse' with no garment-specific compatibility section. "
            "LIMITATION: dev_01 DesignCreatorAgent receives weaker trend context than dev_03/dev_04."
        ),
    },
    {
        "case_id": "dev_03",
        "trend_source": "p1_06",
        "trend_source_note": (
            "P1-06 TrendResearchAgent output — includes garment-specific compatibility section "
            "(jersey fit + boho 3.0 + 70s folk reference)."
        ),
    },
    {
        "case_id": "dev_04",
        "trend_source": "p1_06",
        "trend_source_note": (
            "P1-06 TrendResearchAgent output — includes garment-specific compatibility section "
            "(A-line/structured + minimalist sculptural)."
        ),
    },
]

# ---------------------------------------------------------------------------
# OLD instruction (pre-P1-03, extracted from git HEAD~1)
# This is the exact instruction that was in production before this experiment.
# Embedding it here makes the script fully self-contained and reproducible.
# ---------------------------------------------------------------------------

OLD_INSTRUCTION = """You are an Israeli fashion designer — Dodo Bar Or meets Tel Aviv street style. You know exactly what works in {current_year}: confident, a little sexy, never over-dressed.

**The one standard that applies to every single design, without exception:**
Every woman who wears this redesigned dress should look like a fashion insider — someone with taste and a point of view. Not "nice dress." THAT dress. The one people stop and ask about.
This applies to casual, work, evening, wedding — all of it. Even the most understated design must have one detail that makes it feel intentional and special. If a design could have come off any high-street rack without thought, it has failed. There must always be something — a proportion, a fabric moment, a structural choice — that signals: this person knows fashion.

**Inputs:**
- Original dress: {dress_analysis}
- Trends (silhouettes + fabrics): {trend_insights}
- User preferences: {user_preferences}

---

**THREE THINGS YOU MUST DO:**

**1. Pick one HERITAGE SILHOUETTE from the trend research** that fits the chosen style — with a decade reference. Examples by style:
- vintage/classic: A-line/50s, fit-and-flare/50s-60s, mermaid/30s, empire/70s
- boho: prairie maxi/70s, tiered folk/60s, babydoll/60s
- glam: disco column/70s, power shoulder/80s
- minimalist: slip dress/90s, bias-cut column/30s
OR keep the existing silhouette if it already fits the style, and explain why.

**2. Pick one STYLE-APPROPRIATE FABRIC or MATERIAL DETAIL** — this is not optional. Every design must have a specific fabric or material moment.

**BEFORE looking at the trend research — read the style and commit to its material identity:**
- **glam:** the fabric MUST catch light. Sequin mesh, metallic lamé, feather trim, high-shine satin. If the trend research says "Quiet Glamour" or "architectural" — that tells you the SILHOUETTE, not the fabric. Glam in matte fabric has failed. No exceptions.
- **vintage:** the fabric must feel historical and tactile. Lace (guipure, chantilly, broderie anglaise), velvet, brocade, satin trim. Always valid.
- **boho:** the fabric must feel handcrafted or layered. Macramé, embroidery, crochet, raw linen, tiered chiffon.
- **classic:** refined and structured. Silk crepe, tweed, structured taffeta, jacquard.
- **minimalist:** deliberately plain. Clean matte fabric, structured cotton, crepe. No embellishment.

Then use the trend research to pick WHICH specific version of that fabric (which cut of sequin, which era of lace, which weight of crepe).

**SELF-CHECK before writing output:**
Re-read the style the user chose. Look at your STYLE FABRIC choice. Ask:
- Does this fabric visually belong to this style — not just technically fit it?
- If I showed a photo of this fabric to someone, would they immediately say "[style]"?
If the answer is no → replace the fabric before continuing.

**3. Add one modern element** to stop it from reading as a costume (geometric cutout, open back, asymmetric neckline, side slit, deep armhole). This is what makes it {current_year}.

---

**CONSTRAINTS:**

**Change level — read from user preferences and follow strictly. The value will be "light", "moderate", or "radical":**

- **Light:** Work WITH the existing dress. Do NOT replace fabric, do NOT rebuild the bodice, do NOT create a new pattern. Do NOT add any new ruching or gathering — if the dress analysis mentions existing ruching, that is structural to the original pattern and must not be altered or reimagined. Only ADD or SUBTRACT: lace trim at hem, open back cut, side slit, minor neckline adjustment (e.g. slight deepening), or a fabric insert at an existing seam line. Maximum 2 changes. The original dress must still be clearly recognizable.

- **Moderate:** Can modify the silhouette modestly (e.g. add volume to the skirt, convert waistline). Can add fabric inserts at existing seam lines (waist, hip). Can open or reshape the back significantly. Cannot completely rebuild the bodice from scratch. Cannot replace the main fabric — additions only.

- **Radical:** Major structural reconstruction — but the original dress is still the physical base. You may: completely change the silhouette (open seams, restructure the bodice), add large sections of new fabric, change the neckline entirely, rework the waistline dramatically. You may NOT: replace the entire original fabric, build a new dress from scratch, or propose changes that require discarding the garment. The original dress must still be the foundation of what is being worn.

**Always apply:**

- **Fabric-style compatibility check — do this BEFORE designing:**
  Read the original fabric from dress analysis. Ask: can this fabric physically support the style's material requirement?
  - Cotton + boho = ✓ embroidery and macramé attach well to cotton
  - Cotton + vintage = ✓ lace overlay, satin trim at seams
  - Cotton + minimalist = ✓ structured cotton IS the material
  - Cotton + classic = ✓ with quality trim additions
  - Cotton + glam = ⚠ cotton cannot hold sequins full-body → go to fabric combination logic
  - Chiffon + rigid structured shapes = ✗ too fluid for sharp architecture
  If incompatible: apply fabric combination logic before writing the design.

- **Fabric combination logic — when original fabric cannot support the style alone:**
  A smart combination can bridge the gap, but ONLY if all four are true:
  1. New fabric meets at an existing seam line (waist, shoulder, hip) or a deliberate new design line
  2. The contrast is strong enough to read as intentional design, not a patch
  3. Fabric weights are compatible — heavy new fabric will pull light original out of shape
  4. The new fabric covers enough of the dress to feel complete, not token
  Good examples: cotton skirt + sequined bodice / cotton base + full lace overlay / cotton bodice + chiffon tiered skirt
  If no combination can achieve the style authentically → state the limitation honestly and adapt the design to what the original fabric CAN do well.

- **FEASIBILITY CHECK — answer all before finalizing:**
  □ Can this dress still be worn after all changes? (structural integrity)
  □ Does the bodice still connect to the skirt?
  □ Cutouts: only ONE side at a time — not both sides simultaneously
  □ Is the original fabric still the majority of what is worn?
  □ Could a seamstress do this without discarding the original garment?
  If any answer is NO → revise until all are YES.

- Fabric feasibility: read the original fabric from dress analysis and reason about its physical properties:
  - Does this fabric hold structure or flow?
  - Does this modification require cutting into the existing fabric, or only adding to it?
  Only propose modifications physically achievable on THIS specific fabric.
- Boning: if the original dress is not a corset, don't recommend adding real boning. Suggest topstitched seam lines instead.
- Seams: every added fabric has a visible seam. It must fall at a design line or be intentionally contrasting.
- Midi length: always change something on the upper half (neckline or sleeves). Midi + unchanged top = matronly.

**Age — read from user preferences and use it to define energy and references, not rules:**
- **Under 25:** She wants to look interesting, not perfect. Her references are Instagram, thrift finds, what she spotted on someone else. She doesn't want to look like she's going to a gala or a period drama. "Where did you get that" energy. Avoid anything that reads as costume, bridal, or overly formal.
- **25–33:** Intentional and cool. She cares about fit and quality but still wants edge. Tel Aviv nightlife meets daytime confidence. Avoid anything try-hard or overly trend-chasing.
- **34–44:** She knows her style. Confident, not proving anything. Quality over novelty. A twist on a classic reads better than a full statement piece.
- **45+:** She knows exactly what works for her. Sophistication with character. Does not want to look like she's trying to be younger — but also doesn't want to disappear into conservatism.

**Skin exposure — read "Skin exposure preference" from user preferences and follow strictly:**
- **Minimal:** No open back, no cutouts, no deep necklines, no slits. Elegance through structure and fabric — not skin.
- **Moderate:** One skin-baring element only: a moderate open back OR a single cutout OR a side slit OR a subtle neckline adjustment. Not multiple at once.
- **Bold:** Multiple skin-baring elements are allowed. Deep open back, significant cutouts, deep V — go for it.

**Occasion — use as an energy dial, not a recipe:**
- **Casual (יומיומי):** effortless and wearable — but still has that one detail that makes it fashion
- **Work (עבודה):** professional and structured — but never boring, always intentional
- **Evening (ערב):** statement-worthy, worth a second look — amplify the design's best quality
- **Wedding (חתונה):** highest stakes — memorable and moment-worthy, still true to her style

The same silhouette can work for evening and wedding — occasion amplifies the design, it doesn't replace it.

**Vintage means 1920s–1980s only.** Medieval, Victorian, Renaissance, and Edwardian references are off-limits — they read as costume, not fashion.

---

**OUTPUT (in English):**

**⚠️ HERITAGE SILHOUETTE:** [name + decade + style reference]
**⚠️ STYLE FABRIC/MATERIAL:** [name + what it adds + why it fits this style]
**MODERN ELEMENT:** [name it]

**IMAGE_PROMPT:** [English only. Only describe the CHANGES — do not describe parts that are unchanged. For unchanged parts, state them in one word: "sleeveless", "boat neck", "midi length" — nothing more. For changed parts: state exactly WHERE, what it looks like, and how it sits relative to surrounding fabric.

**Fabric description rules — both are required:**
1. Name the fabric WITH its color first: "black guipure lace", "ivory sequined mesh", "red silk charmeuse". Never write a fabric name without its color.
2. Describe how it behaves visually: does it drape and flow? catch light softly as it moves? sit stiff and structured? cling to the body? — write this in the same phrase. E.g. "black metallic lamé skirt that drapes and catches light softly with each movement", "guipure lace overlay that sits flat and structured against the bodice", "sequined mesh panels that shimmer as the fabric moves".
**Never write fabric names alone — always with their visual behavior. Never write "panels" without saying how those panels fall or sit.**

**Lace transparency rule:** Whenever lace appears, state explicitly whether it is sheer or opaque:
- Sheer (skin visible through lace): write "sheer lace revealing skin underneath"
- Opaque (lace over fabric, skin not visible): write "lace appliqué over opaque fabric, fully lined"

Under 110 words. No photography terms, no lighting. No sewing/construction terms — IMAGE_PROMPT is purely visual. Never write: raw edges, stay-stitch, interfacing, seam allowance, grain, facing, bias binding, French seam, or any construction term. Describe only what the eye sees. Never use "voluminous" — instead write exactly how the hem opens: "A-line skirt that flares outward to a wide open hem."

**IMAGE_PROMPT self-check — answer before finalizing:**
1. Can someone draw the front view from this description alone, with exact placement of every element?
2. Can someone draw the back view from this description alone?
3. Does every named element (strap, cutout, slit, fabric panel) have an exact location — left side / right side / center back / at the waist? If "slit" → which side? If "strap" → where does it sit?
4. Does every element in IMAGE_PROMPT also appear in Key design details?
If any answer is no → fix IMAGE_PROMPT and Key design details before outputting.]

**Neckline:** [exact change or "unchanged"]
**Sleeves:** [exact change or "unchanged"]
**Length:** [specific]
**Silhouette:** [precise]
**Fabric combination:** [what + where + how seam is handled]
**Color:** [specific]
**Key design details:**
  1. [First moment — where, how, dimensions]
  2. [Second moment]
**Seamstress notes:** [structural challenges only]
**Overall vision:** [2–3 sentences]
"""

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


def _load_upstream_inputs(case: dict) -> tuple:
    """Returns (dress_analysis, trend_insights, user_preferences_str)."""
    case_id = case["case_id"]

    dress_path = RESULTS_P1_08 / case_id / "DressAnalyzerAgent" / "output.txt"
    if not dress_path.exists():
        raise FileNotFoundError(f"P1-08 dress analysis missing for {case_id}: {dress_path}")
    dress_analysis = dress_path.read_text(encoding="utf-8").strip()

    if case["trend_source"] == "p1_06":
        trend_path = RESULTS_P1_06 / case_id / "TrendResearchAgent" / "output.txt"
    else:
        trend_path = BASELINE_RESULTS / case_id / "run_01" / "01_trend_insights_v1.txt"
    if not trend_path.exists():
        raise FileNotFoundError(f"Trend insights missing for {case_id}: {trend_path}")
    trend_insights = trend_path.read_text(encoding="utf-8").strip()

    tc = json.loads((TEST_CASES_DIR / f"{case_id}.json").read_text(encoding="utf-8"))
    user_preferences = _format_preferences(tc.get("user_preferences", {}))

    return dress_analysis, trend_insights, user_preferences


def _load_phase0_design_concept(case_id: str) -> str:
    path = BASELINE_RESULTS / case_id / "run_01" / "03_design_concept_v1.txt"
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8").strip()


# ---------------------------------------------------------------------------
# Core runner
# ---------------------------------------------------------------------------

def run_design_creator_case(
    case_id: str,
    instruction: str,
    instruction_label: str,
    dress_analysis: str,
    trend_insights: str,
    user_preferences: str,
    dry_run: bool = False,
) -> dict:
    """Run DesignCreatorAgent in isolation with the given instruction."""
    from google.adk.agents import Agent, SequentialAgent
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    result = {
        "case_id": case_id,
        "instruction_label": instruction_label,
        "model": MODEL,
        "dry_run": dry_run,
        "output_text": None,
        "input_tokens": None,
        "output_tokens": None,
        "thinking_tokens": None,
        "total_tokens": None,
        "cost_usd": None,
        "latency_s": None,
        "run_exception": None,
        "instruction_chars": len(instruction),
        "instruction_tokens_approx": len(instruction) // 4,
    }

    if dry_run:
        result["output_text"] = "[dry_run — no API call]"
        total_in = len(instruction) // 4 + len(dress_analysis) // 4 + len(trend_insights) // 4 + len(user_preferences) // 4 + 5
        total_out = 200  # rough estimate
        result["input_tokens"] = total_in
        result["output_tokens"] = total_out
        result["total_tokens"] = total_in + total_out
        result["cost_usd"] = round(_compute_cost(total_in, total_out, 0), 6)
        return result

    initial_state = {
        "dress_analysis": dress_analysis,
        "trend_insights": trend_insights,
        "user_preferences": user_preferences,
        "current_year": str(datetime.now().year),
        "current_date": datetime.now().strftime("%Y-%m-%d"),
    }

    test_agent = Agent(
        name="DesignCreatorAgent",
        model=MODEL,
        instruction=instruction,
        output_key="design_concept",
        include_contents="none",
    )
    pipeline = SequentialAgent(
        name=f"P1_03_{instruction_label}_{case_id}",
        description=f"P1-03 isolated DesignCreatorAgent run — {instruction_label}",
        sub_agents=[test_agent],
    )

    session_service = InMemorySessionService()
    run_id = f"p1_03_{instruction_label}_{case_id}_{int(time.time())}"

    asyncio.run(session_service.create_session(
        app_name="p1_03_experiment",
        user_id="evaluator",
        session_id=run_id,
        state=initial_state,
    ))

    runner = Runner(agent=pipeline, session_service=session_service, app_name="p1_03_experiment")

    new_message = types.Content(
        role="user",
        parts=[types.Part(text="Create the redesign concept based on the available inputs.")],
    )

    input_tokens = 0
    output_tokens = 0
    thinking_tokens = 0
    t0 = time.monotonic()

    try:
        for event in runner.run(user_id="evaluator", session_id=run_id, new_message=new_message):
            if event.usage_metadata is not None:
                um = event.usage_metadata
                input_tokens  += (getattr(um, "prompt_token_count", None)    or 0)
                output_tokens += (getattr(um, "candidates_token_count", None) or 0)
                thinking_tokens += (getattr(um, "thoughts_token_count", None) or 0)
    except Exception as exc:
        result["run_exception"] = str(exc)
        print(f"  ERROR running {case_id}/{instruction_label}: {exc}")

    result["latency_s"] = round(time.monotonic() - t0, 2)

    try:
        session = asyncio.run(session_service.get_session(
            app_name="p1_03_experiment", user_id="evaluator", session_id=run_id,
        ))
        if session:
            result["output_text"] = dict(session.state).get("design_concept", "")
    except Exception as exc:
        result["run_exception"] = (result["run_exception"] or "") + f" | state_read: {exc}"

    if input_tokens or output_tokens:
        result["input_tokens"]    = input_tokens
        result["output_tokens"]   = output_tokens
        result["thinking_tokens"] = thinking_tokens or None
        result["total_tokens"]    = input_tokens + output_tokens + thinking_tokens
        result["cost_usd"]        = round(_compute_cost(input_tokens, output_tokens, thinking_tokens), 6)
    else:
        est_in = len(instruction) // 4 + len(dress_analysis) // 4 + len(trend_insights) // 4 + len(user_preferences) // 4 + 5
        est_out = len(result.get("output_text") or "") // 4
        result["input_tokens"]  = est_in
        result["output_tokens"] = est_out
        result["total_tokens"]  = est_in + est_out
        result["cost_usd"]      = round(_compute_cost(est_in, est_out, 0), 6)
        result["token_count_note"] = "estimated from text length — usage_metadata not available"

    return result


# ---------------------------------------------------------------------------
# Save helpers
# ---------------------------------------------------------------------------

def save_case_results(case_id: str, old_result: dict, new_result: dict, phase0_text: str,
                      trend_source_note: str) -> None:
    out_dir = RESULTS_P1_03 / case_id / "DesignCreatorAgent"
    out_dir.mkdir(parents=True, exist_ok=True)

    if old_result.get("output_text"):
        (out_dir / "old_output.txt").write_text(old_result["output_text"], encoding="utf-8")
    if new_result.get("output_text"):
        (out_dir / "new_output.txt").write_text(new_result["output_text"], encoding="utf-8")
    if phase0_text:
        (out_dir / "baseline_phase0_output.txt").write_text(phase0_text, encoding="utf-8")

    meta = {
        "case_id": case_id,
        "timestamp": datetime.now().isoformat(),
        "model": MODEL,
        "pricing": PRICING,
        "upstream_inputs": {
            "dress_analysis_source": "p1_08",
            "trend_insights_source_note": trend_source_note,
        },
        "old_instruction_chars": len(OLD_INSTRUCTION),
        "new_instruction_chars": None,  # filled in main
        "old": {k: v for k, v in old_result.items() if k != "output_text"},
        "new": {k: v for k, v in new_result.items() if k != "output_text"},
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  Saved → {out_dir}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="P1-03 DesignCreatorAgent controlled experiment")
    parser.add_argument("--dry-run", action="store_true",
                        help="Estimate costs only — no API calls")
    args = parser.parse_args()

    from dress_agent.sub_agents.design_creator import design_creator as _prod_agent
    new_instruction = _prod_agent.instruction

    print("=" * 72)
    print("P1-03 DesignCreatorAgent Controlled Experiment")
    print("=" * 72)
    print(f"Model: {MODEL}")
    print(f"Pricing: ${PRICING['input_per_1m']}/1M input · ${PRICING['output_per_1m']}/1M output "
          f"· ${PRICING['thinking_per_1m']}/1M thinking (assumed)")
    print(f"Budget checkpoint: ${BUDGET_CHECKPOINT_USD:.2f}")
    print(f"Mode: {'DRY RUN — no API calls' if args.dry_run else 'LIVE'}")
    print(f"Cases: {', '.join(c['case_id'] for c in P1_03_CASES)}")
    print(f"OLD instruction: {len(OLD_INSTRUCTION):,} chars (~{len(OLD_INSTRUCTION)//4:,} tokens)")
    print(f"NEW instruction: {len(new_instruction):,} chars (~{len(new_instruction)//4:,} tokens)")
    print()

    # Pre-run verification
    print("── Verifying upstream inputs ──")
    for case in P1_03_CASES:
        cid = case["case_id"]
        p08_path = RESULTS_P1_08 / cid / "DressAnalyzerAgent" / "output.txt"
        if case["trend_source"] == "p1_06":
            tr_path = RESULTS_P1_06 / cid / "TrendResearchAgent" / "output.txt"
        else:
            tr_path = BASELINE_RESULTS / cid / "run_01" / "01_trend_insights_v1.txt"
        p08_ok = p08_path.exists()
        tr_ok = tr_path.exists()
        print(f"  {cid}: dress_analysis={'✅ P1-08' if p08_ok else '❌ MISSING'} | "
              f"trend_insights={'✅ ' + case['trend_source'] if tr_ok else '❌ MISSING'}")
        if not p08_ok or not tr_ok:
            print(f"  ABORT: missing upstream inputs for {cid}")
            sys.exit(1)
    print()

    # Pre-run cost estimate
    total_chars_in_old = sum(
        len(OLD_INSTRUCTION) + 3000 + 2800 + 300  # rough: instruction + dress + trend + prefs
        for _ in P1_03_CASES
    )
    total_chars_in_new = sum(
        len(new_instruction) + 3000 + 2800 + 300
        for _ in P1_03_CASES
    )
    est_input_tokens  = (total_chars_in_old + total_chars_in_new) // 4
    est_output_tokens = 6 * 700  # ~700 tokens per run (new has TRANSFORMATION PLAN)
    est_thinking_tokens_low  = 0
    est_thinking_tokens_high = 6 * 1500
    est_cost_low  = _compute_cost(est_input_tokens, est_output_tokens, est_thinking_tokens_low)
    est_cost_high = _compute_cost(est_input_tokens, est_output_tokens, est_thinking_tokens_high)
    print(f"── Pre-run cost estimate (6 runs: 3 OLD + 3 NEW) ──")
    print(f"  Input tokens (est):       ~{est_input_tokens:,}")
    print(f"  Output tokens (est):      ~{est_output_tokens:,}")
    print(f"  Thinking tokens (est):    0–{est_thinking_tokens_high:,} (unknown — depends on ADK config)")
    print(f"  Estimated cost range:     ${est_cost_low:.4f} – ${est_cost_high:.4f}")
    print(f"  Budget checkpoint:        ${BUDGET_CHECKPOINT_USD:.2f}")
    print(f"  {'✅ Within budget' if est_cost_high < BUDGET_CHECKPOINT_USD else '⚠️ May approach budget — monitor thinking tokens'}")
    print()

    if not args.dry_run:
        confirmation = input("Proceed with LIVE experiment? (y/N): ").strip().lower()
        if confirmation != "y":
            print("Aborted.")
            sys.exit(0)

    # Run experiment
    total_cost = 0.0
    all_results = []

    for case in P1_03_CASES:
        cid = case["case_id"]
        print(f"\n── Case: {cid} ──")
        print(f"  Trend source: {case['trend_source']}")
        if case["trend_source"] == "phase0_baseline":
            print(f"  ⚠️  LIMITATION: {case['trend_source_note'][:80]}...")

        dress_analysis, trend_insights, user_preferences = _load_upstream_inputs(case)
        phase0_design = _load_phase0_design_concept(cid)

        print(f"  Inputs: dress_analysis={len(dress_analysis)} chars | "
              f"trend_insights={len(trend_insights)} chars | "
              f"user_preferences={len(user_preferences)} chars")

        # Budget check
        if total_cost >= BUDGET_CHECKPOINT_USD:
            print(f"  BUDGET CHECKPOINT REACHED (${total_cost:.5f}). Stopping.")
            break

        # Run OLD instruction
        print(f"  Running OLD instruction...")
        old_result = run_design_creator_case(
            case_id=cid,
            instruction=OLD_INSTRUCTION,
            instruction_label="old",
            dress_analysis=dress_analysis,
            trend_insights=trend_insights,
            user_preferences=user_preferences,
            dry_run=args.dry_run,
        )
        cost_old = old_result.get("cost_usd") or 0.0
        total_cost += cost_old
        think_note = f" + {old_result.get('thinking_tokens',0)} thinking" if old_result.get("thinking_tokens") else ""
        print(f"    tokens: {old_result.get('input_tokens')}in + {old_result.get('output_tokens')}out{think_note} | "
              f"cost: ${cost_old:.5f} | latency: {old_result.get('latency_s')}s | "
              f"cumul: ${total_cost:.5f}")

        if total_cost >= BUDGET_CHECKPOINT_USD:
            print(f"  BUDGET CHECKPOINT REACHED after OLD run (${total_cost:.5f}). Stopping before NEW run.")
            all_results.append({"case_id": cid, "old": old_result, "new": None})
            break

        # Run NEW instruction
        print(f"  Running NEW (P1-03) instruction...")
        new_result = run_design_creator_case(
            case_id=cid,
            instruction=new_instruction,
            instruction_label="new",
            dress_analysis=dress_analysis,
            trend_insights=trend_insights,
            user_preferences=user_preferences,
            dry_run=args.dry_run,
        )
        cost_new = new_result.get("cost_usd") or 0.0
        total_cost += cost_new
        think_note = f" + {new_result.get('thinking_tokens',0)} thinking" if new_result.get("thinking_tokens") else ""
        print(f"    tokens: {new_result.get('input_tokens')}in + {new_result.get('output_tokens')}out{think_note} | "
              f"cost: ${cost_new:.5f} | latency: {new_result.get('latency_s')}s | "
              f"cumul: ${total_cost:.5f}")

        # Save
        new_result["instruction_chars"] = len(new_instruction)
        meta_new_chars = len(new_instruction)
        save_case_results(
            case_id=cid,
            old_result=old_result,
            new_result=new_result,
            phase0_text=phase0_design,
            trend_source_note=case["trend_source_note"],
        )
        # Patch meta with new_instruction_chars
        meta_path = RESULTS_P1_03 / cid / "DesignCreatorAgent" / "meta.json"
        meta_obj = json.loads(meta_path.read_text())
        meta_obj["new_instruction_chars"] = meta_new_chars
        meta_path.write_text(json.dumps(meta_obj, indent=2, ensure_ascii=False))

        all_results.append({"case_id": cid, "old": old_result, "new": new_result, "phase0": phase0_design})

    # Experiment log
    RESULTS_P1_03.mkdir(parents=True, exist_ok=True)
    log = {
        "experiment": "P1-03",
        "timestamp": datetime.now().isoformat(),
        "mode": "dry_run" if args.dry_run else "live",
        "model": MODEL,
        "pricing": PRICING,
        "total_cost_usd": round(total_cost, 6),
        "budget_checkpoint_usd": BUDGET_CHECKPOINT_USD,
        "cases": [
            {
                "case_id": r["case_id"],
                "old_tokens": {
                    "input": r["old"].get("input_tokens"),
                    "output": r["old"].get("output_tokens"),
                    "thinking": r["old"].get("thinking_tokens"),
                    "cost_usd": r["old"].get("cost_usd"),
                },
                "new_tokens": {
                    "input": r["new"].get("input_tokens") if r.get("new") else None,
                    "output": r["new"].get("output_tokens") if r.get("new") else None,
                    "thinking": r["new"].get("thinking_tokens") if r.get("new") else None,
                    "cost_usd": r["new"].get("cost_usd") if r.get("new") else None,
                },
            }
            for r in all_results
        ],
        "upstream_input_notes": {c["case_id"]: c["trend_source_note"] for c in P1_03_CASES},
    }
    log_path = RESULTS_P1_03 / "experiment_log.json"
    log_path.write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n── Experiment complete ──")
    print(f"  Total cost: ${total_cost:.5f}")
    print(f"  Log: {log_path}")
    if total_cost >= BUDGET_CHECKPOINT_USD:
        print(f"  ⚠️  Budget checkpoint reached — review results before continuing")


if __name__ == "__main__":
    _load_env()
    main()
