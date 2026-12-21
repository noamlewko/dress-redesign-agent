# Development Roadmap — Dress Redesign Agent

> Version 2 — Updated 2026-12-21 to reflect Phase 1 + Phase 2 checkpoint state.
> Version 1 was written prior to Phase 0 baseline. Every recommendation is tagged: **confirmed** (direct evidence), **hypothesis** (supported but untested on this system), or **decision required** (depends on product intent).

---

## Current Architecture

> **Post Phase 2 checkpoint — 2026-12-21.**
> Pipeline order and all model names reflect production code. See `dress_agent/sub_agents/` for authoritative values.

```
app.py (Streamlit RTL Hebrew)
  → SequentialAgent (Google ADK 2.3.0)
      1. DressAnalyzerAgent       [gemini-3.5-flash-lite, multimodal vision]
      2. TrendResearchAgent       [gemini-3.5-flash-lite, google_search, uses dress_analysis]
      3. DesignCreatorAgent       [gemini-2.5-flash, EXPLORATION block]
      4. DesignValidatorAgent     [gemini-2.5-flash, 8 checks]
      5. ImageGeneratorAgent      [gemini-3.5-flash-lite → generate_dress_sketch]
      6. SketchValidatorAgent     [gemini-3.5-flash-lite → validate_sketch]
      7. SeamstressGuideAgent     [gemini-3.5-flash-lite]
      8. SeamstressValidatorAgent [gemini-3.5-flash-lite → validate_seamstress_guide]

Tools:
  generate_dress_sketch     → gemini-3.1-flash-image (hybrid image-to-image, DEFAULT)
  validate_sketch           → gemini-2.5-flash (vision)
  validate_seamstress_guide → gemini-2.5-flash

Validation layer:
  dress_agent/validation/plan_checks.py      → deterministic Python validation of design_concept
  dress_agent/validation/callbacks.py        → ADK callback hooks
  dress_agent/validation/pipeline_integration.py → pipeline-level validation orchestration
```

---

## Existing Strengths — Do Not Regress

- Professional-grade seamstress knowledge: 13-step construction sequence, grain direction, needle matching, edge finishing by fabric type
- Explicit alteration vs. new-construction distinction: Light/Moderate changes begin with garment assessment, never pre-shrink steps
- Change level constraints (light/moderate/radical) preserve the original garment as the base
- DesignValidatorAgent with gemini-2.5-flash running 8 compliance + consistency checks
- Validation retry loops (up to 3 attempts for sketch and seamstress guide)
- Safety mechanisms: shadow seam warning, irreversible steps marked with ⚠️
- Multi-user safety with UUID per run
- Image rendering specification with fabric-specific rendering rules
- Deterministic design_concept validation (plan_checks.py) — 6 structural checks run before LLM validation
- Hybrid image-to-image generation: original garment photo passed alongside IMAGE_PROMPT; `DEFAULT_GENERATION_APPROACH = "hybrid"`
- DressAnalyzerAgent uncertainty markers: properties tagged מאושר / מנוחש; non-visible properties listed explicitly
- TrendResearcher uses dress_analysis for garment-specific research (not style-generic)

---

## Known Bugs — Status

> Phase 0 bugs documented in `tests/baseline/known_bugs.md`. Phase 0 visual findings added 2026-12-17.

