"""
CA-01 Compositional Awareness — experiment runner.

Runs matched control/candidate pairs for DressAnalyzerAgent and DesignCreatorAgent.
State is isolated: no historical design_concept, validation outputs or sketch state leaks
into either group. TrendResearcher runs once per case and is shared between groups.

Run order per case:
  run_{N}   TrendResearcher (shared — baseline prompt, existing dress_analysis prior-run)
  run_{N+1} DressAnalyzer CONTROL  (main-branch instruction, 11 sections)
  run_{N+2} DressAnalyzer CANDIDATE (CA-01 instruction, 11 + Section 12)
  run_{N+3} DesignCreator CONTROL  (main-branch instruction, fresh dress_analysis_control)
  run_{N+4} DesignCreator CANDIDATE (CA-01 instruction, fresh dress_analysis_candidate)

Usage:
  python3 tests/baseline/scripts/run_ca01.py --cases dev_03 dev_01 dev_06 [--dry-run] [--no-confirm] [--check-only]
  python3 tests/baseline/scripts/run_ca01.py --cases dev_03 --dry-run

Do NOT run this script until the user approves execution.
"""
import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import textwrap
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

RESULTS_DIR = PROJECT_ROOT / "tests" / "baseline" / "results"
CASES_DIR   = PROJECT_ROOT / "tests" / "baseline" / "test_cases"
IMAGES_DIR  = PROJECT_ROOT / "tests" / "baseline" / "images"

# Downstream state keys that must never be present in either group's input state.
DOWNSTREAM_KEYS = {
    "design_concept", "design_concept_with_exploration",
    "final_design_concept", "sketch_path", "image_generation_status",
    "generation_approach_used", "back_view_status",
    "sketch_validation", "sketch_validation_status", "sketch_validation_mode",
    "seamstress_guide", "seamstress_validation", "seamstress_validation_status",
    # DR-01 / CA-01 experiment keys — must not carry forward
    "dr01_control_concept", "dr01_candidate_concept",
    "ca01_control_analysis", "ca01_candidate_analysis",
}

# Prior runs that supply dress_analysis + trend_insights for TrendResearcher input.
# These runs pre-date CA-01 and contain main-baseline dress_analysis (11 sections).
TREND_PRIOR_RUNS = {
    "dev_01": "tests/baseline/results/dev_01/run_19",
    "dev_03": "tests/baseline/results/dev_03/run_32",
    "dev_06": "tests/baseline/results/dev_06/run_19",
}

GEMINI_PRICING = {
    "input_per_1m":  0.30,
    "output_per_1m": 2.50,
}

MODEL = "gemini-2.5-flash"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_env():
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip())


def _hash_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _estimate_cost(input_tokens: int, output_tokens: int) -> float:
    return (input_tokens / 1_000_000 * GEMINI_PRICING["input_per_1m"]
            + output_tokens / 1_000_000 * GEMINI_PRICING["output_per_1m"])


def _next_run_dir(case_id: str) -> Path:
    case_dir = RESULTS_DIR / case_id
    existing = [int(p.name.replace("run_", ""))
                for p in case_dir.iterdir()
                if p.is_dir() and p.name.startswith("run_")]
    next_n = max(existing) + 1 if existing else 1
    return case_dir / f"run_{next_n}"


def _extract_instruction(py_source: str) -> str:
    """Extract the instruction=''' string from agent Python source."""
    match = re.search(r'instruction="""(.*?)"""', py_source, re.DOTALL)
    if match:
        return match.group(1)
    match = re.search(r"instruction='''(.*?)'''", py_source, re.DOTALL)
    if match:
        return match.group(1)
    raise ValueError("Could not find instruction string in agent source")


def _read_main_instruction(agent_rel_path: str) -> str:
    """Read main-branch instruction for an agent file."""
    result = subprocess.run(
        ["git", "show", f"main:{agent_rel_path}"],
        capture_output=True, text=True, cwd=str(PROJECT_ROOT),
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Cannot read main branch {agent_rel_path}: {result.stderr.strip()}"
        )
    return _extract_instruction(result.stdout)


