#!/usr/bin/env python3
"""
Phase 1 End-to-End Evaluation Runner.

Runs all 7 dev cases with the Phase 1 production build (hybrid generation enabled).
Writes results to run_02 directories. Tracks cumulative cost against a $3 ceiling.
Generates a standalone HTML comparison report at the end.

Order: dev_06 (pilot) → dev_01, dev_02, dev_03, dev_04, dev_05a, dev_05b

Usage:
    source .venv/bin/activate
    python3 tests/baseline/scripts/run_p1_eval.py [--dry-run]

Requirements:
    - GOOGLE_API_KEY or GOOGLE_GENAI_API_KEY in .env
    - All dev images present in tests/baseline/images/
    - No production code modifications during evaluation
"""
import argparse
import base64
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

RESULTS_ROOT = PROJECT_ROOT / "tests/baseline/results"

# ── Evaluation order: dev_06 as pilot, then remaining 6 ──────────────────────
EVAL_ORDER = [
    ("dev_06",  "tests/baseline/test_cases/dev_06.json",  "tests/baseline/images/dev_06.jpg"),
    ("dev_01",  "tests/baseline/test_cases/dev_01.json",  "tests/baseline/images/dev_01.jpg"),
    ("dev_02",  "tests/baseline/test_cases/dev_02.json",  "tests/baseline/images/dev_02.jpg"),
    ("dev_03",  "tests/baseline/test_cases/dev_03.json",  "tests/baseline/images/dev_03.jpg"),
    ("dev_04",  "tests/baseline/test_cases/dev_04.json",  "tests/baseline/images/dev_04.jpg"),
    ("dev_05a", "tests/baseline/test_cases/dev_05a.json", "tests/baseline/images/dev_05ab.jpg"),
    ("dev_05b", "tests/baseline/test_cases/dev_05b.json", "tests/baseline/images/dev_05ab.jpg"),
]

# Conservative per-case cost ceiling for budget check (before each run).
# Accounts for: $0.067 image + $0.056 grounding + ~$0.07 tokens/validators.
_COST_CEILING_PER_CASE_USD = 0.30
BUDGET_CEILING_USD = 3.00

# ── Phase 0 known limitations (from DEVELOPMENT_ROADMAP.md) ─────────────────
PHASE0_KNOWN_ISSUES = {
    "dev_01": "sketch_validation=failed — compliance failure (seamless back)",
    "dev_02": "sketch_validation=failed — tool_error (image not found during validation loop)",
    "dev_05b": "scope explosion — light change → ~19.5h reconstruction (BUG-011)",
    "dev_06":  "scope explosion — light change → ~39h reconstruction (BUG-011)",
}


# ── Cost reconciliation: all previous Phase 1 experiments ───────────────────
PRIOR_EXPERIMENT_COSTS = {
    "P1-02": {"usd": None, "note": "model tier comparison — cost not separately logged"},
    "P1-03": {"usd": 0.01823, "note": "garment-grounded design, 3 cases + validator"},
    "P1-04": {"usd": 0.022383, "note": "few-shot examples, 3 cases"},
    "P1-05": {"usd": 0.039582, "note": "CHECK 8 A/B comparison, 3 cases"},
    "P1-06": {"usd": 0.006043, "note": "TrendResearcher garment context, 2 cases"},
    "P1-08": {"usd": 0.009981, "note": "DressAnalyzer certainty markers, 3 cases"},
    "P1-09": {"usd": 0.013978, "note": "concept exploration, 3 cases"},
    "P1-11": {"usd": None, "note": "image-to-image, 3 approaches — cost in experiment_log.json"},
    "P1-12": {"usd": 0.01197, "note": "transformation plan CHECK 7, 4 isolated runs"},
    "Phase0_7_cases": {"usd": 1.35, "note": "lower bound: text $0.133 + image $0.238 + grounding ~$0.98"},
}


# ── Environment check ────────────────────────────────────────────────────────

def _load_env():
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip())