| Bug | File | Severity | Status |
|-----|------|----------|--------|
| BUG-001: `gemini-flash-lite-latest` moving alias routing to 3× more expensive model | All agents | High | ✅ **FIXED** — all agents pinned to explicit version strings |
| BUG-002: Seamstress validator doesn't check the 5mm re-stitching rule stated in the guide | seamstress_guide.py, validate_seamstress_tool.py | Low | 🔲 **OPEN** |
| BUG-003: Construction sequence designed for new garments, not alterations | seamstress_guide.py | High | ✅ **FIXED** — explicit alteration vs. construction distinction; Step 0 "Assess existing garment" required for all change levels |
| BUG-004: IMAGE_PROMPT extraction uses fragile regex | validate_sketch_tool.py:432 | Medium | 🔲 **OPEN** — regex still in use; structured output blocked by ADK schema+tools constraint (see 2.1) |
| BUG-005: TrendResearch runs before DressAnalysis (style-generic, not garment-specific) | agent.py pipeline order | Medium | ✅ **FIXED** — DressAnalyzer is now step 1; TrendResearcher uses `{dress_analysis}` |
| BUG-006: DressAnalyzerAgent states fabric properties as confirmed facts from photos | dress_analyzer.py | Medium | ✅ **FIXED** — properties tagged מאושר / מנוחש; non-visible properties listed in explicit unknowns section |
| BUG-007: DesignValidatorAgent has no aesthetic quality check | design_validator.py | Medium | ✅ **FIXED** — CHECK 7 (TRANSFORMATION PLAN cross-consistency) and CHECK 8 (material + alteration compatibility) added; 8 checks total |
| BUG-008: SketchValidator reports "image not found" but pipeline continues — sketch_validation_status=failed but run_success=True | validate_sketch_tool.py | High | ✅ **FIXED** — `tool_error` status distinguishes load failure from compliance failure; file existence checked via Pillow header verification |
| BUG-009: dev_02 sketch generates 4 garment illustrations instead of front/back pair | image generation | High | 🔲 **OPEN** — image quality issue; not addressed by hybrid mode |
| BUG-010: dev_03 sketch — original geometric print disappears; front/back inconsistency | image generation | High | 🔲 **OPEN** — linked to Phase 3 design quality work |
| BUG-011: Light change_level produces 19.5–39h construction guides (dev_05b, dev_06) | DesignCreatorAgent + SeamstressGuideAgent | Critical | 🔲 **OPEN** — root cause is DesignCreatorAgent design scope; addressed in Phase 3 |

Full documentation: `tests/baseline/known_bugs.md`

---

## Phase 0 — Baseline Capture ✅ COMPLETE

**Completed:** 2026-12-17 (runs); visual review 2026-12-17 (standalone HTML report). All 7 dev cases run. All reached `run_success=True` (pipeline execution completion). **Execution success ≠ validation success** — see critical note below.

**Key findings:**

CRITICAL — Execution vs. Validation:
- `run_success=True` means the pipeline executed to completion with all required state keys written. It does NOT mean sketch or seamstress validation passed.
- dev_01: `sketch_validation_status=FAILED` — validator ran 3 attempts; found seamless back violated (sketch showed back closure). Sketch is non-compliant.
- dev_02: `sketch_validation_status=FAILED` — validation tool execution failure (image not found during validation loop). Sketch compliance is UNKNOWN — the sketch was never reviewed by the vision model.
- Result: 2/7 baseline sketches are unvalidated. BUG-008 reclassified as High severity.
- dev_03 through dev_06, dev_05a, dev_05b: both sketch and seamstress validation = passed.

Formula rigidity (confirmed):
- Formula A (vintage): 1950s fit-and-flare + Chantilly lace + seamless back — observed in dev_01, MT-01, MT-02
- Formula B (glam): 1970s–1980s glam + sequined mesh overlay + asymmetric one-shoulder — observed in dev_02, dev_05a
- dev_01 uses Formula A ONLY — it is NOT part of the glam/one-shoulder formula. Chantilly lace and sequined mesh are distinct materials from distinct formulas.

Seamstress corrections: SeamstressValidator required v2 in **3/7 cases**: dev_02, dev_05a, dev_05b. (NOT 4/7.)

Additional visual findings (from standalone HTML report review):
- dev_02 sketch: 4 garment illustrations instead of front/back pair (BUG-009, High).
- dev_03 sketch: original geometric print disappears; front has linen panels, back does not — front/back inconsistency (BUG-010, High).
- dev_05b: change_level=light → seamstress guide ~19.5h reconstruction (BUG-011, Critical).
- dev_06: change_level=light → seamstress guide ~39h, essentially new garment construction (BUG-011, Critical).
- Core finding: absence of coherent garment-specific transformation plan is the root cause linking all disconnection and scope issues.

dev_05a era note: The original garment is YSL/Dior circa 1960 (1960s era). The design system independently chose 1980s Power Silhouette as its heritage reference. These are distinct: the original garment era and the design output era must not be conflated.

Preference leakage hypothesis (UNCONFIRMED): DressAnalyzerAgent is the only agent without `include_contents="none"`, meaning it receives user preferences alongside the garment image. In dev_01, the analysis reported "midi" for a dress where user preferences also specify midi. This is an observed risk factor, not a proven causal effect. Requires a controlled test (cases where preferences contradict the image) to verify.

Other confirmed findings:
- BUG-001 resolved: `gemini-flash-lite-latest` → `gemini-3.5-flash-lite` confirmed. Cost: $0.30/$2.50 per 1M.
- BUG-008 discovered (High severity): SketchValidator image-load failure in dev_02. See known_bugs.md.
- Material compatibility gaps confirmed: dev_03 (linen+jersey), dev_06 (lace+beads). Also confirmed by MT-01, MT-02.
- Personalization (dev_05a vs dev_05b): designs are clearly distinct ✅.
- Aesthetic quality positive: user liked generated output overall.