def _format_preferences(prefs: dict) -> str:
    exposure_full = {
        "minimal": "minimal — covered and elegant",
        "moderate": "moderate — some skin",
        "bold": "bold — I love skin exposure",
    }
    skin = prefs.get("skin_exposure", "")
    color = prefs.get("color", "keep original")
    return (
        f"Style: {prefs.get('style', '')}\n"
        f"Change level: {prefs.get('change_level', '')}\n"
        f"Age: {prefs.get('age', '')}\n"
        f"Length: {prefs.get('length', '')}\n"
        f"Occasion: {prefs.get('occasion', '')}\n"
        f"Skin exposure preference: {exposure_full.get(skin, skin)}\n"
        f"Zipper location: {prefs.get('zipper_location', 'unknown')}\n"
        f"Color: {'keep original color' if color == 'keep original' else f'change color to: {color}'}"
    )


def _save_run(run_dir: Path, state: dict, metadata: dict, text_key: str, text_prefix: str) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    state_path = run_dir / "final_session_state.json"
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2))
    meta_path = run_dir / "ca01_metadata.json"
    meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2))
    if text_key in state and state[text_key]:
        text_path = run_dir / f"{text_prefix}_v1.txt"
        text_path.write_text(state[text_key], encoding="utf-8")


def _build_isolated_creator_state(
    dress_analysis: str,
    trend_insights: str,
    user_preferences: str,
    image_path: str,
) -> dict:
    """Build the DesignCreator input state with only required keys — no downstream leakage."""
    now = datetime.now()
    return {
        "dress_analysis": dress_analysis,
        "trend_insights": trend_insights,
        "user_preferences": user_preferences,
        "current_date": now.strftime("%B %Y"),
        "current_year": str(now.year),
        "original_image_path": image_path,
    }


# ---------------------------------------------------------------------------
# Gemini API calls (direct, no ADK)
# ---------------------------------------------------------------------------

def _call_gemini_multimodal(instruction: str, image_path: Path, dry_run: bool) -> dict:
    """Call Gemini with garment image for DressAnalyzer."""
    if dry_run:
        return {
            "text": "[DRY RUN — no API call made]",
            "model_version": "dry-run",
            "input_tokens": 0, "output_tokens": 0,
            "cost": 0.0, "latency_s": 0.0,
        }
    from google import genai
    from google.genai import types

    _load_env()
    api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GOOGLE_GENAI_API_KEY")
    client = genai.Client(api_key=api_key)

    img_bytes = image_path.read_bytes()
    suffix = image_path.suffix.lower()
    mime = ("image/jpeg" if suffix in (".jpg", ".jpeg")
            else "image/webp" if suffix == ".webp"
            else "image/png")

    contents = [
        types.Content(role="user", parts=[
            types.Part(inline_data=types.Blob(mime_type=mime, data=img_bytes)),
            types.Part(text="Analyze this garment photograph."),
        ])
    ]
    config = types.GenerateContentConfig(
        system_instruction=instruction,
        temperature=1.0,
    )

    t0 = time.time()
    response = client.models.generate_content(model=MODEL, contents=contents, config=config)
    latency = time.time() - t0

    usage = response.usage_metadata
    return {
        "text": response.text,
        "model_version": response.model_version if hasattr(response, "model_version") else MODEL,
        "input_tokens": usage.prompt_token_count or 0,
        "output_tokens": usage.candidates_token_count or 0,
        "cost": _estimate_cost(usage.prompt_token_count or 0, usage.candidates_token_count or 0),
        "latency_s": round(latency, 2),
    }


def _substitute_state(instruction: str, state: dict) -> str:
    """Substitute {key} placeholders in instruction with values from state dict.

    Uses string replacement (not str.format) to avoid breaking literal { } in the instruction.
    """
    for key, value in state.items():
        instruction = instruction.replace(f"{{{key}}}", str(value))
    return instruction


