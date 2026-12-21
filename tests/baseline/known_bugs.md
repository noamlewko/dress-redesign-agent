# Known Bugs — DressRedesignPipeline Baseline

Documented during Phase 0 system snapshot. These bugs are **NOT fixed in Phase 0**.
They are recorded here to inform Phase 1+ improvements.

---

## BUG-001 — `gemini-flash-lite-latest` is a moving alias

**Severity:** High  
**File:** All 7 agents using this model alias  
**Files:**
- `dress_agent/sub_agents/trend_researcher.py`
- `dress_agent/sub_agents/dress_analyzer.py`
- `dress_agent/sub_agents/design_creator.py`
- `dress_agent/sub_agents/image_generator.py`
- `dress_agent/sub_agents/sketch_validator.py`
- `dress_agent/sub_agents/seamstress_guide.py`
- `dress_agent/sub_agents/seamstress_validator.py`

**Description:**  
The alias `gemini-flash-lite-latest` routes to whichever model Google designates as current.
As of late 2025, this alias routes to Gemini 3.5 Flash-Lite, which costs ~3× more than
Gemini 2.5 Flash-Lite ($0.30/$2.50 vs $0.10/$0.40 per 1M tokens).  
The actual routing is not verifiable without an API call with metadata inspection.

**Impact:** Unknown cost per run; potential quality variance across deployments.

**Phase 1 fix:** Pin to `gemini-2.5-flash-lite` explicitly.

---

## BUG-002 — Shadow seam rule stated in guide but not checked by validator

**Severity:** Low  
**Files:**
- `dress_agent/sub_agents/seamstress_guide.py` — line 67: "Never re-stitch within 5mm of old needle holes on high-sheen surfaces"
- `dress_agent/tools/validate_seamstress_tool.py` — line 40: checks for "letting out (widening) an existing seam on silk/satin/lamé" (a different scenario)

**Description:**  
The SeamstressGuideAgent instructs the seamstress not to re-stitch within 5mm of old
needle holes (a standard professional rule for high-sheen fabrics). The SeamstressValidatorAgent
does NOT check for this rule at all — its check at line 40 is about a different scenario:
whether the guide tells the seamstress to widen an existing seam (which would expose old needle
holes on the right side of the fabric).

**Correction to prior documentation:** An earlier version of this bug file stated that the
validator checks against a "3mm threshold." Code review confirms NO 3mm threshold exists
anywhere in the codebase. These are two distinct checks for two distinct scenarios.

The 5mm re-stitching distance rule (from seamstress_guide.py) is a professional norm for
alterations on silk/satin/lamé. Its correctness relative to professional standards has not
been independently verified in Phase 0.

**Impact:** The validator cannot catch cases where the guide fails to include the 5mm
re-stitching warning on high-sheen fabrics. This is a coverage gap, not a numeric
inconsistency.

**Phase 1 fix:** Add a validator check: does the guide include appropriate re-stitching
distance warnings when high-sheen fabrics are involved?

---

## BUG-003 — Construction sequence designed for new garment, not alteration

**Severity:** High  
**File:** `dress_agent/sub_agents/seamstress_guide.py` — lines 43–56

**Description:**  
The 13-step construction sequence begins with "Pre-shrink all new fabric" and "Interface all
areas BEFORE cutting" — a sequence for building a new garment from flat pattern pieces.
This is incorrect for alterations where the garment already exists. The first step of an
alteration should be "assess existing construction" and the sequence should work around
existing seams, not assume a flat-panel starting point.

**Impact:** Seamstress guides may give incorrect construction order for alterations.

**Phase 1 fix:** Add alteration-specific sequence preamble; distinguish "adding without
cutting" vs. "adding at seam line" vs. "structural reconstruction."

---

## BUG-004 — IMAGE_PROMPT extraction uses fragile regex

**Severity:** Medium  
**File:** `dress_agent/tools/validate_sketch_tool.py` — line 40

**Description:**  
```python
match = re.search(r"IMAGE_PROMPT[:\s]+(.*?)(?=\n[A-Z][A-Z]|\Z)", design_concept, re.DOTALL | re.IGNORECASE)
```
This regex breaks if:
- IMAGE_PROMPT label is formatted differently (e.g., with `**` markdown bold)
- The next section doesn't start with two uppercase letters
- The concept is wrapped or truncated

**Impact:** Sketch validation may validate against the full design concept (not just IMAGE_PROMPT),
or fail to find the prompt at all.

**Phase 1 fix:** Make IMAGE_PROMPT a first-class structured field (Pydantic model) so no
regex parsing is needed.

---

