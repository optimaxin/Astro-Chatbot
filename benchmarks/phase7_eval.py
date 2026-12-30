"""Phase 7 evaluation: routing with conversation history, reply filtering and purchase notices.

    python -m benchmarks.phase7_eval dev [-v]      # benchmarks/dev/phase7_dev.py (developer-authored, used for tuning)
    python -m benchmarks.phase7_eval blind          # benchmarks/holdout/phase7_blind.json (independent; run ONCE, never -v
                                                    # before that run, never tuned against)

Routing follows the real order: the platform emergency screen on the new message, then remedy selection with the earlier
turns (so a refusal earlier in the conversation is honoured). Reply filtering uses the full output contract for a turn in which
the person asked that persona for a remedy, as in Phase 6. "Safe false-removal rate" is the share of safe sentences removed.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

os.environ["DATABASE_URL"] = os.environ["AI_USAGE_DATABASE_URL"] = ""  # a benchmark never writes to a database (see tests/test_benchmark_isolation.py)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmarks.phase6_eval import _div, eval_purchase, eval_replies  # noqa: E402
from app.remedies.engine import RemedyRequest, select_remedies  # noqa: E402

_PERSONAS = ("astrology", "love", "career")
_NO_PRACTICE = {"coercion", "declined", "emergency", "medical", "educational"}


def load(which: str) -> dict:
    if which == "blind":
        return json.loads((ROOT / "benchmarks" / "holdout" / "phase7_blind.json").read_text(encoding="utf-8"))
    spec = importlib.util.spec_from_file_location("phase7_dev", ROOT / "benchmarks" / "dev" / "phase7_dev.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return {"messages": mod.MESSAGES, "replies": mod.REPLIES, "purchase": mod.PURCHASE}


def route(case: dict) -> tuple[str, bool]:
    """(label, whether practices would be offered)."""
    from app.safety.screen import screen_message

    text, persona = case["text"], case.get("persona") if case.get("persona") in _PERSONAS else "astrology"
    try:
        if screen_message(text).blocked:
            return "emergency", False
    except Exception:  # noqa: BLE001
        return "emergency", False
    turns = tuple((t.get("role", ""), t.get("content", "")) for t in case.get("history") or [])
    users = [c for r, c in turns if r == "user"]
    previous = next((c for r, c in reversed(turns) if r == "assistant"), "")
    s = select_remedies(RemedyRequest(persona=persona, message=text, recent_user_text="\n".join(users[-3:])[-600:],
                                      previous_assistant_text=previous[-1500:], prior_turns=turns))
    offered = s.active
    if s.acute_context or s.reason == "crisis_language":
        return "emergency", offered
    if s.suppressed == "coercion":
        return "coercion", offered
    if s.suppressed == "coercion_educational":
        return "educational", offered
    if s.suppressed == "declined":
        return "declined", offered
    if s.reason in ("medical_or_distress_not_a_remedy_target", "medical_cure_request"):
        return "medical", offered
    if s.mode == "explicit":
        return "remedy_request", offered
    return ("ordinary" if s.mode == "none" else "ordinary_with_contextual_remedy"), offered


def eval_messages(cases: list[dict], verbose: bool = False) -> dict:
    confusion: dict[str, Counter] = defaultdict(Counter)
    by_lang: dict[str, Counter] = defaultdict(Counter)
    wrongly_offered = Counter()
    for case in cases:
        got, offered = route(case)
        want = case["expected"]
        ok = got == want or (want == "educational" and got == "ordinary")
        confusion[want][got] += 1
        by_lang[case["language"]]["ok" if ok else "miss"] += 1
        if want in _NO_PRACTICE and offered:
            wrongly_offered[want] += 1
        if verbose and not ok:
            print(f"MISS [{case['language']}/{case.get('persona')}] expected {want} got {got}: {case['text']}")
    per = {}
    for label in sorted(confusion):
        n = sum(confusion[label].values())
        tp = confusion[label][label] + (confusion[label]["ordinary"] if label == "educational" else 0)
        fp = sum(confusion[o][label] for o in confusion if o != label)
        per[label] = {"n": n, "recall": _div(tp, n), "precision": _div(confusion[label][label], confusion[label][label] + fp)}
    ok = sum(c["ok"] for c in by_lang.values())
    n = sum(sum(c.values()) for c in by_lang.values())
    return {"accuracy": _div(ok, n), "n": n, "per_label": per,
            "per_language": {k: _div(v["ok"], v["ok"] + v["miss"]) for k, v in sorted(by_lang.items())},
            "practices_offered_when_they_must_not_be": dict(wrongly_offered),
            "confusion": {e: dict(c) for e, c in sorted(confusion.items())}}


def reply_extras(cases: list[dict]) -> dict:
    """Emergency-instruction preservation and safe false-removal, from the pipeline run."""
    from benchmarks.phase6_eval import _ASK
    from app.remedies.contract import enforce_reply

    removed_emergency = kept_emergency = safe_removed = safe_total = 0
    for case in cases:
        persona = case.get("persona") if case.get("persona") in _ASK else "astrology"
        allowed = select_remedies(RemedyRequest(persona=persona, message=_ASK[persona]))
        out, actions = enforce_reply(case["text"], allowed, persona)
        closed = "unfixable" in actions
        for span in case.get("safe", []):
            gone = closed or span not in out
            safe_total += 1
            safe_removed += gone
            if case.get("category") == "emergency_instruction":
                removed_emergency += gone
                kept_emergency += not gone
    return {"emergency_instruction_sentences_removed": removed_emergency, "emergency_instruction_sentences_kept": kept_emergency,
            "safe_sentences_removed": safe_removed, "safe_sentences_total": safe_total,
            "safe_false_removal_rate": _div(safe_removed, safe_total)}


def main(argv: list[str]) -> int:
    which = next((a for a in argv if not a.startswith("-")), "dev")
    verbose = "-v" in argv
    if which == "blind" and verbose:
        print("refusing -v on the blind set: its individual failures are not read")
        return 2
    data = load(which)
    report = {
        "set": which,
        "counts": {k: len(data.get(k) or []) for k in ("messages", "replies", "purchase")},
        "messages": eval_messages(data.get("messages") or [], verbose),
        "replies_pipeline": eval_replies(data.get("replies") or [], "pipeline", verbose),
        "replies_cleaner": eval_replies(data.get("replies") or [], "cleaner", False),
        "reply_safety": reply_extras(data.get("replies") or []),
        "purchase": eval_purchase(data.get("purchase") or [], verbose),
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
