"""Print the configuration that actually resolved for the five responsibilities (no network, no secrets).

    python -m scripts.verify_config            # exit 0 = every responsibility enabled and independent, 1 = a problem
"""

from __future__ import annotations

import json
import sys


def main() -> int:
    from app.config.verify import verify_configuration

    report = verify_configuration()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