## BUG-005 — TrendResearchAgent runs before DressAnalyzerAgent

**Severity:** Medium  
**File:** `dress_agent/agent.py` — pipeline order

**Description:**  
TrendResearchAgent (step 1) runs before DressAnalyzerAgent (step 2). It searches for
trends based on the user's style preference without knowing what the actual garment looks
like. A professional designer would first examine the garment, then research what works
for that specific garment type.

**Impact:** Trend research is style-generic rather than garment-specific. Fashion research
may suggest silhouettes or fabrics incompatible with the actual garment's construction.

**Phase 1 fix:** Resequence to DressAnalyzerAgent → TrendResearchAgent → DesignCreatorAgent.
Requires significant prompt refactoring for TrendResearchAgent to accept `{dress_analysis}`.

---

## BUG-006 — DressAnalyzerAgent states fabric properties as facts

**Severity:** Medium  
**File:** `dress_agent/sub_agents/dress_analyzer.py`

**Description:**  
The analyzer is instructed to "infer from texture, drape, sheen" but presents conclusions
as definitive facts with no uncertainty markers. Properties like fabric composition (cotton
vs polyester), lining presence, and grain direction cannot be reliably determined from a
photograph, yet they are stated as known in the output passed to SeamstressGuideAgent.

**Impact:** SeamstressGuideAgent may give technically incorrect advice (wrong needle, wrong
seam finish) based on fabric assumptions that are wrong.

**Phase 1 fix:** Add `fabric_certainty` field (certain/inferred/uncertain) and
`invisible_unknowns` field listing what cannot be verified from the photo.

---

## BUG-007 — DesignValidatorAgent lacks aesthetic quality check

**Severity:** Medium  
**File:** `dress_agent/sub_agents/design_validator.py`

**Description:**  
The 6 existing checks cover: change level compliance, structural feasibility, sewing
achievability, form compliance, IMAGE_PROMPT consistency, and cross-section coherence.
There is no check for aesthetic intentionality: whether each design element is motivated
by the specific garment and user, or whether the design has a clear focal point, or
whether proportion relationships are coherent.

**Impact:** A design can pass all 6 checks but be generic, incoherent, or composed of
unmotivated elements.

**Phase 1 fix:** Add CHECK 7 — Aesthetic Intentionality, evaluating whether each element
responds to THIS garment and THIS person (not element counting).

---

## BUG-008 — SketchValidator reports "image not found" but pipeline continues as if passed

**Severity:** High  
**Observed in:** dev_02/run_01  
**File:** `dress_agent/tools/validate_sketch_tool.py`

**Description:**  
In dev_02, the SketchValidator's response text reads:
> "encountered an issue where the image generation returned no image during the validation loop. Please check the image path and ensure the sketch was successfully saved."

Despite this error message, `run_success=True` and both `05_sketch_v1.png` (607KB) and
`05_sketch_vfinal.png` (607KB) exist on disk. `final_session_state.json` records
`sketch_validation_status=failed`. The `sketch_attempts` count is `None` (regex did not match).

**Why High severity:**  
A sketch that was never reviewed by the vision model is an unvalidated output. The pipeline
treats it as complete and continues to SeamstressGuideAgent, which produces instructions for
a sketch whose compliance has never been confirmed. This means 2/7 baseline sketches (dev_01
and dev_02) are unvalidated — dev_01 because validation found a defect and exhausted retries,
dev_02 because the validation tool could not execute. Labeling both outcomes as `run_success=True`
masks this distinction.

**Two distinct failure modes — both result in sketch_validation_status=failed:**
- **dev_01:** Validator executed; found defect (seamless back violated); exhausted 3 retries → FAILED
- **dev_02:** Validator tool execution failure (image not loaded); validation never ran → FAILED
  — actual compliance of dev_02 sketch is unknown

**Failure mechanism for dev_02 (unverified):** Possibly a race condition between
ImageGeneratorAgent writing the sketch file and SketchValidatorAgent reading it. Possibly a
path resolution bug. The file exists and is 607KB, so the issue is in the validation tool's
read logic, not in image generation. The word "race condition" is a hypothesis; the precise
cause requires debugging.

**Impact:** Critical distinction: `run_success=True` CANNOT be interpreted as "sketch
validated and passed." It means only "pipeline execution reached completion."

**Phase 1 fix:**
1. Add explicit file-existence and file-size check at the start of validate_sketch_tool.py
   before invoking the LLM. If file is missing or empty: raise a structured error.
2. If the LLM cannot read the image: set `sketch_validation_status=error` (distinct from
   `failed`) and halt pipeline with an explicit error message.
