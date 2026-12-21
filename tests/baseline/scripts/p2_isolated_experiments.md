# Phase 2 — Isolated-Agent Experiments

> **Status:** PENDING USER APPROVAL before execution.
> All experiments use `run.py single` mode — one agent in isolation, prior-run state from Phase 1 (run_02).
> No full pipeline runs. No holdout cases touched.

---

## Cost Summary (Pre-approval)

| Experiment | Agent | Searches | Est. Cost | Purpose |
|------------|-------|----------|-----------|---------|
| P2-01 | DesignValidatorAgent | 0 | ~$0.01 | dev_06 status rule: "approved unchanged" vs. physical dep notes |
| P2-02a | TrendResearchAgent | 4 | ~$0.15–0.18 | dev_01 (wool+vintage): fabric list garment-compatible |
| P2-02b | TrendResearchAgent | 4 | ~$0.15–0.18 | dev_06 (sequin+glam): fabric list garment-compatible |
| P2-03a | DressAnalyzerAgent | 0 | ~$0.01–0.02 | dev_03: Section 11 questions about print/slit potential |
| P2-03b | DressAnalyzerAgent | 0 | ~$0.01–0.02 | dev_06: Section 11 questions about drape/gradation potential |
| P2-04 | DesignCreatorAgent | 0 | ~$0.03–0.05 | dev_04 (radical): SELECTED rationale justifies change_level |
| P2-05 | DesignValidatorAgent | 0 | ~$0.01 | Distinctiveness advisory: all Section 9 in PRESERVE |
| **Total** | | 8 | **~$0.37–0.46** | |

---

## Run Commands

All commands assume: `cd /Users/noamlewkowicz/Documents/Projects/dress-redesign-agent && source .venv/bin/activate`

### P2-01 — DesignValidator: Status Rule (dev_06)
**Goal:** Verify that when DesignValidatorAgent adds PHYSICAL DEPENDENCY notes to Seamstress section, it outputs "⚠️ תלות פיזית לא פתורה" not "✅ עיצוב אושר ללא שינויים".

```bash
python tests/baseline/scripts/run.py single \
  --case tests/baseline/test_cases/dev_06.json \
  --image tests/baseline/images/dev_06.jpg \
  --agent DesignValidatorAgent \
  --prior-run tests/baseline/results/dev_06/run_02
```

**Pass criteria:**
- Final design concept starts with "⚠️ תלות פיזית לא פתורה" or "⚠️ תוקן"
- NOT "✅ עיצוב אושר ללא שינויים" when any content was added to Seamstress notes
- `plan_validation.status_inconsistency_detected = False` in pipeline_log.json

---

### P2-02a — TrendResearcher: Garment-compatible Fabrics (dev_01, wool+vintage)
**Goal:** Fabric section should contain wool-compatible fabrics (not lace/charmeuse/chiffon).

```bash
python tests/baseline/scripts/run.py single \
  --case tests/baseline/test_cases/dev_01.json \
  --image tests/baseline/images/dev_01.jpg \
  --agent TrendResearchAgent \
  --prior-run tests/baseline/results/dev_01/run_02
```

**Pass criteria:**
- "בדים וחומרים מתאימים לסגנון" section mentions fabric compatibility with wool explicitly
- NO Chantilly lace or charmeuse in the garment-compatible fabric list (unless explained as incompatible)
- At least one fabric listed is wool-weight compatible (crepe, tweed, structured woven, velvet)

---

### P2-02b — TrendResearcher: Garment-compatible Fabrics (dev_06, sequined+glam)
**Goal:** Fabric section should reference sequined fabric constraints.

```bash
python tests/baseline/scripts/run.py single \
  --case tests/baseline/test_cases/dev_06.json \
  --image tests/baseline/images/dev_06.jpg \
  --agent TrendResearchAgent \
  --prior-run tests/baseline/results/dev_06/run_02
```

**Pass criteria:**
- Fabric section acknowledges that the original garment is sequined and notes attachment constraints
- Lists fabrics compatible with sequin overlay (lightweight additions at seam boundaries only)

