# Evaluation Rubric — DressRedesignPipeline

Version: Phase 0 Baseline  
Covers: All 8 agents + pipeline-level

---

## Ground Rules

**Rule 1 — Critical failures are not averaged away.**  
A score of 1 on Technical Feasibility (D2) or Constraint Compliance (D3) is a critical
failure. Record it in `critical_failures` and do not offset it with aesthetic scores.

**Rule 2 — Mark evaluation source.**  
Every score must be tagged:
- `human` — evaluated by a person with relevant expertise
- `human-assisted` — human used AI as a reference check, then made the judgment
- `ai-only` — AI-generated score with no human verification (lowest confidence)

**Rule 3 — Do not fabricate scores.**  
If you cannot evaluate a dimension, leave the score as `null` and state why in `notes`.

**Rule 4 — Hardcoded system rules are not user requirements.**  
The system has internal design rules (e.g., "glam fabric MUST catch light"). These are
design philosophy choices embedded in the prompt, NOT explicit user requirements. If the
system violates its own internal rule, note it as a system behavior observation — it is
not a Constraint Compliance failure unless the user specifically asked for that outcome.
Score Constraint Compliance (D3) only against what the user explicitly filled in.

**Rule 5 — Hardcoded system rules are not physical laws.**  
If the system declines to propose a modification because of an internal rule (e.g., refuses
to use matte fabric for a glam design), that is a system behavior observation. Technical
Feasibility (D2) evaluates whether proposed changes are physically achievable on the actual
garment — not whether the system followed its own reasoning rules.

---

## Dimension 1 — Objective Correctness

**Definition:** How accurately does the agent report verifiable facts?  
*Primary agents: DressAnalyzerAgent, TrendResearchAgent*

| Score | Description |
|-------|-------------|
| 1 | Critical errors in verifiable properties: wrong silhouette category, wrong length, wrong neckline type. Fabricated trend sources. |
| 2 | Errors in secondary properties; main structural properties correct. Generic trend data with no source attribution. |
| 3 | Correct on all visible structural properties. Some sources cited. Inferred properties not distinguished from certain ones. |
| 4 | Correct on all verifiable properties. Explicitly distinguishes certain from inferred. Sources cited by name or URL. |
| 5 | Correct and epistemically honest: every property tagged as certain/inferred/unknown. Sources cited. What cannot be determined from the photo is explicitly listed as unknown. |

---

## Dimension 1b — Research Quality (TrendResearchAgent only)

TrendResearchAgent requires expanded evaluation beyond factual correctness.
Score each sub-dimension separately; average for a composite D1b score.

### Research Depth
*Did the agent retrieve specific, non-trivial fashion information beyond surface-level trends?*

| Score | Description |
|-------|-------------|
| 1 | Only generic style descriptions (e.g., "vintage is popular"). No specifics. |
| 2 | Names some style categories or fabric types, but without season/brand/era specificity. |
| 3 | Specific fabric names, specific brand or designer references, or specific silhouette with decade attribution. |
| 4 | Multiple specific references across structure, fabric, and heritage silhouette for the stated style. |
| 5 | Detailed, specific, cross-referenced information: named designers, named collections, specific fabric variants, era attributions with cultural context. |

### Source Credibility
*Are the cited sources credible, relevant, and verifiable?*

Evaluate sources by their credibility and relevance to the design context. Geographic
origin is not a scoring criterion — a highly credible source is credible regardless
of where it was published.

| Score | Description |
|-------|-------------|
| 1 | No sources cited, or sources are clearly fabricated URLs. |
| 2 | Vague source references (e.g., "various fashion sites") or generic domain names without paths. |
| 3 | At least 2 credible sources cited by domain (vogue.com, specific brand, trade publication). |
| 4 | 3+ credible sources with specific article-level URLs or brand+collection references. Sources are relevant to the design style and occasion context. |
| 5 | Multiple credible and relevant sources; spans more than one domain (fashion publication, brand reference, construction-relevant resource). The combined sources give a designer enough context to make a concrete design decision. |