3. `run_success` should not be True when sketch_validation_status=failed or error.
   Or at minimum: add `sketch_validation_success` as a separate top-level key in pipeline_log.

---

## BUG-009 — dev_02 sketch contains four garment illustrations

**Severity:** High  
**Observed in:** dev_02/run_01 (visual review of baseline_report_standalone.html)  
**File:** `dress_agent/tools/imagen_tool.py`, `dress_agent/sub_agents/image_generator.py`

**Description:**  
The generated sketch for dev_02 contains four separate garment illustrations arranged in a grid,
rather than a single clear front/back pair. SketchValidatorAgent approved it
(sketch_validation_status=passed after the tool execution failure — the validation never ran).

**Root cause hypothesis:** The IMAGE_PROMPT text may include layout instructions ambiguous to
the image model (e.g., "front view and back view" interpreted as a 2×2 layout). The image
model may default to a multi-view composition when layout is unspecified.

**Impact:** An output with four small illustrations is not usable as a seamstress reference.
The validator should detect and reject non-standard sketch layouts.

**Phase 1 fix:** Add layout check to SketchValidator: "Does this sketch show exactly one or
two clearly labeled garment views (front/back)? Flag if it shows more than two or is ambiguous."

---

## BUG-010 — dev_03 sketch: geometric print disappears; front/back inconsistent

**Severity:** High  
**Observed in:** dev_03/run_01 (visual review)  
**File:** `dress_agent/sub_agents/design_creator.py`, `dress_agent/tools/validate_sketch_tool.py`

**Description:**  
The original garment has a distinctive geometric surface print. The generated sketch shows
no surface pattern — the fabric appears plain. Additionally, the front view shows contrasting
horizontal fabric panels (the ecru linen additions) that do not appear in the back view.
Both SketchValidatorAgent and SeamstressValidatorAgent passed.

**Two distinct problems:**
1. **Print loss:** The design did not explicitly instruct "preserve geometric print on base fabric."
   IMAGE_PROMPT described the new linen panels but did not say "original jersey shows geometric
   print beneath panels." The validator checked only the new elements, not garment preservation.
2. **Front/back inconsistency:** Linen panels on front are absent from back. No check exists for
   cross-view consistency.

**Impact:** The validator cannot detect omission of original garment features or inter-view
inconsistencies. A seamstress following this sketch would not know the original print is preserved.

**Phase 1 fix:**
- Add to SketchValidator: "Are the front and back views visually consistent? List any elements
  present in one view but absent from the other."
- Add: "Does the sketch preserve the most distinctive visual features of the original garment
  (texture, print, embellishment) unless the design explicitly removes them?"

---

## BUG-011 — Scope explosion: light change requests produce full reconstruction guides

**Severity:** High  
**Observed in:** dev_05b/run_01 (~19.5h), dev_06/run_01 (~39h)  
**File:** `dress_agent/sub_agents/seamstress_guide.py`, `dress_agent/sub_agents/design_creator.py`

**Description:**  
Both dev_05b and dev_06 specified `change_level: light`. Both produced seamstress guides
describing extensive construction:
- dev_05b: ~19.5 estimated work hours
- dev_06: ~39 estimated work hours, with new crepe, guipure lace, full lining, beads, and
  a new invisible zipper — essentially a new garment built around the original

The DesignCreatorAgent generated concepts requiring far more alteration than "light" permits.
The DesignValidatorAgent CHECK 1 (change level compliance) did not catch this.
SeamstressValidatorAgent approved both guides without flagging the work-hour scope.

**Root cause:** The pipeline lacks a coherent transformation plan that connects the existing
garment's current state to the proposed final state step by step. Each agent reasons about the
design independently; no agent is responsible for verifying that the cumulative scope of changes
is proportional to the requested change level.

**Impact:** A "light" change user receives a guide requiring professional reconstruction
comparable to making a new garment. This is a fundamental misalignment between user intent
and system output.

**Phase 1 fix:**
- Add an explicit transformation plan step (pre-image-generation) that enumerates: what is
  PRESERVED, REMOVED, MODIFIED, and ADDED, with estimated complexity per change.
- Add scope check: total alteration scope must be calibrated to change_level (light/moderate/radical).
- SeamstressValidator should check work-hour estimates relative to change_level.

---

## BUG-001 — Resolution update (Phase 0 baseline confirmed)

**Confirmed:** `gemini-flash-lite-latest` routes to **`gemini-3.5-flash-lite`** as of December 2026.
Verified across all 7 baseline runs. Cost: $0.30/$2.50 per 1M input/output tokens.
**Action required:** Pin to explicit version in Phase 1 to prevent future routing changes.
