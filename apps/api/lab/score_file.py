"""Write the daily shared score file from the scorecard: `python -m lab.score_file OUT`.

Only scores from sources on the allow-list are written. It is empty, because no source's sharing
terms have been checked: the owner must approve each one. So for now the file holds no scores.
"""

import json
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from heimdall_api.catalog import EFFORTS, SCORECARD, read_cards
from heimdall_api.score_file import VERSION, parse

from .scorecard import _replace

ALLOWED_SOURCES: frozenset[str] = frozenset()
"""Sources the owner has approved for sharing. Add one only with that approval."""


def export(
    cards: Sequence[Mapping[str, Any]], day: date, allowed: frozenset[str] = ALLOWED_SOURCES
) -> bytes:
    """Raises `score_file.Refused` rather than make a file that would not be read."""
    best: dict[tuple[str, ...], dict[str, Any]] = {}
    for card in cards:
        if card["variant"] is not None:
            continue  # Copies of the same model's scores.
        for s in card["scores"]:
            if s["source"] not in allowed or (
                s["effort"] is not None and s["effort"] not in EFFORTS
            ):
                continue
            item = {
                "model_id": card["model_id"],
                **{k: s[k] for k in ("area", "source", "effort", "value")},
                **{k: s[k] for k in ("test", "framework") if s.get(k)},
            }
            key = tuple(
                str(item.get(k) or "")
                for k in ("model_id", "area", "source", "test", "framework", "effort")
            )
            # The ranking takes the best of several results of one test, so only that is sent.
            if key not in best or item["value"] > best[key]["value"]:
                best[key] = item
    scores = [best[key] for key in sorted(best)]
    file = {"version": VERSION, "date": day.isoformat(), "scores": scores}
    data = json.dumps(file, allow_nan=False, separators=(",", ":")).encode()
    parse(data, day)
    return data


def main(arguments: Sequence[str]) -> None:
    if len(arguments) != 1:
        raise SystemExit("usage: python -m lab.score_file OUT")
    data = export(read_cards(SCORECARD), datetime.now(UTC).date())
    _replace(Path(arguments[0]), data)


if __name__ == "__main__":
    main(sys.argv[1:])