def _call_gemini_dc(
    instruction: str,
    image_path: Path,
    user_preferences: str,
    dry_run: bool,
) -> dict:
    """Call Gemini for DesignCreator — replicates production ADK behavior.

    Production behavior (run.py + ADK):
    - system_instruction = agent instruction with {key} substituted from session state
    - user message (new_message) = image bytes + user_preferences text
    Both control and candidate receive the same image and user_preferences in this structure.
    """
    if dry_run:
        return {
            "text": "[DRY RUN — no API call made]",
            "model_version": "dry-run",
            "input_tokens": 0, "output_tokens": 0,
            "cost": 0.0, "latency_s": 0.0,
            "image_included": True,
        }
    from google import genai
    from google.genai import types

    _load_env()
    api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GOOGLE_GENAI_API_KEY")
    client = genai.Client(api_key=api_key)

    img_bytes = image_path.read_bytes()
    suffix = image_path.suffix.lower()
    mime = ("image/jpeg" if suffix in (".jpg", ".jpeg")
            else "image/webp" if suffix == ".webp"
            else "image/png")

    # Replicates production new_message: image blob + user_preferences text
    contents = [
        types.Content(role="user", parts=[
            types.Part(inline_data=types.Blob(mime_type=mime, data=img_bytes)),
            types.Part(text=user_preferences),
        ])
    ]
    config = types.GenerateContentConfig(
        system_instruction=instruction,
        temperature=1.0,
    )

    t0 = time.time()
    response = client.models.generate_content(model=MODEL, contents=contents, config=config)
    latency = time.time() - t0

    usage = response.usage_metadata
    return {
        "text": response.text,
        "model_version": response.model_version if hasattr(response, "model_version") else MODEL,
        "input_tokens": usage.prompt_token_count or 0,
        "output_tokens": usage.candidates_token_count or 0,
        "cost": _estimate_cost(usage.prompt_token_count or 0, usage.candidates_token_count or 0),
        "latency_s": round(latency, 2),
        "image_included": True,
        "image_mime": mime,
        "image_hash": "sha256:" + __import__("hashlib").sha256(img_bytes).hexdigest()[:16],
    }


# ---------------------------------------------------------------------------
# Individual run steps
# ---------------------------------------------------------------------------

def run_trend_researcher(case_id: str, case_data: dict, dry_run: bool) -> dict:
    """Run TrendResearcher via run.py subprocess (requires google_search tool)."""
    prior_run = PROJECT_ROOT / TREND_PRIOR_RUNS[case_id]
    image_path = IMAGES_DIR / case_data["image_path"].split("/")[-1]
    run_dir = _next_run_dir(case_id)

    print(f"  [TR] TrendResearcher — prior-run={prior_run.name}, output={run_dir.name}")
    if dry_run:
        # Return mock state for downstream use
        prior_state = json.loads((prior_run / "final_session_state.json").read_text())
        trend_insights = prior_state.get("trend_insights", "[dry-run mock trend_insights]")
        return {
            "run_dir": run_dir,
            "trend_insights": trend_insights,
            "dry_run": True,
        }

    result = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "tests" / "baseline" / "scripts" / "run.py"),
            "single",
            "--case", str(CASES_DIR / f"{case_id}.json"),
            "--image", str(image_path),
            "--agent", "TrendResearchAgent",
            "--prior-run", str(prior_run),
            "--no-confirm",
        ],
        capture_output=False,  # let output stream to terminal
        cwd=str(PROJECT_ROOT),
    )
    if result.returncode != 0:
        raise RuntimeError(f"TrendResearcher failed for {case_id}")

    # Find the run directory that was just created
    actual_run_dir = _next_run_dir(case_id)
    created_run_n = int(actual_run_dir.name.replace("run_", "")) - 1
    created_dir = RESULTS_DIR / case_id / f"run_{created_run_n}"

    state = json.loads((created_dir / "final_session_state.json").read_text())
    trend_insights = state.get("trend_insights", "")
    if not trend_insights:
        raise RuntimeError(f"TrendResearcher produced no trend_insights for {case_id}")

    return {"run_dir": created_dir, "trend_insights": trend_insights, "dry_run": False}


def run_dress_analyzer(
    case_id: str,
    case_data: dict,
    group: str,
    instruction: str,
    dry_run: bool,
) -> dict:
    """Run DressAnalyzer (CONTROL or CANDIDATE) via direct Gemini API."""
    image_rel = case_data.get("image_path", f"tests/baseline/images/{case_id}.jpg")
    image_path = PROJECT_ROOT / image_rel
    run_dir = _next_run_dir(case_id)

    print(f"  [DA-{group}] DressAnalyzer — output={run_dir.name}")

    result = _call_gemini_multimodal(instruction, image_path, dry_run)

    state = {
        "dress_analysis": result["text"],
        "original_image_path": str(image_path),
    }
    metadata = {
        "experiment": "CA-01",
        "step": "DressAnalyzer",
        "group": group,
        "case_id": case_id,
        "model": MODEL,
        "model_version": result["model_version"],
        "input_tokens": result["input_tokens"],
        "output_tokens": result["output_tokens"],
        "cost_usd": result["cost"],
        "latency_s": result["latency_s"],
        "run_dir": str(run_dir),
        "image_hash": _hash_file(image_path) if image_path.exists() else "unknown",
        "timestamp": datetime.now().isoformat(),
    }

    _save_run(run_dir, state, metadata, "dress_analysis", "02_dress_analysis")
    return {"run_dir": run_dir, "dress_analysis": result["text"]}