**Deliverables:**
- `tests/baseline/system_state_v1.json` — model aliases, instruction hashes, ADK version, git revision
- `tests/baseline/test_cases/` — 7 dev + 3 holdout cases with verified/unverified property separation
- `tests/baseline/rubric/evaluation_rubric.md` — 7-dimension rubric with validator metrics
- `tests/baseline/rubric/evaluation_template.json` — per-run scoring template
- `tests/baseline/scripts/run.py` — full/replay/single pipeline runner
- `tests/baseline/known_bugs.md` — all bugs documented (BUG-001 through BUG-008)
- 7 dev baseline runs: `tests/baseline/results/dev_01` through `dev_06`
- Manual tests documented: `tests/baseline/results/manual_tests.md`
- **Human evaluation scores: PENDING** — sketches available for review at `tests/baseline/results/*/run_01/05_sketch_vfinal.png`

**Actual cost (7 dev runs):**
- Text tokens: ~$0.133 (gemini-3.5-flash-lite confirmed)
- Image generation: $0.238 (7 × $0.034)
- Grounding: ~$0.98 estimated (not directly measurable from ADK events)
- Tool calls: unobservable
- **Total known floor: ~$1.35**

---

## Phase 1 — High-ROI Improvements ✅ COMPLETE

> **Full Phase 1 implementation plan and experiment results:** `docs/PHASE1_PLAN.md`.
> All P1-01 through P1-12 experiments completed. Items below are summaries; for experiment design, acceptance criteria, and paid eval results, see PHASE1_PLAN.md.

### 1.1 Pin Model Versions ✅ IMPLEMENTED
**Change:** Replace `gemini-flash-lite-latest` with explicit version strings in all agents.
**Why:** The alias was routing to Gemini 3.5 Flash-Lite at $0.30/$2.50 per 1M tokens — 3× more than intended. This was a cost bug, not a quality change.
**Result:** All agents now use pinned model strings. BUG-001 resolved. See `tests/baseline/system_state_v1.json` for verified model identities.

---

### 1.2 Upgrade Core Creative Agents to Gemini 2.5 Flash ✅ PARTIAL
**Change:** Upgrade agents with complex reasoning requirements from flash-lite to `gemini-2.5-flash`.

**Evidence for the gap:**
- Gemini 2.5 Flash vs. 2.5 Flash-Lite: 2.1× better reasoning, 1.7× better vision/multimodal (LLM Stats benchmarks)
- DesignCreatorAgent has a ~170-line prompt with multi-step reasoning; SeamstressGuideAgent has ~150 lines with complex alteration rules

**Implemented:** DesignCreatorAgent → `gemini-2.5-flash` (highest-complexity agent; clearest quality gap).

**Not upgraded:** DressAnalyzerAgent (`gemini-3.5-flash-lite`) and SeamstressGuideAgent (`gemini-3.5-flash-lite`) — upgrade not yet validated against quality threshold. Remaining as confirmed improvements in a future eval cycle.

**Keep at flash-lite:** TrendResearchAgent, SketchValidatorAgent, SeamstressValidatorAgent (dispatchers; actual evaluation logic runs in tools with `gemini-2.5-flash`).

---

### 1.3 Image-to-Image Generation ✅ IMPLEMENTED
**Change:** `imagen_tool.py` uses `gemini-3.1-flash-image` image-to-image editing as the default generation mode.

**Why:** Text-to-image has no structural obligation to preserve the original garment's silhouette, construction, or identity. Image-to-image editing anchors the output to the actual garment.

**Implementation:** Original garment photo is passed alongside IMAGE_PROMPT as modification instructions. `DEFAULT_GENERATION_APPROACH = "hybrid"` is the single source of truth in `imagen_tool.py`. Configurable via `state["generation_approach"]`; `state["generation_approach_used"]` records which path ran.

**Human eval:** Garment identity preservation improvement — pending full 7-case eval.

---

### 1.4 Uncertainty Markers in DressAnalyzerAgent ✅ IMPLEMENTED
**Change:** DressAnalyzerAgent marks each property as מאושר (confirmed) or מנוחש (inferred); non-visible properties listed explicitly.