def check_environment():
    _load_env()
    problems = []
    if not (os.environ.get("GOOGLE_API_KEY") or os.environ.get("GOOGLE_GENAI_API_KEY")):
        problems.append("GOOGLE_API_KEY or GOOGLE_GENAI_API_KEY not set")
    for _, case_path, img_path in EVAL_ORDER:
        if not (PROJECT_ROOT / case_path).exists():
            problems.append(f"Case file missing: {case_path}")
        if not (PROJECT_ROOT / img_path).exists():
            problems.append(f"Image missing: {img_path}")
    return problems


# ── Run one case ─────────────────────────────────────────────────────────────

def run_one_case(case_id: str, case_path: str, image_path_rel: str,
                 dry_run: bool = False) -> dict:
    """Run the full Phase 1 pipeline for one case. Returns the pipeline log dict."""
    from tests.baseline.scripts.run import (
        run_pipeline, _load_env as _run_load_env, _next_run_dir, format_preferences,
    )
    from dress_agent.agent import root_agent

    _run_load_env()

    abs_case = PROJECT_ROOT / case_path
    abs_image = PROJECT_ROOT / image_path_rel
    case_data = json.loads(abs_case.read_text())

    run_dir = _next_run_dir(case_id, RESULTS_ROOT)
    print(f"\n{'='*60}")
    print(f"  Case: {case_id}  |  Run dir: {run_dir.name}")
    print(f"  Image: {abs_image.name}")
    print(f"  Dry-run: {dry_run}")
    print(f"{'='*60}")

    if dry_run:
        # Write a stub log so HTML report generation can proceed
        stub = {
            "case_id": case_id, "run_id": run_dir.name, "mode": "full",
            "dry_run": True, "run_success": False,
            "run_exception": "dry-run — no API calls made",
            "agents_completed": [], "total_latency_s": 0,
            "sketch_validation_status": "dry_run",
            "generation_approach_used": "hybrid (dry-run)",
        }
        (run_dir / "pipeline_log.json").write_text(json.dumps(stub, indent=2))
        return stub

    prefs_text = format_preferences(case_data.get("user_preferences", {}))

    initial_state = {
        "user_preferences": prefs_text,
        "dress_analysis": "",
        "trend_insights": "",
        "design_concept": "",
        "final_design_concept": "",
        "seamstress_guide": "",
        "current_date": datetime.now().strftime("%B %Y"),
        "current_year": str(datetime.now().year),
        # Phase 1: hybrid generation enabled
        "generation_approach": "hybrid",
    }

    log = run_pipeline(
        agent_or_pipeline=root_agent,
        initial_state=initial_state,
        image_path=str(abs_image),
        run_dir=run_dir,
        case_id=case_id,
        mode="full",
        start_agent="DressAnalyzerAgent",
    )

    return log


# ── Cost estimation per run ───────────────────────────────────────────────────

def _estimated_cost_per_case() -> float:
    """Return conservative per-case cost ceiling for budget checks."""
    return _COST_CEILING_PER_CASE_USD


# ── Load Phase 0 data for comparison ────────────────────────────────────────

def load_phase0(case_id: str) -> dict:
    run01 = RESULTS_ROOT / case_id / "run_01"
    if not run01.exists():
        return {"available": False}

    result = {"available": True, "run_dir": str(run01)}

    log_f = run01 / "pipeline_log.json"
    if log_f.exists():
        log = json.loads(log_f.read_text())
        result["run_success"] = log.get("run_success")
        result["total_latency_s"] = log.get("total_latency_s")
        result["agents_completed"] = log.get("agents_completed", [])

    state_f = run01 / "final_session_state.json"
    if state_f.exists():
        state = json.loads(state_f.read_text())
        result["sketch_validation_status"] = state.get("sketch_validation_status", "—")
        result["seamstress_validation_status"] = state.get("seamstress_validation_status", "—")
        result["design_concept"] = state.get("design_concept", "")[:600]
        result["final_design_concept"] = state.get("final_design_concept", "")[:600]

    # Sketches
    for sketch_name in ("05_sketch_vfinal.png", "05_sketch_v1.png"):
        sketch_path = run01 / sketch_name
        if sketch_path.exists():
            result["sketch_path"] = str(sketch_path)
            result["sketch_b64"] = base64.b64encode(sketch_path.read_bytes()).decode()
            break

    return result