def run_design_creator(
    case_id: str,
    case_data: dict,
    group: str,
    instruction: str,
    dress_analysis: str,
    trend_insights: str,
    dry_run: bool,
) -> dict:
    """Run DesignCreator (CONTROL or CANDIDATE) via direct Gemini API.

    Replicates production ADK behavior:
    - system_instruction = agent instruction with {key} substituted from state
    - user message = image bytes + user_preferences (identical to production new_message)
    Both groups receive the same image bytes and MIME type (verified per pair).
    """
    run_dir = _next_run_dir(case_id)
    image_rel = case_data.get("image_path", f"tests/baseline/images/{case_id}.jpg")
    image_path = PROJECT_ROOT / image_rel
    user_prefs = _format_preferences(case_data.get("user_preferences", {}))
    now = datetime.now()

    print(f"  [DC-{group}] DesignCreator — output={run_dir.name}")

    # Build isolated input state — no downstream keys
    input_state = _build_isolated_creator_state(
        dress_analysis=dress_analysis,
        trend_insights=trend_insights,
        user_preferences=user_prefs,
        image_path=str(image_path),
    )

    # Verify isolation before call
    leaked = set(input_state.keys()) & DOWNSTREAM_KEYS
    if leaked:
        raise RuntimeError(f"State isolation failure — downstream keys present: {leaked}")

    # Substitute {key} placeholders in instruction (ADK does this from session state)
    substituted_instruction = _substitute_state(instruction, {
        "dress_analysis": dress_analysis,
        "trend_insights": trend_insights,
        "user_preferences": user_prefs,
        "current_year": str(now.year),
        "current_date": now.strftime("%B %Y"),
    })

    result = _call_gemini_dc(substituted_instruction, image_path, user_prefs, dry_run)

    state = {**input_state, "design_concept": result["text"]}
    metadata = {
        "experiment": "CA-01",
        "step": "DesignCreator",
        "group": group,
        "case_id": case_id,
        "model": MODEL,
        "model_version": result["model_version"],
        "input_tokens": result["input_tokens"],
        "output_tokens": result["output_tokens"],
        "cost_usd": result["cost"],
        "latency_s": result["latency_s"],
        "run_dir": str(run_dir),
        "timestamp": datetime.now().isoformat(),
        "dress_analysis_source": group,
        "trend_insights_shared": True,
        "image_included": result.get("image_included", False),
        "image_mime": result.get("image_mime", "unknown"),
        "image_hash": result.get("image_hash", "unknown"),
        "production_parity": "image+user_prefs as new_message, instruction with state substituted",
    }

    _save_run(run_dir, state, metadata, "design_concept", "03_design_concept")
    return {"run_dir": run_dir, "design_concept": result["text"]}


# ---------------------------------------------------------------------------
# Offline checks (no API calls)
# ---------------------------------------------------------------------------

def check_state_isolation(case_id: str) -> list[str]:
    """Verify that prior-run state contains no downstream keys that could leak."""
    issues = []
    prior_path = PROJECT_ROOT / TREND_PRIOR_RUNS[case_id]
    if not (prior_path / "final_session_state.json").exists():
        issues.append(f"{case_id}: prior-run state file missing at {prior_path}")
        return issues

    prior_state = json.loads((prior_path / "final_session_state.json").read_text())
    for key in DOWNSTREAM_KEYS:
        if key in prior_state and prior_state[key]:
            issues.append(
                f"{case_id}: downstream key '{key}' present in prior-run state "
                f"({prior_path.name}) — verify it won't be loaded for TrendResearcher"
            )
    return issues


