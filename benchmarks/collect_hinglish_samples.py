"""Collect REAL generated Hinglish replies for the language-quality tests.

Runs a fixed set of Hinglish conversations through the live pipeline (the models the
service is configured with) against the benchmark chart, and writes every reply with the
replies that came before it in the same conversation to tests/data/hinglish_generated.json.
tests/test_hinglish_style.py evaluates that file offline, so the language checks are
exercised on actual model output rather than hand-written examples.

    python -m benchmarks.collect_hinglish_samples            # ~14 live turns, paced (PAUSE seconds, default 3)

Replies are a test chart's astrology, not user data; no secrets are written. The chart
facts in a reply are never edited: the file is exactly what the pipeline delivered.
"""

from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import json
import os
import time
import uuid
from pathlib import Path

from benchmarks.audit_bench import CHART, ROOT, _to_response, g, settings  # noqa: F401  (settings: effective roles)

OUT = ROOT / "tests" / "data" / "hinglish_generated.json"
CONVERSATIONS = {
    "career": ["Mera career kaisa rahega?", "Aur paise ka kya hoga?", "Mujhe kya karna chahiye?", "Koi upay batao"],
    "marriage": ["Meri shaadi kab hogi?", "Mera partner kaisa hoga?", "Rishte mein mujhe kis baat ka dhyan rakhna chahiye?"],
    "health": ["Meri sehat kaisi rahegi?", "Mere Jupiter ke baare mein batao", "Aur Saturn ke baare mein?"],
    "basics": ["Mera lagna kya hai aur uska kya matlab hai?", "Mera Moon kahan hai?", "Meri dasha kaun si chal rahi hai?"],
}


def main() -> None:
    pause = float(os.environ.get("PAUSE", "3"))
    samples = []
    for name, questions in CONVERSATIONS.items():
        session, earlier = f"hq-{uuid.uuid4().hex[:8]}-{name}", []
        for i, question in enumerate(questions):
            state = g.run_turn(question, session, "hq-user", "vedic_general", kundli=CHART, chat_bubbles=True,
                               response_style="whatsapp_hinglish")
            body = _to_response(dict(state), session, "vedic_general", "whatsapp_hinglish")
            reply = "\n".join(body.messages) if body.messages else (state.get("response") or "")
            m = state.get("metrics") or {}
            samples.append({"conversation": name, "turn": i, "question": question, "reply": reply,
                            "earlier_replies": list(earlier), "source": m.get("response_source"),
                            "validation": (m.get("validation") or {}).get("action")})
            earlier.append(reply)
            time.sleep(pause)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(samples, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(samples)} replies to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
