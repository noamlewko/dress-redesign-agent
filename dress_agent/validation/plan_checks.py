"""
Deterministic validation checks for DesignCreatorAgent output.

These checks are structural and logical — they complement the AI DesignValidatorAgent,
which handles semantic and professional judgment. These checks catch:

  - Missing TRANSFORMATION PLAN or required fields          (blocking)
  - ADD items without HOW coverage                          (blocking)
  - PRESERVE/REMOVE conflicts                               (blocking)
  - PHYSICAL DEPENDENCY not reflected in Seamstress notes  (warning, heuristic)
  - Validator status inconsistent with observed changes     (warning, needs both I/O)

These checks do NOT:
  - Use verb/word matching for visual or semantic consistency (AI responsibility)
  - Invent solutions for missing information
  - Suppress creatively valid designs (all checks are non-destructive)

Usage:
    from dress_agent.validation.plan_checks import run_all_checks

    report = run_all_checks(design_concept_text)
    if report.has_blocking_failures:
        # incomplete/failed validation must not silently pass as approved
"""

import re
from dataclasses import dataclass, field
from typing import List, Optional


REQUIRED_PLAN_FIELDS = ["PRESERVE", "MODIFY", "ADD", "REMOVE", "HOW", "PHYSICAL DEPENDENCY"]

_EMPTY_VALUE = re.compile(r"^\s*(None|N/A|none|n/a|—|–|-|:?\s*)$")


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass
class CheckResult:
    check_id: str
    passed: bool
    severity: str  # "blocking" | "warning"
    message: str
    details: List[str] = field(default_factory=list)


@dataclass
class ValidationReport:
    checks: List[CheckResult]

    @property
    def all_passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def has_blocking_failures(self) -> bool:
        return any(not c.passed and c.severity == "blocking" for c in self.checks)

    @property
    def blocking_failures(self) -> List[CheckResult]:
        return [c for c in self.checks if not c.passed and c.severity == "blocking"]

    @property
    def warnings(self) -> List[CheckResult]:
        return [c for c in self.checks if not c.passed and c.severity == "warning"]

    def summary(self) -> str:
        blocking = len(self.blocking_failures)
        warnings = len(self.warnings)
        if blocking == 0 and warnings == 0:
            return "all deterministic checks passed"
        parts = []
        if blocking:
            ids = ", ".join(c.check_id for c in self.blocking_failures)
            parts.append(f"{blocking} blocking failure(s): {ids}")
        if warnings:
            ids = ", ".join(c.check_id for c in self.warnings)
            parts.append(f"{warnings} warning(s): {ids}")
        return "; ".join(parts)


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------


def _extract_plan_block(text: str) -> Optional[str]:
    """Extract the TRANSFORMATION PLAN block; returns None if absent."""
    pattern = re.compile(
        r"\*{0,2}TRANSFORMATION PLAN:?\*{0,2}\s*\n(.*?)"
        r"(?=\n\s*\*{0,2}IMAGE_PROMPT\b|\n\s*\*{0,2}Neckline\b|\Z)",
        re.DOTALL | re.IGNORECASE,
    )
    m = pattern.search(text)
    return m.group(1).strip() if m else None


