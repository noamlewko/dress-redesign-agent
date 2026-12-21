# Phase 1 — Implementation Plan

> **Status: ALL Phase 1 tasks implemented and integrated into production. P1-07 implemented, paid eval pending. P1-11 hybrid wired to production (configurable, default on). 343 tests passing.**
>
> Completed: P1-01, P1-02, P1-03 (paid eval), P1-04 (paid eval $0.022), P1-05 (paid eval $0.040), P1-06 (paid eval $0.006), P1-07 (implemented; 2 replay runs pending), P1-08 (paid eval $0.010), P1-09 (paid eval $0.014), P1-10, P1-11 (paid eval p1_11/p1_11b; production-wired this session), P1-12 (paid eval $0.012), deterministic validation layer (plan_checks.py, 35 tests).
>
> Remaining before full-system evaluation: P1-07 paid replay (2 runs, ~$0.08–$0.16); full replay of 7 dev cases (~$0.50–$0.85); human evaluation against rubric D1–D7.
> Version 1.7, revised 2026-12-21.
> Builds on Phase 0 baseline (7 dev cases). **run_success=True ≠ validation passed.** 2/7 sketches are unvalidated. See `tests/baseline/results/`.
> Extends `docs/DEVELOPMENT_ROADMAP.md` v1 — do not duplicate items documented there.

---

## Scope Principle

Phase 1 addresses the most impactful problems confirmed by the Phase 0 baseline and two
additional manual tests. Every change must:
1. Have a controlled experiment using the replay infrastructure
2. Be measurable against baseline results
3. Not regress existing aesthetic strengths or add unnecessary architectural complexity
4. Not rely on new paid services or external dependencies beyond those already in the project

**Not in Phase 1 scope:** DSPy/GEPA (requires larger eval dataset), Fashionpedia integration,
visual multimodal retrieval, additional paid APIs, production infrastructure changes.

---

## Baseline Evidence Summary

| Problem confirmed in baseline | Cases | Severity |
|-------------------------------|-------|---------|
| Absent transformation plan — no coherent step-by-step path from existing garment to design | All 7 cases | Critical |
| Scope explosion: light change → 19.5h (dev_05b) and 39h (dev_06) reconstruction | dev_05b, dev_06 | Critical |
| Formula rigidity: glam/vintage → one-shoulder + sequined/lace without garment-specific reasoning | dev_01, dev_02, dev_05a, MT-01, MT-02 | Critical |
| Garment disconnection: analysis error (dev_04 A-line/sheath); original print lost (dev_03) | dev_03, dev_04, dev_06 | High |
| Front/back inconsistency: linen panels on front absent from back (dev_03); 4 illustrations (dev_02) | dev_02, dev_03 | High |
| Validation status conflation: tool_error and compliance_failure both recorded as "failed" | dev_01 (compliance), dev_02 (tool_error) | High |
| Sketch correction logic semantically wrong: unwanted/incorrect elements framed as "missing" | dev_01 (seamless back) | High |
| Material compatibility not checked | dev_03 (linen+jersey), dev_06 (lace+beads), MT-01, MT-02 | High |
| Construction sequence assumes new garment, not alteration | All 7 cases | High |
| Trend research runs before garment analysis | Structural — all 7 cases | Medium |
| Fabric certainty not communicated across agents | dev_03, dev_04, dev_06 | Medium |

---

## P1-01 — Pin model aliases to explicit versions [BUG-001 fix — stabilization only]

**Problem:** `gemini-flash-lite-latest` is a moving alias. It currently routes to `gemini-3.5-flash-lite`, confirmed across all 7 baseline runs. Future Google routing changes will be silent and undetectable from ADK events.

**This is a stabilization fix, NOT a model upgrade.** The goal is to prevent future silent routing changes, not to improve quality. Pinning to the current routing target (`gemini-3.5-flash-lite`) preserves exact baseline behavior with zero quality risk.

**Files to change:**
- `dress_agent/sub_agents/trend_researcher.py`
- `dress_agent/sub_agents/dress_analyzer.py`
- `dress_agent/sub_agents/design_creator.py`
- `dress_agent/sub_agents/image_generator.py`
- `dress_agent/sub_agents/sketch_validator.py`
- `dress_agent/sub_agents/seamstress_guide.py`
- `dress_agent/sub_agents/seamstress_validator.py`

**Change:** Replace `gemini-flash-lite-latest` with `gemini-3.5-flash-lite` (the confirmed current routing target — not a different model).

**Experiment:** Run one full case after the pin. Verify pipeline_log shows the explicit model string. Confirm output is indistinguishable from baseline.

**Acceptance criteria:** All 7 agents use the pinned string. Pipeline output on 1 replay run is equivalent to baseline (no quality regression introduced). Latency and cost unchanged.

**Regressions:** None expected — this is a string replacement to the same model that was already running.

**Note — model downgrade experiment (separate):** Switching to a different model (e.g., `gemini-2.5-flash-lite`) is a SEPARATE experiment (see P1-02 and cost discussion below). It must not be conflated with this stabilization step. P1-01 does not change the model; it only makes the current model explicit.

**Complexity:** Low — string replacement in 7 files.

---

## P1-02 — Selective model tier experiment: test gemini-2.5-flash on core agents [hypothesis — requires comparative evidence]

**What this is:** A controlled experiment to test whether `gemini-2.5-flash` outperforms `gemini-3.5-flash-lite` on the specific tasks of this pipeline. This is NOT an assumed upgrade. The hypothesis that `gemini-2.5-flash` is better has not been verified on this system, on these prompts, on fashion/vision tasks.

**What we know (as of Dec 2026):**
- `gemini-2.5-flash` is a larger model than `gemini-3.5-flash-lite`
- Published benchmarks (LLM Stats, LiveBench) show `gemini-2.5-flash` outperforms `gemini-3.5-flash-lite` on reasoning tasks
- **Unknown:** whether this advantage holds for (a) garment visual analysis from photographs, (b) creative fashion design writing under complex constraints, (c) alteration-specific sewing instruction generation
- **Unknown:** pricing of `gemini-2.5-flash` relative to `gemini-3.5-flash-lite` for input-heavy prompts (verify at ai.google.dev/pricing before running)

**Before running this experiment:**
1. Verify `gemini-2.5-flash` pricing and availability (ai.google.dev/pricing)
2. Verify model capabilities on vision tasks — does `gemini-2.5-flash` support multimodal image input in the same way as the current model?
3. Confirm this is a separate step from P1-01 (stabilization); P1-01 must complete first