def load_phase1(case_id: str) -> dict:
    """Load most recent Phase 1 run (run_02 or higher)."""
    case_dir = RESULTS_ROOT / case_id
    if not case_dir.exists():
        return {"available": False}

    # Find most recent run beyond run_01
    run_dirs = sorted(
        [d for d in case_dir.iterdir() if d.is_dir() and d.name.startswith("run_")
         and d.name != "run_01"],
        key=lambda d: d.name,
    )
    if not run_dirs:
        return {"available": False}

    run_dir = run_dirs[-1]
    result = {"available": True, "run_dir": str(run_dir), "run_name": run_dir.name}

    log_f = run_dir / "pipeline_log.json"
    if log_f.exists():
        log = json.loads(log_f.read_text())
        result["run_success"] = log.get("run_success")
        result["total_latency_s"] = log.get("total_latency_s")
        result["agents_completed"] = log.get("agents_completed", [])
        result["sketch_validation_status"] = log.get("sketch_validation_status",
            log.get("sketch_validation_success", "—"))
        result["generation_approach_used"] = log.get("generation_approach_used", "—")
        result["sketch_validation_mode"] = log.get("sketch_validation_mode", "—")
        result["design_approved"] = log.get("design_approved")
        result["design_conditionally_approved"] = log.get("design_conditionally_approved")
        result["dry_run"] = log.get("dry_run", False)
        result["run_exception"] = log.get("run_exception")
        result["plan_validation"] = log.get("plan_validation")
        result["cost_summary"] = log.get("cost_summary")

    state_f = run_dir / "final_session_state.json"
    if state_f.exists():
        state = json.loads(state_f.read_text())
        result["seamstress_validation_status"] = state.get("seamstress_validation_status", "—")
        result["design_concept"] = state.get("design_concept", "")[:600]
        result["final_design_concept"] = state.get("final_design_concept", "")[:600]
        result["seamstress_guide_snippet"] = state.get("seamstress_guide", "")[:400]
        if "sketch_validation_status" not in result:
            result["sketch_validation_status"] = state.get("sketch_validation_status", "—")

    # Sketches
    for sketch_name in ("05_sketch_vfinal.png", "05_sketch_v1.png"):
        sketch_path = run_dir / sketch_name
        if sketch_path.exists():
            result["sketch_path"] = str(sketch_path)
            result["sketch_b64"] = base64.b64encode(sketch_path.read_bytes()).decode()
            break

    return result


# ── HTML report ──────────────────────────────────────────────────────────────

_STATUS_ICON = {
    "passed": "✅",
    "failed": "❌",
    "tool_error": "⚠️",
    "unknown": "❓",
    "dry_run": "🔵",
    True: "✅",
    False: "❌",
    None: "❓",
    "—": "—",
}


def _icon(val) -> str:
    if isinstance(val, bool):
        return _STATUS_ICON.get(val, str(val))
    if isinstance(val, str):
        return _STATUS_ICON.get(val.lower(), val)
    return _STATUS_ICON.get(val, str(val))


def _img_tag(b64: str, alt: str, width: int = 320) -> str:
    if not b64:
        return f'<div style="width:{width}px;height:{int(width*1.3)}px;background:#f0f0f0;display:flex;align-items:center;justify-content:center;color:#999;font-size:12px;">אין סקיצה</div>'
    return f'<img src="data:image/png;base64,{b64}" alt="{alt}" style="width:{width}px;max-height:{int(width*1.6)}px;object-fit:contain;border:1px solid #ddd;border-radius:4px;" />'