def check_prompt_diff(agent_path: str) -> dict:
    """Diff main-branch vs CA-01-branch instruction for an agent."""
    main_instruction = _read_main_instruction(agent_path)
    current_source = (PROJECT_ROOT / agent_path).read_text()
    ca01_instruction = _extract_instruction(current_source)

    added_lines = [
        line for line in ca01_instruction.splitlines()
        if line not in main_instruction.splitlines()
    ]
    removed_lines = [
        line for line in main_instruction.splitlines()
        if line not in ca01_instruction.splitlines()
    ]
    return {
        "agent": agent_path,
        "added_lines_count": len(added_lines),
        "removed_lines_count": len(removed_lines),
        "added_sample": added_lines[:5],
        "removed_sample": removed_lines[:5],
    }


def run_offline_checks(cases: list[str]) -> bool:
    """Run all offline input-equivalence and state-isolation checks."""
    print("\n=== OFFLINE CHECKS ===\n")
    all_ok = True

    # 1. Verify prior-run states exist and contain required keys
    for case_id in cases:
        prior_path = PROJECT_ROOT / TREND_PRIOR_RUNS[case_id]
        if not prior_path.exists():
            print(f"  ✗ {case_id}: prior-run directory missing: {prior_path}")
            all_ok = False
            continue

        state_file = prior_path / "final_session_state.json"
        if not state_file.exists():
            print(f"  ✗ {case_id}: final_session_state.json missing")
            all_ok = False
            continue

        state = json.loads(state_file.read_text())
        for key in ("dress_analysis", "trend_insights"):
            if not state.get(key):
                print(f"  ✗ {case_id}: required key '{key}' missing or empty in prior-run")
                all_ok = False
            else:
                print(f"  ✓ {case_id}: {key} present (len={len(state[key])})")

        # Verify Section 12 NOT present in prior-run dress_analysis
        if "12. ניתוח קומפוזיציה" in state.get("dress_analysis", ""):
            print(f"  ✗ {case_id}: CONTAMINATION — Section 12 found in prior-run dress_analysis")
            all_ok = False
        else:
            print(f"  ✓ {case_id}: dress_analysis is pre-CA-01 (no Section 12)")

        # State isolation check
        issues = check_state_isolation(case_id)
        for issue in issues:
            print(f"  ⚠ {issue}")

    # 2. Verify images exist
    print()
    for case_id in cases:
        case_data = json.loads((CASES_DIR / f"{case_id}.json").read_text())
        image_path = PROJECT_ROOT / case_data.get("image_path", f"tests/baseline/images/{case_id}.jpg")
        if image_path.exists():
            print(f"  ✓ {case_id}: image found at {image_path.name}")
        else:
            print(f"  ✗ {case_id}: image MISSING at {image_path}")
            all_ok = False

    # 3. Verify main-branch instruction is readable and differ correctly
    print()
    for agent_rel_path in [
        "dress_agent/sub_agents/dress_analyzer.py",
        "dress_agent/sub_agents/design_creator.py",
    ]:
        try:
            diff = check_prompt_diff(agent_rel_path)
            agent_name = Path(agent_rel_path).stem
            if diff["added_lines_count"] > 0:
                print(f"  ✓ {agent_name}: +{diff['added_lines_count']} lines in CA-01 (Section 12 / criterion 5)")
                for line in diff["added_sample"][:3]:
                    if line.strip():
                        print(f"      + {line.strip()[:80]}")
            else:
                print(f"  ✗ {agent_name}: no diff found — CA-01 changes may not be applied")
                all_ok = False
            if diff["removed_lines_count"] > 0:
                print(f"  ⚠ {agent_name}: {diff['removed_lines_count']} lines removed (verify intentional)")
        except Exception as e:
            print(f"  ✗ {agent_rel_path}: {e}")
            all_ok = False

    # 4. Verify Section 12 in CA-01 DressAnalyzer instruction
    print()
    da_instruction = _extract_instruction((PROJECT_ROOT / "dress_agent/sub_agents/dress_analyzer.py").read_text())
    if "12. ניתוח קומפוזיציה ויזואלית" in da_instruction:
        print("  ✓ DressAnalyzer: Section 12 present in CA-01 instruction")
    else:
        print("  ✗ DressAnalyzer: Section 12 NOT found in CA-01 instruction")
        all_ok = False

    # Verify no change_level guidance in Section 12
    section_12_text = da_instruction[da_instruction.find("12. ניתוח"):] if "12. ניתוח" in da_instruction else ""
    for forbidden in ["light:", "moderate:", "radical:", "change_level"]:
        if forbidden.lower() in section_12_text.lower()[:800]:
            print(f"  ✗ DressAnalyzer: Section 12 contains forbidden prescriptive term: '{forbidden}'")
            all_ok = False

    # 5. Verify criterion (5) in CA-01 DesignCreator instruction
    dc_instruction = _extract_instruction((PROJECT_ROOT / "dress_agent/sub_agents/design_creator.py").read_text())
    if "(5) COMPOSITIONAL REASONING" in dc_instruction:
        print("  ✓ DesignCreator: criterion (5) present in CA-01 instruction")
    else:
        print("  ✗ DesignCreator: criterion (5) NOT found in CA-01 instruction")
        all_ok = False

    # Verify Section 12C reference
    if "Section 12C" in dc_instruction:
        print("  ✓ DesignCreator: Section 12C reference present")
    else:
        print("  ✗ DesignCreator: Section 12C reference NOT found")
        all_ok = False

    print()
    return all_ok