**Hypothesis to test:** `gemini-2.5-flash` on DressAnalyzerAgent, DesignCreatorAgent, and SeamstressGuideAgent produces measurably better outputs than `gemini-3.5-flash-lite` on those same agents, on this pipeline's specific prompts and tasks.

**Agents to test:**
- `dress_agent/sub_agents/dress_analyzer.py` — vision + professional analysis
- `dress_agent/sub_agents/design_creator.py` — creative design writing
- `dress_agent/sub_agents/seamstress_guide.py` — technical 146-line prompt

**Keep at current tier:** TrendResearchAgent, SketchValidatorAgent, SeamstressValidatorAgent, ImageGeneratorAgent.

**Experiment design:** Run dev_04 (the confirmed analysis error case — A-line vs. sheath) with the new tier, comparing against baseline. If analysis improves: extend to all 7 cases. If analysis does not improve or introduces new errors: stop.

**Acceptance criteria:**
- DressAnalyzerAgent correctly identifies silhouette, length, and neckline in ≥6/7 dev cases vs. baseline's confirmed errors
- No new hallucinations vs. baseline
- Human-scored design quality does not decline

**Accept only if:** quality improvement is confirmed AND cost increase is explicitly approved.

**Complexity:** Low — model identifier change in 3 files, but requires comparative experiment before accepting.

---

## P1-03 — Garment-grounded design reasoning [addresses formula rigidity]

**Problem:** DesignCreatorAgent applies rigid style→formula mappings (vintage→Chantilly lace+fit-and-flare, glam→sequined mesh+one-shoulder) independent of the actual garment. This was confirmed in 5/7 baseline cases and both manual tests.

**Root cause:** The DesignCreatorAgent prompt defines fixed fabric choices per style and a fixed "modern element" list. These are never evaluated against the actual garment's properties.

**Files to change:**
- `dress_agent/sub_agents/design_creator.py` — prompt restructuring

**Change approach:**
1. Remove hardcoded style → fabric mapping
2. Add explicit instruction: "Before selecting any material or silhouette, ask: Why does THIS specific garment warrant this choice? What garment property motivates it?"
3. Restructure the concept generation order: garment properties first → then style context → then material choice
4. For the "modern element" selection: add instruction that if change_level=light and an appropriate modern element exists in the original garment, the original element may be refined rather than replaced
5. Add garment-specific constraint: "If the dress_analysis identifies a specific distinctive feature (unusual texture, embellishment, construction method), the design must reference this feature explicitly"

