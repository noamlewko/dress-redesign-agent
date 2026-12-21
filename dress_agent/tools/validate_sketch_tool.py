"""Sketch validation tool: compares the generated sketch against the design concept using Gemini Vision."""
import json
import re
from pathlib import Path
from typing import Optional

from google import genai
from google.genai import types
from google.adk.tools import ToolContext

from dress_agent.tools.imagen_tool import generate_dress_sketch

MAX_ATTEMPTS = 3

# Validation status values — treat as an enum:
#   "passed"      — LLM reviewed the image and found no defects
#   "failed"      — LLM reviewed the image and found compliance defects
#   "tool_error"  — the tool could not execute (file corrupt, too small, LLM error,
#                   malformed validator response, or explicit validation_error from model)
#
# "tool_error" and "failed" are distinct:
#   tool_error  → sketch was never evaluated OR response was structurally invalid
#               → does NOT trigger regeneration (no paid call without valid findings)
#   failed      → sketch was evaluated and corrections were identified
#               → triggers regeneration up to MAX_ATTEMPTS

# Validator response three-state contract:
#   "approved"            → overall_status == "approved" in JSON
#   "correction_required" → overall_status == "correction_required" in JSON
#   "validation_error"    → overall_status == "validation_error" in JSON,
#                           malformed JSON, missing field, or empty response


def _parse_validation_response(response_text: str) -> dict:
    """Parse a structured JSON validator response into a three-state result.

    Returns a dict with key "status" (one of "approved", "correction_required",
    "tool_error") plus optional "corrections" (list[str]) and "reason" (str).

    Contract:
      - approved            → all checks passed; "corrections" is empty
      - correction_required → at least one check failed; "corrections" lists actions
      - tool_error          → response is empty, malformed JSON, missing required fields,
                              unknown overall_status, or model reported "validation_error"

    Malformed or empty responses → tool_error (never silently approved, never trigger
    unnecessary regeneration).
    """
    if not response_text or not response_text.strip():
        return {"status": "tool_error", "reason": "empty response from validator"}

    # Strip markdown code fences the model may add despite instructions
    cleaned = response_text.strip()
    if cleaned.startswith("```"):
        lines = [l for l in cleaned.splitlines() if not l.startswith("```")]
        cleaned = "\n".join(lines).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return {"status": "tool_error", "reason": f"malformed JSON response: {exc}"}

    if not isinstance(parsed, dict):
        return {"status": "tool_error", "reason": "validator response is not a JSON object"}

    overall = str(parsed.get("overall_status", "")).lower().strip()

    if overall == "approved":
        # Contradiction: approved but correction_instructions is non-empty
        raw_corrections = parsed.get("correction_instructions", [])
        if raw_corrections and isinstance(raw_corrections, list) and any(
            str(c).strip() for c in raw_corrections
        ):
            return {
                "status": "tool_error",
                "reason": (
                    "contradictory response: overall_status is 'approved' "
                    "but correction_instructions is non-empty"
                ),
            }
        # Contradiction: approved but a mandatory check field reports 'fail'
        _CHECK_KEYS = ("layout", "consistency", "preservation", "modification", "compliance")
        failing_checks = [
            k for k in _CHECK_KEYS
            if str(parsed.get(k, {}).get("status", "")).lower().strip() == "fail"
        ]
        if failing_checks:
            return {
                "status": "tool_error",
                "reason": (
                    "contradictory response: overall_status is 'approved' but "
                    f"the following checks report 'fail': {', '.join(failing_checks)}"
                ),
            }
        return {"status": "approved", "corrections": [], "raw": parsed}

    if overall == "correction_required":
        corrections = parsed.get("correction_instructions", [])
        if not isinstance(corrections, list):
            corrections = [str(corrections)]
        return {"status": "correction_required", "corrections": corrections, "raw": parsed}

    if overall == "validation_error":
        reason = "model reported validation_error"
        # Look for detail in any check field
        for check_key in ("layout", "consistency", "preservation", "modification", "compliance"):
            detail = parsed.get(check_key, {}).get("detail", "")
            if detail:
                reason = f"model reported validation_error: {detail}"
                break
        return {"status": "tool_error", "reason": reason}

    # Unknown or missing overall_status
    return {
        "status": "tool_error",
        "reason": (
            f"unexpected overall_status value: {overall!r} — "
            "expected 'approved', 'correction_required', or 'validation_error'"
        ),
    }