---

### P2-03a — DressAnalyzer: Design Potential Questions (dev_03, floral print)
**Goal:** Section 11 includes garment-specific open questions about the red floral print.

```bash
python tests/baseline/scripts/run.py single \
  --case tests/baseline/test_cases/dev_03.json \
  --image tests/baseline/images/dev_03.jpg \
  --agent DressAnalyzerAgent \
  --prior-run tests/baseline/results/dev_03/run_02
```

**Pass criteria:**
- Section 11 (פוטנציאל עיצובי) is present in output
- Contains 2–3 questions
- At least one question references the geometric/floral print specifically (not a generic style question)
- Questions are open-ended (no imperative language, no design recommendations)

---

### P2-03b — DressAnalyzer: Design Potential Questions (dev_06, drape+sequin)
**Goal:** Section 11 includes questions about the cascading drape and sequin gradation.

```bash
python tests/baseline/scripts/run.py single \
  --case tests/baseline/test_cases/dev_06.json \
  --image tests/baseline/images/dev_06.jpg \
  --agent DressAnalyzerAgent \
  --prior-run tests/baseline/results/dev_06/run_02
```

**Pass criteria:**
- Section 11 present with 2–3 questions
- At least one question references the sequin gradation or cascading drape specifically
- Questions distinguish confirmed from inferred properties

---

### P2-04 — DesignCreator: Change_level Alignment (dev_04, radical)
**Goal:** SELECTED rationale in [EXPLORATION] explicitly justifies why the chosen direction matches `radical` change_level.

```bash
python tests/baseline/scripts/run.py single \
  --case tests/baseline/test_cases/dev_04.json \
  --image tests/baseline/images/dev_04.jpg \
  --agent DesignCreatorAgent \
  --prior-run tests/baseline/results/dev_04/run_02
```

**Pass criteria:**
- [EXPLORATION] block contains exactly 3 directions + SELECTED line
- SELECTED rationale includes explicit statement about CHANGE_LEVEL FIT (e.g. "for radical: this produces a visually unmistakable difference from the original")
- If a conservative direction is selected over a bolder one, rationale explains why
- IMAGE_PROMPT describes a visually distinctive result (not just trim-level changes)

---

### P2-05 — DesignValidator: Distinctiveness Advisory
**Goal:** When all Section 9 features are in PRESERVE, advisory note appears in Seamstress notes.

**Method:** Use dev_03's run_02 design_concept (which preserves all features except the slit).
If dev_03 already modifies a distinctive feature, use dev_01's run_02 instead.

```bash
python tests/baseline/scripts/run.py single \
  --case tests/baseline/test_cases/dev_03.json \
  --image tests/baseline/images/dev_03.jpg \
  --agent DesignValidatorAgent \
  --prior-run tests/baseline/results/dev_03/run_02
```

**Pass criteria:**
- If all Section 9 features are in PRESERVE: Seamstress notes contains "Advisory: all identified distinctive features are preserved unchanged"
- Status is NOT "✅ עיצוב אושר ללא שינויים" when advisory note was added
- `plan_validation.status_inconsistency_detected = False` (advisory note in Seamstress notes must NOT trigger inconsistency check)

---

## Evaluation Instructions

For each experiment, after running:
1. Check `pipeline_log.json` for `status_inconsistency_detected`, `design_eligible`, `run_success`
2. Read the agent's output file (e.g. `04_final_design_concept_v1.txt`) for content criteria
3. Record: pass / fail / partial for each criterion
4. If fail: note specifically which criterion failed and why

**Human evaluation required (cannot be automated):**
- P2-02: Does the fabric list feel garment-specific, or still generic?
- P2-03: Are the Section 11 questions useful to a designer, or generic?
- P2-04: Does the design feel appropriately radical, or is it still conservative?

---

## Approval Checkpoint

Do not execute any of these commands until approval is given.
Estimated total cost: **$0.37–$0.46**

After execution, compare results against Phase 1 (run_02) baselines.
Proceed to full Phase 2 pipeline run only after isolated experiments pass.