**Why:** Properties like fabric composition, lining, grain direction, and GSM weight cannot be reliably determined from a photograph. Confident-but-wrong fabric data was causing SeamstressGuideAgent to generate technically incorrect instructions (wrong needle, wrong seam finish).

**Result:** Each property in Sections 1–10 carries a certainty tag. Section 11 lists open structural questions specific to this garment. BUG-006 resolved.

---

## Phase 2 — Architectural Improvements

### 2.1 Structured Output for Design Concept 🔲 OPEN
**Change:** Introduce a Pydantic model for `design_concept` with `image_prompt` as an explicit field.

**Why:** `validate_sketch_tool.py` uses a fragile regex to extract IMAGE_PROMPT from free text (line 432). If the format changes, sketch validation silently degrades. Making `image_prompt` a typed field eliminates the regex entirely.

**ADK constraint:** `output_schema` + `tools` has known bugs (GitHub issues #3413, #3969 — infinite loop or schema ignored). Use the split-agent pattern: tool-calling agent → formatter agent with `output_schema`.

**Applies to:** DressAnalyzerAgent → produces `DressAnalysis` model; DesignCreatorAgent → produces `DesignConcept` model.

---

### 2.2 Resequence Pipeline: DressAnalysis Before TrendResearch ✅ IMPLEMENTED
**Change:** DressAnalyzerAgent moved to step 1, TrendResearchAgent to step 2.

**Why:** TrendResearchAgent was researching trends before knowing what the garment looks like — producing style-generic rather than garment-specific research. BUG-005 resolved.

**Result:** TrendResearchAgent now receives `{dress_analysis}` and uses garment-specific context to validate material compatibility and filter irrelevant trends.

---

### 2.3 Validation Checks Expansion ✅ IMPLEMENTED
**Original plan:** Add a seventh check (CHECK 7) to DesignValidatorAgent evaluating design intentionality.

**What was implemented:** Two checks added — 8 total:
- **CHECK 7 — TRANSFORMATION PLAN cross-consistency:** Verifies that PRESERVE/MODIFY/ADD/REMOVE/HOW fields are internally consistent; flags contradictions between what is stated in different sections.
- **CHECK 8 — Material and alteration compatibility:** Flags structural incompatibilities between original fabric type and proposed additions or replacements (Category A: informational; Category B/C: actionable, added to PHYSICAL DEPENDENCY or Seamstress notes).

**Scope boundary (CHECK 8):** Covers material-to-material structural compatibility only. Execution techniques remain CHECK 3's responsibility.

---

### 2.4 Internal Concept Exploration ✅ IMPLEMENTED
**Change:** DesignCreatorAgent generates 3 internally distinct directions and selects the strongest before writing the final design.

**Research basis:** Microsoft Research (arXiv 2605.17885) found multi-agent creative competition exceeded the top human idea by 58%. The key mechanism is diversity across the generation set before selection, not iteration on a single concept.

**Implementation (no UI change):** DesignCreatorAgent writes an `[EXPLORATION]` block with Directions A/B/C before committing to a concept. The block is marked as internal reasoning only — it must not bleed into canonical output fields (IMAGE_PROMPT, TRANSFORMATION PLAN, Seamstress notes). User sees one design; the pipeline benefits from competitive selection.

**Known issue:** EXPLORATION block appears in ~50% of historical runs despite being required. Self-check enforcement is insufficient. This is a Phase 3 prompt engineering target.

---

### 2.5 Correct Construction Sequence for Alterations ✅ IMPLEMENTED
**Change:** SeamstressGuideAgent now distinguishes alteration scenarios from new construction.

**Problem addressed:** The original 13-step sequence started with "Pre-shrink all new fabric" and "Interface all areas BEFORE cutting" — instructions for building from flat pattern pieces. For alterations, the garment already exists and may not be deconstructed at all.

**Result:**
- Light and Moderate changes: explicitly labelled as ALTERATION. First obligation is to assess what already exists (grain, seam allowances, construction methods, lining, existing interfacing).
- Step 0 "Assess the existing garment" is now required for all change levels, including Radical.
- Pre-shrink applies only to NEW fabric being added — not the existing garment.
- BUG-003 resolved.

---

### 2.6 Deterministic Validation Layer ✅ IMPLEMENTED (new — not in original plan)
**What was added:** `dress_agent/validation/plan_checks.py` — a pure-Python deterministic validator that runs before LLM validation.

**Checks:**
1. PLAN block present in design_concept
2. All required fields populated (PRESERVE, MODIFY/ADD/REMOVE, HOW, PHYSICAL DEPENDENCY)
3. ADD/HOW fields cover all added items
4. No PRESERVE↔REMOVE conflict
5. PHYSICAL DEPENDENCY items referenced in Seamstress notes
6. Validator status consistency (input vs. output)

**Why:** Deterministic checks catch structural errors regardless of LLM interpretation drift. Provides a stable regression baseline independent of model behavior.

**Coverage:** 357-test suite (`tests/`). Deterministic checks run in `tests/test_validation.py` and `tests/test_pipeline_callbacks.py` against fixtures in `tests/fixtures/`.

---

## Improvement Directions — Phase Assignment and Status

> Added 2026-12-17. Phase assignments based on baseline findings, complexity, and dependency on eval dataset size.
> Status updated 2026-12-21.

| Direction | Phase | Status |
|-----------|-------|--------|
| Context engineering per agent | Phase 1 (P1-03, P1-08) | ✅ Implemented — DesignCreator + DressAnalyzer prompt restructuring |
| Structured inter-agent contracts | Phase 2 (2.1) | 🔲 Open — ADK schema+tools constraint |
| Creative concept exploration / selection | Phase 1 (P1-09) | ✅ Implemented — EXPLORATION block in DesignCreator |
| Evidence-based model selection | Phase 1 (P1-01, P1-02) | ✅ Implemented — models pinned; DesignCreator upgraded |
| Hybrid knowledge: stable + live | Phase 2 | 🔲 Open — RAG for textile/construction |
| Dynamic fashion research (garment-specific) | Phase 1 (P1-06) | ✅ Implemented — TrendResearcher uses dress_analysis; pipeline reordered |
| Visual fashion research / multimodal retrieval | Phase 3 | 🔲 Open — requires permitted sources |
| Fashionpedia + professional ontologies | Phase 3 | 🔲 Open — dataset build ~100h |
| Expert-designed few-shot examples | Phase 1 (P1-04) | ✅ Implemented — few-shot examples in DesignCreator |
| Professional knowledge RAG | Phase 2 | 🔲 Open |
| Garment engineering + alteration feasibility | Phase 1 (P1-05, P1-07) | ✅ Implemented — material compatibility check (CHECK 8); alteration sequence |
| Image-to-image generation | Phase 1 (1.3) | ✅ Implemented — hybrid mode, DEFAULT |
| Targeted image correction + front/back consistency | Phase 2 | 🔲 Open — BUG-009, BUG-010 |
| Evaluator-optimizer workflows | Phase 2 | 🔲 Open |
| DSPy/GEPA prompt optimization | Phase 3 | 🔲 Open — requires ≥50 labeled examples |
| Metamorphic testing / repeated trials | Phase 2 | ✅ Partial — deterministic plan_checks.py; LLM-level metamorphic testing open |
| Human aesthetic + expert technical evaluation | Phase 1 (scoring pending) | 🔲 Open — rubric + eval template exist; scores not collected |
| Google ADK native evaluation | Phase 2 | 🔲 Open |

**Product vision principle (added 2026-12-17):** The system must combine capabilities of a
professional fashion designer, creative director, textile specialist, pattern maker, and
alteration specialist. Each improvement must be evaluated against this goal, not just
against benchmark numbers. Preserve aesthetic strengths; do not trade creativity for
technical correctness.

---

## Phase 3 — Creative Quality Improvement 🔲 IN PROGRESS (not yet implemented)

> **Active plan:** DC-01 through DC-07 prompt experiments on DesignCreatorAgent.
> See project plan file for full experiment design, before/after prompt text, and acceptance criteria.

**Root cause analysis (Phase 2 investigation — 2026-12-21):** DesignCreatorAgent produces conservative, predictable designs due to 6 identified prompt-level mechanisms:

1. "light" defined as max 2 physical changes but does not require visible aesthetic transformation
2. SELECTED criteria order places CHANGE_LEVEL FIT before AESTHETIC DESIRABILITY — satisfices compliance rather than maximising impact
3. Section 11 (open structural questions from DressAnalyzerAgent) is never referenced as a creative opportunity
4. Exploration directions for light change_level cluster in "add small thing" space — no diversity mandate across design spaces
5. Output formulas are locked (Heritage Silhouette always 1930s–1980s; "Tel Aviv masterclass" tagline)
6. EXPLORATION block skipped in ~50% of historical runs despite being required

**Phase 3 experiments (DesignCreatorAgent prompt edits only, no model changes):**
- DC-01: Reorder SELECTED criteria — AESTHETIC DESIRABILITY first; CHANGE_LEVEL FIT as hard constraint
- DC-02: Redefine "light" — limited physical intervention, not invisible change
- DC-03: Section 11 → creative direction hook (structural uncertainty as design opportunity)
- DC-04: Exploration space diversity mandate (STRUCTURE/SILHOUETTE, SURFACE/TEXTURE/PRINT, DETAIL/PROPORTION)
- DC-05: TrendResearcher citation required in SELECTED rationale
- DC-06: Combination of DC-01+02+03+04 with holdout case dev_01
- DC-07: TrendResearcher Creative Directions Tag (only if DC-05 shows gap)

**Constraints (fixed for all Phase 3 experiments):**
- Model: `gemini-2.5-flash` unchanged
- Light-modification limits preserved ("max 2 physical changes", "original must remain recognizable")
- No new rigid design formulas
- Holdout cases dev_01 / dev_02 reserved for independent final evaluation only
- Acceptance criterion: human aesthetic judgment — not validator approval or prompt compliance

**Estimated cost:** ~$0.35–$0.55 total (text-only runs + 2 image generations for shortlisted concepts)

---

## Phase 3 — Experimental / Research

These require significant validation before committing:

**3.1 Chain-of-Thought for style rules** — Replace hardcoded style rules (e.g., "glam MUST have light-catching fabric") with reasoning prompts that derive fabric decisions from physical properties and design goals. Supported by arXiv 2407.14944; untested on this system.

**3.2 Multi-agent Design Jury** — 3–5 agent personas with distinct design perspectives (minimalist, maximalist, heritage, structural, contemporary) synthesized by a facilitator. High research support (arXiv 2510.23904); high implementation complexity.

**3.3 Lightweight Fashion Knowledge Graph** — Structured retrieval from a fashion knowledge graph (not text RAG, which degrades accuracy; see FashionKG-RAG, arXiv 2608.22688). Requires substantial build effort (~100+ hours to construct and validate).

**3.4 Cross-provider evaluation** — GPT-4o for DressAnalyzerAgent (documented ~80% accuracy on fabric visual analysis, arXiv 2509.04705), Claude Sonnet for DesignCreatorAgent. Requires leaving Google ecosystem; test only if Gemini Flash does not deliver sufficient quality.

---

## Cost Reference

| Configuration | Estimated cost/run | Notes |
|--------------|-------------------|----|
| Phase 0 baseline (actual, 7 dev runs) | ~$1.35 known floor | Text $0.133 + images $0.238 + grounding ~$0.98 estimated |
| Current production (Phase 2 checkpoint, text only) | ~$0.040–$0.063 | DesignCreator on 2.5-flash; others on 3.5-flash-lite |
| Phase 3 isolated prompt experiment (single agent, no images) | ~$0.015–$0.03 | DesignCreatorAgent only, text only |
| Phase 3 total (DC-01–DC-06 + 2 image generations) | ~$0.35–$0.55 | |
| Cross-provider premium (Phase 3 research) | ~$0.096 | Requires leaving Google ecosystem |

Image generation = 55–85% of total cost in all configurations. Text model upgrades have proportionally smaller cost impact than they might appear.

**Price verification status:**
- `gemini-2.5-flash` token pricing: **confirmed** (ai.google.dev/pricing)
- `gemini-3.1-flash-image` per-image pricing: **confirmed** (ai.google.dev/pricing)
- `gemini-3.5-flash-lite` confirmed routing: $0.30/$2.50 per 1M (resolved from `gemini-flash-lite-latest` alias — Dec 2026)
- Google Search grounding rate: **confirmed** ($0.035/request); billing unit per ADK tool call: **assumed, unverified**

---

## Evaluation Protocol

For every change in Phase 1+, run on 7 dev cases before and after:

**Minimum threshold to accept a change:** +0.5 mean on the targeted dimension.
**Regression threshold:** No dimension drops more than 0.3.

Evaluation dimensions (from `tests/baseline/rubric/evaluation_rubric.md`):
- D1 Objective Correctness
- D2 Technical Feasibility ⚠️ critical
- D3 Constraint Compliance ⚠️ critical
- D4 Aesthetic Quality
- D5 Creativity
- D6 Personalization
- D7 Professional Usefulness (seamstress guide only)
- Validator metrics (detected/missed/false-positive/regression)

Holdout cases (`holdout_01` through `holdout_03`) are not run until there is a Phase 1+ variant to compare against baseline.