def _extract_plan_field(plan_block: str, field_name: str) -> Optional[str]:
    """Extract the value of a named field from a TRANSFORMATION PLAN block."""
    pattern = re.compile(
        rf"^{re.escape(field_name)}:\s*(.*?)(?=\n[A-Z][A-Z/ ]+:|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    m = pattern.search(plan_block)
    return m.group(1).strip() if m else None


def _extract_seamstress_notes(text: str) -> Optional[str]:
    """Extract the Seamstress notes section.

    Handles both plain-text format (Seamstress notes: ...)
    and markdown-header format (**Seamstress notes:** ...).
    The colon must precede any closing markdown markers.
    """
    pattern = re.compile(
        r"\*{0,2}Seamstress notes:?\*{0,2}\s*(.*?)"
        r"(?=\n\s*\*{0,2}Overall vision\b|\Z)",
        re.DOTALL | re.IGNORECASE,
    )
    m = pattern.search(text)
    return m.group(1).strip() if m else None


def _is_empty_field(value: Optional[str]) -> bool:
    """Return True if a field value is absent, empty, or an explicit None/N/A marker."""
    if not value:
        return True
    return bool(_EMPTY_VALUE.match(value.strip()))


def _strip_markdown(text: str) -> str:
    return re.sub(r"\*{1,3}", "", text)


def _norm(text: Optional[str]) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", _strip_markdown(text)).strip()


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------


def check_plan_present(design_concept: str) -> CheckResult:
    """BLOCKING: TRANSFORMATION PLAN section must be present."""
    if re.search(r"TRANSFORMATION PLAN", design_concept, re.IGNORECASE):
        return CheckResult(
            check_id="plan_present",
            passed=True,
            severity="blocking",
            message="TRANSFORMATION PLAN section found.",
        )
    return CheckResult(
        check_id="plan_present",
        passed=False,
        severity="blocking",
        message=(
            "TRANSFORMATION PLAN section is absent. "
            "Missing transformation information cannot result in successful validation."
        ),
        details=["No 'TRANSFORMATION PLAN' block found in design concept."],
    )


def check_required_fields(design_concept: str) -> CheckResult:
    """BLOCKING: All six TRANSFORMATION PLAN fields must be present."""
    missing = [
        f for f in REQUIRED_PLAN_FIELDS
        if not re.search(rf"(?:^|\n)\s*{re.escape(f)}\s*:", design_concept, re.IGNORECASE)
    ]
    if not missing:
        return CheckResult(
            check_id="required_fields",
            passed=True,
            severity="blocking",
            message="All required TRANSFORMATION PLAN fields present.",
        )
    return CheckResult(
        check_id="required_fields",
        passed=False,
        severity="blocking",
        message=f"Missing required TRANSFORMATION PLAN field(s): {', '.join(missing)}",
        details=missing,
    )


def check_add_how_coverage(design_concept: str) -> CheckResult:
    """BLOCKING: If ADD has substantive content, HOW field must be non-empty.

    Limitation: this check verifies that the HOW field is non-empty when ADD is
    non-empty. It does NOT verify 1:1 correspondence between individual ADD items
    and individual HOW entries. A single HOW sentence covering multiple ADD items
    passes this check. Per-item verification requires semantic analysis (AI responsibility).

    Does not penalise ADD: None or legitimately empty ADD."""
    plan_block = _extract_plan_block(design_concept)
    if plan_block is None:
        return CheckResult(
            check_id="add_how_coverage",
            passed=True,
            severity="blocking",
            message="TRANSFORMATION PLAN absent — skipping ADD/HOW check.",
        )

    add_val = _extract_plan_field(plan_block, "ADD")
    how_val = _extract_plan_field(plan_block, "HOW")

    if _is_empty_field(add_val):
        return CheckResult(
            check_id="add_how_coverage",
            passed=True,
            severity="blocking",
            message="ADD is empty or None — no HOW entry required.",
        )

    if _is_empty_field(how_val):
        return CheckResult(
            check_id="add_how_coverage",
            passed=False,
            severity="blocking",
            message="ADD has content but HOW is absent or empty.",
            details=[f"ADD: {(add_val or '')[:120]}"],
        )

    return CheckResult(
        check_id="add_how_coverage",
        passed=True,
        severity="blocking",
        message="ADD and HOW are both present.",
    )


def check_preserve_remove_conflict(design_concept: str) -> CheckResult:
    """BLOCKING: PRESERVE items must not appear in REMOVE."""
    plan_block = _extract_plan_block(design_concept)
    if plan_block is None:
        return CheckResult(
            check_id="preserve_remove_conflict",
            passed=True,
            severity="blocking",
            message="TRANSFORMATION PLAN absent — skipping conflict check.",
        )

    preserve_val = _extract_plan_field(plan_block, "PRESERVE")
    remove_val = _extract_plan_field(plan_block, "REMOVE")

    if _is_empty_field(preserve_val) or _is_empty_field(remove_val):
        return CheckResult(
            check_id="preserve_remove_conflict",
            passed=True,
            severity="blocking",
            message="PRESERVE or REMOVE is empty — no conflict possible.",
        )

    preserve_items = [i.strip().lower() for i in re.split(r"[;,\n]", preserve_val) if i.strip()]
    remove_lower = remove_val.lower()

    conflicts = []
    for item in preserve_items:
        item_words = [w for w in item.split() if len(w) > 3]
        if item_words and sum(1 for w in item_words if w in remove_lower) >= min(2, len(item_words)):
            conflicts.append(item)

    if conflicts:
        return CheckResult(
            check_id="preserve_remove_conflict",
            passed=False,
            severity="blocking",
            message=f"PRESERVE/REMOVE conflict: {'; '.join(conflicts[:3])}",
            details=conflicts,
        )

    return CheckResult(
        check_id="preserve_remove_conflict",
        passed=True,
        severity="blocking",
        message="No PRESERVE/REMOVE conflicts detected.",
    )


def check_physical_dependency_in_seamstress_notes(design_concept: str) -> CheckResult:
    """WARNING: If PHYSICAL DEPENDENCY contains verification requirements,
    Seamstress notes should contain corresponding verification language.

    Heuristic: looks for 'verif' prefix (verify/verification) in both sections.
    Limitation: designs where the dependency is addressed through specific technique
    rather than 'verify' language (e.g. dev_03) will trigger a false-positive warning.
    Severity is WARNING (non-blocking) to avoid suppressing valid designs.
    """
    plan_block = _extract_plan_block(design_concept)
    dep_val = _extract_plan_field(plan_block, "PHYSICAL DEPENDENCY") if plan_block else None

    if _is_empty_field(dep_val):
        return CheckResult(
            check_id="physical_dep_in_seamstress",
            passed=True,
            severity="warning",
            message="PHYSICAL DEPENDENCY is empty or None — no surfacing required.",
        )

    seamstress = _extract_seamstress_notes(design_concept)
    if not seamstress:
        return CheckResult(
            check_id="physical_dep_in_seamstress",
            passed=False,
            severity="warning",
            message="PHYSICAL DEPENDENCY has content but Seamstress notes section not found.",
            details=[f"PHYSICAL DEPENDENCY: {(dep_val or '')[:120]}"],
        )

    dep_has_verify = bool(re.search(r"\bverif", dep_val, re.IGNORECASE))
    notes_has_verify = bool(re.search(r"\bverif|\bcheck\b|\bconfirm\b|\bלוודא\b|\bבדוק\b", seamstress, re.IGNORECASE))

    if dep_has_verify and not notes_has_verify:
        return CheckResult(
            check_id="physical_dep_in_seamstress",
            passed=False,
            severity="warning",
            message=(
                "PHYSICAL DEPENDENCY requires verification but Seamstress notes "
                "contains no corresponding verification step."
            ),
            details=[f"PHYSICAL DEPENDENCY: {(dep_val or '')[:120]}"],
        )

    return CheckResult(
        check_id="physical_dep_in_seamstress",
        passed=True,
        severity="warning",
        message="PHYSICAL DEPENDENCY verification is reflected in Seamstress notes.",
    )


def _extract_validator_status(output: str) -> str:
    """Return validation status line(s) from the top of validator output."""
    status_lines = []
    for line in output.strip().splitlines():
        s = line.strip()
        if s.startswith(("✅", "⚠️")):
            status_lines.append(s)
        elif not s:
            continue
        else:
            break
    return "\n".join(status_lines)


def check_status_consistency(validator_input: str, validator_output: str) -> CheckResult:
    """WARNING: If the validator reports 'approved unchanged', the TRANSFORMATION PLAN
    body must not have changed between input and output.

    Compares TRANSFORMATION PLAN content only — not Seamstress notes. Validators may
    legitimately add advisory notes or physical dependency annotations to Seamstress notes
    without modifying the design itself. Those additions are not design modifications and
    must not trigger a status inconsistency flag.

    Requires both the original design_concept (validator input) and the
    final_design_concept (validator output, including status lines at top).
    """
    status = _extract_validator_status(validator_output)
    approved_unchanged = "✅ עיצוב אושר ללא שינויים" in status

    if not approved_unchanged:
        return CheckResult(
            check_id="status_consistency",
            passed=True,
            severity="warning",
            message="Status indicates modifications were made — no inconsistency to check.",
        )

    plan_in = _norm(_extract_plan_block(validator_input))
    plan_out = _norm(_extract_plan_block(validator_output))

    if plan_in != plan_out:
        return CheckResult(
            check_id="status_consistency",
            passed=False,
            severity="warning",
            message=(
                "Status reports 'approved unchanged' but TRANSFORMATION PLAN "
                "differs between input and output. "
                "Validation status must accurately reflect whether corrections were applied."
            ),
        )

    return CheckResult(
        check_id="status_consistency",
        passed=True,
        severity="warning",
        message="Status is consistent with observed TRANSFORMATION PLAN content.",
    )


# ---------------------------------------------------------------------------
# Exploration block stripping
# ---------------------------------------------------------------------------


_CANONICAL_SECTION_MARKERS = (
    "**⚠️ HERITAGE SILHOUETTE:**",
    "**⚠️ STYLE FABRIC",
    "**MODERN ELEMENT:**",
    "**TRANSFORMATION PLAN:**",
)

# Sentinel returned when [EXPLORATION] is present but [END EXPLORATION] is
# absent and no canonical section can be found. The empty string will cause
# gate_design_validator to block with "design_concept absent" rather than
# silently passing malformed exploration content to the validator.
_MALFORMED_EXPLORATION_SENTINEL = ""


def strip_exploration_block(text: str) -> str:
    """Remove the [EXPLORATION]...[END EXPLORATION] block from design_concept.

    Called by gate_design_validator before DesignValidatorAgent receives
    design_concept. Exploration notes are internal reasoning only and must not
    reach AI validation, structural checks, or image generation.

    Three cases:
    - No [EXPLORATION] marker: return text unchanged (pre-P1-09 output).
    - Both markers present: strip the block, return the canonical remainder.
    - [EXPLORATION] present but [END EXPLORATION] missing (malformed output):
      attempt to recover the canonical section by finding the first recognised
      canonical section header. If found, return from that header onwards.
      If not found, return _MALFORMED_EXPLORATION_SENTINEL (empty string) so
      gate_design_validator blocks rather than passing exploration content.
    """
    start = text.find("[EXPLORATION]")
    if start == -1:
        return text  # No exploration block — return unchanged.

    end = text.find("[END EXPLORATION]")
    if end != -1:
        # Normal case — well-formed block.
        before = text[:start].rstrip()
        after = text[end + len("[END EXPLORATION]"):].lstrip()
        if before:
            return (before + "\n\n" + after).strip()
        return after.strip()

    # Malformed — [EXPLORATION] present but [END EXPLORATION] missing.
    # Attempt recovery: find the first canonical section header AFTER the
    # [EXPLORATION] start. This handles the case where the model began the
    # exploration block but forgot the closing marker.
    search_text = text[start + len("[EXPLORATION]"):]
    for marker in _CANONICAL_SECTION_MARKERS:
        idx = search_text.find(marker)
        if idx != -1:
            return search_text[idx:].strip()

    # No canonical section found — return sentinel to block downstream.
    return _MALFORMED_EXPLORATION_SENTINEL


# ---------------------------------------------------------------------------
# Composite runner
# ---------------------------------------------------------------------------


def run_all_checks(
    design_concept: str,
    validator_input: Optional[str] = None,
    validator_output: Optional[str] = None,
) -> ValidationReport:
    """Run all deterministic checks on a design concept.

    Args:
        design_concept: Text to validate (DesignCreatorAgent output or
            final_design_concept). The structural checks run on this.
        validator_input: Original design_concept before AI validation.
            Required for status_consistency check.
        validator_output: final_design_concept after AI validation
            (includes status lines at top). Required for status_consistency check.
    """
    checks = [
        check_plan_present(design_concept),
        check_required_fields(design_concept),
        check_add_how_coverage(design_concept),
        check_preserve_remove_conflict(design_concept),
        check_physical_dependency_in_seamstress_notes(design_concept),
    ]

    if validator_input is not None and validator_output is not None:
        checks.append(check_status_consistency(validator_input, validator_output))

    return ValidationReport(checks=checks)
