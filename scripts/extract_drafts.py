"""Build draft records for every LoL game in the GRID hackathon data.

Reads each series feed, keeps only the draft actions (bans/picks) and joins
them with meta/games.csv for result, patch, sides and event context.

Outputs (paths configurable):
  data/derived/drafts.jsonl.gz   one line per game: full ordered draft + result
  artifacts/aggregates.json      aggregate statistics + model card (committed)

The raw data is never modified or copied into the project.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import sys
import time
from collections import defaultdict

import zstandard

DRAFT_EVENT_TYPES = {"team-picked-character", "team-banned-character"}


def load_games(data_dir: str) -> dict[str, list[dict]]:
    path = os.path.join(data_dir, "meta", "games.csv")
    by_series: dict[str, list[dict]] = defaultdict(list)
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["title"] != "lol":
                continue
            by_series[row["series_id"]].append(row)
    for rows in by_series.values():
        rows.sort(key=lambda r: int(r["game_number"]))
    return by_series


def load_series(data_dir: str) -> dict[str, dict]:
    path = os.path.join(data_dir, "lol", "series.csv")
    out: dict[str, dict] = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            out[row["series_id"]] = {"event": row["event"], "stage": row["stage"],
                                     "scheduled_start": row["scheduled_start"]}
    return out


def extract_series(path: str) -> dict[str, dict[int, dict]]:
    """Return {game_id: {action_id: action}} for one series feed."""
    games: dict[str, dict[int, dict]] = defaultdict(dict)
    with zstandard.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if '"draftActions"' not in line:
                continue
            env = json.loads(line)
            for event in env.get("events", []):
                if event.get("type") not in DRAFT_EVENT_TYPES:
                    continue
                for scope in ("seriesStateDelta", "seriesState"):
                    state = event.get(scope) or {}
                    for game in state.get("games", []):
                        gid = game.get("id")
                        if not gid:
                            continue
                        for action in game.get("draftActions") or []:
                            seq = action.get("sequenceNumber")
                            if seq is None:
                                continue
                            games[gid][int(seq)] = {
                                "seq": int(seq),
                                "type": action.get("type"),
                                "drafter": (action.get("drafter") or {}).get("id"),
                                "character": (action.get("draftable") or {}).get("name"),
                                "character_id": (action.get("draftable") or {}).get("id"),
                            }
    return games


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=os.environ.get(
        "STL_DATA_DIR",
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "..", "stl-hackathon-2026-grid-starter")))
    ap.add_argument("--out", default="data/derived/drafts.jsonl.gz")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    games_meta = load_games(args.data_dir)
    series_meta = load_series(args.data_dir)
    series_files = sorted(
        (sid, os.path.join(args.data_dir, "lol", f"events_{sid}_grid.jsonl.zst"))
        for sid in games_meta
    )
    if args.limit:
        series_files = series_files[: args.limit]

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    t0 = time.time()
    wrote = 0
    no_draft = 0
    games_written = 0
    with gzip.open(args.out, "wt", encoding="utf-8") as out:
        for i, (sid, path) in enumerate(series_files, 1):
            if not os.path.exists(path):
                continue
            drafts = extract_series(path)
            for row in games_meta[sid]:
                gid = row["game_id"]
                actions = [drafts[gid][s] for s in sorted(drafts.get(gid, {}))]
                if not actions:
                    no_draft += 1
                    continue
                sides = {row["team1_id"]: row["team1_side"], row["team2_id"]: row["team2_side"]}
                teams = {row["team1_id"]: row["team1_name"], row["team2_id"]: row["team2_name"]}
                for action in actions:
                    action["drafter_side"] = sides.get(action["drafter"])
                record = {
                    "series_id": sid,
                    "game_id": gid,
                    "game_number": int(row["game_number"]),
                    "event": series_meta.get(sid, {}).get("event", ""),
                    "stage": series_meta.get(sid, {}).get("stage", ""),
                    "patch": row["patch"],
                    "started_at": row["started_at"],
                    "winner_team_id": row["winner_team_id"] or None,
                    "team1": {"id": row["team1_id"], "name": row["team1_name"],
                              "side": row["team1_side"]},
                    "team2": {"id": row["team2_id"], "name": row["team2_name"],
                              "side": row["team2_side"]},
                    "draft": [
                        {"seq": a["seq"], "type": a["type"], "team_id": a["drafter"],
                         "team_side": a["drafter_side"], "champion": a["character"]}
                        for a in actions
                    ],
                }
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                games_written += 1
            wrote += 1
            if i % 50 == 0:
                print(f"{i}/{len(series_files)} series, {games_written} games, "
                      f"{time.time() - t0:.0f}s", file=sys.stderr, flush=True)

    print(json.dumps({"series": wrote, "games": games_written,
                      "games_without_draft": no_draft,
                      "seconds": round(time.time() - t0, 1), "out": args.out}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
