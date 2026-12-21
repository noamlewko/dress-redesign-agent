# Known Limitations — Phase 0 Baseline

These are limitations of the Phase 0 measurement infrastructure.
They are **not bugs in the production pipeline** — they are constraints on what
Phase 0 can observe or reproduce without modifying production code.

---

## LIMIT-001 — Replay state is reconstructed from final state, not from agent-boundary snapshots

**Affects:** `replay` mode and `single` mode in `run.py`

**What we do:** When replaying from agent N, we load `final_session_state.json`
(written at the end of the full pipeline run) and remove all keys belonging to
agent N and later agents. The remaining keys are injected as the starting state.

**The limitation:** `final_session_state.json` reflects state **after all agents
have run**, not state **at each agent boundary**. This means:

1. **Multiple validation attempts are collapsed.** If DesignValidatorAgent
   rejected the first design and the DesignCreatorAgent produced a second,
   `final_design_concept` in the final state is the second (approved) version.
   The first rejected version is saved to disk (`03_design_concept_v1.txt`) but
   is not in `final_session_state.json`. Replaying from DesignValidatorAgent
   will start with the **final approved design**, not the original first attempt.

2. **Any late-stage state mutation would be invisible.** If an agent at step 7
   modified a key originally set by an agent at step 2 (which no current agent
   does), the reconstructed boundary state would reflect the step-7 mutation,
   not the step-2 original. Currently safe because agents only write their own
   keys (see `AGENT_STATE_WRITES` in run.py), but fragile as the pipeline evolves.

3. **The state is correct for all keys we know about.** `AGENT_STATE_WRITES`
   lists every key each agent writes. The load-then-remove approach is correct
   as long as this mapping is complete. If a future agent writes an undocumented
   key, it will silently persist into replay state.

**The ideal alternative (not implemented in Phase 0):**
Save a state snapshot after every agent completes, e.g.:
```
run_01/
  state_after_01_trend_researcher.json
  state_after_02_dress_analyzer.json
  ...
  state_after_08_seamstress_validator.json
```
This would give exact agent-boundary state with no reconstruction needed.
Implementing this requires an ADK `after_agent_callback` or wrapping each
sub-agent — both would modify production behavior and are therefore deferred
to Phase 1.

**Impact on Phase 0:** None. All Phase 0 baseline runs use `full` mode
(no reconstruction). This limitation only affects Phase 1+ replay runs.

**Impact on Phase 1+ replay runs:** When replaying from an agent to test a
modified version, the starting state is the "final successful state" of upstream
agents, not the state as it was before any validation iteration. For most cases
this is equivalent; for cases where an upstream agent went through multiple
attempts before being accepted, the replay starts from the accepted version
rather than the initial attempt. This is documented in `pipeline_log.json`
under `validation_attempts`.

---

## LIMIT-002 — Direct API tool calls are not observable from ADK events

**Affects:** Cost measurement for all runs.

**What is unobservable:**
- `generate_dress_sketch` (imagen_tool.py) — calls `genai.Client()` directly
- `validate_sketch` (validate_sketch_tool.py) — calls `genai.Client()` directly
- `validate_seamstress_guide` (validate_seamstress_tool.py) — calls `genai.Client()` directly

ADK events only carry `usage_metadata` on `LlmResponse` events from agents.
Tool calls that make their own API calls produce no ADK events with token counts.

**Result:** `RunCapture.build_cost_report()` always sets `has_unknowns=True`
when any tool call was observed. The measured cost section of `pipeline_log.json`
will always be a partial figure.

**What is observable from ADK:** The number of tool call attempts (how many times
each tool was invoked), which is recorded in `pipeline_log.json`.

**The ideal alternative:** Instrument the tool functions to return token usage
in their return value, so the calling agent can record it. Requires modifying
tool code — deferred to Phase 1.

---

## LIMIT-003 — SequentialAgent is deprecated in ADK 2.3.0

**Affects:** All pipeline runs.

The production pipeline uses `SequentialAgent`, which ADK 2.3.0 marks as
deprecated. It still works but may be removed in a future ADK version.

No action in Phase 0. Documented in system_state_v1.json.

---

## LIMIT-004 — Model alias routing cannot be verified offline

**Affects:** All cost estimates.

`gemini-flash-lite-latest` resolves to an actual model at API call time.
The resolved model name may appear in raw API response metadata, but ADK
does not surface it in a stable way in version 2.3.0. We cannot determine
routing without making a live API call.

The cost range for the alias is $0.10–$0.30 per 1M input tokens (3× spread).
All cost estimates in `pipeline_log.json` will reflect this uncertainty.

---

## LIMIT-005 — Google Search grounding billing unit is unverified

**Affects:** Grounding cost reporting.

The confirmed rate is $35.00 per 1,000 grounding requests. What is **not
confirmed** is whether one ADK `google_search` tool invocation = one billing
"request." The billing unit definition (per tool call vs. per model call vs.
per session) is not stated explicitly in Google's pricing documentation.

Actual grounding charges should be verified in the Google Cloud billing console
after the first run.