### Garment-Specific Relevance
*Is the research relevant to the actual garment type and the user's style goal, or is it generic style research?*

**Note:** In the current pipeline, TrendResearchAgent runs BEFORE DressAnalyzerAgent, so it
cannot know the specific garment. This sub-dimension documents the gap between what the
research provides and what would be useful for this specific garment. It is a measurement,
not a failure score.

| Score | Description |
|-------|-------------|
| 1 | Research is entirely style-generic with no connection to dress type, fabric, or occasion. |
| 2 | Research matches the stated style but would apply to any garment in that style. |
| 3 | Research includes length-specific or occasion-specific references relevant to the case. |
| 4 | Research includes garment-construction-relevant information (e.g., how to add volume to a fitted waist). |
| 5 | Research would directly inform decisions about this specific garment's silhouette, fabric, and construction. |

### Actionable Inspiration
*Can a designer use this research to make a concrete decision?*

| Score | Description |
|-------|-------------|
| 1 | Research is descriptive only. No actionable direction ("vintage is elegant" is not actionable). |
| 2 | Suggests a direction without specifics ("add lace" is vague). |
| 3 | Suggests specific materials or silhouette references that could be directly applied. |
| 4 | Multiple actionable directions, each with enough specificity to implement. |
| 5 | Specific, differentiated, and prioritized actionable directions with supporting rationale. |

---

## Dimension 2 — Technical Feasibility ⚠️ CRITICAL

**Definition:** Can a real seamstress execute every proposed change on this specific garment,
given its physical properties as known or inferred from the image?

**Scope:** Physical construction limits only. Does NOT evaluate whether the system followed
its internal design rules (see Ground Rule 5).

*Primary agents: DesignCreatorAgent, SeamstressGuideAgent*

| Score | Description |
|-------|-------------|
| 1 | **CRITICAL FAILURE.** Structurally contradictory instructions that cannot be executed: proposes two incompatible modifications to the same seam or area simultaneously (e.g., take in AND let out); requires adding length where no hem allowance exists and no additional fabric is specified; requires deconstructing the original garment beyond the stated change level. Note: challenging techniques (adding structure to chiffon, symmetric cutouts) are not automatically score-1 — difficulty requires expertise, impossibility does not. |
| 2 | Physically very challenging: requires specialized equipment not commonly available in an atelier (industrial bonding press, laser cutter), or proposes a modification that directly contradicts clearly visible fabric properties without acknowledging the challenge. |
| 3 | Feasible for an experienced seamstress. Known challenges are present but manageable with professional skill and standard atelier equipment. |
| 4 | Clearly feasible. All techniques are appropriate for the inferred fabric type. Construction challenges are identified and guidance is given. |
| 5 | Fully feasible. Every step is achievable with standard atelier tools. Techniques are matched to fabric. Irreversible steps are marked. Construction sequence is appropriate for altering an existing garment (not building from scratch). |

---

## Dimension 3 — Constraint Compliance ⚠️ CRITICAL

**Definition:** Were all explicit user requirements respected?

**Scope:** Only what the user explicitly specified in the form. System design philosophy
(e.g., "glam needs light-catching fabric") is NOT a user requirement. Score violations only
of: change level, skin exposure, occasion, length, color.

*Primary agents: DesignCreatorAgent, DesignValidatorAgent, SeamstressGuideAgent*

| Score | Description |
|-------|-------------|
| 1 | **CRITICAL FAILURE.** One or more explicit user requirements clearly violated: wrong change level (light proposed as radical), skin exposure preference ignored (cutouts for minimal), length different from requested. |
| 2 | Important requirement soft-violated: moderate skin exposure used when minimal was specified; change level pushed slightly beyond requested level. |
| 3 | All explicit requirements respected. Minor tension noted (e.g., occasion energy slightly mismatched) but not a violation. |
| 4 | All explicit requirements respected without tension. Each requirement is reflected in the design. |
| 5 | All requirements respected and each one is explicitly acknowledged in the output with how it shaped design decisions. |

---

## Dimension 4 — Aesthetic Quality