def _verify_image_integrity(path: Path) -> Optional[str]:
    """Attempt to decode the image with Pillow. Return None on success, error string on failure."""
    try:
        from PIL import Image
        with Image.open(path) as img:
            img.verify()  # checks file header and structure without full decode
        # verify() leaves the file in an unusable state — reopen to confirm it loads
        with Image.open(path) as img:
            img.load()
        return None
    except Exception as exc:
        return f"image integrity check failed: {exc}"


def _load_original_image(tool_context: ToolContext) -> tuple:
    """Try to load the original garment photograph from state.

    Returns:
        (image_bytes, mime_type) if the file is found and readable, else (None, None).
    """
    path_str = tool_context.state.get("original_image_path")
    if not path_str:
        return None, None
    p = Path(path_str)
    if not p.exists():
        return None, None
    try:
        p_lower = str(p).lower()
        if p_lower.endswith((".jpg", ".jpeg")):
            mime = "image/jpeg"
        elif p_lower.endswith(".webp"):
            mime = "image/webp"
        else:
            mime = "image/png"
        return p.read_bytes(), mime
    except OSError:
        return None, None


def _build_garment_reference(tool_context: ToolContext) -> str:
    """Build a garment reference block from state for the fidelity check (text fallback).

    Used when the original garment photograph is not available.
    When the photo IS available, the two-image validation path is used instead.
    """
    analysis = tool_context.state.get("dress_analysis", "")
    if analysis and analysis.strip():
        return (
            "GARMENT REFERENCE (from DressAnalyzerAgent — text only; "
            "original photograph is not available to this tool):\n"
            + analysis.strip()
        )
    return (
        "GARMENT REFERENCE: not available — dress_analysis was not found in session state. "
        "Original-garment fidelity cannot be evaluated in this run."
    )


def _build_correction_instructions(issues_text: str) -> str:
    """Convert categorised issue lines into imperative correction instructions."""
    lines = []
    for line in issues_text.splitlines():
        line = line.strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("ADD:"):
            detail = line[4:].strip()
            lines.append(f"• MUST be clearly visible: {detail}")
        elif upper.startswith("REMOVE:"):
            detail = line[7:].strip()
            lines.append(f"• MUST NOT appear in the sketch: {detail}")
        elif upper.startswith("MODIFY:"):
            detail = line[7:].strip()
            lines.append(f"• MUST be changed: {detail}")
        elif upper.startswith("LAYOUT ISSUE:"):
            detail = line[13:].strip()
            lines.append(
                f"• LAYOUT: show exactly one front view and one back view, "
                f"clearly labelled. Issue was: {detail}"
            )
        elif upper.startswith("FRONT/BACK INCONSISTENCY:"):
            detail = line[25:].strip()
            lines.append(f"• FRONT/BACK: both views must show: {detail}")
        elif upper.startswith("FIDELITY:"):
            detail = line[9:].strip()
            lines.append(f"• PRESERVE from original garment: {detail}")
        else:
            lines.append(f"• {line}")
    return "\n".join(lines) if lines else issues_text


# ── Validator prompts — single-image path (no original photo available) ────────