# ---------------------------------------------------------------------------
# Main experiment loop
# ---------------------------------------------------------------------------

def run_case(case_id: str, dry_run: bool) -> dict:
    """Run the full CA-01 paired experiment for one case."""
    case_data = json.loads((CASES_DIR / f"{case_id}.json").read_text())
    print(f"\n{'='*60}")
    print(f"CASE: {case_id} | change_level={case_data['user_preferences']['change_level']}")
    print(f"{'='*60}")

    # Read instructions — main branch (control) and CA-01 branch (candidate)
    da_main   = _read_main_instruction("dress_agent/sub_agents/dress_analyzer.py")
    da_ca01   = _extract_instruction((PROJECT_ROOT / "dress_agent/sub_agents/dress_analyzer.py").read_text())
    dc_main   = _read_main_instruction("dress_agent/sub_agents/design_creator.py")
    dc_ca01   = _extract_instruction((PROJECT_ROOT / "dress_agent/sub_agents/design_creator.py").read_text())

    total_cost = 0.0

    # Step 1: TrendResearcher (shared)
    print("\n[1/5] TrendResearcher (shared baseline)...")
    tr_result = run_trend_researcher(case_id, case_data, dry_run)
    shared_trend_insights = tr_result["trend_insights"]
    print(f"      trend_insights len={len(shared_trend_insights)}")

    # Step 2: DressAnalyzer CONTROL
    print("\n[2/5] DressAnalyzer CONTROL (main instruction, 11 sections)...")
    da_ctrl = run_dress_analyzer(case_id, case_data, "CONTROL", da_main, dry_run)
    total_cost += 0.00516  # estimated; actual tracked in metadata

    # Step 3: DressAnalyzer CANDIDATE
    print("\n[3/5] DressAnalyzer CANDIDATE (CA-01 instruction, Section 12)...")
    da_cand = run_dress_analyzer(case_id, case_data, "CANDIDATE", da_ca01, dry_run)
    total_cost += 0.00516

    # Verify candidate dress_analysis contains Section 12
    if not dry_run:
        if "12. ניתוח קומפוזיציה" not in da_cand["dress_analysis"]:
            print("  ✗ WARNING: Candidate dress_analysis does NOT contain Section 12")
        else:
            print("  ✓ Candidate dress_analysis contains Section 12")

    # Step 4: DesignCreator CONTROL
    print("\n[4/5] DesignCreator CONTROL (main instruction, dress_analysis_control)...")
    dc_ctrl = run_design_creator(
        case_id, case_data, "CONTROL", dc_main,
        dress_analysis=da_ctrl["dress_analysis"],
        trend_insights=shared_trend_insights,
        dry_run=dry_run,
    )
    total_cost += 0.00528

    # Step 5: DesignCreator CANDIDATE
    print("\n[5/5] DesignCreator CANDIDATE (CA-01 instruction, dress_analysis_candidate)...")
    dc_cand = run_design_creator(
        case_id, case_data, "CANDIDATE", dc_ca01,
        dress_analysis=da_cand["dress_analysis"],
        trend_insights=shared_trend_insights,
        dry_run=dry_run,
    )
    total_cost += 0.00528

    if not dry_run:
        # Verify candidate design_concept contains criterion (5)
        if "(5) COMPOSITIONAL REASONING" not in dc_cand["design_concept"]:
            print("  ⚠ WARNING: Candidate design_concept does not contain criterion (5)")
        else:
            print("  ✓ Candidate design_concept contains criterion (5)")

    return {
        "case_id": case_id,
        "tr_run": str(tr_result["run_dir"]),
        "da_control_run": str(da_ctrl["run_dir"]),
        "da_candidate_run": str(da_cand["run_dir"]),
        "dc_control_run": str(dc_ctrl["run_dir"]),
        "dc_candidate_run": str(dc_cand["run_dir"]),
        "trend_insights_shared": True,
        "estimated_cost": total_cost,
    }