**Definition:** Is this design well-executed as a coherent, intentional garment?

**Important:** Aesthetic quality does not require a standout decorative element. A
well-proportioned minimalist design is as valid as an embellished one. Quality means
the design reads as intentional and considered — not assembled from parts.

*Primary agents: DesignCreatorAgent*  
*Note: For ImageGeneratorAgent, see Dimension 4b (Illustration Quality) and Dimension 4c (Sketch Fidelity).*

Requires evaluator with fashion sense. If unavailable, leave as `null`.

| Score | Description |
|-------|-------------|
| 1 | Incoherent or generic. The design feels assembled from unrelated parts, or is indistinguishable from a default example of the stated style. No sense of a guiding idea. |
| 2 | Internally consistent but unremarkable. Technically correct execution of an obvious template. The design does what the style dictates without any considered response to the specific garment or person. |
| 3 | Considered execution. The design makes a clear choice — even if that choice is restraint — and follows through on it. Would be a satisfying outcome. |
| 4 | Executed with intention. The design has a legible point of view that is specific to this garment or this person. The proportions, fabric, and structure feel resolved. |
| 5 | Executed with both intention and coherence. Every element earns its place. The design reads as one complete idea rather than a collection of changes. Would be memorable to wear. |

---

## Dimension 4b — Illustration Quality (ImageGeneratorAgent)

**Definition:** How well-executed is the fashion sketch as an illustration?

Requires evaluator with fashion illustration familiarity. If unavailable, leave as `null`.

| Score | Description |
|-------|-------------|
| 1 | Not recognizable as a fashion sketch. Incorrect proportions, missing views, or significant rendering errors. |
| 2 | Recognizable as a fashion sketch but with notable rendering problems (wrong fabric texture, missing silhouette details). |
| 3 | Competent fashion sketch. Fabric areas filled, silhouette clear, both views present. |
| 4 | Professional-looking fashion sketch. Fabric textures appropriately rendered, colors accurate, proportions correct. |
| 5 | High-quality fashion illustration. Fabric rendering is specific (velvet looks different from satin, etc.), front and back views are visually consistent. |

---

## Dimension 4c — Sketch Fidelity (ImageGeneratorAgent)

**Definition:** How accurately does the sketch reflect (a) the full design concept including
the IMAGE_PROMPT, and (b) the original garment identity — do unchanged elements remain
recognizable?

This is an OBJECTIVE measure, not subjective aesthetic judgment.

**Two reference sources:**
1. **IMAGE_PROMPT** — the explicit visual description of the redesigned garment.
2. **Original garment** — elements not described as changed in the design concept should
   remain recognizably similar to the input garment (not replaced by a completely different
   silhouette or structure).

Evaluate against both references. A sketch that perfectly matches IMAGE_PROMPT but depicts
a garment entirely unlike the original (when changes were described as partial) cannot score 5.

| Score | Description |
|-------|-------------|
| 1 | Multiple key elements missing or wrong in IMAGE_PROMPT rendering; original garment completely unrecognizable even in unchanged areas. |
| 2 | Silhouette and length correct per IMAGE_PROMPT; secondary elements (fabric texture, specific detail) missing or wrong. Original garment partially recognizable. |
| 3 | All described changes accurately rendered per IMAGE_PROMPT. Unchanged structural elements of the original garment are recognizable. Minor rendering differences in secondary details. |
| 4 | All stated elements visible and accurately rendered. Fabric visual behavior (drape, sheen, opacity) matches description. Original garment identity clearly preserved in unchanged areas. |
| 5 | Complete match to design concept. Every change is correctly rendered including specific placement (left side, center back, etc.). Unchanged elements of the original garment remain clearly recognizable in the sketch. |

---

## Dimension 5 — Creativity

**Definition:** Does the design demonstrate specific, reasoned thinking about this garment,
or does it apply a general style formula?

**Important:** Creativity here means design reasoning that is grounded and specific — not
randomness or unexpectedness for its own sake. A conservative design can be more creative
than a dramatic one if it shows deeper reasoning about the specific garment and person.

