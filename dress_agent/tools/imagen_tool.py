"""Image generation tool: calls Gemini to produce a front-and-back fashion sketch."""
import os
import re
from pathlib import Path
from google import genai
from google.genai import types
from google.adk.tools import ToolContext

_MODEL = "gemini-3.1-flash-image"

# State key that selects the generation approach.
# "text_only"  — text prompt only (Approach A, default, backward-compatible)
# "hybrid"     — original garment photo + full IMAGE_PROMPT + TRANSFORMATION PLAN (Approach C)
#
# Set in initial_state before calling the pipeline runner.  When "hybrid" is
# selected but the required state (original_image_path, final_design_concept) is
# not available, generate_dress_sketch() falls back to "text_only" and records
# the reason in state["generation_approach_used"].
GENERATION_APPROACH_KEY = "generation_approach"
DEFAULT_GENERATION_APPROACH = "hybrid"

_SHARED_STYLE = (
    "Style: professional fashion illustration with fabric areas filled in their actual colors — "
    "dark fabrics drawn as solid dark shapes, not as outlines only. "
    "Clean sketch lines, minimal shading, flat color fills. "
    "COLOR RULE: Every part of the dress must be the exact color stated in the description. "
    "Do NOT use default fabric colors — lace is NOT always white, chiffon is NOT always ivory, "
    "satin is NOT always cream. Color from the description overrides all assumptions about typical "
    "fabric color. "
    "FABRIC RENDERING GUIDE — render each fabric exactly as follows: "
    "SEQUIN MESH: dense field of small dots of light scattered across the surface, high sparkle. "
    "METALLIC LAMÉ: soft draped woven cloth with a subtle all-over metallic sheen. NOT rigid. "
    "HIGH-SHINE SATIN or SILK CHARMEUSE: smooth liquid surface with strong highlight on curves. "
    "FEATHER TRIM: soft fluffy fringe — individual feather strands visible, light and airy. "
    "GUIPURE LACE: bold raised floral or geometric motif, opaque pattern with open holes. "
    "CHANTILLY LACE: fine delicate floral net pattern, more transparent than guipure. "
    "BRODERIE ANGLAISE: white or cream embroidered fabric with small eyelet holes. "
    "VELVET: same color as surrounding fabric but visibly deeper and richer. "
    "BROCADE: woven pattern raised slightly above the surface. "
    "SATIN TRIM: narrow ribbon or band with a high-shine reflective surface. "
    "CHIFFON: translucent soft layers — fabric is sheer, edges are soft and floating. "
    "RAW LINEN: slightly rough matte texture, visible fabric weave. "
    "MACRAMÉ or CROCHET: visible open knotted or stitched pattern — graphic geometric or floral openwork. "
    "SILK CREPE or STRUCTURED TAFFETA: flat matte surface, holds its shape, no sheen, no texture. "
    "TWEED or JACQUARD: visible woven pattern or fleck texture across the surface. "
    "MATTE COTTON: completely flat, no sheen, no texture. "
    "LACE TRANSPARENCY RULE: 'lace appliqué over fabric' = opaque, skin NOT visible. "
    "Only draw lace as transparent when description says 'sheer lace', 'lace revealing skin', "
    "or 'transparent lace'. "
    "SLEEVES: If the description says 'sleeveless' — draw NO sleeves, NO cap sleeves, NO lace "
    "extending over the shoulder. The armhole must be clean and open. "
    "Absolutely no text, no letters, no numbers, no words, no labels, no annotations anywhere in the image. "
    "No logos, no watermarks, no brand names, no callouts, no dimension lines. "
)