**Experiment:** Replay from DesignCreatorAgent on all 7 dev cases. Human evaluation: does each design explicitly reference at least one garment-specific property? Compare formula diversity (how many unique design directions vs. baseline's 3 formulas).

**Acceptance criteria:**
- ≥5/7 designs explicitly reference a specific garment property in their rationale
- 0/7 designs repeat the identical formula (same silhouette + same material + same modern element as a previous case with same style)
- Human aesthetic score does not decline from baseline

**Regressions:**
- Removing rigid formulas may produce incoherent or low-quality designs without enough guidance
- Mitigation: add a few-shot example showing garment-grounded reasoning (see P1-04)
- Risk: increased hallucination of garment properties not in dress_analysis

**Complexity:** Medium — significant prompt restructuring in one file.

---

## P1-04 — Few-shot examples for garment-grounded design [supports P1-03]

**Problem:** Removing the formula without providing examples may leave the model without sufficient direction, increasing variance.

**Files to change:**
- `dress_agent/sub_agents/design_creator.py` — add 2–3 few-shot examples

**Example design:** One example showing:
- Input: specific garment properties (e.g., "jersey knit maxi with geometric print, boho, light change")
- Reasoning: "The jersey's stretch property means added panels must also stretch OR be attached at seam lines only. The geometric print is the defining visual element — a redesign should either echo or deliberately contrast this geometry, not replace it with an unrelated texture."
- Output: design that references both constraints

**Sources for examples:** Existing baseline results that scored well on garment connection, hand-crafted by domain expert if available.

**Experiment:** A/B test: DesignCreatorAgent with vs. without few-shot examples on 3 dev cases. Human evaluation of garment connection quality.

**Acceptance criteria:** Garment connection score ≥4/5 (human rubric) in ≥2/3 test cases.

**Regressions:** Few-shot examples can bias the model toward the specific style of the example. Use diverse examples (at least: lightweight fabric, embellished garment, simple garment).

**Complexity:** Low — add examples to existing prompt.

---

## P1-05 — Material compatibility check [new validation]

**Problem:** No check verifies that proposed materials are compatible with the original garment's construction. Confirmed failures: linen panels on jersey knit (dev_03), guipure lace over beaded bodice (dev_06), Chantilly lace over ribbed knit (manual tests).

**Approach A (preferred): Add to DesignValidatorAgent as CHECK 8**
- After design is generated, ask: "Are the proposed materials compatible with the original garment's fabric in terms of stretch, weight, drape, and seam attachment method?"
- If incompatible: flag and suggest alternative or add construction note
- Advantage: no new agent, uses existing validation infrastructure

**Approach B: New tool (alternative)**
- Too complex for Phase 1; defer to Phase 2 if Approach A is insufficient.

**Files to change:**
- `dress_agent/sub_agents/design_validator.py` — add CHECK 8

**Specific compatibility rules to add:**
- Stretch fabrics (jersey, spandex) + non-stretch fabric additions: attachment must be at hem, center, or seam points only; panels cannot be inserted without allowance for stretch differential
- Heavy embellishment (beads, sequins) + overlay: overlay attachment method must be specified; note that existing beads may be damaged by machine stitching
- Sheer overlays + opaque base: note that lining of overlay may be required

**Experiment:** Replay from DesignValidatorAgent on dev_03 and dev_06. Confirm incompatibilities are flagged and designs are updated.

**Acceptance criteria:**
- dev_03: linen+jersey incompatibility is flagged AND resolved (design modified or attachment method specified)
- dev_06: lace+beads overlay is flagged AND resolved
- No false positives on dev_01 (Chantilly lace over black fabric — compatible)

**Regressions:**
- Over-aggressive compatibility checking may block designs that are technically achievable with appropriate construction methods
- Mitigation: flag + suggest rather than reject

**Complexity:** Medium — add new check to existing validator prompt.

---

## P1-06 — Resequence: DressAnalyzer before TrendResearcher [BUG-005]

**Problem:** Trend research currently runs without knowing what the garment looks like. Research recommendations (fabric types, silhouettes) are style-generic and may be physically impossible for the actual garment.

**Files to change:**
- `dress_agent/agent.py` — swap pipeline positions
- `dress_agent/sub_agents/trend_researcher.py` — update prompt to reference `{dress_analysis}`

**Change:**
1. Move DressAnalyzerAgent to position 1
2. Move TrendResearchAgent to position 2
3. Update TrendResearchAgent prompt: add `{dress_analysis}` context; instruction to "research trends specifically relevant to [garment type, fabric, construction] as identified in the analysis"

**Complexity note:** This is architecturally the most impactful change. It requires confirming that DressAnalyzerAgent can run without TrendResearchAgent output (confirmed — it currently runs first anyway in production, without prior trend context). It also requires ensuring TrendResearchAgent's state_key dependencies are updated.

**Experiment:** Run full pipeline on dev_03 (jersey knit maxi). Compare trend research quality: does the new TrendResearcher mention jersey-compatible construction techniques vs. the baseline's generic results?

**Acceptance criteria:**
- TrendResearchAgent output references at least one garment-specific consideration (e.g., fabric behavior, construction constraint) ≥4/7 dev cases
- Overall design quality does not decline

**Regressions:**
- TrendResearcher currently searches by style only. Adding garment-specific context will change search behavior and results.
- Risk: TrendResearcher may now focus on garment type rather than contemporary fashion trends, losing trend relevance
- Mitigation: provide both {user_preferences.style} AND key garment properties; instruct to weight both equally

**Complexity:** Medium — reordering + prompt update in 2 files.

---

## P1-07 — Alteration-specific construction sequence [BUG-003]

**Problem:** SeamstressGuideAgent's 13-step sequence starts with "Pre-shrink all new fabric" and "Interface all areas BEFORE cutting" — new construction steps. For alterations, the garment already exists and may not be deconstructed.

**Files to change:**
- `dress_agent/sub_agents/seamstress_guide.py` — modify sequence preamble

**Change:** Add a 3-way conditional preamble based on change_level and design type:
- **Overlay/addition (no deconstruction):** "Begin by preparing the original garment: press flat, check for damage, mark attachment points. Do NOT pre-shrink the existing garment. Only pre-shrink NEW fabric additions."
- **Seam-level alteration (partial deconstruction):** "Assess existing seam construction before unpicking. Mark seam allowances. Only remove stitching at the specific seam being altered."
- **Structural reconstruction (radical change):** Standard new-construction preamble applies.

**Experiment:** Replay from SeamstressGuideAgent on dev_02 (overlay/addition), dev_04 (structural). Verify sequence type matches design.

**Acceptance criteria:**
- Overlay designs (dev_02, dev_05a) start with "press and prepare existing garment," not "pre-shrink all new fabric"
- SeamstressValidatorAgent approves on first attempt (no v2 correction needed for sequence type)

**Regressions:** None expected — this is a correctness fix, not a quality tradeoff.

**Complexity:** Low-medium — modify preamble logic in one file.

---

## P1-08 — Fabric certainty markers in DressAnalyzerAgent [BUG-006]

**Problem:** DressAnalyzerAgent states fabric properties as confirmed facts. SeamstressGuideAgent receives confident but potentially wrong data and generates technically incorrect instructions.

**Files to change:**
- `dress_agent/sub_agents/dress_analyzer.py` — add certainty instruction

**Change:** Add instruction: "For each fabric property, append certainty level in brackets: [CONFIRMED from photo], [INFERRED from visual cues], or [UNCERTAIN — cannot determine from photograph]. Add an `invisible_unknowns` section listing properties that must be verified physically before irreversible steps."

**Experiment:** Run on dev_03 (jersey knit). Verify that "fabric_composition: jersey knit [INFERRED from visual cues]" appears rather than stated as fact. Check whether SeamstressGuideAgent's instructions now condition on certainty.

**Acceptance criteria:**
- DressAnalyzerAgent output includes at least one [INFERRED] or [UNCERTAIN] marker ≥5/7 dev cases
- SeamstressGuideAgent at least once notes "verify fabric type before applying interfacing" or equivalent

**Regressions:** SeamstressGuideAgent may become less specific/confident when it receives uncertain input. Acceptable — better to hedge than to be confident and wrong.

**Complexity:** Low — add instruction to existing prompt.

---

## P1-09 — Creative concept exploration: internal multi-direction selection

**Problem:** DesignCreatorAgent produces one design. The first valid concept is accepted regardless of whether it is the most creative, appropriate, or distinctive for this specific garment.

**Approach:** Internal multi-concept generation and selection (no UI change). DesignCreatorAgent generates 3 candidate directions internally, evaluates them against 3 criteria, then outputs only the selected concept. The selection reasoning is included in the state for observability.

**Three candidate directions:**
- **A — Distinctive feature leverage:** "What is the most unusual or valuable property of THIS garment? Design around that."
- **B — Maximum silhouette impact:** "What transformation would create the most dramatic visual difference while respecting constraints?"
- **C — Material contrast or continuity:** "What material choice would create the most interesting relationship with the original fabric?"

**Selection criteria (internal evaluation):**
1. Garment-specificity: "Does this concept require THIS garment specifically, or could it apply to any dress of this style?"
2. Preference alignment: "Does this concept fully satisfy all stated preferences without compromise?"
3. Feasibility: "Can this be executed on the original garment as described?"

**Files to change:**
- `dress_agent/sub_agents/design_creator.py` — restructure prompt to include internal exploration

**Experiment:** Compare baseline design concepts for dev_01 and dev_03 against new multi-direction concepts. Human evaluation: which is more distinctive, more garment-specific?

**Acceptance criteria:**
- Selected concepts explicitly name the winning direction and why
- Human evaluation prefers Phase 1 output over baseline in ≥4/7 dev cases
- Concept diversity across all 7 cases increases (fewer repeated formulas)

**Regressions:**
- Longer output from DesignCreatorAgent → more tokens → higher cost (~1.5× token cost for this agent)
- Increased latency (~5–10s)
- Risk: internal evaluation may be low quality if the model cannot reliably compare its own outputs; mitigation: use strong evaluation criteria with examples

**Complexity:** Medium — significant prompt restructuring.

---

## P1-10 — Validation reliability: three-way status + sketch correction logic [BUG-008 / BUG-004 / BUG-009 / BUG-010]

**Problems addressed:**

1. **BUG-008 — Tool execution failure indistinguishable from compliance failure:** `validate_sketch_tool.py` sets `sketch_validation_status="failed"` for both a missing file and an actual compliance defect. These are fundamentally different and require different responses.

2. **BUG-004 — Correction loop conflates missing, unwanted, and incorrect elements:** The enhancement prompt always says "these elements were MISSING — MUST be clearly visible." For dev_01 (seamless back), the defect is an UNWANTED element (back closure) that must be REMOVED, not added. This causes the correction loop to reinforce the wrong behavior.

3. **BUG-009 / BUG-010 — No layout check; no front/back consistency check:** dev_02 produced 4 illustrations. dev_03 had panels on front absent from back. Neither was detected.

**Three-way validation status:**
- `passed` — LLM reviewed the image and found no defects
- `failed` — LLM reviewed the image and found compliance defects
- `tool_error` — the tool could not execute (file not found, file empty, LLM exception)

**Files to change:**
- `dress_agent/tools/validate_sketch_tool.py`

**Changes — validate_sketch_tool.py:**
1. **Entry guard:** Check `Path(sketch_path).exists()` and `Path(sketch_path).stat().st_size > 10_000`. If either fails: set `sketch_validation_status = "tool_error"`, return structured message immediately — do not invoke LLM.
2. **Three-way return in correction loop failure:** On LLM exception or empty response: set `tool_error` (not `failed`).
3. **Correction prompt categorization:** Replace "elements were MISSING" framing with structured issue list. The validator prompt is updated to ask the LLM to output issues as:
   - `ADD: [element] — should be visible but is absent`
   - `REMOVE: [element] — present in sketch but must not appear`
   - `MODIFY: [element] — present but incorrect, should look like [description]`
   Then the enhancement prompt uses each category with the correct imperative: ADD → "MUST be clearly visible", REMOVE → "MUST NOT appear", MODIFY → "must be changed to look like".
4. **Layout check:** Add to validation prompt: "Does this sketch show exactly one or two clearly labeled garment views (front/back)? If it shows more than two views or is ambiguous, include LAYOUT ISSUE in your response."
5. **Front/back consistency:** Add to validation prompt: "If both front and back views are present, are they visually consistent? List any element present in one view but absent from the other."
6. **Original garment fidelity:** Add: "Does the sketch preserve the most distinctive visual features of the original garment (texture, print, embellishment) unless explicitly removed by the design? List any apparent omissions."

**Inter-agent contract (minimal, prompt-level — no ADK output_schema):**
Formally enforced Pydantic schemas are deferred to Phase 2 due to ADK 2.3.0 bugs with `output_schema + tools` (GitHub issues #3413, #3969). However, the three-way status value is a minimal code-level contract: `sketch_validation_status` is documented as accepting exactly `"passed"`, `"failed"`, or `"tool_error"` — enforced by the tool's return logic, readable by any downstream agent via `tool_context.state`. No ADK schema enforcement required.

**Mocked regression tests (all offline, no API calls):**
- `test_tool_error_on_missing_file` — sketch_path set, file does not exist → tool_error
- `test_tool_error_on_empty_file` — file exists, size 0 → tool_error
- `test_tool_error_distinct_from_failed` — verify status string is "tool_error" not "failed"
- `test_remove_element_in_correction_prompt` — verify correction prompt includes "MUST NOT appear" for REMOVE issues
- `test_layout_issue_propagated` — validator returns "LAYOUT ISSUE" → flagged in state
- `test_existing_pass_case_unaffected` — APPROVED response still → passed

**Experiment (paid, requires explicit approval):** Replay on dev_02. Confirm tool_error is set. Replay on dev_01 to verify REMOVE framing reaches ImageGenerator.

**Complexity:** Medium — logic in validate_sketch_tool.py only; state key name preserved for compatibility.

---

## P1-12 — Explicit alteration plan before image generation [BUG-011 — scope explosion]

**Problem:** The pipeline has no step that explicitly plans the transformation from the existing garment to the proposed design. Each agent reasons independently about the design; no agent is responsible for the cumulative scope. This is the root cause of scope explosion (dev_05b: 19.5h, dev_06: 39h for "light" changes) and of garment disconnection (dev_04 A-line error, dev_03 print loss).

**What is missing:** A coherent, garment-specific transformation plan that specifies:
- **PRESERVE:** What must remain unchanged from the original garment
- **REMOVE:** What is explicitly taken away (embellishments, structural elements)
- **MODIFY:** What is altered (neckline shape, hem length, silhouette)
- **ADD:** What is new material, embellishment, or structural element
- **HOW:** Attachment/construction method for each change (overlay, seam-level, reconstruction)
- **SCOPE:** Estimated complexity category for the total (light/moderate/radical)

**Where it fits in the pipeline:** Between DesignCreatorAgent and ImageGeneratorAgent. The transformation plan is generated from the final validated design concept + dress analysis. It is consumed by ImageGeneratorAgent (as constraints for IMAGE_PROMPT) and SeamstressGuideAgent (as scope anchor).

**Approach:** A new step in the existing DesignCreatorAgent or DesignValidatorAgent prompt (not a new agent in Phase 1) that appends a structured `TRANSFORMATION_PLAN:` section to the final design concept before it reaches the image generator.

**Files to change:**
- `dress_agent/sub_agents/design_validator.py` — add CHECK 9: generate and validate transformation plan

**Change:** After validating the design, DesignValidatorAgent generates a `TRANSFORMATION_PLAN` block with the five sections above. CHECK 9 verifies: (a) every ADD/MODIFY item has a HOW, (b) the cumulative SCOPE matches `change_level`, (c) no item in REMOVE or MODIFY conflicts with an item in PRESERVE.

**Scope calibration (embedded in CHECK 9) — evaluates structural complexity, not counts:**
- `light`: all original structural elements preserved; additions only (overlay, trim, minor neckline); no deconstruction; no new base fabric; estimated work hours ≤ 4–6h for experienced seamstress
- `moderate`: partial structural modification; at most one seam-level change; one new fabric component; garment base preserved; estimated hours proportional to specific changes
- `radical`: comprehensive transformation; full reconstruction of affected sections; garment serves as physical base only; no arbitrary hour ceiling

**Scope is not evaluated by counting changes.** A single complex modification (e.g., reboning a bodice) may exceed a "light" scope. Three simple additions (overlay, trim, button change) may be within "light" scope. CHECK 9 evaluates: structural complexity, material requirements, garment preservation, user constraints, and practical alteration feasibility against change_level.

**Mocked tests (offline):**
- Verify transformation plan block appears in validator output
- Verify scope mismatch flagged when radical changes appear in light plan
- Verify PRESERVE/ADD/MODIFY are logically consistent

**Acceptance criteria:**
- dev_05b replay: plan shows ≤3 items; estimated scope = light; seamstress guide work hours ≤ 4h
- dev_06 replay: plan flags the new crepe+lace+lining as exceeding light scope; design is revised
- dev_03 replay: plan explicitly lists "PRESERVE: original geometric print on base jersey"

**Complexity:** Medium — prompt addition to design_validator.py.

---

## P1-11 — Image-to-image sketch generation [confirmed API capability]

**Problem:** The current approach generates a sketch from a text description alone. The model has no structural obligation to preserve the original garment's silhouette, construction, or identity. The generated sketch is a new illustration, not a visual transformation of the specific garment.

**Confirmed capability:** `gemini-3.1-flash-image` supports image-to-image editing. The original garment image can be passed alongside the IMAGE_PROMPT as modification instructions. Already referenced in DEVELOPMENT_ROADMAP.md section 1.3.

**Files to change:**
- `dress_agent/tools/imagen_tool.py` — update to accept original image as input alongside text prompt

**What changes:**
- Current: `generate_dress_sketch(image_prompt: str)` → text-only → generated sketch
- New: `generate_dress_sketch(image_prompt: str, original_image_path: str)` → image + modification instructions → transformed sketch

**Multi-turn context:** `previous_interaction_id` can chain front and back sketch generation, preserving visual context between views.

**Experiment:** Run on dev_03 (jersey knit maxi — garment has distinctive surface texture that the current pipeline discards) and dev_04 (sheath dress where current sketch produces A-line). Compare garment identity preservation before/after. Human evaluation: does the sketch look like a redesign of the original, or a new unrelated garment?

**Acceptance criteria:**
- Human-rated garment identity preservation score ≥4/5 in ≥2/3 test cases vs. baseline
- Original garment's distinctive visual features (texture, silhouette, proportions) are recognizably present in the sketch
- Validation pass rate does not decline

**Hypothesis (not confirmed on this system):** image-to-image will improve garment identity connection. Requires testing to confirm.

**Cost:** Same per-image cost ($0.034). No additional cost beyond the experiment runs.

**Complexity:** Medium — update imagen_tool.py to pass image input; test for API compatibility.

---

## Notes on creative exploration (P1-09)

P1-09 proposes three internal concept directions as generation prompts. These are flexible:
- Direction names and descriptions may be changed between experiments; they are not fixed design formulas.
- Repeating a material or silhouette from a previous case is allowed and correct when the garment properties justify it.
- **Selection criteria explicitly include:** garment-specificity, preference alignment, **aesthetic desirability**, **originality** relative to this specific garment (not to other cases), and **professional fashion quality** (coherence, focal point, visual hierarchy, wearability).
- A concept that is garment-specific but aesthetically weak or professionally unconvincing should not be selected even if it scores well on specificity.
- The selection output must name the winning direction, explain the aesthetic rationale, and briefly explain why the rejected directions were weaker for this specific garment.

## P1-02 Model Comparison — Experiment Design (pending approval)

**What is being compared:**
- Baseline (current): `gemini-3.5-flash-lite` on DressAnalyzerAgent, DesignCreatorAgent, SeamstressGuideAgent
- Candidate: `gemini-2.5-flash` on the same three agents
- Control: all other agents remain unchanged; identical prompts; identical inputs

**Why these three agents specifically:**
- DressAnalyzerAgent: multimodal vision + professional garment analysis — confirmed analysis error (dev_04 A-line/sheath) with current model
- DesignCreatorAgent: 161-line creative design prompt — formula rigidity may be partly a model capability issue
- SeamstressGuideAgent: 146-line technical instruction prompt — scope explosion (dev_05b/dev_06) may partly reflect model inability to reason about scope constraints

**Why not full replays:** Testing individual agents in isolation avoids cascading effects — a better DressAnalyzer output changes all downstream results, making it impossible to isolate the specific agent's improvement. Procedure:

1. **DressAnalyzerAgent — single agent test (2 cases):**
   - Run SketchValidatorAgent in `single` mode with dev_04 input (the confirmed A-line/sheath error case)
   - Actually, run DressAnalyzerAgent in `single` mode on dev_04 and dev_01
   - Compare analysis outputs: does `gemini-2.5-flash` correctly identify sheath/column for dev_04?
   - Estimated cost: 2 × ~$0.003 (single agent, text only, no image gen) = ~$0.006

2. **DesignCreatorAgent — single agent test (3 cases):**
   - Replay from DesignCreatorAgent start on dev_01, dev_03, dev_04 with the existing baseline dress_analysis in state
   - Compare: does the design reference garment-specific properties explicitly?
   - Estimated cost: 3 × ~$0.004 = ~$0.012

3. **SeamstressGuideAgent — single agent test (2 cases):**
   - Replay from SeamstressGuideAgent start on dev_05b and dev_06 (the scope explosion cases)
   - Compare: are work-hour estimates calibrated to change_level=light?
   - Estimated cost: 2 × ~$0.003 = ~$0.006

**Total estimated cost: ~$0.024 — pending approval.**

**Acceptance criteria:**
- DressAnalyzerAgent: identifies sheath/column correctly for dev_04 (vs. baseline "A-line" error)
- DesignCreatorAgent: ≥2/3 designs include garment-specific rationale not present in baseline
- SeamstressGuideAgent: dev_05b and dev_06 produce scope-proportional guides (estimated hours ≤6h for light)
- No regression: does not introduce new errors not present in baseline on the same cases

**Reject if:** no improvement on any of the three agents, or if new errors are introduced.

## Mocked tests and paid experiment separation

| Item | Mocked offline | Requires paid call |
|------|---------------|-------------------|
| P1-01: model string replacement | ✅ grep/AST check | ❌ no paid call needed |
| P1-10: file guard, three-way status | ✅ pytest mocks | ❌ no paid call needed |
| P1-10: correction loop categorization | ✅ pytest mocks | ❌ no paid call needed |
| P1-12: transformation plan validation (CHECK 7) | ✅ 14 offline tests | ✅ 4 isolated runs COMPLETE — $0.01197 |
| P1-12 deterministic layer: plan_checks.py + 35 behavioral tests (test_validation.py) | ✅ 35 offline tests | ❌ no paid call needed |
| P1-02: model tier comparison | ❌ | ✅ requires approval |
| All other P1 items | Partial | ✅ requires approval |

Paid experiments are run only after mocked tests pass and explicit approval is given.

## Baseline artifact preservation

All files in `tests/baseline/results/*/run_01/` are read-only reference artifacts. No Phase 1 implementation modifies them. Replay runs write to new run directories (run_02, run_03, etc.) or to separate experiment directories. Human evaluation scores, when collected, are stored in `human_evaluation.json` per run and are clearly distinct from AI-generated pipeline outputs. AI-assisted quality assessments (e.g., using gemini-2.5-flash to score outputs) are labelled `ai_assisted_assessment` — not `human_evaluation`.

## Implementation Sequence

Implement in this order. Steps 1–2 are approved. All subsequent steps require explicit approval before execution of paid calls.

| Step | Change | Offline work | Paid experiment | Risk |
|------|--------|-------------|----------------|------|
| 1 ✅ | P1-01: Pin model aliases to gemini-3.5-flash-lite | String replacement + grep test | None | Low |
| 2 ✅ | P1-10: Three-way validation status + correction loop fix | 128 pytest mocks | replay (needs approval) | Low |
| 3 ✅ | P1-02: Model comparison — gemini-3.5-flash-lite vs. gemini-2.5-flash | Offline setup | 14 API calls, $0.0441 | Medium |
| 4 ✅ | P1-02 (provisional): Apply gemini-2.5-flash to DesignCreatorAgent | Model string change + test | None — provisional | Low |
| 5 ✅ | P1-08: Observed/inferred discipline in DressAnalyzerAgent | Instruction rewrite + 8 offline tests | Needs approval — see below | Low |
| 6 ✅ | P1-06: Resequence pipeline + TrendResearcher garment context | Reorder + prompt update + 5 offline tests | Needs approval — see below | Medium |
| 7 | P1-07: Alteration sequence (SeamstressGuide) | Prompt review + mock test | 2 replay runs | Low |
| 8 ✅ offline+paid | P1-12: CHECK 7 in DesignValidatorAgent + deterministic validation layer (plan_checks.py) — 2 known AI failures addressed by structural Python checks; 35 behavioral tests in test_validation.py | 14+35 offline tests | 4 isolated runs COMPLETE — $0.01197 | Low |
| 8b ✅ offline | P1-03 refinement: stretch knit rule (seam-edge vs. body-inset distinction, fitted garment consideration); fluid fabric rule (seam-boundary construction allowed) | 6 offline tests | No paid call needed | Low |
| 9 | P1-05: Material compatibility CHECK 8 (DesignValidatorAgent) | Mock test | 2 replay runs | Medium |
| 10 ✅ offline | P1-03: Garment-grounded design — garment-first process, fabric compatibility by type, justification requirement, DESIGN SELF-CHECK, TRANSFORMATION PLAN in output | Instruction rewrite + offline tests | P1-03 paid experiment COMPLETE — $0.01823 | Medium |
| 10b | P1-04: Few-shot examples (1–2 examples teaching garment-grounded reasoning) | Example design + offline test | Shared with P1-03 replay | Medium |
| 11 | P1-11: Image-to-image | API research | 2 full runs | Medium |
| 12 | P1-09: Internal concept exploration | Prompt test | 4 full runs | Medium |

---

## Detailed Experiment Cost Estimate

### Observable costs per full run (confirmed sources)

| Component | Cost | Source |
|-----------|------|--------|
| Image generation (1 sketch, 2 views) | $0.034 | ai.google.dev/pricing, gemini-3.1-flash-image confirmed |
| Text tokens — gemini-3.5-flash-lite — input | ~$0.012–$0.016 | $0.30/1M × ~40–55K tokens/run, estimated |
| Text tokens — gemini-3.5-flash-lite — output | ~$0.003–$0.006 | $2.50/1M × ~1.2–2.5K tokens/run, estimated |
| Google Search grounding | ~$0.14 | $0.035/request × ~4 requests/run; billing unit definition unverified |

**Text token observable range: ~$0.015–$0.022/run**

### Unobservable costs (tool API calls, not surfaced in ADK events)

| Component | Estimate | Basis |
|-----------|----------|-------|
| `validate_sketch` tool call — gemini-2.5-flash with image input, 1 attempt | ~$0.003–$0.005 | $0.15/1M input × ~20–30K tokens (image + prompt); $0.60/1M output × ~0.5K tokens |
| `validate_sketch` — additional attempts (up to 3), if any | ×1–3 multiplier | Each retry = new LLM call with image; dev_01 cost = ~$0.009–$0.015 total |
| Image regeneration in sketch loop (0–2 regenerations) | $0–$0.068 | $0.034 per regeneration |
| `validate_seamstress_guide` tool call — 1 attempt | ~$0.004–$0.008 | $0.15/1M input × ~25–50K tokens; $0.60/1M output |
| `validate_seamstress_guide` — v2 correction cycle, if any | ×1–2 multiplier | dev_02, dev_05a, dev_05b triggered v2 |

**Tool call unobservable range per run: ~$0.009–$0.113**
(narrow range: 1 sketch attempt, 1 seamstress attempt; wide range: 3 sketch attempts + image regenerations + 2 seamstress cycles)

### Total per full run

| Scenario | Known observable | Unobservable estimate | Total range |
|----------|-----------------|----------------------|-------------|
| Best case (1 attempt each) | ~$0.19 | ~$0.009 | ~$0.20 |
| Typical (1–2 attempts) | ~$0.19 | ~$0.025–$0.050 | ~$0.22–$0.24 |
| Worst case (3 sketch + regen + 2 seamstress) | ~$0.19 | ~$0.113 | ~$0.30–$0.32 |

### Phase 1 experiment budget estimate

| Experiment type | Cost | Notes |
|----------------|------|-------|
| Replay from DressAnalyzerAgent start | ~$0.05–$0.10 | Skips TrendResearch and image-gen; re-runs analysis + design + validation + sketch |
| Replay from DesignCreatorAgent start | ~$0.04–$0.08 | Re-runs design + validation + sketch + seamstress only |
| Replay from SeamstressGuideAgent start | ~$0.01–$0.03 | Re-runs guide + validator only; no image gen |
| Full run | ~$0.20–$0.32 | Full pipeline including image generation |

**Estimated Phase 1 budget:**
- P1-01 (pin aliases): 1 full run = ~$0.20–$0.32
- P1-10 (validation handling): 2 replay runs = ~$0.08–$0.16
- P1-08 + P1-07 + P1-05: 2 replay runs each = ~$0.24–$0.48
- P1-06 (resequence): 2 full runs = ~$0.40–$0.64
- P1-03 + P1-04 (garment-grounded): 3 full runs = ~$0.60–$0.96
- P1-11 (image-to-image): 2 full runs = ~$0.40–$0.64
- P1-09 (concept exploration): 4 full runs = ~$0.80–$1.28
- P1-02 (model tier experiment): 2–7 runs = ~$0.40–$2.24

**Total Phase 1 estimate: ~$3.12–$6.72**
**Recommended budget checkpoint: $3 (stop and report before exceeding)**

### Verification gaps
- Grounding cost ($0.035/request): confirmed rate; definition of "request" per ADK tool call is assumed, not verified against billing records.
- Tool API call costs: estimated from token counts; actual billing not verifiable from ADK events alone.
- Image regeneration count in sketch loop: not logged separately in pipeline_log.json.

---

## P1-08 and P1-06 — Controlled Experiment Designs (pending approval)

### P1-08 — DressAnalyzerAgent observed/inferred discipline

**What changed (offline, complete):**
- Instruction rewritten with explicit OBSERVED/INFERRED labeling (sections 1–8 each labeled)
- Section 9: distinctive features that survive a redesign
- Section 10: explicit reporting of unobservable properties
- Length section: directed to describe from photograph, not stated preference
- Explicit instruction: ignore user preferences text
- Model unchanged: `gemini-3.5-flash-lite`
- 8 offline tests added to `TestDressAnalyzerP1_08`

**What the experiment measures:**
1. Does the new instruction eliminate the confirmed preference-leakage error (dev_04: "midi" from preferences vs. knee-length in photograph)?
2. Do outputs contain at least one INFERRED marker with explicit visual reasoning ≥5/7 dev cases?
3. Is the distinctive features section populated with garment-specific content (not generic style descriptors)?
4. Does downstream DesignCreatorAgent produce garment-specific designs more often when dress_analysis includes explicit uncertainty markers?

**Test cases for P1-08 (single agent runs — no downstream, no image gen):**
- `dev_04` — confirmed length error (reported "midi" vs. actual knee-length). Primary validation target.
- `dev_01` — baseline reference (run_01 dress_analysis exists for comparison).
- `dev_03` — jersey knit with distinctive geometric print. Test whether distinctive feature is captured.

**Procedure:** `single` mode — DressAnalyzerAgent only, no downstream agents. Image required for each case.

**Cost estimate:**
- DressAnalyzerAgent multimodal call: ~1,350 input tokens (image + instruction) + ~800–1,000 output tokens
- Input cost (image bytes): image is ~960 × 1,440px → ~1,300 vision tokens at $0.30/1M → ~$0.0004
- Output cost: ~900 tokens × $2.50/1M → ~$0.0023
- Per case total: ~$0.003–$0.004
- 3 cases: **~$0.009–$0.012**

**Budget ceiling for P1-08 experiment: $0.03**

**Acceptance criteria:**
- dev_04 output: length described as "עד הברך" or "מעל הברך" or equivalent — NOT "מידי" or any variant of the user-stated preference
- dev_04 output: INFERRED marker ("ככל הנראה" or "נראה כי") appears ≥once in fabric section
- dev_01 output: Section 9 (distinctive features) names ≥1 garment-specific feature not derivable from generic style description
- dev_03 output: Section 9 names the geometric print specifically; Section 6 (fabric) explicitly states inference with visual reasoning
- Regression check: no section previously correctly identified now produces clearly wrong information

---

### P1-06 — TrendResearcher with garment context

**What changed (offline, complete):**
- Pipeline reordered: DressAnalyzerAgent now at index 0, TrendResearchAgent at index 1
- TrendResearcher instruction adds `{dress_analysis}` as input context
- TrendResearcher adds garment-compatibility section to structured output
- `AGENT_ORDER` in `run.py` updated: DressAnalyzerAgent first
- 5 offline tests added to `TestPipelineReorderP1_06`
- `dress_analyzer.py` docstring: Step 1 of 8; `trend_researcher.py` docstring: Step 2 of 8

**What the experiment measures:**
1. Does TrendResearchAgent output now include at least one garment-specific compatibility assessment (referencing the actual fabric, construction, or distinctive feature from dress_analysis)?
2. Does garment-specific context cause TrendResearcher to surface more physically relevant trend research?
3. Does the new order break any state dependency (dress_analysis available in state before TrendResearcher runs)?
4. Does downstream DesignCreatorAgent benefit from more relevant trend_insights?

**Test cases for P1-06:**
- `dev_03` (jersey knit maxi — distinctive fabric type). Primary target: does TrendResearcher mention jersey-compatible construction or weight considerations?
- `dev_04` (pencil/sheath dress, neutral). Check garment-specific compatibility assessment with structured garment.

**Procedure:** `single` mode — TrendResearchAgent only, using prior run state (dress_analysis from run_01 in final_session_state.json). Google Search grounding is required.

**State dependency:** TrendResearchAgent at index 1 requires `dress_analysis` in prior state. `run.py` load_prior_state preserves `dress_analysis` when replaying from TrendResearchAgent (index 1). Existing run_01 final_session_state.json files contain `dress_analysis` → compatible.

**Note on the new P1-08 dress_analysis:** To test P1-06 with P1-08-improved analysis, run P1-08 first on dev_03 and dev_04, save outputs, then run P1-06 single agent using the new dress_analysis outputs as prior state. This requires two approval steps.

**Cost estimate:**
- TrendResearchAgent: 4 Google Search grounding requests × $0.035 = $0.140 per case
- Text tokens (instruction + dress_analysis + search results): ~8,000–12,000 input tokens → ~$0.003–$0.004
- Output tokens: ~600–800 tokens → ~$0.002
- Per case total: ~$0.145–$0.148
- 2 cases (dev_03 + dev_04): **~$0.29–$0.30**

**Budget ceiling for P1-06 experiment: $0.40**

**Acceptance criteria:**
- dev_03 output: **תאימות לגרמנט הספציפי** section references jersey fabric (stretch behavior, weight, seam attachment), not just generic boho style
- dev_04 output: **תאימות לגרמנט הספציפי** section references the structured silhouette or fabric inference from dress_analysis
- State dependency check: TrendResearchAgent runs successfully using dress_analysis from prior state — no key-missing error
- Regression check: trend research quality (sources cited, specificity of fabric/silhouette names, Israeli source quality) does not decline vs. baseline run_01 trend_insights for the same cases

---

### Combined P1-08 + P1-06 approval request

| Experiment | Cases | Calls | Estimated cost | Budget ceiling |
|-----------|-------|-------|---------------|---------------|
| P1-08: DressAnalyzerAgent single | 3 cases (dev_04, dev_01, dev_03) | 3 | ~$0.009–$0.012 | $0.03 |
| P1-06: TrendResearchAgent single | 2 cases (dev_03, dev_04) | 2 (+ 4 Google searches each) | ~$0.29–$0.30 | $0.40 |
| **Total** | | | **~$0.30–$0.31** | **$0.43** |

**Note:** Running P1-08 before P1-06 and using P1-08 outputs as P1-06 input is recommended but requires sequential approval. Combined budget for both experiments: **$0.43**. Stop and report before exceeding the ceiling.

---

## Structured Inter-Agent Contracts — Deferral Rationale

**Why deferred to Phase 2:** ADK 2.3.0 has known bugs when combining `output_schema` with function-calling tools in the same agent (GitHub issues #3413, #3969). Symptoms: infinite loop, schema silently ignored, or tool calls suppressed. All 8 agents in the pipeline use function-calling tools. Forcing `output_schema` on these agents in Phase 1 would require the split-agent pattern (tool-calling agent → separate formatter agent with output_schema), adding 8 new agents to the pipeline — high complexity, high regression risk.

**What Phase 1 provides instead (minimal convention-based contracts):**
- P1-08 adds structured certainty markers to DressAnalyzerAgent output: `[CONFIRMED]`, `[INFERRED]`, `[UNCERTAIN]` — a de facto typed contract readable by downstream agents
- P1-03 adds garment-specific rationale fields to DesignCreatorAgent output: mandatory "WHY" section referencing garment properties — a de facto minimal design concept schema
- P1-10 adds `sketch_validation_success` as a first-class state key — a minimal observable contract

These are prompt-level conventions, not ADK-enforced schemas. They carry no regression risk (no ADK schema enforcement) and provide partial observability. The limitation: downstream agents cannot rely on them as guaranteed structure; they can only be validated by text parsing, not by ADK type enforcement. Full Pydantic output_schema implementation deferred to Phase 2 when ADK compatibility is confirmed.

---

## Changes NOT in Phase 1 Scope

The following improvement directions from the user's list require more infrastructure or a larger evaluation dataset before they can be responsibly implemented:

| Direction | Why Phase 2+ |
|-----------|-------------|
| DSPy/GEPA prompt optimization | Requires ≥50 labeled examples per dimension; we have 7 dev cases |
| Fashionpedia integration | Requires dataset download, indexing, retrieval infrastructure |
| Visual fashion research / multimodal retrieval | Source permission issues; complex retrieval architecture |
| RAG for professional knowledge | Requires knowledge base curation; acceptable to defer until Phase 1 results show which knowledge gaps are most impactful |
| Google ADK native evaluation | Requires ADK 2.3.0+ evaluation API research; not blocking Phase 1 |
| Metamorphic testing / repeated trials | Requires Phase 1 implementation to test against |
| Expert technical evaluation | Can be commissioned after Phase 1 results |
| Human aesthetic evaluation rubric | Partially exists in `tests/baseline/rubric/`; extend in Phase 2 |

---

## Hybrid Knowledge Architecture (Phase 2 direction)

The user's instruction to pursue a hybrid knowledge architecture (stable + live) is directionally correct and aligns with the confirmed problem of style-generic trend research. The Phase 1 resequencing (P1-06) addresses the garment-specificity aspect. The full hybrid architecture (stable RAG for textile/construction knowledge + live search for current trends + garment-specific searches) is a Phase 2 initiative.

**Phase 2 design (preliminary):**
- **Stable layer:** Local knowledge base of textile properties, fabric compatibility rules, garment construction methods, alteration techniques, pattern making principles. No external API calls. Source: open fashion/garment-making references.
- **Live layer:** Current TrendResearchAgent google_search, refocused to search for garment-type-specific current trends (not just style-generic searches). Already in production — improve through P1-06.
- **Visual layer:** Requires permitted source identification and retrieval architecture. Defer to Phase 2.
- **Integration:** SeamstressGuideAgent retrieves from stable layer for technical decisions; TrendResearchAgent retrieves from live layer for aesthetic decisions.

---

## Evaluation Plan for Phase 1

**Primary evaluation:** Replay all 7 dev cases from DressAnalyzerAgent start (after P1-02) and from DesignCreatorAgent start (after P1-03). Use `tests/baseline/scripts/run.py replay` mode.

**Human evaluation dimensions (from rubric):**
1. Garment identity connection (1–5): Does the design visibly relate to the original?
2. Formula diversity (binary): Is this concept clearly distinct from "vintage→lace+one-shoulder" and "glam→sequined mesh+one-shoulder"?
3. Material compatibility (binary): Are proposed materials physically compatible with the original?
4. Construction feasibility (1–5): Can the seamstress guide be executed on the original garment?
5. Aesthetic quality (1–5): Is this design fashionable, coherent, and desirable?

**Success threshold:** Phase 1 must improve average scores vs. baseline on dimensions 1, 2, 3, and 4 without declining on dimension 5.

**Holdout cases:** Remain sealed until Phase 2 comparison. Do not run Phase 1 experiments on holdout cases.

**Cost budget for Phase 1 experiments:** Maximum 20 replay runs × ~$0.10/run (replay costs less than full run) = ~$2 estimated. Present before execution.