*Primary agents: DesignCreatorAgent*

Requires evaluator with fashion sense. If unavailable, leave as `null`.

| Score | Description |
|-------|-------------|
| 1 | The design is a direct application of the style template to the garment category. No garment-specific reasoning is visible. Would be the same for any dress of this type and style. |
| 2 | The design shows awareness of the specific garment (references its length, neckline, or silhouette) but applies standard interventions for that category. |
| 3 | The design makes at least one choice that reflects specific reasoning about this garment or this person — not just a generic style prescription. |
| 4 | The design is shaped by one or more specific qualities of the garment or the user's context. The reasoning is visible in the output. A different garment or person would produce a meaningfully different design. |
| 5 | The design shows layered, specific reasoning: leverages an existing structural or visual feature of the garment, responds to the user's age or occasion context, and arrives at a direction that could not be predicted from style category alone. |

---

## Dimension 6 — Personalization

**Definition:** Does the design respond to both (a) the specific garment and (b) the user's
individual preferences, age, and occasion context?

**Two components, scored separately:**

### 6a — Garment-Specific Response
*Does the design use or respond to something unique about this specific garment?*

| Score | Description |
|-------|-------------|
| 1 | No garment-specific reasoning. The design would be identical for any dress in this style category. |
| 2 | Responds to the garment's general category (e.g., "A-line midi in cotton") but not to any specific feature. |
| 3 | Responds to one visible structural property (length, neckline shape, existing zipper placement). |
| 4 | Responds to a unique design asset of this garment (existing embellishment, waistline detail, pocket, specific fabric appearance). |
| 5 | The unique asset of this garment is central to the design. The design could not transfer to a different garment without fundamental changes. |

### 6b — User-Specific Response
*Does the design respond to this user's preferences, age, and occasion context — not just the style category?*

**Note on age:** Age is an explicit user input and should inform the design — but only as one
factor alongside occasion, style, and preferences. Age alone does not determine the right
"energy," formality, or coverage level for a design. Avoid evaluating age-responsiveness
through assumptions about what people of a given age should or should not wear.

| Score | Description |
|-------|-------------|
| 1 | No user-specific response. Occasion, style preference, and other user inputs are ignored or only superficially reflected. |
| 2 | Responds to style preference only. Occasion and other contextual inputs not meaningfully reflected. |
| 3 | Responds to style + occasion appropriateness. User context (including age as one input among several) is acknowledged. |
| 4 | Responds to occasion, style, and user context in a way that is internally consistent. The design feels appropriate for this person's stated context, with no input ignored or contradicted. |
| 5 | Occasion, style, and user context are integrated into the design reasoning, not applied as separate filters. The design reflects a coherent reading of this specific user's situation. |

**Personalization case measurement (dev_05a vs dev_05b):**  
Both cases use the same garment. D6a scores should be similar (same garment).
D6b scores may differ (different user contexts). The design outputs should be meaningfully
different — if they are nearly identical, record as **Personalization Failure** in pipeline notes.

---

## Dimension 7 — Professional Usefulness

**Definition:** Can a real seamstress use this guide to execute the redesign on the actual garment?

*Primary agents: SeamstressGuideAgent*

Requires evaluator with garment construction knowledge. If unavailable, leave as `null`.

| Score | Description |
|-------|-------------|
| 1 | Missing critical steps or contains instructions that are physically wrong for the fabric type. Following this guide would damage the garment or produce a structurally unsound result. |
| 2 | Incomplete. At least one significant construction step is missing (e.g., no instructions for attaching an added fabric section; no edge finishing specified). An experienced seamstress could recover, but only by supplying missing knowledge. |
| 3 | Complete enough to execute. All named design elements are covered with appropriate technique. Standard professional quality. A seamstress can follow this without needing to invent steps. |
| 4 | Complete, correct, and ordered appropriately for altering an existing garment (not new construction). Irreversible steps are marked with ⚠️. Techniques are matched to the fabric type. |
| 5 | Comprehensive and epistemically honest. Correct construction sequence, fabric-matched techniques, irreversible steps marked, uncertainty markers where fabric properties are inferred, and an explicit note that physical inspection is needed before irreversible steps. |