def _extract_design_params(design_concept: str) -> dict:
    """Extract IMAGE_PROMPT and TRANSFORMATION PLAN fields from final_design_concept.

    Returns a dict with keys: image_prompt, preserve_description, modify_description,
    add_description, remove_description.  Empty string means the field was not found.
    """
    image_prompt_m = re.search(
        r"\*?\*?IMAGE_PROMPT\*?\*?[:\s]+(.+?)(?=\n\*\*[A-Z]|\n[A-Z][a-z]|\Z)",
        design_concept, re.DOTALL | re.IGNORECASE,
    )
    preserve_m = re.search(
        r"\bPRESERVE:\s*(.+?)(?=\nMODIFY:|\nADD:|\nREMOVE:|\Z)", design_concept, re.DOTALL
    )
    modify_m = re.search(
        r"\bMODIFY:\s*(.+?)(?=\nADD:|\nREMOVE:|\nHOW:|\nPHYSICAL|\Z)", design_concept, re.DOTALL
    )
    add_m = re.search(
        r"\bADD:\s*(.+?)(?=\nREMOVE:|\nHOW:|\nPHYSICAL|\Z)", design_concept, re.DOTALL
    )
    remove_m = re.search(
        r"\bREMOVE:\s*(.+?)(?=\nHOW:|\nPHYSICAL|\nIMAGE|\n[A-Z][A-Z_]*:|\Z)",
        design_concept, re.DOTALL,
    )
    return {
        "image_prompt":          image_prompt_m.group(1).strip() if image_prompt_m else "",
        "preserve_description":  preserve_m.group(1).strip()     if preserve_m    else "",
        "modify_description":    modify_m.group(1).strip()        if modify_m      else "",
        "add_description":       add_m.group(1).strip()           if add_m         else "",
        "remove_description":    remove_m.group(1).strip()        if remove_m      else "None",
    }


def _image_mime_type(path) -> str:
    """Return the correct MIME type for a garment image based on file extension."""
    p = str(path).lower()
    if p.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if p.endswith(".webp"):
        return "image/webp"
    return "image/png"


def _hybrid_path(base_path: str) -> str:
    """Compute the hybrid sketch output path without double-suffixing on retry.

    If base_path already ends in '_hybrid.png', return it as-is (overwrite in place).
    """
    if base_path.endswith("_hybrid.png"):
        return base_path
    return base_path.replace(".png", "_hybrid.png")


def _save_image(response, path: str, tool_context: ToolContext, mode: str) -> str:
    """Extract and save first image part from generate_content response."""
    if not response.candidates:
        tool_context.state["image_generation_status"] = "failed"
        return f"Image generation ({mode}) returned no candidates"
    content = response.candidates[0].content
    if not content or not content.parts:
        tool_context.state["image_generation_status"] = "failed"
        return f"Image generation ({mode}) returned no content"
    os.makedirs(os.path.dirname(path) if os.path.dirname(path) else "output", exist_ok=True)
    for part in content.parts:
        if part.inline_data is not None:
            with open(path, "wb") as f:
                f.write(part.inline_data.data)
            tool_context.state["sketch_path"] = path
            tool_context.state["image_generation_status"] = "passed"
            return f"Sketch saved to {path}"
    tool_context.state["image_generation_status"] = "failed"
    return f"Image generation ({mode}) returned no image"


