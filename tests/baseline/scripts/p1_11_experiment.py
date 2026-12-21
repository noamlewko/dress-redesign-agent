"""
P1-11 Controlled Experiment: Reference-image-based dress redesign (image-to-image).

Compares two image generation approaches on the validated P1-04 dev_03 design:
  Approach A — text-to-image: generate_dress_sketch(IMAGE_PROMPT)
  Approach B — reference-image: generate_dress_sketch_with_reference(PRESERVE, MODIFICATIONS)
              using the original dev_03 garment photograph as a visual anchor.

Each sketch receives one vision validation pass (no auto-regeneration loop).

Budget checkpoint: $0.15
  2 × image generation @ $0.067 = $0.134
  2 × sketch validation @ ~$0.004 = ~$0.008
  Total estimated: ~$0.142

Design source: tests/baseline/results/p1_04/dev_03/validator_output.txt (validated P1-04)
Reference image: tests/baseline/images/dev_03.jpg
Comparison reference: tests/baseline/results/dev_03/run_01/05_sketch_v1.png (Phase 0 baseline)

Usage:
  .venv/bin/python tests/baseline/scripts/p1_11_experiment.py [--dry-run]
"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

BASELINE_IMAGES  = PROJECT_ROOT / "tests" / "baseline" / "images"
BASELINE_RESULTS = PROJECT_ROOT / "tests" / "baseline" / "results"
RESULTS_P1_04    = BASELINE_RESULTS / "p1_04"
RESULTS_P1_11    = BASELINE_RESULTS / "p1_11"
PHASE0_SKETCH    = BASELINE_RESULTS / "dev_03" / "run_01" / "05_sketch_v1.png"
REFERENCE_IMAGE  = BASELINE_IMAGES / "dev_03.jpg"

MODEL_IMAGE  = "gemini-3.1-flash-image"
MODEL_VISION = "gemini-2.5-flash"

PRICING = {
    "image_generation_per_image": 0.067,
    "vision_input_per_1m": 0.30,
    "vision_output_per_1m": 2.50,
    "source": "confirmed: aistudio.google.com/docs/pricing (2026-12-21)",
}

BUDGET_CHECKPOINT_USD = 0.15

# Validated P1-04 dev_03 design (source: p1_04/dev_03/validator_output.txt)
IMAGE_PROMPT = (
    "Red matte jersey maxi dress. Front: unchanged scoop neckline, short sleeves, "
    "centered symmetrical tribal-floral print. Back: deep scoop back dropping to "
    "mid-shoulder blade level, bridged across the upper shoulders by a narrow self-fabric tie. "
    "Left side: high vertical slit starting mid-thigh and opening downward to the floor. "
    "Maxi length, straight column silhouette."
)

PRESERVE_DESCRIPTION = (
    "Red base color, front symmetrical geometric-floral print, scoop neckline, "
    "short sleeves, maxi length"
)

MODIFICATIONS_DESCRIPTION = (
    "MODIFY: Center back → lowered scoop back dropping 8cm lower (to mid-shoulder blade level); "
    "ADD: 1cm wide matching self-fabric tie bridge across the upper back shoulders; "
    "ADD: 40cm side slit on the left seam starting mid-thigh and opening downward to the floor; "
    "REMOVE: None"
)

# Documented prompt differences between approaches (for comparison fairness documentation)
PROMPT_DIFFERENCES = {
    "approach_a_information_source": "single synthesized IMAGE_PROMPT (visual description of final state)",
    "approach_b_information_source": "PRESERVE+MODIFY/ADD/REMOVE structured breakdown + reference photograph",
    "print_terminology": {
        "approach_a": "tribal-floral print (IMAGE_PROMPT wording)",
        "approach_b": "geometric-floral print (TRANSFORMATION PLAN wording)",
        "note": "both describe the same print on the original garment — minor wording variation from the same validated design",
    },
    "back_view_information": {
        "approach_a": "explicit: 'Back: deep scoop back dropping to mid-shoulder blade level, bridged by narrow self-fabric tie'",
        "approach_b": "derived: MODIFY center back + ADD tie bridge; reference photo shows front only",
        "note": "semantically equivalent; approach B requires model to combine text modification with photo context",
    },
    "silhouette_information": {
        "approach_a": "explicit: 'straight column silhouette'",
        "approach_b": "implicit: preserved from reference photograph + 'maxi length'",
    },
    "approach_b_advantage": "preserved elements copied visually from photo (actual garment color, exact print geometry, sleeve shape)",
    "approach_a_advantage": "complete final-state description in one coherent text prompt",
}


def _load_env() -> None:
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        import os
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip())


def _load_final_design_concept() -> str:
    path = RESULTS_P1_04 / "dev_03" / "validator_output.txt"
    return path.read_text(encoding="utf-8").strip()


def _estimate_vision_cost(output_text: str) -> float:
    """Estimate cost of one vision validation call from response text length."""
    # Estimate input: ~3000 tokens (sketch image + design concept + prompt)
    # Estimate output: response text length / 4 chars per token
    est_in = 3000
    est_out = max(100, len(output_text) // 4)
    return (
        est_in / 1e6 * PRICING["vision_input_per_1m"]
        + est_out / 1e6 * PRICING["vision_output_per_1m"]
    )


class _ToolContext:
    """Minimal ToolContext for direct tool calls outside the ADK runner."""
    def __init__(self, state: dict):
        self.state = state


def _run_image_generation(approach: str, sketch_path: str, state: dict, dry_run: bool) -> dict:
    """Run one image generation call and return a result dict."""
    result = {
        "approach": approach,
        "sketch_path": sketch_path,
        "cost_usd": PRICING["image_generation_per_image"],
        "latency_s": None,
        "status": None,
        "message": None,
        "dry_run": dry_run,
    }

    if dry_run:
        result["status"] = "dry_run"
        result["message"] = f"[dry_run: would generate {approach} sketch → {sketch_path}]"
        result["cost_usd"] = PRICING["image_generation_per_image"]
        return result

    from dress_agent.tools.imagen_tool import (
        generate_dress_sketch,
        generate_dress_sketch_with_reference,
    )

    ctx = _ToolContext(state)
    t0 = time.monotonic()

    if approach == "text-to-image":
        message = generate_dress_sketch(design_description=IMAGE_PROMPT, tool_context=ctx)
    elif approach == "reference-image":
        message = generate_dress_sketch_with_reference(
            preserve_description=PRESERVE_DESCRIPTION,
            modifications_description=MODIFICATIONS_DESCRIPTION,
            tool_context=ctx,
        )
    else:
        raise ValueError(f"Unknown approach: {approach}")

    result["latency_s"] = round(time.monotonic() - t0, 2)
    result["status"] = ctx.state.get("image_generation_status", "unknown")
    result["message"] = message
    # Capture the actual saved path (may differ from requested, e.g. reference suffix)
    result["actual_sketch_path"] = ctx.state.get("sketch_path", sketch_path)
    if approach == "reference-image":
        result["back_view_annotation"] = ctx.state.get(
            "back_view_status",
            "MISSING — back_view_status not set by tool",
        )
    return result


def _run_vision_validation(sketch_path: str, final_design_concept: str, dry_run: bool) -> dict:
    """Run one vision validation call against the generated sketch. No auto-regeneration."""
    result = {
        "sketch_path": sketch_path,
        "cost_usd": None,
        "latency_s": None,
        "verdict": None,
        "issues": None,
        "dry_run": dry_run,
    }

    if dry_run:
        result["verdict"] = "dry_run"
        result["cost_usd"] = round(_estimate_vision_cost("[dry_run]"), 6)
        return result

    if not Path(sketch_path).exists():
        result["verdict"] = "error"
        result["issues"] = f"sketch file not found at {sketch_path}"
        return result

    from google import genai
    from google.genai import types

    sketch_bytes = Path(sketch_path).read_bytes()

    # Extract IMAGE_PROMPT from final_design_concept for the validation prompt
    image_prompt_line = ""
    for line in final_design_concept.splitlines():
        if line.strip().startswith("**IMAGE_PROMPT:**"):
            image_prompt_line = line.strip()
            break
    if not image_prompt_line:
        # Try extracting between IMAGE_PROMPT: and the next ** heading
        import re
        m = re.search(r"IMAGE_PROMPT:\*\*\s*(.+?)(?=\*\*|\Z)", final_design_concept, re.DOTALL)
        image_prompt_line = m.group(1).strip() if m else IMAGE_PROMPT

    validation_prompt = (
        "You are a fashion sketch validator. Examine this fashion sketch image.\n\n"
        f"DESIGN REQUIREMENT:\n{final_design_concept}\n\n"
        "Does the sketch accurately represent the described design? "
        "List any visible discrepancies between the sketch and the IMAGE_PROMPT. "
        "Start your response with APPROVED if no significant discrepancies, "
        "or ISSUES FOUND if there are discrepancies. "
        "List each issue on its own line prefixed with ADD:, REMOVE:, or MODIFY:."
    )

    client = genai.Client()
    t0 = time.monotonic()

    try:
        response = client.models.generate_content(
            model=MODEL_VISION,
            contents=[
                types.Part(text=validation_prompt),
                types.Part(inline_data=types.Blob(mime_type="image/png", data=sketch_bytes)),
            ],
        )
        result["latency_s"] = round(time.monotonic() - t0, 2)
        response_text = response.text or ""
        result["cost_usd"] = round(_estimate_vision_cost(response_text), 6)
        if response_text.strip().upper().startswith("APPROVED"):
            result["verdict"] = "APPROVED"
        else:
            result["verdict"] = "ISSUES FOUND"
            result["issues"] = response_text
    except Exception as exc:
        result["latency_s"] = round(time.monotonic() - t0, 2)
        result["verdict"] = "error"
        result["issues"] = str(exc)

    return result


def _preflight_check() -> None:
    """Verify all required inputs exist before starting the experiment."""
    errors = []
    if not REFERENCE_IMAGE.exists():
        errors.append(f"Reference image not found: {REFERENCE_IMAGE}")
    if not PHASE0_SKETCH.exists():
        errors.append(f"Phase 0 baseline sketch not found: {PHASE0_SKETCH}")
    p1_04_concept = RESULTS_P1_04 / "dev_03" / "validator_output.txt"
    if not p1_04_concept.exists():
        errors.append(f"P1-04 validated design not found: {p1_04_concept}")
    if errors:
        print("PREFLIGHT FAILED:")
        for e in errors:
            print(f"  ❌ {e}")
        sys.exit(1)
    print("  Preflight ✅")
    print(f"  Reference image: {REFERENCE_IMAGE} ({REFERENCE_IMAGE.stat().st_size // 1024}KB)")
    print(f"  Phase 0 sketch:  {PHASE0_SKETCH}")
    print(f"  P1-04 design:    {p1_04_concept}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    _load_env()

    print("=" * 72)
    print("P1-11 Experiment: Text-to-image vs. Reference-image Generation")
    print("=" * 72)
    print(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE'}")
    print(f"Budget checkpoint: ${BUDGET_CHECKPOINT_USD:.2f}")
    print(f"  2 image generations: 2 × ${PRICING['image_generation_per_image']:.3f} = ${2 * PRICING['image_generation_per_image']:.3f}")
    print(f"  2 vision validations: ~$0.008 estimated")
    print(f"  Total estimated: ~${2 * PRICING['image_generation_per_image'] + 0.008:.3f}")
    print()

    print("Preflight check:")
    _preflight_check()
    print()

    final_design_concept = _load_final_design_concept()

    if not args.dry_run:
        confirm = input("Proceed with LIVE P1-11 experiment? (y/N): ").strip().lower()
        if confirm != "y":
            print("Aborted.")
            sys.exit(0)

    RESULTS_P1_11.mkdir(parents=True, exist_ok=True)

    total_cost = 0.0
    log = {
        "experiment": "P1-11",
        "timestamp": datetime.now().isoformat(),
        "mode": "dry_run" if args.dry_run else "live",
        "case": "dev_03",
        "reference_image": str(REFERENCE_IMAGE),
        "phase0_sketch": str(PHASE0_SKETCH),
        "pricing": PRICING,
        "budget_checkpoint_usd": BUDGET_CHECKPOINT_USD,
        "approaches": {},
        "total_cost_usd": 0.0,
        "prompt_differences": PROMPT_DIFFERENCES,
        "comparison": {},
    }

    # ── Approach A: text-to-image ─────────────────────────────────────────────
    print("\n── Approach A: text-to-image ──")
    sketch_path_a = str(RESULTS_P1_11 / "dev_03_text_to_image.png")
    state_a = {"sketch_path": sketch_path_a}

    print("  Generating sketch from IMAGE_PROMPT...")
    gen_a = _run_image_generation("text-to-image", sketch_path_a, state_a, args.dry_run)
    total_cost += gen_a["cost_usd"]
    print(f"  Status: {gen_a['status']} | ${gen_a['cost_usd']:.3f} | {gen_a['latency_s']}s | cumul: ${total_cost:.4f}")
    print(f"  → {gen_a.get('actual_sketch_path', sketch_path_a)}")

    actual_sketch_a = gen_a.get("actual_sketch_path", sketch_path_a)

    if total_cost >= BUDGET_CHECKPOINT_USD:
        print(f"BUDGET CHECKPOINT reached (${total_cost:.4f}). Stopping.")
        sys.exit(1)

    print("  Validating sketch (1 pass, no auto-regeneration)...")
    val_a = _run_vision_validation(actual_sketch_a, final_design_concept, args.dry_run)
    total_cost += val_a.get("cost_usd") or 0.0
    print(f"  Verdict: {val_a['verdict']} | ${val_a.get('cost_usd', 0):.4f} | {val_a.get('latency_s')}s | cumul: ${total_cost:.4f}")
    if val_a.get("issues"):
        for line in (val_a["issues"] or "").splitlines()[:8]:
            print(f"    {line}")

    log["approaches"]["A_text_to_image"] = {
        "generation": {k: v for k, v in gen_a.items() if k not in ("status",) or True},
        "validation": val_a,
    }

    # ── Approach B: reference-image ───────────────────────────────────────────
    print("\n── Approach B: reference-image ──")
    sketch_path_b_base = str(RESULTS_P1_11 / "dev_03_text_to_image.png")
    # _reference suffix is applied by generate_dress_sketch_with_reference
    expected_ref_path = str(RESULTS_P1_11 / "dev_03_text_to_image_reference.png")
    state_b = {
        "sketch_path": sketch_path_b_base,
        "original_image_path": str(REFERENCE_IMAGE),
    }

    print("  Generating sketch from reference image + modifications...")
    gen_b = _run_image_generation("reference-image", sketch_path_b_base, state_b, args.dry_run)
    total_cost += gen_b["cost_usd"]
    print(f"  Status: {gen_b['status']} | ${gen_b['cost_usd']:.3f} | {gen_b['latency_s']}s | cumul: ${total_cost:.4f}")
    actual_sketch_b = gen_b.get("actual_sketch_path", expected_ref_path)
    print(f"  → {actual_sketch_b}")
    print(f"  Back-view annotation: {gen_b.get('back_view_annotation', 'N/A')}")

    if total_cost >= BUDGET_CHECKPOINT_USD:
        print(f"BUDGET CHECKPOINT reached (${total_cost:.4f}). Stopping.")
        sys.exit(1)

    print("  Validating sketch (1 pass, no auto-regeneration)...")
    val_b = _run_vision_validation(actual_sketch_b, final_design_concept, args.dry_run)
    total_cost += val_b.get("cost_usd") or 0.0
    print(f"  Verdict: {val_b['verdict']} | ${val_b.get('cost_usd', 0):.4f} | {val_b.get('latency_s')}s | cumul: ${total_cost:.4f}")
    if val_b.get("issues"):
        for line in (val_b["issues"] or "").splitlines()[:8]:
            print(f"    {line}")

    log["approaches"]["B_reference_image"] = {
        "generation": gen_b,
        "validation": val_b,
        "back_view_annotation": gen_b.get("back_view_annotation"),
    }

    # ── Comparison summary ────────────────────────────────────────────────────
    log["comparison"] = {
        "approach_a_verdict": val_a["verdict"],
        "approach_b_verdict": val_b["verdict"],
        "approach_a_sketch": actual_sketch_a,
        "approach_b_sketch": actual_sketch_b,
        "phase0_sketch": str(PHASE0_SKETCH),
        "reference_photograph": str(REFERENCE_IMAGE),
        "back_view_note": (
            "Back view for Approach B is inferred — the reference photograph shows the front only. "
            "Back details are drawn based on the modifications list only."
        ),
        "visual_evaluation_dimensions": [
            "aesthetic_quality",
            "original_garment_preservation",
            "accuracy_of_modifications",
            "front_back_consistency",
            "unrequested_changes",
            "illustration_quality",
            "latency",
            "cost",
        ],
        "evaluation_status": "pending_visual_review",
    }

    log["total_cost_usd"] = round(total_cost, 6)
    (RESULTS_P1_11 / "experiment_log.json").write_text(
        json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print("\n" + "=" * 72)
    print("P1-11 COMPLETE")
    print(f"  Total cost: ${total_cost:.4f}  (checkpoint: ${BUDGET_CHECKPOINT_USD:.2f})")
    print(f"  Approach A sketch: {actual_sketch_a}")
    print(f"  Approach B sketch: {actual_sketch_b}")
    print(f"  Phase 0 baseline:  {PHASE0_SKETCH}")
    print(f"  Reference photo:   {REFERENCE_IMAGE}")
    print()
    print("Visual comparison ready:")
    print("  1. Original dress photograph: " + str(REFERENCE_IMAGE))
    print("  2. Phase 0 baseline sketch:   " + str(PHASE0_SKETCH))
    print("  3. Approach A (text-to-image): " + actual_sketch_a)
    print("  4. Approach B (reference-img): " + actual_sketch_b)
    print(f"  Back-view note (Approach B): {gen_b.get('back_view_annotation', 'N/A')}")
    print(f"\n  Results: {RESULTS_P1_11}")


if __name__ == "__main__":
    main()
