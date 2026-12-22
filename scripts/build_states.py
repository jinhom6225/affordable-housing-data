"""Download the HUD layers and update the files under docs/.

Usage: python3 -I scripts/build_states.py --gazetteer 2024_Gaz_zcta_national.txt
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
# ``python3 -I`` leaves the repository root off the import path.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ahd import arcgis, build  # noqa: E402


def main() -> int:
    """Run the build and return the process exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gazetteer", type=Path, required=True)
    parser.add_argument("--docs", type=Path, default=ROOT / "docs")
    parser.add_argument(
        "--accept-drop",
        action="append",
        default=[],
        metavar="ST",
        help="accept that this state lost records or disappeared; repeatable",
    )
    parser.add_argument("--verbose", action="store_true", help="log each layer")
    args = parser.parse_args()

    def fetch(spec: arcgis.LayerSpec, where: str) -> list[dict[str, Any]]:
        rows = arcgis.fetch_layer(spec, where)
        if args.verbose:
            print(f"fetched {spec.name} rows={len(rows)}", file=sys.stderr)
        return rows

    try:
        stats = build.run(
            build.Paths(args.docs.resolve()),
            gazetteer_path=args.gazetteer,
            now=datetime.now(UTC),
            fetch=fetch,
            accept_drop=args.accept_drop,
        )
    except (arcgis.ArcgisError, build.GuardError, OSError, ValueError) as error:
        print(f"failed: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    summary = f"stats={json.dumps(stats, separators=(',', ':'))}"
    if stats["unchanged"]:
        print(f"unchanged {summary}")
    else:
        print(f"wrote states={stats['states']} places={stats['places']} {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
