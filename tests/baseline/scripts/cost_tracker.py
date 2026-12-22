"""
Tracks costs for baseline pipeline runs.
Distinguishes estimated costs (computed before the run) from measured costs
(recorded from actual API responses).

Measured costs require token count data from pipeline_log.json.
Estimated costs use hard-coded per-unit prices and known call counts.

Usage:
    from tests.baseline.scripts.cost_tracker import CostTracker, PRICE_TABLE
    tracker = CostTracker()
    tracker.add_estimated("image_generation", units=1, price_per_unit=0.034)
    tracker.add_measured("design_validator", input_tokens=5000, output_tokens=1000)
    report = tracker.report()
"""

from dataclasses import dataclass, field
from typing import Optional


# ---------------------------------------------------------------------------
# Price table — Phase 0 baseline (all USD)
# Sources: ai.google.dev/pricing, pricepertoken.com
# Mark "confirmed" only when the number comes from official pricing page.
# Mark "estimated" when derived from token count estimates or incomplete info.
# ---------------------------------------------------------------------------

PRICE_TABLE = {
    # Key: model identifier as it appears in source code
    "gemini-2.5-flash": {
        "input_per_1m": 0.30,
        "output_per_1m": 2.50,
        "source": "confirmed — ai.google.dev/pricing",
    },
    "gemini-flash-lite-latest": {
        # This is a moving alias. At time of snapshot it may route to 3.5 Flash-Lite.
        # Gemini 2.5 Flash-Lite:  $0.10/$0.40 per 1M tokens
        # Gemini 3.5 Flash-Lite:  $0.30/$2.50 per 1M tokens (3× more expensive)
        # We cannot determine routing without a live API call.
        "input_per_1m": None,
        "output_per_1m": None,
        "source": "unknown — alias routing unverified. See BUG-001 in known_bugs.md.",
        "lower_bound": {"input_per_1m": 0.10, "output_per_1m": 0.40, "model": "gemini-2.5-flash-lite"},
        "upper_bound": {"input_per_1m": 0.30, "output_per_1m": 2.50, "model": "gemini-3.5-flash-lite"},
    },
    "gemini-3.8-flash": {
        # MC-01 candidate model (replaces gemini-2.5-pro which is 404 on this key)
        # Thinking tokens are billed at the output rate — no separate thinking rate.
        # Pricing valid through 2026-12-31; increases to $1.50/$7.50 from 2027-01-01.
        "input_per_1m": 0.75,
        "output_per_1m": 3.75,
        "thinking_per_1m": 3.75,  # same rate as output — billed as output tokens
        "source": "confirmed — aistudio.google.com/docs/pricing (2026-12-22)",
        "note": (
            "Thinking tokens (thoughts_token_count) billed at output rate. "
            "Cost = input_tokens × 0.75/1M + (candidates + thoughts) × 3.75/1M. "
            "No aliasing — model_version resolves to 'gemini-3.8-flash' identically."
        ),
    },
    "gemini-3.5-flash-lite": {
        # Actual model served when gemini-2.5-flash is requested (server-side alias)
        # Confirmed in MC-01 control run_12: configured_model=gemini-2.5-flash → model_version=gemini-3.5-flash-lite
        "input_per_1m": 0.30,
        "output_per_1m": 2.50,
        "source": "confirmed — aistudio.google.com/docs/pricing. Alias confirmed MC-01 2026-12-22.",
    },
    "gemini-3.1-flash-image": {
        "cost_per_image": 0.067,
        "resolution": "1K (1024x1024px)",
        "source": "confirmed — aistudio.google.com/docs/pricing (re-verified 2026-12-21; prior $0.034 was outdated)",
        "note": "text-to-image and image-to-image (reference) billed identically; image input tokens ~$0.0005 extra per 1MB",
    },
}

GOOGLE_SEARCH_GROUNDING = {
    "cost_per_request": 0.014,
    "free_tier_requests_per_month": 5000,
    # CORRECTED 2026-12-20 (was: $0.035/req, 1,500/day free — both wrong):
    #   confirmed: $14.00 per 1,000 requests = $0.014/request (aistudio.google.com/docs/pricing)
    #   confirmed: 5,000 requests/month free tier (not 1,500/day)
    #   confirmed: grounding context is NOT charged as input tokens (separate from prompt_token_count)
    #   confirmed: tool_use_prompt_token_count = 0 even when grounding fires (grounding managed separately)
    #   verified in E2 experiment 2026-12-20: 4 queries fired, grounding_metadata non-null, $0.00 (free tier)
    # ASSUMED: each ADK google_search built-in tool invocation = 1 billing request
    #   Not explicitly confirmed against billing console — verify on first paid run.
    # NOTE: TrendResearchAgent makes 4 google_search calls = $0.056/run paid tier
    #   With 5,000/month free tier, most experiment runs will be $0.00 for grounding.
    "source": "confirmed: $0.014/request from aistudio.google.com/docs/pricing (2026-12-20). "
              "ASSUMED: 1 built-in tool invocation = 1 billing request.",
}


@dataclass
class CostEntry:
    label: str
    kind: str          # "estimated" | "measured"
    usd: Optional[float]
    details: dict = field(default_factory=dict)
    note: str = ""


