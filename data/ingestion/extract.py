"""Extract the raw StatsBomb files for the 2022 FIFA World Cup."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = PROJECT_ROOT / "open-data-master" / "open-data-master" / "data"
DESTINATION = PROJECT_ROOT / "data" / "raw" / "world-cup-2022"
MATCH_INDEX = Path("matches/43/106.json")


def extract(source: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError(f"Output already exists: {destination}")

    match_index = (source / MATCH_INDEX).read_bytes()
    matches = json.loads(match_index)
    match_ids = [match["match_id"] for match in matches]
    if any(type(match_id) is not int or match_id <= 0 for match_id in match_ids):
        raise ValueError("The match index contains an invalid match ID.")
    team_ids = {
        match[side][f"{side}_id"]
        for match in matches
        for side in ("home_team", "away_team")
    }
    if len(match_ids) != 64 or len(set(match_ids)) != 64 or len(team_ids) != 32:
        raise ValueError("Expected 64 unique matches and 32 teams for the 2022 World Cup.")

    missing_360 = []
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temporary:
        staged = Path(temporary) / destination.name
        for folder in (MATCH_INDEX.parent, "events", "lineups", "three-sixty"):
            (staged / folder).mkdir(parents=True, exist_ok=True)
        (staged / MATCH_INDEX).write_bytes(match_index)

        for match_id in sorted(match_ids):
            for folder in ("events", "lineups", "three-sixty"):
                file = Path(folder) / f"{match_id}.json"
                try:
                    payload = (source / file).read_bytes()
                except FileNotFoundError:
                    if folder != "three-sixty":
                        raise
                    missing_360.append(match_id)
                    continue
                (staged / file).write_bytes(payload)

        manifest = {
            "source": "https://github.com/hudl/open-data",
            "competition_id": 43,
            "season_id": 106,
            "match_count": len(match_ids),
            "team_count": len(team_ids),
            "missing_360_match_ids": missing_360,
        }
        (staged / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        staged.rename(destination)

    print(f"Extracted {len(match_ids)} StatsBomb matches to {destination}")
    print(f"360 files available for {len(match_ids) - len(missing_360)}/{len(match_ids)} matches")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, default=DEFAULT_SOURCE,
        help="StatsBomb snapshot's data directory (defaults to the local snapshot)",
    )
    args = parser.parse_args()
    try:
        extract(args.source, DESTINATION)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Extraction failed: {error}\n")
