"""Emit a release event as one JSON log line, so it reaches ELK like any service log (plan D13).

python -m tatkal_ops.events release_deployed --from <sha> --to <sha> [--model <sha>] [--reason TEXT]
"""

from __future__ import annotations

import argparse
import sys

from tatkal_common.logging import configure_logging, get_logger
from tatkal_contracts.events import LogEvent

ALLOWED = (
    LogEvent.RELEASE_DEPLOYED,
    LogEvent.ROLLBACK_TRIGGERED,
    LogEvent.MODEL_PROMOTED,
    LogEvent.MODEL_REJECTED,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tatkal_ops.events")
    parser.add_argument("event", choices=[e.value for e in ALLOWED])
    parser.add_argument("--from", dest="from_version", default="")
    parser.add_argument("--to", dest="to_version", default="")
    parser.add_argument("--model", dest="model_version", default="")
    parser.add_argument("--reason", action="append", default=[])
    args = parser.parse_args(argv)
    configure_logging("ops-events", args.to_version or "ops", None)
    get_logger(deployment="tatkalguard").info(
        args.event,
        from_version=args.from_version,
        to_version=args.to_version,
        model_version=args.model_version,
        reasons=args.reason,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
