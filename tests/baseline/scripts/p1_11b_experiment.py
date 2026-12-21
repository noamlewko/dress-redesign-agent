"""
P1-11b Controlled Experiment: Hybrid image generation (Approach C).

Combines the original garment photograph WITH the complete validated IMAGE_PROMPT and
the full TRANSFORMATION PLAN (PRESERVE / MODIFY / ADD / REMOVE).

Approach A — text only         : strong structural accuracy, lost print character
Approach B — reference + text  : strong print fidelity, weaker structural accuracy
Approach C — hybrid (this run) : photo anchors preserved elements, IMAGE_PROMPT drives target

Validation: improved two-image validator (original photo + sketch) with TASK 3A/3B.
Re-validates existing P1-11 Approach A and B sketches with the same improved validator
so all three approaches are compared under identical evaluation conditions.

Same design as P1-11: validated P1-04 dev_03 concept.
Same model (gemini-3.1-flash-image), no explicit temperature, default inference settings.
Existing P1-11 results are read-only — this script writes to p1_11b/ only.

Estimated cost (approved 2026-12-21, budget checkpoint $0.10):
  1 × hybrid generation:         $0.0670 + ~$0.0002 (image input)
  3 × two-image validation:      ~$0.0023 each × 3 = ~$0.0069
  Total estimated:               ~$0.0741

Usage:
  .venv/bin/python tests/baseline/scripts/p1_11b_experiment.py --dry-run
  .venv/bin/python tests/baseline/scripts/p1_11b_experiment.py   # live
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
RESULTS_P1_11B   = BASELINE_RESULTS / "p1_11b"
PHASE0_SKETCH    = BASELINE_RESULTS / "dev_03" / "run_01" / "05_sketch_v1.png"
REFERENCE_IMAGE  = BASELINE_IMAGES / "dev_03.jpg"

MODEL_IMAGE  = "gemini-3.1-flash-image"
MODEL_VISION = "gemini-2.5-flash"

PRICING = {
    "image_generation_per_image": 0.067,
    "image_input_per_mb": 0.0005,
    "vision_input_per_1m": 0.30,
    "vision_output_per_1m": 2.50,
    "source": "confirmed: aistudio.google.com/docs/pricing (2026-12-21)",
    "note": "image input for hybrid: ~332KB ≈ 0.332MB × $0.0005 ≈ $0.000166",
}

BUDGET_CHECKPOINT_USD = 0.10

# Same validated P1-04 dev_03 design as P1-11
IMAGE_PROMPT = (
    "Red matte jersey maxi dress. Front: unchanged scoop neckline, short sleeves, "
    "centered symmetrical tribal-floral print. Back: deep scoop back dropping to "
    "mid-shoulder blade level, bridged across the upper shoulders by a narrow self-fabric tie. "
    "Left side: high vertical slit starting mid-thigh and opening downward to the floor. "
    "Maxi length, straight column silhouette."
)

PRESERVE_DESCRIPTION = (
    "Red base color, front symmetrical geometric-floral print (the repeating tribal pattern "
    "with white leaf-shaped motifs and red wavy lines — copy exact geometry from photo), "
    "scoop neckline, short sleeves, maxi length"
)

MODIFY_DESCRIPTION = "Center back → lowered scoop back dropping 8cm lower (to mid-shoulder blade level)"

ADD_DESCRIPTION = (
    "1cm wide matching self-fabric tie bridge across the upper back shoulders; "
    "40cm side slit on the left seam starting mid-thigh and opening downward to the floor"
)

REMOVE_DESCRIPTION = "None"

# Cost estimate (pre-run, for approval confirmation)
COST_ESTIMATE = {
    "hybrid_generation": {
        "cost_usd": PRICING["image_generation_per_image"],
        "image_input_overhead_usd": round(
            (REFERENCE_IMAGE.stat().st_size / 1024 / 1024) * PRICING["image_input_per_mb"]
            if REFERENCE_IMAGE.exists() else 0.0,
            6,
        ),
        "note": "gemini-3.1-flash-image — text-to-image and image-to-image billed identically",
    },
    "two_image_validation": {
        "estimated_input_tokens": 3800,
        "estimated_output_tokens": 450,
        "estimated_cost_usd": round(
            3800 / 1e6 * PRICING["vision_input_per_1m"]
            + 450 / 1e6 * PRICING["vision_output_per_1m"],
            6,
        ),
        "note": (
            "gemini-2.5-flash — 2 images (~516 image tokens total at ~258/image) "
            "+ prompt (~1500 text tokens) + design concept (~800 tokens) + output (~450 tokens)"
        ),
    },
}

COST_ESTIMATE["revalidation_a_and_b"] = {
    "cost_usd": round(2 * COST_ESTIMATE["two_image_validation"]["estimated_cost_usd"], 6),
    "note": "Two additional two-image validations of existing P1-11 sketches (A and B) — no regeneration",
}

COST_ESTIMATE["total_usd"] = round(
    COST_ESTIMATE["hybrid_generation"]["cost_usd"]
    + COST_ESTIMATE["hybrid_generation"]["image_input_overhead_usd"]
    + COST_ESTIMATE["two_image_validation"]["estimated_cost_usd"] * 3,
    6,
)

# Generation settings — for comparison fairness documentation
GENERATION_SETTINGS = {
    "image_model": MODEL_IMAGE,
    "config": "default (no explicit temperature, top_p, or seed)",
    "response_modalities": ["IMAGE", "TEXT"],
    "approach_a": {
        "type": "text-to-image",
        "contents_structure": "single string — full prompt text only",
        "prompt_includes": "IMAGE_PROMPT + SHARED_STYLE",
    },
    "approach_b": {
        "type": "reference-image",
        "contents_structure": "Part(text=prompt) first, Part(image=orig_photo) second",
        "prompt_includes": "PRESERVE/MODIFY structured text (no IMAGE_PROMPT)",
    },
    "approach_c": {
        "type": "hybrid",
        "contents_structure": "Part(text=prompt) first, Part(image=orig_photo) second — same as B",
        "prompt_includes": "complete IMAGE_PROMPT + TRANSFORMATION PLAN (PRESERVE/MODIFY/ADD/REMOVE)",
        "key_difference_vs_b": "Authoritative final-state IMAGE_PROMPT added; REMOVE field explicit",
    },
}

COMPARISON_FAIRNESS_NOTES = [
    "All 3 generation calls used identical model (gemini-3.1-flash-image) and billing tier",
    "No explicit temperature, seed, or top_p — default inference settings for all 3 approaches",
    "B and C use same content ordering: Part(text) first, Part(image) second",
    "All 3 validations in this run use same _VALIDATOR_PROMPT_WITH_PHOTO and same design concept",
    "P1-11 original validation used single-image prompt without TASK 3A/3B — re-validation is a "
    "new evaluation with improved methodology, not a replay of P1-11 validation",
    "Validation calls are independent — results are not cross-contaminated between approaches",
    "Validator prompt was not modified between validating A, B, and C in this run",
    "A and B were generated in a prior session (P1-11); only C was generated in this run",
    "REMOVE='None' for this design — REMOVE compliance check passes vacuously for all approaches",
]

# Comparison context — what P1-11 established
P1_11_FINDINGS = {
    "approach_a_text_to_image": {
        "print_fidelity": "FAILED — single centered medallion instead of repeating tribal-geometric",
        "back_modification": "PASSED — correct scoop depth and self-fabric tie",
        "slit": "PASSED — left side, mid-thigh",
        "no_text_rule": "PASSED",
        "validation_verdict": "APPROVED (single-image validator, no photo comparison)",
        "validation_note": "APPROVED was false — fidelity check skipped (dress_analysis not in state)",
    },
    "approach_b_reference_image": {
        "print_fidelity": "PASSED — exact original pattern geometry preserved",
        "back_modification": "PARTIAL — opening present but square, self-fabric tie absent",
        "slit": "PARTIAL — present but subtle",
        "no_text_rule": "FAILED — FRONT/BACK labels embedded in image",
        "validation_verdict": "APPROVED (single-image validator, no photo comparison)",
        "validation_note": "APPROVED was false — fidelity check skipped (dress_analysis not in state)",
    },
    "validator_root_causes": [
        "dress_analysis not loaded into experiment state → TASK 3 (fidelity) skipped",
        "Single-image validator compared sketch vs text only — no visual comparison to original photo",
        "'Only flag real problems, not minor artistic differences' applied to print character incorrectly",
    ],
}

# Approach C hypothesis — what hybrid should improve
HYPOTHESIS = {
    "expected_improvement_vs_a": "Print fidelity — model copies exact print from photo instead of imagining it",
    "expected_improvement_vs_b": "Back modification accuracy — IMAGE_PROMPT provides complete final-state description",
    "risk": "Model may favor photo over text (Approach B regression) or text over photo (Approach A regression)",
    "validation_improvement": (
        "Two-image validator with original photo now catches print fidelity failures directly — "
        "not relying on text-only dress_analysis comparison"
    ),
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


class _ToolContext:
    """Minimal ToolContext for direct tool calls outside the ADK runner."""
    def __init__(self, state: dict):
        self.state = state


def _run_hybrid_generation(sketch_path: str, state: dict, dry_run: bool) -> dict:
    result = {
        "approach": "hybrid",
        "sketch_path": sketch_path,
        "cost_usd": round(
            COST_ESTIMATE["hybrid_generation"]["cost_usd"]
            + COST_ESTIMATE["hybrid_generation"]["image_input_overhead_usd"],
            6,
        ),
        "latency_s": None,
        "status": None,
        "message": None,
        "dry_run": dry_run,
    }
    if dry_run:
        result["status"] = "dry_run"
        result["message"] = f"[dry_run: would generate hybrid sketch → {sketch_path}_hybrid.png]"
        return result

    from dress_agent.tools.imagen_tool import generate_dress_sketch_hybrid
    ctx = _ToolContext(state)
    t0 = time.monotonic()
    message = generate_dress_sketch_hybrid(
        image_prompt=IMAGE_PROMPT,
        preserve_description=PRESERVE_DESCRIPTION,
        modify_description=MODIFY_DESCRIPTION,
        add_description=ADD_DESCRIPTION,
        remove_description=REMOVE_DESCRIPTION,
        tool_context=ctx,
    )
    result["latency_s"] = round(time.monotonic() - t0, 2)
    result["status"] = ctx.state.get("image_generation_status", "unknown")
    result["message"] = message
    result["actual_sketch_path"] = ctx.state.get("sketch_path", sketch_path + "_hybrid.png")
    result["back_view_annotation"] = ctx.state.get(
        "back_view_status", "MISSING — back_view_status not set"
    )
    return result


def _run_two_image_validation(
    sketch_path: str, final_design_concept: str, dry_run: bool
) -> dict:
    """Run the improved two-image validator (original photo + sketch) — no auto-regeneration."""
    result = {
        "sketch_path": sketch_path,
        "validation_mode": None,
        "cost_usd": None,
        "latency_s": None,
        "verdict": None,
        "issues": None,
        "dry_run": dry_run,
    }
    if dry_run:
        result["verdict"] = "dry_run"
        result["validation_mode"] = "two-image (dry_run)"
        result["cost_usd"] = COST_ESTIMATE["two_image_validation"]["estimated_cost_usd"]
        return result

    sketch_p = Path(sketch_path)
    if not sketch_p.exists():
        result["verdict"] = "error"
        result["issues"] = f"sketch not found at {sketch_path}"
        return result

    orig_p = REFERENCE_IMAGE
    if not orig_p.exists():
        result["verdict"] = "error"
        result["issues"] = f"original photo not found at {orig_p}"
        return result

    from google import genai
    from google.genai import types
    from dress_agent.tools.validate_sketch_tool import _VALIDATOR_PROMPT_WITH_PHOTO
    import re

    sketch_bytes = sketch_p.read_bytes()
    orig_bytes = orig_p.read_bytes()

    # Extract IMAGE_PROMPT from design concept
    match = re.search(
        r"IMAGE_PROMPT[:\s]+(.*?)(?=\n[A-Z][A-Z]|\Z)",
        final_design_concept, re.DOTALL | re.IGNORECASE,
    )
    image_prompt_text = match.group(1).strip() if match else IMAGE_PROMPT

    # Extract PRESERVE, MODIFY/ADD, and REMOVE
    preserve_m = re.search(r"PRESERVE:\s*(.+?)(?=\nMODIFY:|\nADD:|\nREMOVE:|\Z)", final_design_concept, re.DOTALL)
    modify_add_m = re.search(r"(?:MODIFY:|ADD:)(.+?)(?=\nREMOVE:|\nHOW:|\nPHYSICAL|\Z)", final_design_concept, re.DOTALL)
    remove_m = re.search(r"\bREMOVE:\s*(.+?)(?=\nHOW:|\nPHYSICAL|\nIMAGE|\n[A-Z][A-Z_]*:|\Z)", final_design_concept, re.DOTALL)
    preserve_text = preserve_m.group(1).strip() if preserve_m else PRESERVE_DESCRIPTION
    modify_add_text = (
        modify_add_m.group(1).strip() if modify_add_m
        else f"MODIFY: {MODIFY_DESCRIPTION}; ADD: {ADD_DESCRIPTION}"
    )
    remove_text = remove_m.group(1).strip() if remove_m else REMOVE_DESCRIPTION

    prompt_text = _VALIDATOR_PROMPT_WITH_PHOTO.format(
        image_prompt=image_prompt_text,
        preserve_description=preserve_text,
        modify_add_description=modify_add_text,
        remove_description=remove_text,
    )

    client = genai.Client()
    t0 = time.monotonic()
    try:
        response = client.models.generate_content(
            model=MODEL_VISION,
            contents=[
                types.Content(
                    role="user",
                    parts=[
                        types.Part(inline_data=types.Blob(mime_type="image/jpeg", data=orig_bytes)),
                        types.Part(inline_data=types.Blob(mime_type="image/png", data=sketch_bytes)),
                        types.Part(text=prompt_text),
                    ],
                )
            ],
        )
        result["latency_s"] = round(time.monotonic() - t0, 2)
        response_text = (response.text or "").strip()
        result["validation_mode"] = "two-image (original photo + sketch)"
        result["cost_usd"] = COST_ESTIMATE["two_image_validation"]["estimated_cost_usd"]

        if response_text.upper() == "APPROVED":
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
    errors = []
    if not REFERENCE_IMAGE.exists():
        errors.append(f"Reference image not found: {REFERENCE_IMAGE}")
    if not PHASE0_SKETCH.exists():
        errors.append(f"Phase 0 sketch not found: {PHASE0_SKETCH}")
    if not (RESULTS_P1_11 / "dev_03_text_to_image.png").exists():
        errors.append(f"P1-11 Approach A sketch not found — run p1_11_experiment.py first")
    if not (RESULTS_P1_11 / "dev_03_text_to_image_reference.png").exists():
        errors.append(f"P1-11 Approach B sketch not found — run p1_11_experiment.py first")
    if not (RESULTS_P1_04 / "dev_03" / "validator_output.txt").exists():
        errors.append(f"P1-04 validated design not found")
    if errors:
        print("PREFLIGHT FAILED:")
        for e in errors:
            print(f"  ❌ {e}")
        sys.exit(1)
    ref_kb = REFERENCE_IMAGE.stat().st_size // 1024
    print(f"  Preflight ✅")
    print(f"  Reference image: {REFERENCE_IMAGE} ({ref_kb}KB)")
    print(f"  P1-11 results:   {RESULTS_P1_11} (preserved — not modified)")


def _effective_verdict(val: dict) -> str:
    """Return the validator's actual decision regardless of response formatting.

    The two-image prompt may produce structured per-task output with "APPROVED" at the
    end of each task and a final "APPROVED" on the last line, rather than the exact single
    word the check expects. When the last non-empty line of the issues text is "APPROVED",
    the validator effectively approved the sketch.

    Returns one of: "APPROVED", "ISSUES FOUND", "error", "dry_run", or the raw verdict.
    """
    raw = val.get("verdict", "")
    if raw in ("APPROVED", "dry_run", "error"):
        return raw
    issues = (val.get("issues") or "").strip()
    if not issues:
        return raw
    last_non_empty = next(
        (l.strip() for l in reversed(issues.splitlines()) if l.strip()),
        "",
    )
    return "APPROVED" if last_non_empty.upper() == "APPROVED" else raw


def _b64(path) -> str:
    """Return base64-encoded data URI for an image file."""
    import base64
    p = Path(path)
    if not p.exists():
        return ""
    suffix = p.suffix.lower()
    mime = "image/jpeg" if suffix in (".jpg", ".jpeg") else "image/png"
    data = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}"


def _verdict_badge(val: dict) -> str:
    ev = _effective_verdict(val)
    raw = val.get("verdict", "")
    if ev == "APPROVED":
        note = ""
        if raw != "APPROVED":
            note = (' <span style="font-size:10px;color:#888;font-weight:normal">'
                    '(structured response — see integration gaps)</span>')
        return f'<span style="color:#2a9d2a;font-weight:bold">✓ APPROVED</span>{note}'
    if ev == "ISSUES FOUND":
        return '<span style="color:#cc3333;font-weight:bold">✗ ISSUES FOUND</span>'
    if ev in ("dry_run", None):
        return '<span style="color:#888">— (not run)</span>'
    return f'<span style="color:#cc6600">{ev}</span>'


def _issues_html(issues) -> str:
    if not issues:
        return ""
    lines = [l.strip() for l in issues.splitlines() if l.strip()]
    items = "".join(f"<li>{l}</li>" for l in lines)
    return f'<ul style="margin:4px 0 0 0;padding-left:18px;font-size:12px;color:#333">{items}</ul>'


def _generate_html_comparison(
    gen_c: dict,
    val_a: dict,
    val_b: dict,
    val_c: dict,
    actual_cost: float,
    output_path: Path,
    timestamp: str,
) -> None:
    """Generate a standalone HTML visual comparison with all five images embedded."""
    sketch_a = str(RESULTS_P1_11 / "dev_03_text_to_image.png")
    sketch_b = str(RESULTS_P1_11 / "dev_03_text_to_image_reference.png")
    sketch_c = gen_c.get("actual_sketch_path", str(RESULTS_P1_11B / "dev_03_text_to_image_hybrid.png"))

    img_orig   = _b64(REFERENCE_IMAGE)
    img_phase0 = _b64(PHASE0_SKETCH)
    img_a      = _b64(sketch_a)
    img_b      = _b64(sketch_b)
    img_c      = _b64(sketch_c)

    fairness_items = "".join(f"<li>{n}</li>" for n in COMPARISON_FAIRNESS_NOTES)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>P1-11b Hybrid Experiment — Visual Comparison</title>
<style>
  body {{ font-family: system-ui, sans-serif; background: #f5f5f5; margin: 0; padding: 20px; }}
  h1 {{ font-size: 20px; color: #222; margin-bottom: 4px; }}
  .meta {{ font-size: 12px; color: #666; margin-bottom: 20px; }}
  .grid {{ display: flex; gap: 16px; flex-wrap: nowrap; overflow-x: auto; align-items: flex-start; }}
  .col {{ flex: 0 0 220px; background: #fff; border-radius: 8px; padding: 12px;
          box-shadow: 0 1px 4px rgba(0,0,0,.12); }}
  .col img {{ width: 100%; border-radius: 4px; display: block; }}
  .col h3 {{ font-size: 13px; font-weight: 600; margin: 10px 0 4px 0; color: #222; }}
  .col .label {{ font-size: 11px; color: #888; margin-bottom: 8px; }}
  .verdict {{ margin-top: 8px; font-size: 13px; }}
  .tag {{ display: inline-block; font-size: 10px; padding: 2px 6px; border-radius: 3px;
          background: #eee; color: #555; margin: 2px 2px 0 0; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 24px;
           font-size: 12px; background: #fff; border-radius: 8px;
           box-shadow: 0 1px 4px rgba(0,0,0,.12); }}
  th, td {{ border: 1px solid #ddd; padding: 7px 10px; text-align: left; }}
  th {{ background: #f0f0f0; font-weight: 600; }}
  td.pass {{ color: #2a7a2a; }}
  td.fail {{ color: #cc3333; }}
  td.partial {{ color: #cc6600; }}
  td.na {{ color: #aaa; }}
  .section {{ margin-top: 28px; }}
  .section h2 {{ font-size: 15px; color: #333; border-bottom: 1px solid #ddd;
                 padding-bottom: 6px; margin-bottom: 10px; }}
  .note {{ font-size: 12px; color: #555; background: #fff8e1; border-left: 3px solid #f0a000;
           padding: 10px 14px; border-radius: 4px; margin-bottom: 10px; }}
  ul.fairness {{ font-size: 12px; color: #444; padding-left: 20px; }}
  ul.fairness li {{ margin-bottom: 4px; }}
</style>
</head>
<body>
<h1>P1-11b Hybrid Experiment — Visual Comparison</h1>
<div class="meta">
  dev_03 · gemini-3.1-flash-image · validated P1-04 design concept ·
  generated {timestamp} · actual cost ${actual_cost:.4f} / ${BUDGET_CHECKPOINT_USD:.2f} checkpoint
</div>

<div class="grid">

  <div class="col">
    <img src="{img_orig}" alt="Original garment photograph">
    <h3>Original Garment</h3>
    <div class="label">Reference photograph (dev_03.jpg)</div>
    <div class="verdict"><span style="color:#888;font-size:12px">No validation — reference only</span></div>
  </div>

  <div class="col">
    <img src="{img_phase0}" alt="Phase 0 baseline sketch">
    <h3>Phase 0 Baseline</h3>
    <div class="label">Production pipeline — text-only, no Phase 1 improvements</div>
    <div class="verdict"><span style="color:#888;font-size:12px">No two-image validation — historical reference</span></div>
  </div>

  <div class="col">
    <img src="{img_a}" alt="Approach A sketch">
    <h3>Approach A — Text-to-Image</h3>
    <div class="label">P1-11 · text prompt only · no reference photo</div>
    <span class="tag">gemini-3.1-flash-image</span>
    <span class="tag">text-only</span>
    <div class="verdict">
      {_verdict_badge(val_a)}
      {_issues_html(val_a.get('issues'))}
    </div>
    <div style="font-size:11px;color:#888;margin-top:6px">
      Validator: two-image (re-evaluated) · {val_a.get('latency_s', '—')}s
    </div>
  </div>

  <div class="col">
    <img src="{img_b}" alt="Approach B sketch">
    <h3>Approach B — Reference-Image</h3>
    <div class="label">P1-11 · original photo + PRESERVE/MODIFY text</div>
    <span class="tag">gemini-3.1-flash-image</span>
    <span class="tag">reference-image</span>
    <div class="verdict">
      {_verdict_badge(val_b)}
      {_issues_html(val_b.get('issues'))}
    </div>
    <div style="font-size:11px;color:#888;margin-top:6px">
      Validator: two-image (re-evaluated) · {val_b.get('latency_s', '—')}s
    </div>
  </div>

  <div class="col">
    <img src="{img_c}" alt="Approach C sketch">
    <h3>Approach C — Hybrid</h3>
    <div class="label">P1-11b · original photo + full IMAGE_PROMPT + TRANSFORMATION PLAN</div>
    <span class="tag">gemini-3.1-flash-image</span>
    <span class="tag">hybrid</span>
    <div class="verdict">
      {_verdict_badge(val_c)}
      {_issues_html(val_c.get('issues'))}
    </div>
    <div style="font-size:11px;color:#888;margin-top:6px">
      Validator: two-image · {val_c.get('latency_s', '—')}s · gen {gen_c.get('latency_s', '—')}s
    </div>
  </div>

</div>

<div class="section">
<h2>Comparison Summary — Key Dimensions</h2>
<table>
<tr>
  <th>Dimension</th>
  <th>Approach A (text-to-image)</th>
  <th>Approach B (reference-image)</th>
  <th>Approach C (hybrid)</th>
</tr>
<tr>
  <td>Print fidelity (repeating tribal-geometric)</td>
  <td class="fail">FAILED — medallion, not repeating pattern (P1-11 observation)</td>
  <td class="pass">PASSED — exact geometry preserved (P1-11 observation)</td>
  <td>See two-image validator above</td>
</tr>
<tr>
  <td>Back scoop depth and shape</td>
  <td class="pass">PASSED — correct scoop (P1-11 observation)</td>
  <td class="partial">PARTIAL — square opening, not scoop (P1-11 observation)</td>
  <td>See two-image validator above</td>
</tr>
<tr>
  <td>Self-fabric tie (back shoulders)</td>
  <td class="pass">PASSED — present (P1-11 observation)</td>
  <td class="fail">FAILED — absent (P1-11 observation)</td>
  <td>See two-image validator above</td>
</tr>
<tr>
  <td>Left side slit</td>
  <td class="pass">PASSED — left, mid-thigh (P1-11 observation)</td>
  <td class="partial">PARTIAL — present but subtle (P1-11 observation)</td>
  <td>See two-image validator above</td>
</tr>
<tr>
  <td>No-text rule (labels in image)</td>
  <td class="pass">PASSED</td>
  <td class="fail">FAILED — FRONT/BACK labels embedded (P1-11 observation)</td>
  <td>See two-image validator above</td>
</tr>
<tr>
  <td>Validator (this run)</td>
  <td>two-image (re-evaluated)<br><small>{_effective_verdict(val_a)}<br><span style="color:#888">raw: {val_a.get('verdict','—')}</span></small></td>
  <td>two-image (re-evaluated)<br><small>{_effective_verdict(val_b)}<br><span style="color:#888">raw: {val_b.get('verdict','—')}</span></small></td>
  <td>two-image (new)<br><small>{_effective_verdict(val_c)}<br><span style="color:#888">raw: {val_c.get('verdict','—')}</span></small></td>
</tr>
</table>
</div>

<div class="section">
<h2>Comparison Fairness Notes</h2>
<ul class="fairness">
{fairness_items}
</ul>
</div>

<div class="section">
<h2>P1-11 Validator Root Cause (why A and B were falsely approved)</h2>
<div class="note">
  {'<br>'.join(P1_11_FINDINGS['validator_root_causes'])}
</div>
</div>

<div class="section">
<h2>Generation Settings</h2>
<table>
<tr><th>Setting</th><th>Value</th></tr>
<tr><td>Image model</td><td>{GENERATION_SETTINGS['image_model']}</td></tr>
<tr><td>Config</td><td>{GENERATION_SETTINGS['config']}</td></tr>
<tr><td>Response modalities</td><td>IMAGE, TEXT</td></tr>
<tr><td>Approach A contents</td><td>{GENERATION_SETTINGS['approach_a']['contents_structure']}</td></tr>
<tr><td>Approach B contents</td><td>{GENERATION_SETTINGS['approach_b']['contents_structure']}</td></tr>
<tr><td>Approach C contents</td><td>{GENERATION_SETTINGS['approach_c']['contents_structure']}</td></tr>
<tr><td>Approach C vs B key difference</td><td>{GENERATION_SETTINGS['approach_c']['key_difference_vs_b']}</td></tr>
</table>
</div>

</body>
</html>"""

    output_path.write_text(html, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    _load_env()

    print("=" * 72)
    print("P1-11b Experiment: Hybrid Generation (Approach C)")
    print("=" * 72)
    print(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE'}")
    print()
    print("Cost estimate:")
    print(f"  Hybrid generation:         ${COST_ESTIMATE['hybrid_generation']['cost_usd']:.4f}"
          f" + ${COST_ESTIMATE['hybrid_generation']['image_input_overhead_usd']:.6f} input")
    print(f"  Two-image validation × 3:  ${COST_ESTIMATE['two_image_validation']['estimated_cost_usd']:.4f} each")
    print(f"  Total estimated:           ${COST_ESTIMATE['total_usd']:.4f}")
    print(f"  Budget checkpoint:         ${BUDGET_CHECKPOINT_USD:.2f}")
    print()

    print("Preflight check:")
    _preflight_check()
    print()

    RESULTS_P1_11B.mkdir(parents=True, exist_ok=True)
    final_design_concept = _load_final_design_concept()
    base_sketch_path = str(RESULTS_P1_11B / "dev_03_text_to_image.png")
    sketch_a = str(RESULTS_P1_11 / "dev_03_text_to_image.png")
    sketch_b = str(RESULTS_P1_11 / "dev_03_text_to_image_reference.png")

    state = {
        "sketch_path": base_sketch_path,
        "original_image_path": str(REFERENCE_IMAGE),
    }

    # ── Phase 1: Generate hybrid sketch (Approach C) ───────────────────────────
    print("── Phase 1: Hybrid generation (Approach C) ──")
    gen_c = _run_hybrid_generation(base_sketch_path, state, args.dry_run)
    sketch_c = gen_c.get("actual_sketch_path", base_sketch_path.replace(".png", "_hybrid.png"))
    print(f"  Status:  {gen_c['status']} | ${gen_c['cost_usd']:.4f} | {gen_c.get('latency_s')}s")
    print(f"  → {sketch_c}")
    if not args.dry_run and gen_c["status"] != "passed":
        print("  ❌ Generation failed — stopping without retry (per experiment protocol)")
        sys.exit(1)

    # ── Phase 2: Validate all three approaches with two-image validator ────────
    print()
    print("── Phase 2: Two-image validation ──")
    print("  2a. Approach C (new hybrid sketch):")
    val_c = _run_two_image_validation(sketch_c, final_design_concept, args.dry_run)
    print(f"      Verdict: {val_c['verdict']} | ${val_c.get('cost_usd', 0):.4f} | {val_c.get('latency_s')}s")

    print("  2b. Approach A (P1-11 text-to-image — re-evaluation, no regeneration):")
    val_a = _run_two_image_validation(sketch_a, final_design_concept, args.dry_run)
    print(f"      Verdict: {val_a['verdict']} | ${val_a.get('cost_usd', 0):.4f} | {val_a.get('latency_s')}s")

    print("  2c. Approach B (P1-11 reference-image — re-evaluation, no regeneration):")
    val_b = _run_two_image_validation(sketch_b, final_design_concept, args.dry_run)
    print(f"      Verdict: {val_b['verdict']} | ${val_b.get('cost_usd', 0):.4f} | {val_b.get('latency_s')}s")

    # ── Phase 3: Cost reconciliation ──────────────────────────────────────────
    actual_cost = round(
        gen_c["cost_usd"]
        + sum(v.get("cost_usd", 0) for v in [val_a, val_b, val_c]),
        6,
    )
    print()
    print(f"── Cost: ${actual_cost:.4f} actual (estimated ${COST_ESTIMATE['total_usd']:.4f},"
          f" checkpoint ${BUDGET_CHECKPOINT_USD:.2f}) ──")
    if actual_cost > BUDGET_CHECKPOINT_USD:
        print(f"  ⚠️  Actual cost ${actual_cost:.4f} exceeded checkpoint ${BUDGET_CHECKPOINT_USD:.2f}")

    # ── Phase 4: Validation findings summary ──────────────────────────────────
    timestamp = datetime.now().isoformat()
    print()
    print("── Validation findings ──")
    for label, val in [("A (text-to-image)", val_a), ("B (reference-image)", val_b), ("C (hybrid)", val_c)]:
        print(f"  {label}: {val['verdict']}")
        if val.get("issues"):
            for line in val["issues"].splitlines()[:5]:
                if line.strip():
                    print(f"    {line.strip()}")
            remaining = len([l for l in val["issues"].splitlines() if l.strip()]) - 5
            if remaining > 0:
                print(f"    ... ({remaining} more lines in experiment_log.json)")

    # ── Phase 5: Save experiment log ──────────────────────────────────────────
    log = {
        "experiment": "P1-11b",
        "timestamp": timestamp,
        "mode": "dry_run" if args.dry_run else "live",
        "case": "dev_03",
        "budget_checkpoint_usd": BUDGET_CHECKPOINT_USD,
        "cost_estimate": COST_ESTIMATE,
        "actual_cost_usd": actual_cost,
        "generation_settings": GENERATION_SETTINGS,
        "comparison_fairness_notes": COMPARISON_FAIRNESS_NOTES,
        "hypothesis": HYPOTHESIS,
        "p1_11_findings_context": P1_11_FINDINGS,
        "prompt_design": {
            "image_prompt": IMAGE_PROMPT,
            "preserve_description": PRESERVE_DESCRIPTION,
            "modify_description": MODIFY_DESCRIPTION,
            "add_description": ADD_DESCRIPTION,
            "remove_description": REMOVE_DESCRIPTION,
        },
        "generation_c": gen_c,
        "validation_c": val_c,
        "validation_a_reeval": val_a,
        "validation_b_reeval": val_b,
        "comparison_artifacts": {
            "original_photo": str(REFERENCE_IMAGE),
            "phase0_sketch": str(PHASE0_SKETCH),
            "approach_a_sketch": sketch_a,
            "approach_b_sketch": sketch_b,
            "approach_c_sketch": sketch_c,
        },
        "preserved_results": "P1-11 results in results/p1_11/ were NOT modified by this experiment",
    }
    log_name = "experiment_log_dryrun.json" if args.dry_run else "experiment_log.json"
    (RESULTS_P1_11B / log_name).write_text(
        json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # ── Phase 6: Generate HTML comparison ────────────────────────────────────
    if not args.dry_run:
        html_path = RESULTS_P1_11B / "visual_comparison.html"
        _generate_html_comparison(gen_c, val_a, val_b, val_c, actual_cost, html_path, timestamp)
        html_kb = html_path.stat().st_size // 1024
        print()
        print(f"── HTML comparison: {html_path} ({html_kb}KB) ──")

    # ── Summary ───────────────────────────────────────────────────────────────
    print()
    print("=" * 72)
    mode_label = "DRY RUN" if args.dry_run else "LIVE RUN"
    print(f"P1-11b {mode_label} COMPLETE")
    print(f"  Actual cost: ${actual_cost:.4f} / ${BUDGET_CHECKPOINT_USD:.2f} checkpoint")
    print(f"  Results: {RESULTS_P1_11B}")
    if not args.dry_run:
        print()
        print("  Stopping for visual review before continuing to P1-07.")
        print("  Do NOT adopt hybrid approach as production default until review is complete.")


if __name__ == "__main__":
    main()