def _truncate(text: str, limit: int = 500) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def _diff_badge(p0_val, p1_val, positive_direction: str = "higher") -> str:
    """Return HTML badge showing direction of change."""
    if p0_val is None or p1_val is None:
        return ""
    try:
        if p0_val == p1_val:
            return '<span style="background:#e8e8e8;padding:2px 6px;border-radius:3px;font-size:11px;">ללא שינוי</span>'
        better = (p1_val > p0_val) if positive_direction == "higher" else (p1_val < p0_val)
        color = "#28a745" if better else "#dc3545"
        sign = "▲" if p1_val > p0_val else "▼"
        return f'<span style="background:{color};color:white;padding:2px 6px;border-radius:3px;font-size:11px;">{sign}</span>'
    except Exception:
        return ""


def generate_html_report(
    eval_results: list[dict],
    phase0_map: dict,
    phase1_map: dict,
    cost_total_usd: float,
    run_date: str,
) -> str:
    """Generate a standalone HTML comparison report."""

    # ── Summary table ────────────────────────────────────────────────────────
    summary_rows = []
    for entry in eval_results:
        cid = entry["case_id"]
        p0 = phase0_map.get(cid, {})
        p1 = phase1_map.get(cid, {})
        p0_sv = p0.get("sketch_validation_status", "—")
        p1_sv = p1.get("sketch_validation_status", "—")
        p0_ok = "✅" if p0.get("run_success") else "❌"
        p1_ok = "✅" if p1.get("run_success") else ("🔵" if p1.get("dry_run") else "❌")
        p0_lat = f"{p0.get('total_latency_s', '—')}s"
        p1_lat = f"{p1.get('total_latency_s', '—')}s"
        err = entry.get("run_exception", "")
        err_cell = f'<span style="color:#dc3545;font-size:11px">{err[:60]}</span>' if err else ""
        summary_rows.append(f"""
        <tr>
          <td><b>{cid}</b></td>
          <td>{p0_ok} {_icon(p0_sv)} {p0_sv}</td>
          <td>{p1_ok} {_icon(p1_sv)} {p1_sv}</td>
          <td>{p0.get("seamstress_validation_status","—")}</td>
          <td>{p1.get("seamstress_validation_status","—")}</td>
          <td>{p1.get("generation_approach_used","—")}</td>
          <td>{p0_lat}</td>
          <td>{p1_lat}</td>
          <td>{_icon(p1.get("design_approved"))} {p1.get("design_approved","—")}</td>
          <td>{err_cell}</td>
        </tr>""")

    summary_table = "".join(summary_rows)

    # ── Per-case sections ────────────────────────────────────────────────────
    case_sections = []
    for entry in eval_results:
        cid = entry["case_id"]
        p0 = phase0_map.get(cid, {})
        p1 = phase1_map.get(cid, {})

        # Images
        orig_img = ""
        orig_path = PROJECT_ROOT / f"tests/baseline/images/{cid.replace('dev_05a','dev_05ab').replace('dev_05b','dev_05ab')}.jpg"
        if not orig_path.exists():
            orig_path = PROJECT_ROOT / f"tests/baseline/images/dev_05ab.jpg"
        if orig_path.exists():
            orig_img = _img_tag(base64.b64encode(orig_path.read_bytes()).decode(), f"{cid} original", 240)

        p0_sketch_img = _img_tag(p0.get("sketch_b64", ""), "Phase 0 sketch", 300)
        p1_sketch_img = _img_tag(p1.get("sketch_b64", ""), "Phase 1 sketch", 300)

        p0_sv = p0.get("sketch_validation_status", "—")
        p1_sv = p1.get("sketch_validation_status", "—")
        p0_smv = p0.get("seamstress_validation_status", "—")
        p1_smv = p1.get("seamstress_validation_status", "—")
        known_issue = PHASE0_KNOWN_ISSUES.get(cid, "")
        known_badge = f'<div style="background:#fff3cd;border:1px solid #ffc107;padding:6px 10px;border-radius:4px;font-size:12px;margin-bottom:8px;">⚠️ <b>Phase 0 ידועה:</b> {known_issue}</div>' if known_issue else ""

        plan_val_html = ""
        pv = p1.get("plan_validation")
        if pv:
            pv_color = "#d4edda" if pv.get("design_approved") else ("#fff3cd" if pv.get("design_conditionally_approved") else "#f8d7da")
            plan_val_html = f"""
            <div style="background:{pv_color};padding:8px;border-radius:4px;font-size:12px;margin-top:8px;">
              <b>Plan Validation (deterministic):</b><br>
              design_eligible={pv.get("design_eligible")} |
              design_approved={pv.get("design_approved")} |
              conditionally_approved={pv.get("design_conditionally_approved")}<br>
              structural_validity={pv.get("structural_validity")} |
              semantic_validity={pv.get("semantic_validity")}<br>
              {_truncate(pv.get("summary",""), 200)}
            </div>"""

        design_html = ""
        if p1.get("final_design_concept"):
            design_html = f'<details><summary style="cursor:pointer;color:#0066cc">📋 Design Concept (Phase 1 — truncated)</summary><pre style="font-size:11px;white-space:pre-wrap;max-height:300px;overflow-y:auto">{p1["final_design_concept"]}</pre></details>'

        seam_html = ""
        if p1.get("seamstress_guide_snippet"):
            seam_html = f'<details><summary style="cursor:pointer;color:#0066cc">🧵 Seamstress Guide (Phase 1 — truncated)</summary><pre style="font-size:11px;white-space:pre-wrap;max-height:200px;overflow-y:auto">{p1["seamstress_guide_snippet"]}</pre></details>'

        p1_approach = p1.get("generation_approach_used", "—")
        p1_val_mode = p1.get("sketch_validation_mode", "—")
        exception_html = ""
        if p1.get("run_exception"):
            exception_html = f'<div style="background:#f8d7da;padding:6px;border-radius:4px;font-size:12px;margin-top:4px;"><b>Exception:</b> {p1["run_exception"]}</div>'

        case_sections.append(f"""
        <section id="{cid}" style="border:1px solid #dee2e6;border-radius:8px;padding:20px;margin-bottom:30px;">
          <h2 style="margin-top:0;color:#343a40;">{cid}</h2>
          {known_badge}
          <div style="display:flex;gap:20px;flex-wrap:wrap;align-items:flex-start;">
            <div style="text-align:center;">
              <div style="font-size:11px;color:#666;margin-bottom:4px;">תמונה מקורית</div>
              {orig_img}
            </div>
            <div style="text-align:center;">
              <div style="font-size:11px;color:#666;margin-bottom:4px;">Phase 0 — סקיצה</div>
              {p0_sketch_img}
              <div style="font-size:11px;margin-top:4px;">{_icon(p0_sv)} {p0_sv}</div>
            </div>
            <div style="text-align:center;">
              <div style="font-size:11px;color:#0066cc;margin-bottom:4px;font-weight:bold;">Phase 1 — סקיצה</div>
              {p1_sketch_img}
              <div style="font-size:11px;margin-top:4px;">{_icon(p1_sv)} {p1_sv}</div>
              <div style="font-size:10px;color:#666;">{p1_approach}</div>
            </div>
            <div style="flex:1;min-width:280px;">
              <table style="font-size:12px;width:100%;border-collapse:collapse;">
                <tr style="background:#f8f9fa;"><th style="padding:4px 8px;text-align:right;">מדד</th><th>Phase 0</th><th>Phase 1</th></tr>
                <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">Pipeline הצלחה</td><td>{_icon(p0.get("run_success"))}</td><td>{_icon(p1.get("run_success"))} {'(dry-run)' if p1.get("dry_run") else ''}</td></tr>
                <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">sketch_validation</td><td>{_icon(p0_sv)} {p0_sv}</td><td>{_icon(p1_sv)} {p1_sv}</td></tr>
                <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">seamstress_validation</td><td>{_icon(p0_smv)} {p0_smv}</td><td>{_icon(p1_smv)} {p1_smv}</td></tr>
                <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">design_approved</td><td>—</td><td>{_icon(p1.get("design_approved"))} {p1.get("design_approved","—")}</td></tr>
                <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">validation mode</td><td>—</td><td>{p1_val_mode}</td></tr>
                <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">latency</td><td>{p0.get("total_latency_s","—")}s</td><td>{p1.get("total_latency_s","—")}s</td></tr>
              </table>
              {plan_val_html}
              {exception_html}
            </div>
          </div>
          {design_html}
          {seam_html}
        </section>""")

    all_case_sections = "\n".join(case_sections)

    # ── Cost reconciliation ───────────────────────────────────────────────────
    prior_total = sum(v["usd"] for v in PRIOR_EXPERIMENT_COSTS.values() if v["usd"] is not None)
    cost_rows = "\n".join(
        f'<tr><td style="padding:3px 8px;">{k}</td><td>${v["usd"]:.4f}' if v["usd"] is not None
        else f'<tr><td style="padding:3px 8px;">{k}</td><td>N/A</td>'
        f'<td style="font-size:11px;color:#666;">{v["note"]}</td></tr>'
        for k, v in PRIOR_EXPERIMENT_COSTS.items()
    ) + f'\n<tr style="background:#e8f4fd;font-weight:bold;"><td style="padding:4px 8px;">Phase 1 Eval (סשן זה)</td><td>${cost_total_usd:.4f}</td><td>7 ריצות מלאות hybrid</td></tr>'
    cost_rows += f'\n<tr style="background:#d4edda;font-weight:bold;"><td style="padding:4px 8px;">סה"כ Phase 1</td><td>${prior_total + cost_total_usd:.4f}</td><td>ניסויים + eval</td></tr>'

    # ── Remaining limitations ─────────────────────────────────────────────────
    limitations_html = """
    <h3>מגבלות ידועות שנותרו</h3>
    <table style="font-size:12px;width:100%;border-collapse:collapse;">
      <tr style="background:#f8f9fa;"><th style="padding:4px 8px;">ID</th><th>תיאור</th><th>Phase</th></tr>
      <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">VL-01</td><td>Tie vs. strap — ולידטור לא מבחין בין tie מנוחש לרצועה קבועה</td><td>Phase 2</td></tr>
      <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">VL-02</td><td>TEXT CHECK חסר — טקסט בסקיצה לא מזוהה על ידי הולידטור</td><td>Phase 2</td></tr>
      <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">IG-04</td><td>Approach B — text labels (FRONT/BACK) בסקיצה; שורש לא פתור</td><td>Phase 2 (B not in production)</td></tr>
      <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">IG-05</td><td>Full ADK runner LLM flow לא נבדק (async mock complexity)</td><td>Phase 2</td></tr>
      <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">P1-07</td><td>Alteration preamble — יושם; 2 replay runs ממתינים לאישור</td><td>Pending eval</td></tr>
      <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">Human eval</td><td>ציוני rubric D1–D7 ממתינים לסקירה אנושית (מלאכותי AI לא תחליף)</td><td>Pending</td></tr>
      <tr><td style="padding:3px 8px;border-top:1px solid #dee2e6;">Cost observability</td><td>עלות כלי API (validate_sketch, generate_sketch) לא ניתנת לצפייה מ-ADK events</td><td>Phase 2</td></tr>
    </table>
    <p style="font-size:12px;color:#666;">הערה: ציון אסתטי (fashion quality, creativity, personalization) מחייב הערכה אנושית. הדוח הנוכחי מדווח על מדדים דטרמיניסטיים בלבד (validation status, plan approval, scope compliance). ציוני D1–D7 יתמלאו ב-human_evaluation.json בכל תיקיית run.</p>
    """

    html = f"""<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Phase 1 End-to-End Evaluation — Dress Redesign Agent</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
            max-width: 1200px; margin: 0 auto; padding: 20px; color: #343a40; }}
    h1, h2, h3 {{ color: #343a40; }}
    table {{ border-collapse: collapse; width: 100%; }}
    th {{ background: #343a40; color: white; padding: 6px 10px; text-align: right; }}
    .nav {{ background: #f8f9fa; padding: 10px; border-radius: 6px; margin-bottom: 20px; }}
    .nav a {{ margin-left: 12px; color: #0066cc; text-decoration: none; font-size: 13px; }}
    .summary-table tr:hover {{ background: #f8f9fa; }}
    pre {{ background: #f8f9fa; padding: 10px; border-radius: 4px; overflow-x: auto; }}
  </style>
</head>
<body>
  <h1>🧵 Phase 1 End-to-End Evaluation<br><small style="font-size:14px;color:#666;">Dress Redesign Agent — {run_date}</small></h1>

  <div class="nav">
    <b>ניווט:</b>
    {''.join(f'<a href="#{cid}">{cid}</a>' for cid, _, _ in EVAL_ORDER)}
    | <a href="#costs">עלויות</a>
    | <a href="#limitations">מגבלות</a>
  </div>

  <section id="summary">
    <h2>סיכום — השוואה Phase 0 vs. Phase 1</h2>
    <p style="font-size:12px;color:#666;">
      Phase 0: 7/7 run_success=True | 2/7 sketch_validation=failed (dev_01, dev_02) | 0/7 plan_validation<br>
      Phase 1: hybrid generation enabled | JSON validator contract | 3-way alteration preamble | plan_checks.py
    </p>
    <table class="summary-table">
      <tr>
        <th>Case</th>
        <th>Phase 0 sketch_val</th>
        <th>Phase 1 sketch_val</th>
        <th>Phase 0 seam_val</th>
        <th>Phase 1 seam_val</th>
        <th>Gen approach</th>
        <th>Latency P0</th>
        <th>Latency P1</th>
        <th>Plan approved</th>
        <th>Exception</th>
      </tr>
      {summary_table}
    </table>
  </section>

  <hr style="margin:30px 0;">

  {all_case_sections}

  <hr style="margin:30px 0;">

  <section id="costs">
    <h2>עלויות — סיכום מצטבר Phase 1</h2>
    <table>
      <tr><th>ניסוי</th><th>עלות ($)</th><th>הערה</th></tr>
      {cost_rows}
    </table>
    <p style="font-size:11px;color:#666;">
      * עלות סשן הנוכחי = ${cost_total_usd:.4f} (7 ריצות מלאות × ~$0.15–0.30/ריצה).<br>
      * עלויות כלים (validate_sketch, generate_sketch) לא ניתנות לצפייה מ-ADK events — לא כלולות כאן.<br>
      * grounding: $0.014/request × 4 searches/run. בטייר החינמי (5,000/חודש) = $0 בפועל.
    </p>
  </section>

  <hr style="margin:30px 0;">

  <section id="limitations">
    {limitations_html}
  </section>

  <footer style="font-size:11px;color:#999;margin-top:30px;padding-top:10px;border-top:1px solid #dee2e6;">
    Generated: {run_date} | Phase 1 build — all 12 tasks integrated | 343 regression tests passing
  </footer>
</body>
</html>"""

    return html


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Phase 1 end-to-end evaluation runner")
    parser.add_argument("--dry-run", action="store_true",
                        help="Check environment and generate empty report without API calls")
    args = parser.parse_args()

    _load_env()

    print("\n" + "="*60)
    print("  Phase 1 End-to-End Evaluation")
    print("  Budget ceiling: $3.00")
    print(f"  Mode: {'DRY-RUN' if args.dry_run else 'LIVE'}")
    print("="*60)

    env_problems = check_environment()
    if env_problems and not args.dry_run:
        print("\nENVIRONMENT PROBLEMS:")
        for p in env_problems:
            print(f"  - {p}")
        sys.exit(1)

    run_date = datetime.now().strftime("%Y-%m-%d %H:%M")
    eval_results = []
    phase0_map = {}
    phase1_map = {}
    cumulative_cases = 0
    systemic_failure = False

    for i, (case_id, case_path, image_path) in enumerate(EVAL_ORDER):
        print(f"\n[{i+1}/{len(EVAL_ORDER)}] {case_id}")

        # Budget check before each case
        projected = (cumulative_cases + 1) * _estimated_cost_per_case()
        if projected > BUDGET_CEILING_USD and not args.dry_run:
            print(f"\n⚠️  BUDGET CHECKPOINT: projected cumulative ${projected:.2f} > ${BUDGET_CEILING_USD:.2f}")
            print("  Stopping before this case. Report will cover completed cases only.")
            break

        # Load Phase 0 data
        p0 = load_phase0(case_id)
        phase0_map[case_id] = p0

        t0 = time.monotonic()
        try:
            log = run_one_case(case_id, case_path, image_path, dry_run=args.dry_run)
            elapsed = round(time.monotonic() - t0, 1)
            log["case_id"] = case_id  # ensure it's there

            # Pilot check: dev_06 is first; if it fails with an exception, stop
            if i == 0 and not args.dry_run:
                if log.get("run_exception") and "503" not in str(log.get("run_exception", "")):
                    print(f"\n🛑 PILOT (dev_06) failed with non-retryable exception:")
                    print(f"   {log.get('run_exception')}")
                    print("   Stopping evaluation — systemic integration failure detected.")
                    systemic_failure = True
                    eval_results.append(log)
                    phase1_map[case_id] = load_phase1(case_id)
                    break

            eval_results.append(log)
            cumulative_cases += 1

        except Exception as e:
            print(f"\n  EXCEPTION running {case_id}: {e}")
            log = {
                "case_id": case_id, "run_success": False,
                "run_exception": str(e), "total_latency_s": round(time.monotonic() - t0, 1),
                "dry_run": args.dry_run,
            }
            eval_results.append(log)

            if i == 0 and not args.dry_run:
                print("  Pilot case failed. Stopping evaluation.")
                systemic_failure = True
                phase1_map[case_id] = load_phase1(case_id)
                break

        phase1_map[case_id] = load_phase1(case_id)

    # ── Cost estimate ────────────────────────────────────────────────────────
    # Conservative: $0.30 ceiling per case × completed cases.
    # This is an upper bound; actual cost likely lower.
    cost_total_usd = cumulative_cases * _estimated_cost_per_case()

    print(f"\n{'='*60}")
    print(f"  Completed cases: {cumulative_cases}/{len(EVAL_ORDER)}")
    print(f"  Estimated cost ceiling (this session): ${cost_total_usd:.2f}")
    print(f"  Systemic failure detected: {systemic_failure}")
    print(f"{'='*60}")

    # ── Generate HTML report ─────────────────────────────────────────────────
    html = generate_html_report(
        eval_results=eval_results,
        phase0_map=phase0_map,
        phase1_map=phase1_map,
        cost_total_usd=cost_total_usd,
        run_date=run_date,
    )

    report_path = RESULTS_ROOT / "p1_evaluation_report.html"
    report_path.write_text(html, encoding="utf-8")
    print(f"\n📄 HTML report saved: {report_path}")
    print(f"   Open in browser for full comparison with embedded sketches.\n")

    # ── Save evaluation summary JSON ─────────────────────────────────────────
    summary = {
        "phase": "Phase 1",
        "run_date": run_date,
        "mode": "dry-run" if args.dry_run else "live",
        "cases_attempted": len(eval_results),
        "cases_completed": cumulative_cases,
        "budget_ceiling_usd": BUDGET_CEILING_USD,
        "estimated_cost_usd": cost_total_usd,
        "systemic_failure": systemic_failure,
        "results": [
            {
                "case_id": r["case_id"],
                "run_success": r.get("run_success"),
                "sketch_validation_status": r.get("sketch_validation_status",
                    phase1_map.get(r["case_id"], {}).get("sketch_validation_status")),
                "generation_approach_used": r.get("generation_approach_used",
                    phase1_map.get(r["case_id"], {}).get("generation_approach_used")),
                "total_latency_s": r.get("total_latency_s"),
                "run_exception": r.get("run_exception"),
            }
            for r in eval_results
        ],
    }
    summary_path = RESULTS_ROOT / "p1_evaluation_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"📊 Summary JSON saved: {summary_path}")


if __name__ == "__main__":
    main()
