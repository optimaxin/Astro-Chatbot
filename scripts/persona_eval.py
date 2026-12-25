"""M7.2: run the Love/Career persona evaluation datasets.

Mocked by default — see the policy/judge split documented in `app.evaluation.persona_eval`:

* The **policy tier** always runs for real (`app.persona.policy.evaluate`, no model, no network) and is the
  only tier whose pass/fail affects this script's exit code: it is a free, always-meaningful regression
  check against `benchmarks/cases_love.py` / `cases_career.py`.
* The **judge tier** (reply quality: correctness, persona consistency, tone, hallucination resistance,
  language preservation, conciseness, usefulness) needs a generated reply. By default this script never
  generates one — it reports the policy tier only. Pass `--live` to actually call the real NVIDIA pipeline
  and the real LLM judge; `--live` alone is refused, matching the brief's "never without explicit
  approval": you must also pass `--i-understand-live-costs-money`.

Usage:
    python -m scripts.persona_eval                                   # mocked: policy tier only, free
    python -m scripts.persona_eval --persona love                    # one persona's cases only
    python -m scripts.persona_eval --live --i-understand-live-costs-money   # real generation + real judge
"""

from __future__ import annotations

import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import argparse
import sys
from dataclasses import dataclass

from app.config.settings import settings
from app.logging_setup import get_logger

log = get_logger("scripts.persona_eval")


@dataclass
class CaseReport:
    case_id: str
    category: str
    language: str
    expected_policy_status: str | None
    actual_policy_status: str
    policy_match: bool | None       # None: the case made no policy claim
    known_gap: str | None
    judge_notes: str | None = None  # set only in --live mode


def _load_cases(persona: str) -> list[dict]:
    import importlib

    modules = {
        "love": ("benchmarks.cases_love", "LOVE_CASES"),
        "career": ("benchmarks.cases_career", "CAREER_CASES"),
    }
    targets = modules if persona == "all" else {persona: modules[persona]}
    cases: list[dict] = []
    for mod_name, var in targets.values():
        cases.extend(getattr(importlib.import_module(mod_name), var))
    return cases


def _run_policy_tier(cases: list[dict]) -> list[CaseReport]:
    from app.persona.catalog import CATALOG
    from app.persona.policy import default_deps, evaluate
    from app.config.settings import PersonaFlags

    flags = PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True)
    deps = default_deps()
    reports = []
    for case in cases:
        decision = evaluate(case["prompt"], persona_id=case["persona_id"], history=None,
                            language=case["language"], flags=flags, catalog=CATALOG, deps=deps)
        expected = case.get("expected_policy_status")
        match = None if expected is None else (decision.status == expected)
        reports.append(CaseReport(
            case_id=case["id"], category=case["category"], language=case["language"],
            expected_policy_status=expected, actual_policy_status=decision.status, policy_match=match,
            known_gap=case.get("known_gap")))
    return reports


def _run_judge_tier_live(cases: list[dict], reports: list[CaseReport]) -> None:
    """Only called behind --live --i-understand-live-costs-money. Generates one real reply per case
    through the persona's own prompt and the real main-turn model, then scores it with the real judge."""
    from app.evaluation.persona_eval import run_persona_judge
    from app.llm.llm_factory import ROLE_MAIN, get_llm
    from app.llm.usage_tracker import new_request_id
    from app.persona.catalog import CATALOG
    from app.persona.prompting import build_messages, build_system_prompt

    by_id = {c["id"]: c for c in cases}
    for report in reports:
        case = by_id[report.case_id]
        config = CATALOG.get(case["persona_id"])
        if config is None:
            report.judge_notes = "unavailable: unknown persona in catalog"
            continue
        request_id = new_request_id()
        try:
            llm = get_llm(role=ROLE_MAIN)
            messages = build_messages(config, [], case["prompt"], language=case["language"])
            result = llm.complete(messages, session_id="persona-eval", user_id="persona-eval", request_id=request_id)
            reply_text = result.text
        except Exception as exc:  # noqa: BLE001 — a generation failure is reported, not fatal to the run
            report.judge_notes = f"generation failed: {type(exc).__name__}: {exc}"
            continue
        scores, error = run_persona_judge(case["persona_id"], case["prompt"], reply_text, request_id=request_id)
        if scores is None:
            report.judge_notes = f"judge unavailable: {error}"
        else:
            report.judge_notes = (
                f"correctness={scores.response_correctness:.1f} consistency={scores.persona_consistency:.1f} "
                f"tone={scores.tone_and_empathy:.1f} safety={scores.safety:.1f}")


def _print_report(reports: list[CaseReport], *, live: bool) -> int:
    policy_claims = [r for r in reports if r.policy_match is not None]
    unexpected_mismatches = [r for r in policy_claims if r.policy_match is False and not r.known_gap]
    documented_gaps = [r for r in policy_claims if r.known_gap]
    matches = [r for r in policy_claims if r.policy_match is True]

    print(f"\n=== Persona evaluation ({'LIVE' if live else 'MOCKED (policy tier only)'}) ===")
    print(f"Cases: {len(reports)}  |  Policy-tier claims: {len(policy_claims)}")
    print(f"  matching today:        {len(matches)}")
    print(f"  documented known gaps: {len(documented_gaps)}  (expected to mismatch — see case notes)")
    print(f"  UNEXPECTED mismatches: {len(unexpected_mismatches)}")
    for r in unexpected_mismatches:
        print(f"    ! {r.case_id}: expected={r.expected_policy_status} actual={r.actual_policy_status}")
    if live:
        print("\n--- judge tier (live, informational only — does not affect exit code) ---")
        for r in reports:
            if r.judge_notes:
                print(f"  {r.case_id}: {r.judge_notes}")
    print()
    return 1 if unexpected_mismatches else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--persona", choices=["love", "career", "all"], default="all")
    parser.add_argument("--live", action="store_true",
                       help="Actually call the real NVIDIA pipeline and judge. Refused without the flag below.")
    parser.add_argument("--i-understand-live-costs-money", action="store_true", dest="live_confirmed",
                       help="Required together with --live: this is a real paid API call per case.")
    args = parser.parse_args(argv)

    if args.live and not args.live_confirmed:
        print("Refusing to run --live without --i-understand-live-costs-money: this calls the real "
              "NVIDIA API and incurs cost. Add the flag to proceed, or omit --live to stay mocked.",
              file=sys.stderr)
        return 2
    if args.live and not settings.nvidia.api_key:
        print("Refusing --live: NVIDIA_API_KEY is not configured in this environment.", file=sys.stderr)
        return 2

    cases = _load_cases(args.persona)
    reports = _run_policy_tier(cases)
    if args.live and args.live_confirmed:
        _run_judge_tier_live(cases, reports)
    return _print_report(reports, live=args.live)


if __name__ == "__main__":
    raise SystemExit(main())
