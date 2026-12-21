"""
Generates tests/baseline/system_state_v1.json without making any API calls.
Reads agent and tool source files, computes instruction hashes, and records
the exact model names as configured in the code.

Usage:
    python tests/baseline/scripts/generate_snapshot.py
    python tests/baseline/scripts/generate_snapshot.py --out tests/baseline/system_state_v2.json
"""
import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]

AGENTS = [
    {"name": "TrendResearchAgent",      "file": "dress_agent/sub_agents/trend_researcher.py",     "step": 1},
    {"name": "DressAnalyzerAgent",       "file": "dress_agent/sub_agents/dress_analyzer.py",       "step": 2},
    {"name": "DesignCreatorAgent",       "file": "dress_agent/sub_agents/design_creator.py",       "step": 3},
    {"name": "DesignValidatorAgent",     "file": "dress_agent/sub_agents/design_validator.py",     "step": 4},
    {"name": "ImageGeneratorAgent",      "file": "dress_agent/sub_agents/image_generator.py",      "step": 5},
    {"name": "SketchValidatorAgent",     "file": "dress_agent/sub_agents/sketch_validator.py",     "step": 6},
    {"name": "SeamstressGuideAgent",     "file": "dress_agent/sub_agents/seamstress_guide.py",     "step": 7},
    {"name": "SeamstressValidatorAgent", "file": "dress_agent/sub_agents/seamstress_validator.py", "step": 8},
]

TOOLS = [
    {"name": "generate_dress_sketch",   "file": "dress_agent/tools/imagen_tool.py"},
    {"name": "validate_sketch",          "file": "dress_agent/tools/validate_sketch_tool.py"},
    {"name": "validate_seamstress_guide","file": "dress_agent/tools/validate_seamstress_tool.py"},
]


def sha256_text(text):
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()[:16]


def extract_string_value(source, keyword):
    """Extract the value of a named keyword argument from source text using regex.
    Returns the string value if it's a simple string literal, else a placeholder."""
    # Match keyword="""...""" or keyword="..." or keyword='...'
    pattern = rf'{keyword}\s*=\s*("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"[^"]*"|\'[^\']*\')'
    match = re.search(pattern, source)
    if not match:
        return None
    raw = match.group(1)
    # Strip the quote style
    for q in ('"""', "'''", '"', "'"):
        if raw.startswith(q) and raw.endswith(q) and len(raw) > 2 * len(q) - 1:
            return raw[len(q):-len(q)]
    return raw


def snapshot_agent(agent_meta):
    path = PROJECT_ROOT / agent_meta["file"]
    if not path.exists():
        return {"error": f"file not found: {agent_meta['file']}"}

    source = path.read_text(encoding="utf-8")
    file_hash = sha256_text(source)

    model = extract_string_value(source, "model")
    instruction = extract_string_value(source, "instruction")
    instruction_hash = sha256_text(instruction) if instruction else "unknown — could not extract"

    # Detect include_contents
    has_include_contents_none = 'include_contents="none"' in source or "include_contents='none'" in source

    # Detect tools attached (look for tools=[...] arg)
    tools_match = re.search(r'tools\s*=\s*\[([^\]]*)\]', source)
    tools_listed = []
    if tools_match:
        tools_listed = [t.strip() for t in tools_match.group(1).split(",") if t.strip()]

    return {
        "step": agent_meta["step"],
        "file": agent_meta["file"],
        "model_configured": model or "unknown — could not extract",
        "model_resolved": "unknown — alias resolution requires live API call",
        "instruction_hash": instruction_hash,
        "file_hash": file_hash,
        "include_contents_none": has_include_contents_none,
        "tools_configured": tools_listed,
    }


def snapshot_tool(tool_meta):
    path = PROJECT_ROOT / tool_meta["file"]
    if not path.exists():
        return {"error": f"file not found: {tool_meta['file']}"}

    source = path.read_text(encoding="utf-8")
    file_hash = sha256_text(source)

    # Tools call models directly — look for model string in genai calls.
    # Matches both inline `model="gemini-..."` and module-level `_MODEL = "gemini-..."` constants.
    model_matches = re.findall(r'(?:_MODEL|model)\s*=\s*["\']([^"\']+)["\']', source)
    models_used = list(dict.fromkeys(model_matches))  # dedupe, preserve order

    # Look for MAX_ATTEMPTS
    attempts_match = re.search(r'MAX_ATTEMPTS\s*=\s*(\d+)', source)
    max_attempts = int(attempts_match.group(1)) if attempts_match else None

    return {
        "file": tool_meta["file"],
        "file_hash": file_hash,
        "models_used": models_used,
        "max_attempts": max_attempts,
    }


def adk_version():
    try:
        import importlib.metadata
        return importlib.metadata.version("google-adk")
    except Exception:
        return "unknown — could not import"


def git_revision():
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=5,
        )
        return result.stdout.strip() if result.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def pipeline_config_hash():
    """Hash dress_agent/agent.py as a stable identifier for pipeline configuration."""
    agent_file = PROJECT_ROOT / "dress_agent" / "agent.py"
    if not agent_file.exists():
        return "unknown — agent.py not found"
    return "sha256:" + hashlib.sha256(agent_file.read_bytes()).hexdigest()[:16]


def main():
    parser = argparse.ArgumentParser(description="Generate Phase 0 system snapshot (no API calls)")
    parser.add_argument("--out", default="tests/baseline/system_state_v1.json",
                        help="Output path relative to project root")
    args = parser.parse_args()

    out_path = PROJECT_ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)

    snapshot = {
        "_note": "Generated offline. model_resolved is always 'unknown' — alias resolution requires a live API call.",
        "snapshot_date": datetime.now(timezone.utc).isoformat(),
        "git_revision": git_revision(),
        "adk_version": adk_version(),
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "pipeline_config_hash": pipeline_config_hash(),
        "agents": {},
        "tools": {},
        "known_bugs_file": "tests/baseline/known_bugs.md",
    }

    for agent_meta in AGENTS:
        snapshot["agents"][agent_meta["name"]] = snapshot_agent(agent_meta)

    for tool_meta in TOOLS:
        snapshot["tools"][tool_meta["name"]] = snapshot_tool(tool_meta)

    out_path.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False))
    print(f"Snapshot written to: {out_path}")
    print(f"ADK version: {snapshot['adk_version']}")
    print(f"\nAgents captured:")
    for name, data in snapshot["agents"].items():
        model = data.get("model_configured", "?")
        h = data.get("instruction_hash", "?")
        print(f"  {name:30s}  model={model:30s}  hash={h}")
    print(f"\nTools captured:")
    for name, data in snapshot["tools"].items():
        models = data.get("models_used", [])
        print(f"  {name:30s}  models={models}")


if __name__ == "__main__":
    main()