_VALIDATOR_PROMPT = """\
You are a fashion sketch quality checker.

DESIGN DESCRIPTION (IMAGE_PROMPT):
{image_prompt}

{garment_reference}

Examine this sketch carefully and complete the following five tasks.

---
TASK 1 — LAYOUT CHECK:
This sketch must show exactly two clearly identifiable garment views: a FRONT view and a BACK view.
If the sketch shows more than two views, fewer than two views, or the front and back are not clearly
identifiable as separate views, write:
  LAYOUT ISSUE: <describe what is shown instead>

---
TASK 2 — FRONT/BACK CONSISTENCY:
Compare the front and back views.
- Intentional design differences (e.g., open back when the design specifies an open back,
  an asymmetric strap on the front only when the design specifies it) are CORRECT — do not flag them.
- Unintentional inconsistencies (e.g., a panel present on the front but absent from the back
  with no design justification, or structural elements that should match but don't) must be reported as:
  FRONT/BACK INCONSISTENCY: <element> — present in [front/back] but absent from [back/front] without design justification

---
TASK 3A — PRESERVATION CHECK:
{fidelity_instruction}

---
TASK 3B — MODIFICATION COMPLIANCE:
Verify that every MODIFY and ADD element in the DESIGN DESCRIPTION is correctly shown.
Report each absent or incorrect modification as:
  MODIFY: <element> — required change absent or rendered incorrectly in sketch
  ADD: <element> — required addition is absent in sketch

Specific structural elements that must match the description EXACTLY (not approximately):
- Back construction shape (a scoop and a square cutout are different — do not accept one for the other)
- Tie, strap, or hardware placement (absent hardware is a compliance failure, not a stylistic choice)
- Slit position (left vs. right vs. center) and approximate height (mid-thigh ≠ knee ≠ hip)

---
TASK 4 — DESIGN COMPLIANCE:
For each element in the DESIGN DESCRIPTION above that is wrong or absent, output one line in
exactly this format (choose the correct prefix):
  ADD: <element> — should be visible but is absent
  REMOVE: <element> — present in sketch but must NOT appear per the design
  MODIFY: <element> — present but incorrect, should look like: <correct description>

Rendering style (line weight, shading technique, illustration approach) may vary — do not flag these.
The following are always real compliance problems, not artistic differences:
  - Print pattern TYPE or CHARACTER: a repeating geometric-tribal pattern and a single centered
    medallion are different garments. Flag if the pattern type changes.
  - Back construction shape: scoop vs. square cutout vs. keyhole are distinct shapes — flag mismatches.
  - Specified hardware: a self-fabric tie, button, or zip that must be visible and is absent is a
    compliance failure.
  - Slit position and side: left-side slit and center-front slit are different — flag mismatches.

---
RESPONSE FORMAT — output a single JSON object only. No prose, no markdown code fences:
{{
  "layout":       {{"status": "pass or fail",           "detail": "one-sentence result"}},
  "consistency":  {{"status": "pass or fail",           "detail": "one-sentence result"}},
  "preservation": {{"status": "pass, fail, or skipped", "detail": "one-sentence result"}},
  "modification": {{"status": "pass or fail",           "detail": "one-sentence result"}},
  "compliance":   {{"status": "pass or fail",           "detail": "one-sentence result"}},
  "overall_status": "approved, correction_required, or validation_error",
  "correction_instructions": ["one imperative action per failing check"]
}}

overall_status rules:
- "approved" — every check is pass or skipped; correction_instructions must be [].
- "correction_required" — at least one check failed; list one imperative action per issue.
- "validation_error" — image is completely unreadable or is not a dress sketch at all.
"""

_FIDELITY_WITH_REFERENCE = """\
Based on the GARMENT REFERENCE above, does the sketch preserve the most distinctive visual
features of the original garment that the design does not explicitly remove?
Focus especially on: surface print pattern (type, character, repetition, geometry), texture,
embellishment, and silhouette proportion.
Report any omission or change that is NOT justified by the design as:
  FIDELITY: <feature> — present in original garment description but absent or changed in sketch"""

_FIDELITY_WITHOUT_REFERENCE = """\
Original garment reference is not available in session state.
Fidelity to the original garment CANNOT be evaluated in this run.
Skip this task."""

# ── Validator prompts — two-image path (original photo available) ─────────────