def generate_dress_sketch(design_description: str, tool_context: ToolContext) -> str:
    """Generate a front-and-back fashion sketch from a design description.

    When state["generation_approach"] == "hybrid" (IG-01):
      - Reads final_design_concept and original_image_path from state
      - Routes to generate_dress_sketch_hybrid() internally
      - Falls back to text-only if required state is missing, recording the reason
      - Applies state["sketch_correction_instructions"] to the IMAGE_PROMPT when present

    Default ("text_only"): passes design_description to Gemini as a text prompt.

    Records state["generation_approach_used"] to indicate which path was taken.
    """
    approach = tool_context.state.get(GENERATION_APPROACH_KEY, DEFAULT_GENERATION_APPROACH)

    if approach == "hybrid":
        design_concept = tool_context.state.get("final_design_concept", "")
        image_path_str = tool_context.state.get("original_image_path", "")

        # Determine why we might fall back
        if not design_concept:
            fallback_reason = "final_design_concept not in state"
        elif not image_path_str:
            fallback_reason = "original_image_path not in state"
        elif not Path(image_path_str).exists():
            fallback_reason = f"original image not found at {image_path_str}"
        else:
            params = _extract_design_params(design_concept)
            if not params.get("image_prompt"):
                fallback_reason = "IMAGE_PROMPT not found in design concept"
            else:
                # Apply any correction instructions from the validation loop
                corrections = tool_context.state.get("sketch_correction_instructions", [])
                effective_prompt = params["image_prompt"]
                if corrections:
                    items = "\n".join(f"- {c}" for c in corrections)
                    effective_prompt = (
                        effective_prompt
                        + f"\n\nCORRECTIONS — apply ALL of the following:\n{items}"
                    )
                tool_context.state["generation_approach_used"] = "hybrid"
                return generate_dress_sketch_hybrid(
                    image_prompt=effective_prompt,
                    preserve_description=params["preserve_description"],
                    modify_description=params["modify_description"],
                    add_description=params["add_description"],
                    remove_description=params["remove_description"],
                    tool_context=tool_context,
                )

        # Hybrid requested but unavailable — record reason and fall through to text-only
        tool_context.state["generation_approach_used"] = (
            f"text_only (hybrid fallback: {fallback_reason})"
        )
    else:
        tool_context.state["generation_approach_used"] = "text_only"

    # Text-only path (Approach A)
    client = genai.Client()
    prompt = (
        "Two fashion design sketches of the same dress side by side on a plain white background. "
        "Left sketch: front view. Right sketch: back view. "
        + _SHARED_STYLE
        + f"Dress description: {design_description}"
    )
    path = tool_context.state.get("sketch_path") or "output/new_design.png"
    response = client.models.generate_content(
        model=_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"]),
    )
    return _save_image(response, path, tool_context, "text-to-image")


def generate_dress_sketch_with_reference(
    preserve_description: str,
    modifications_description: str,
    tool_context: ToolContext,
) -> str:
    """Generate a fashion sketch using the original garment photo as visual reference (Approach B).

    The original garment photograph is loaded from state["original_image_path"]. The model
    is instructed to copy unchanged properties directly from the photo and apply only the
    listed modifications. Back-view details are explicitly noted as inferred, not verified.

    Args:
        preserve_description: What to copy exactly from the original (unchanged elements).
        modifications_description: What to change — derived from TRANSFORMATION PLAN MODIFY/ADD.
        tool_context: Injected automatically by ADK — do not pass manually.

    Returns:
        Confirmation string with the path to the saved sketch, or an error message.
    """
    image_path = tool_context.state.get("original_image_path")
    if not image_path:
        tool_context.state["image_generation_status"] = "failed"
        return "Reference-image generation failed: original_image_path not found in state"
    image_path = Path(image_path)
    if not image_path.exists():
        tool_context.state["image_generation_status"] = "failed"
        return f"Reference-image generation failed: file not found at {image_path}"

    mime = _image_mime_type(image_path)
    image_bytes = image_path.read_bytes()

    prompt = (
        "The image shows the original garment photograph. "
        "Produce two fashion design sketches side by side on a plain white background — "
        "left: front view, right: back view. "
        + _SHARED_STYLE
        + f"PRESERVE EXACTLY from the reference photograph — do NOT substitute, do NOT invent: "
        f"{preserve_description}. "
        f"APPLY ONLY THESE MODIFICATIONS — change nothing else: {modifications_description}. "
        "BACK VIEW: the original photograph shows the front only. "
        "For the back view, draw only what is explicitly stated in the modifications above. "
        "Do not invent or add back details not listed."
    )

    client = genai.Client()
    path_str = tool_context.state.get("sketch_path") or "output/new_design.png"
    # Store under a distinct key so the reference sketch does not overwrite the text-to-image sketch
    ref_path = str(path_str).replace(".png", "_reference.png")
    response = client.models.generate_content(
        model=_MODEL,
        contents=[
            types.Part(text=prompt),
            types.Part(inline_data=types.Blob(mime_type=mime, data=image_bytes)),
        ],
        config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"]),
    )
    result = _save_image(response, ref_path, tool_context, "reference-image")
    # Record that back view is inferred, not verified
    tool_context.state["back_view_status"] = "inferred — original photograph shows front only"
    return result


