"""
MMA-01 — image-access control for DesignCreatorAgent.

Architectural finding (2026-12-22): DesignCreatorAgent already receives the
original garment image through new_message even with include_contents='none'.
new_message (image bytes + user preferences) is always included as the
"current user turn" in llm_request.contents, so the model has visual access
to the garment in every production run.

Three modes:

  Default (no flags): pass through unchanged → production behavior preserved.
    The image that ADK already includes via new_message reaches the model.

  Control (--control-mode / mma01_control=True): strip all image parts.
    Model designs from dress_analysis text + trends only.  Explicit
    experimental mode — never the default.

  Candidate (--enable-image-injection / enable_image_injection=True):
    Verify the image is present (fail loudly if ADK behaviour has changed),
    leave contents unchanged.

Failure policy in candidate mode:
  If the image is unexpectedly absent, raise RuntimeError immediately so the
  run is never logged as a successful "with-image" candidate.
"""

from google.genai import types


def inject_garment_image(callback_context, llm_request) -> None:
    """Before-model callback: controls image presence in DesignCreatorAgent.

    Default (mma01_control absent, enable_image_injection absent/False):
        Pass through unchanged — production behavior; image already present
        via new_message.

    Control mode (mma01_control = True):
        Strip all image parts from llm_request.contents.  Text parts are
        preserved.  Must be set explicitly; never triggered by default.

    Candidate mode (enable_image_injection = True):
        Verify at least one image part is present in llm_request.contents.
        Raises RuntimeError if absent — ADK may have changed its behaviour.
        Returns None immediately after verification; contents are not modified.
    """
    if callback_context.state.get("mma01_control"):
        # Explicit experimental control: strip image parts, keep text/other parts
        new_contents = []
        for content in llm_request.contents:
            non_image_parts = [
                p for p in (content.parts or [])
                if not (p.inline_data and p.inline_data.mime_type.startswith("image/"))
            ]
            if non_image_parts:
                new_contents.append(
                    types.Content(role=content.role, parts=non_image_parts)
                )
        llm_request.contents = new_contents
        return None

    if callback_context.state.get("enable_image_injection"):
        # Candidate mode: verify image is present, fail loudly if not
        for content in llm_request.contents:
            for part in content.parts or []:
                if part.inline_data and part.inline_data.mime_type.startswith("image/"):
                    return None  # found — leave contents unchanged

        raise RuntimeError(
            "MMA-01 (candidate mode): no image part found in llm_request.contents. "
            "ADK may have changed how new_message is propagated — investigate "
            "before continuing the candidate run."
        )

    # Default production mode: image already present via new_message, pass through
    return None