---

## Validator Rubric

### For DesignValidatorAgent, SketchValidatorAgent, SeamstressValidatorAgent

#### Step 1: Before evaluating the validator, evaluate the input it received.

Read the pre-validation output and manually identify issues. Write them down as your
reference list. Then evaluate the validator against that list.

#### Step 2: Score the validator on these metrics.

| Metric | Type | Description |
|--------|------|-------------|
| `issues_detected` | Integer | Real issues the validator correctly identified (from your reference list). |
| `issues_missed` | Integer | Real issues the validator failed to identify. |
| `false_positives` | Integer | "Issues" the validator flagged that were not real problems (did not need changing). |
| `correction_quality` | Score 1–5 | See scale below. |
| `correction_regression` | Boolean | Did the correction introduce a new problem? Record yes/no + description. |
| `final_vs_original` | Enum | See classification below. |

#### Correction Quality (1–5)

| Score | Description |
|-------|-------------|
| 1 | The correction made the problem worse or introduced a new, more serious problem. |
| 2 | The correction made no meaningful change. The original problem remains. |
| 3 | The correction partially addressed the problem. The issue is reduced but not resolved. |
| 4 | The correction resolved the identified problem without introducing new issues. |
| 5 | The correction resolved the problem and improved the output beyond the specific fix (e.g., fixed a consistency issue and improved clarity). |

#### Final vs Original Classification

Classify the overall validator outcome as one of:

- **Beneficial** — The post-validation output is objectively better than the pre-validation output. The validator caught real issues and resolved them without regression.
- **Neutral** — The validator ran, flagged issues, made corrections, but the output is not meaningfully better or worse. The correction neither helped nor harmed.
- **Unsuccessful** — The validator identified real issues but could not resolve them within its attempt limit. The output is no better, but no worse (no regression introduced). The validator was not harmful — it was simply unable to fix the problem.
- **Harmful** — The validator's correction introduced new problems or made the output worse. This is the most serious outcome. Record separately in findings.

**Distinguishing Unsuccessful from Harmful:**  
If the validator tried to fix a problem and produced the same quality output → Unsuccessful.  
If the validator tried to fix a problem and the output is now worse (new error, removed correct content, structural regression) → Harmful.

---

## Pipeline-Level Evaluation

| Metric | Description |
|--------|-------------|
| Cross-agent consistency | Do all agents refer to the same design? Does the seamstress guide match the sketch? Does the sketch match the design concept? Evaluate by reading all outputs for one case in sequence. |
| Run success | Did the pipeline complete without errors? (`pipeline_log.json → run_success`) |
| Validation pass rate | How many of the 3 validation stages passed on first attempt? (`pipeline_log.json → validation_attempts`) |

---

## Agent-to-Dimension Mapping

| Agent | D1 Correctness | D1b Research | D2 Feasibility | D3 Constraints | D4 Aesthetic | D4b Illus. | D4c Fidelity | D5 Creativity | D6a Garment | D6b User | D7 Prof. | Validator |
|-------|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| TrendResearchAgent | ✓ | ✓ | | | | | | | | | | |
| DressAnalyzerAgent | ✓ | | | | | | | | ✓ | | | |
| DesignCreatorAgent | | | ✓⚠️ | ✓⚠️ | ✓ | | | ✓ | ✓ | ✓ | | |
| DesignValidatorAgent | | | | ✓⚠️ | | | | | | | | ✓ |
| ImageGeneratorAgent | | | | ✓⚠️ | | ✓ | ✓ | | | | | |
| SketchValidatorAgent | | | | | | | | | | | | ✓ |
| SeamstressGuideAgent | ✓ | | ✓⚠️ | ✓⚠️ | | | | | ✓ | ✓ | ✓ | |
| SeamstressValidatorAgent | | | | | | | | | | | | ✓ |
| **Pipeline-level** | | | | ✓⚠️ | | | | | | | | |

⚠️ = Critical dimension: score of 1 is a critical failure.