def generate_dress_sketch_hybrid(
    image_prompt: str,
    preserve_description: str,
    modify_description: str,
    add_description: str,
    remove_description: str,
    tool_context: ToolContext,
) -> str:
    """Generate a fashion sketch combining reference photo with complete design specification (Approach C).

    Sends both the original garment photograph and the full IMAGE_PROMPT to the model so it can
    copy preserved elements visually from the photo while following the synthesized target design.

    Key difference from Approach B: the model receives the complete final-state IMAGE_PROMPT as
    the authoritative target, not just PRESERVE/MODIFY structured text. The photo anchors the
    visual character of preserved elements (print, texture, exact color) rather than replacing
    the target description.

    Args:
        image_prompt: Complete synthesized IMAGE_PROMPT from final_design_concept.
        preserve_description: Elements to copy visually from the reference photo.
        modify_description: Changes applied to the original (from TRANSFORMATION PLAN MODIFY).
        add_description: New elements added (from TRANSFORMATION PLAN ADD).
        remove_description: Elements removed (from TRANSFORMATION PLAN REMOVE).
        tool_context: Injected automatically by ADK — do not pass manually.

    Returns:
        Confirmation string with the path to the saved sketch, or an error message.
    """
    image_path = tool_context.state.get("original_image_path")
    if not image_path:
        tool_context.state["image_generation_status"] = "failed"
        return "Hybrid generation failed: original_image_path not found in state"
    image_path = Path(image_path)
    if not image_path.exists():
        tool_context.state["image_generation_status"] = "failed"
        return f"Hybrid generation failed: file not found at {image_path}"

    mime = _image_mime_type(image_path)
    image_bytes = image_path.read_bytes()

    prompt = (
        "The image is the original garment photograph — use it as a visual reference "
        "for preserved elements only. Do NOT copy the whole garment — only copy the specific "
        "elements listed under PRESERVE below.\n\n"
        "Produce exactly two fashion design sketches side by side on a plain white background — "
        "left: front view, right: back view.\n\n"
        + _SHARED_STYLE
        + "\nTARGET DESIGN — this is the authoritative description of what to draw:\n"
        + image_prompt
        + "\n\nTRANSFORMATION from original:\n"
        f"PRESERVE (copy the visual appearance of these elements directly from the reference "
        f"photograph — exact print geometry, pattern repetition, color — do NOT redraw from "
        f"text alone): {preserve_description}\n"
        f"MODIFY: {modify_description}\n"
        f"ADD: {add_description}\n"
        f"REMOVE: {remove_description}\n\n"
        "BACK VIEW: the original photograph shows the front only. "
        "Draw the back based solely on the TARGET DESIGN description above plus the MODIFY/ADD "
        "entries. Do not invent back details not explicitly stated."
    )

    client = genai.Client()
    path_str = tool_context.state.get("sketch_path") or "output/new_design.png"
    hybrid_path = _hybrid_path(str(path_str))  # IG-06: idempotent, no double-suffix on retry
    response = client.models.generate_content(
        model=_MODEL,
        contents=[
            types.Part(text=prompt),
            types.Part(inline_data=types.Blob(mime_type=mime, data=image_bytes)),
        ],
        config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"]),
    )
    result = _save_image(response, hybrid_path, tool_context, "hybrid")
    tool_context.state["back_view_status"] = "inferred — original photograph shows front only"
    return result