# ---------------------------------------------------------------------------
# Cost summary
# ---------------------------------------------------------------------------

ESTIMATED_COSTS = {
    "trend_researcher_per_case":  0.012,
    "dress_analyzer_per_run":     0.00516,
    "design_creator_per_run":     0.00528,
    "search_grounding_per_tr_call": 0.0035,
}

def print_cost_summary(cases: list[str]) -> None:
    n = len(cases)
    tr_text = n * ESTIMATED_COSTS["trend_researcher_per_case"]
    da_text = 2 * n * ESTIMATED_COSTS["dress_analyzer_per_run"]
    dc_text = 2 * n * ESTIMATED_COSTS["design_creator_per_run"]
    search  = n * ESTIMATED_COSTS["search_grounding_per_tr_call"]
    total_text = tr_text + da_text + dc_text + search

    print(f"\n=== ESTIMATED COST ({n} cases × 5 runs each) ===")
    print(f"  TrendResearcher ×{n}:          ${tr_text:.4f}")
    print(f"  DressAnalyzer ×{2*n} (ctrl+cand): ${da_text:.4f}")
    print(f"  DesignCreator ×{2*n} (ctrl+cand): ${dc_text:.4f}")
    print(f"  Search grounding (est.):      ${search:.4f}")
    print(f"  TEXT PHASE TOTAL:             ${total_text:.4f}")
    print(f"\n  VISUAL PHASE (if approved):")
    print(f"  DesignValidator ×{2*n}:          ~${2*n*0.00405:.4f}")
    print(f"  ImageGenerator ×{2*n} (LLM):     ~${2*n*0.00206:.4f}")
    print(f"  Imagen ×{2*n}:                   ~${2*n*0.067:.4f}")
    print(f"  VISUAL PHASE TOTAL:           ~${2*n*0.00405 + 2*n*0.00206 + 2*n*0.067:.4f}")
    print(f"  GRAND TOTAL (with visual):    ~${total_text + 2*n*0.00405 + 2*n*0.00206 + 2*n*0.067:.4f}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="CA-01 compositional awareness experiment")
    parser.add_argument("--cases", nargs="+", default=["dev_03", "dev_01", "dev_06"],
                        help="Case IDs to run")
    parser.add_argument("--dry-run", action="store_true",
                        help="Validate setup without making API calls")
    parser.add_argument("--no-confirm", action="store_true",
                        help="Skip interactive confirmation prompt")
    parser.add_argument("--check-only", action="store_true",
                        help="Run offline checks only, then exit")
    args = parser.parse_args()

    print(f"CA-01 Compositional Awareness — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"Cases: {args.cases} | dry_run={args.dry_run} | check_only={args.check_only}")

    # Always run offline checks first
    checks_ok = run_offline_checks(args.cases)
    if not checks_ok:
        print("\n✗ Offline checks FAILED — fix issues above before running.")
        sys.exit(1)

    if args.check_only:
        print("\n✓ All offline checks passed. Exiting (--check-only).")
        sys.exit(0)

    print_cost_summary(args.cases)

    if not args.dry_run and not args.no_confirm:
        print("\nProceed with API calls? [y/N] ", end="", flush=True)
        answer = input().strip().lower()
        if answer != "y":
            print("Aborted.")
            sys.exit(0)

    # Run each case
    all_results = []
    for case_id in args.cases:
        result = run_case(case_id, dry_run=args.dry_run)
        all_results.append(result)

    # Summary
    print(f"\n{'='*60}")
    print("CA-01 RUNS COMPLETED" + (" (DRY RUN)" if args.dry_run else ""))
    print(f"{'='*60}")
    for r in all_results:
        print(f"\n{r['case_id']}:")
        for key, val in r.items():
            if key not in ("case_id", "estimated_cost", "trend_insights_shared"):
                print(f"  {key}: {Path(val).name if isinstance(val, str) and '/' in val else val}")
        print(f"  est. cost: ${r['estimated_cost']:.4f}")


if __name__ == "__main__":
    main()