_VALIDATOR_PROMPT_WITH_PHOTO = """\
You are a fashion sketch quality checker. You have been given two images:
  Image 1: the ORIGINAL GARMENT PHOTOGRAPH (reference — what the garment looked like before redesign)
  Image 2: the GENERATED SKETCH (what to evaluate)

DESIGN DESCRIPTION (IMAGE_PROMPT — the target the sketch must match):
{image_prompt}

TRANSFORMATION PLAN:
  PRESERVE: {preserve_description}
  MODIFY/ADD: {modify_add_description}
  REMOVE: {remove_description}

Examine both images carefully and complete the following five tasks.

---
TASK 1 — LAYOUT CHECK:
Image 2 must show exactly two clearly identifiable garment views: a FRONT view and a BACK view.
If the sketch shows more than two views, fewer than two views, or the views are not clearly
identifiable, write:
  LAYOUT ISSUE: <describe what is shown instead>

---
TASK 2 — FRONT/BACK CONSISTENCY:
Compare the front and back views in Image 2.
Report unintentional inconsistencies (elements that should match but don't, with no design justification):
  FRONT/BACK INCONSISTENCY: <element> — present in [front/back] but absent from [back/front] without design justification

---
TASK 3A — PRESERVATION CHECK (compare Image 1 vs Image 2):
For each element listed in PRESERVE, compare how it appears in Image 1 (original garment) against
how it appears in Image 2 (generated sketch). These must be preserved visually — not just named.
Focus on:
  - Print pattern: type, repetition structure, geometry of motifs, color palette
  - Base color: exact shade, not just the color family
  - Silhouette proportion: column vs. flared, sleeve shape, neckline shape

Report each preservation failure as:
  FIDELITY: <feature> — appears as [X] in original but as [Y] in sketch

CRITICAL: a repeating geometric-tribal print and a single centered medallion are different garments.
Treat a change in print CHARACTER as a FIDELITY failure, not an artistic interpretation.

---
TASK 3B — MODIFICATION COMPLIANCE:
For each MODIFY, ADD, and REMOVE in the TRANSFORMATION PLAN above, verify compliance in Image 2.
Report missing or incorrect modifications:
  MODIFY: <element> — required change absent or rendered incorrectly
  ADD: <element> — required addition is absent
  REMOVE: <element> — element is present in sketch but must NOT appear per the design

Skip REMOVE entries that are "None" or "None specified".

Structural elements that must match EXACTLY (not approximately):
  - Back construction shape: scoop ≠ square cutout ≠ keyhole
  - Tie, strap, or hardware: absent when specified = compliance failure
  - Slit: position (left/right/center) and height must match

---
TASK 4 — OVERALL DESIGN COMPLIANCE:
For any remaining element in the DESIGN DESCRIPTION that is wrong or absent in Image 2:
  ADD: <element> — should be visible but is absent
  REMOVE: <element> — present in sketch but must NOT appear per the design
  MODIFY: <element> — present but incorrect, should look like: <correct description>

Rendering style (line weight, shading, illustration approach) may vary — do not flag these.

---
RESPONSE FORMAT — output a single JSON object only. No prose, no markdown code fences:
{{
  "layout":       {{"status": "pass or fail",           "detail": "one-sentence result"}},
  "consistency":  {{"status": "pass or fail",           "detail": "one-sentence result"}},
  "preservation": {{"status": "pass, fail, or skipped", "detail": "one-sentence result"}},
  "modification": {{"status": "pass or fail",           "detail": "one-sentence result"}},
  "compliance":   {{"status": "pass or fail",           "detail": "one-sentence result"}},
  "overall_status": "approved, correction_required, or validation_error",
  "correction_instructions": ["one imperative action per failing check"]
}}

overall_status rules:
- "approved" — every check is pass or skipped; correction_instructions must be [].
- "correction_required" — at least one check failed; list one imperative action per issue.
- "validation_error" — image is completely unreadable or is not a dress sketch at all.
"""