class CostTracker:
    def __init__(self):
        self._entries: list[CostEntry] = []

    def add_estimated(self, label: str, units: float = 1.0,
                      price_per_unit: Optional[float] = None,
                      usd: Optional[float] = None,
                      note: str = "") -> None:
        if usd is None and price_per_unit is not None:
            usd = units * price_per_unit
        self._entries.append(CostEntry(
            label=label,
            kind="estimated",
            usd=usd,
            details={"units": units, "price_per_unit": price_per_unit},
            note=note,
        ))

    def add_measured(self, label: str,
                     input_tokens: Optional[int] = None,
                     output_tokens: Optional[int] = None,
                     model: Optional[str] = None,
                     cost_per_image: Optional[float] = None,
                     usd: Optional[float] = None,
                     note: str = "") -> None:
        computed_usd = usd
        details: dict = {}

        if cost_per_image is not None:
            computed_usd = cost_per_image
            details = {"cost_per_image": cost_per_image}
        elif input_tokens is not None and output_tokens is not None and model:
            pricing = PRICE_TABLE.get(model, {})
            inp_rate = pricing.get("input_per_1m")
            out_rate = pricing.get("output_per_1m")
            details = {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "model": model,
                "pricing_known": inp_rate is not None,
            }
            if inp_rate is not None and out_rate is not None:
                computed_usd = (input_tokens / 1_000_000 * inp_rate +
                                output_tokens / 1_000_000 * out_rate)
            else:
                computed_usd = None
                note = (note + f" | model '{model}' price unknown (alias unresolved)").strip(" |")

        self._entries.append(CostEntry(
            label=label,
            kind="measured",
            usd=computed_usd,
            details=details,
            note=note,
        ))

    def total_estimated(self) -> Optional[float]:
        vals = [e.usd for e in self._entries if e.kind == "estimated" and e.usd is not None]
        return sum(vals) if vals else None

    def total_measured(self) -> Optional[float]:
        vals = [e.usd for e in self._entries if e.kind == "measured" and e.usd is not None]
        return sum(vals) if vals else None

    def has_unknowns(self) -> bool:
        return any(e.usd is None for e in self._entries)

    def report(self) -> dict:
        return {
            "entries": [
                {
                    "label": e.label,
                    "kind": e.kind,
                    "usd": round(e.usd, 6) if e.usd is not None else None,
                    "details": e.details,
                    "note": e.note or None,
                }
                for e in self._entries
            ],
            "total_estimated_usd": round(self.total_estimated(), 6) if self.total_estimated() is not None else None,
            "total_measured_usd": round(self.total_measured(), 6) if self.total_measured() is not None else None,
            "has_unknown_costs": self.has_unknowns(),
            "warning": (
                "One or more cost entries are unknown. "
                "gemini-flash-lite-latest alias routing is unverified — "
                "actual cost may be 3× higher than lower bound. "
                "See BUG-001 in known_bugs.md."
            ) if self.has_unknowns() else None,
        }


def estimate_run_cost() -> dict:
    """Return a pre-run cost estimate for one full pipeline execution.
    All numbers are estimates until measured from actual API responses."""
    tracker = CostTracker()

    # Image generation — confirmed price
    tracker.add_estimated(
        "image_generation",
        units=1,
        price_per_unit=PRICE_TABLE["gemini-3.1-flash-image"]["cost_per_image"],
        note="confirmed — gemini-3.1-flash-image",
    )

    # DesignValidatorAgent — gemini-2.5-flash, estimated ~5K in + 1K out tokens
    inp, out = 5000, 1000
    pricing = PRICE_TABLE["gemini-2.5-flash"]
    validator_cost = inp / 1e6 * pricing["input_per_1m"] + out / 1e6 * pricing["output_per_1m"]
    tracker.add_estimated(
        "design_validator",
        usd=validator_cost,
        note="estimated ~5K input + 1K output tokens, gemini-2.5-flash",
    )

    # validate_sketch tool — gemini-2.5-flash with image input
    tracker.add_estimated(
        "validate_sketch_tool",
        usd=0.003,
        note="estimated ~3K input (incl. image tokens) + 500 output, gemini-2.5-flash",
    )

    # validate_seamstress tool — gemini-2.5-flash
    tracker.add_estimated(
        "validate_seamstress_tool",
        usd=0.003,
        note="estimated ~3K input + 500 output, gemini-2.5-flash",
    )

    # All flash-lite agents — price unknown due to alias
    tracker.add_estimated(
        "flash_lite_agents_lower_bound",
        usd=0.004,
        note=f"LOWER BOUND assuming 2.5-flash-lite pricing. "
             f"Actual may be 3× higher. See BUG-001.",
    )

    # Google Search grounding — TrendResearchAgent, 4 searches
    tracker.add_estimated(
        "google_search_grounding",
        units=4,
        price_per_unit=GOOGLE_SEARCH_GROUNDING["cost_per_request"],
        note="estimated — verify against actual billing before first run",
    )

    report = tracker.report()
    report["_note"] = (
        "This is a pre-run estimate only. Actual costs will be recorded in pipeline_log.json. "
        "Total does NOT include unknown flash-lite-latest routing cost."
    )
    return report


if __name__ == "__main__":
    import json
    print("Pre-run cost estimate for one pipeline execution:")
    print(json.dumps(estimate_run_cost(), indent=2))