_CORRECTION_PROMPT_TEMPLATE = """\
{image_prompt}

CORRECTIONS REQUIRED — the previous sketch had these issues. Apply ALL of them exactly:

{correction_instructions}
"""


def validate_sketch(tool_context: ToolContext) -> str:
    """Compare the generated sketch against IMAGE_PROMPT using Gemini Vision.

    Reads the sketch, checks it against the design description, and loops —
    regenerating with explicit corrections each time — until the sketch matches
    or MAX_ATTEMPTS is reached.

    Returns:
        Validation result message. Sets tool_context.state["sketch_validation_status"] to
        one of: "passed", "failed", or "tool_error".
    """
    sketch_path = tool_context.state.get("sketch_path")

    # ── Entry guard ────────────────────────────────────────────────────────────
    if not sketch_path:
        tool_context.state["sketch_validation_status"] = "tool_error"
        return "tool_error: no sketch_path in state."

    p = Path(sketch_path)
    if not p.exists():
        tool_context.state["sketch_validation_status"] = "tool_error"
        return f"tool_error: sketch file not found at {sketch_path}."

    integrity_error = _verify_image_integrity(p)
    if integrity_error:
        tool_context.state["sketch_validation_status"] = "tool_error"
        return f"tool_error: {integrity_error} (path: {sketch_path})"

    design_concept = tool_context.state.get("final_design_concept", "")
    if not design_concept:
        tool_context.state["sketch_validation_status"] = "tool_error"
        tool_context.state["sketch_validation"] = "tool_error: no design concept found."
        return "tool_error: no final_design_concept in state."

    # Extract IMAGE_PROMPT section from the design concept
    match = re.search(
        r"IMAGE_PROMPT[:\s]+(.*?)(?=\n[A-Z][A-Z]|\Z)",
        design_concept,
        re.DOTALL | re.IGNORECASE,
    )
    image_prompt = match.group(1).strip() if match else design_concept

    # Try to load original garment photo — enables two-image validation path
    orig_bytes, orig_mime = _load_original_image(tool_context)
    use_two_image_path = orig_bytes is not None

    # Extract PRESERVE, MODIFY/ADD, and REMOVE from design concept for two-image prompt
    preserve_m = re.search(r"PRESERVE:\s*(.+?)(?=\nMODIFY:|\nADD:|\nREMOVE:|\Z)", design_concept, re.DOTALL)
    modify_add_m = re.search(r"(?:MODIFY:|ADD:)(.+?)(?=\nREMOVE:|\nHOW:|\nPHYSICAL|\Z)", design_concept, re.DOTALL)
    remove_m = re.search(r"\bREMOVE:\s*(.+?)(?=\nHOW:|\nPHYSICAL|\nIMAGE|\n[A-Z][A-Z_]*:|\Z)", design_concept, re.DOTALL)
    preserve_text = preserve_m.group(1).strip() if preserve_m else "see DESIGN DESCRIPTION above"
    modify_add_text = modify_add_m.group(1).strip() if modify_add_m else "see DESIGN DESCRIPTION above"
    remove_text = remove_m.group(1).strip() if remove_m else "None specified"

    # Build garment reference and fidelity instruction (text-only fallback path)
    garment_reference = _build_garment_reference(tool_context)
    fidelity_instruction = (
        _FIDELITY_WITH_REFERENCE
        if "not available" not in garment_reference
        else _FIDELITY_WITHOUT_REFERENCE
    )

    try:
        client = genai.Client()
    except Exception as exc:
        tool_context.state["sketch_validation_status"] = "tool_error"
        return f"tool_error: could not initialise Gemini client — {exc}"

    # Record which validation path was used
    tool_context.state["sketch_validation_mode"] = (
        "two-image (original photo + sketch)" if use_two_image_path else "single-image (sketch only)"
    )

    last_issues = ""

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            sketch_bytes = p.read_bytes()
        except OSError as exc:
            tool_context.state["sketch_validation_status"] = "tool_error"
            return f"tool_error: could not read sketch file on attempt {attempt} — {exc}"

        if use_two_image_path:
            prompt_text = _VALIDATOR_PROMPT_WITH_PHOTO.format(
                image_prompt=image_prompt,
                preserve_description=preserve_text,
                modify_add_description=modify_add_text,
                remove_description=remove_text,
            )
            contents = [
                types.Content(
                    role="user",
                    parts=[
                        types.Part(inline_data=types.Blob(mime_type=orig_mime, data=orig_bytes)),
                        types.Part(inline_data=types.Blob(mime_type="image/png", data=sketch_bytes)),
                        types.Part(text=prompt_text),
                    ],
                )
            ]
        else:
            prompt_text = _VALIDATOR_PROMPT.format(
                image_prompt=image_prompt,
                garment_reference=garment_reference,
                fidelity_instruction=fidelity_instruction,
            )
            contents = [
                types.Content(
                    role="user",
                    parts=[
                        types.Part(inline_data=types.Blob(mime_type="image/png", data=sketch_bytes)),
                        types.Part(text=prompt_text),
                    ],
                )
            ]

        try:
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=contents,
            )
            result = (response.text or "").strip()
        except Exception as exc:
            tool_context.state["sketch_validation_status"] = "tool_error"
            return f"tool_error: Gemini Vision call failed on attempt {attempt} — {exc}"

        # Parse structured JSON response — empty string handled inside _parse_validation_response
        parsed = _parse_validation_response(result)

        if parsed["status"] == "tool_error":
            # Malformed or structurally invalid — do NOT regenerate; no paid call without valid findings
            tool_context.state["sketch_validation_status"] = "tool_error"
            return (
                f"tool_error: validator response structurally invalid on attempt {attempt} "
                f"— {parsed.get('reason', 'unknown reason')}"
            )

        if parsed["status"] == "approved":
            tool_context.state["sketch_validation"] = "Sketch matches design."
            tool_context.state["sketch_validation_status"] = "passed"
            return f"Sketch approved after {attempt} attempt(s)."

        # correction_required — trigger regeneration if attempts remain
        corrections = parsed.get("corrections", [])
        last_issues = corrections

        if attempt < MAX_ATTEMPTS:
            # Store corrections in state so the hybrid path can append them to IMAGE_PROMPT
            tool_context.state["sketch_correction_instructions"] = corrections
            correction_text = (
                "\n".join(f"- {c}" for c in corrections)
                if corrections
                else "Review and correct all visible issues."
            )
            enhanced_prompt = _CORRECTION_PROMPT_TEMPLATE.format(
                image_prompt=image_prompt,
                correction_instructions=correction_text,
            )
            regen_result = generate_dress_sketch(enhanced_prompt, tool_context)
            tool_context.state["sketch_correction_instructions"] = []  # clear after use

            if "Sketch saved to" not in regen_result:
                tool_context.state["sketch_validation_status"] = "failed"
                return f"Sketch regeneration failed on attempt {attempt}: {regen_result}"

            new_path = Path(tool_context.state.get("sketch_path", sketch_path))

            # Verify the regenerated file is a valid image
            regen_error = _verify_image_integrity(new_path)
            if regen_error:
                tool_context.state["sketch_validation_status"] = "failed"
                return (
                    f"Regenerated sketch on attempt {attempt} failed integrity check: "
                    f"{regen_error}"
                )

            # Path is the same (overwritten in place) — accept and continue
            if new_path == p:
                pass
            p = new_path

    issues_summary = (
        "\n".join(f"- {c}" for c in last_issues)
        if isinstance(last_issues, list)
        else str(last_issues)
    )
    tool_context.state["sketch_validation_status"] = "failed"
    tool_context.state["sketch_validation"] = f"Validation failed. Remaining issues: {issues_summary}"
    return f"Sketch validation failed after {MAX_ATTEMPTS} attempts. Remaining issues:\n{issues_summary}"
