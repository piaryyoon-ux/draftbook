"""Tests for the Draftbook pipeline.

The parser test builds a miniature GRID feed in memory, so the suite runs with
no hackathon data on disk (CI friendly).
"""
from __future__ import annotations

import json
import os
import sys

import pytest
import zstandard

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import build_artifacts as ba  # noqa: E402
import extract_drafts as ed  # noqa: E402

BLUE, RED = "100", "200"


def action(seq: int, kind: str, team: str, champ: str) -> dict:
    return {"sequenceNumber": seq, "type": kind, "drafter": {"id": team},
            "draftable": {"name": champ, "id": champ.lower()}}


def envelope(actions: list[dict]) -> str:
    return json.dumps({
        "occurredAt": "2026-01-01T00:00:00Z",
        "events": [{
            "type": "team-picked-character" if actions[-1]["type"] == "pick" else "team-banned-character",
            "seriesStateDelta": {"games": [{"id": "g1", "draftActions": actions}]},
        }],
    })


def write_feed(path: str, actions: list[dict]) -> None:
    lines = [json.dumps({"occurredAt": "t", "events": [{"type": "player-killed-player"}]})]
    lines += [envelope([a]) for a in actions]
    with zstandard.open(path, "wt", encoding="utf-8") as f:
        f.write("\n".join(lines))


def test_extract_series_rebuilds_draft_order(tmp_path):
    feed = tmp_path / "feed.jsonl.zst"
    actions = [
        action(1, "ban", BLUE, "Ashe"), action(2, "ban", RED, "Kalista"),
        action(3, "ban", BLUE, "Varus"), action(4, "ban", RED, "Rumble"),
        action(5, "ban", BLUE, "Aurora"), action(6, "ban", RED, "Azir"),
        action(7, "pick", BLUE, "Skarner"), action(8, "pick", RED, "Viktor"),
        action(9, "pick", RED, "Corki"), action(10, "pick", BLUE, "K'Sante"),
        action(11, "pick", BLUE, "Yone"), action(12, "pick", RED, "Kai'Sa"),
        action(13, "ban", RED, "Ziggs"), action(14, "ban", BLUE, "Gwen"),
        action(15, "ban", RED, "Bard"), action(16, "ban", BLUE, "Yunara"),
        action(17, "pick", RED, "Ambessa"), action(18, "pick", BLUE, "Orianna"),
        action(19, "pick", BLUE, "Rell"), action(20, "pick", RED, "Alistar"),
    ]
    write_feed(str(feed), actions)
    drafts = ed.extract_series(str(feed))
    ordered = [drafts["g1"][s] for s in sorted(drafts["g1"])]
    assert [a["character"] for a in ordered] == [a["draftable"]["name"] for a in actions]
    assert sum(1 for a in ordered if a["type"] == "pick") == 10
    assert sum(1 for a in ordered if a["type"] == "ban") == 10


def game_row(game_number: int, winner: str = BLUE, patch: str = "15.1",
             blue_pick: str = "Skarner", red_pick: str = "Viktor") -> dict:
    return {
        "series_id": "1", "game_id": f"g{game_number}", "game_number": game_number,
        "event": "Test Cup", "stage": "Groups", "patch": patch,
        "started_at": f"2025-0{game_number}-01T00:00:00Z", "winner_team_id": winner,
        "team1": {"id": BLUE, "name": "Blue Team", "side": "blue"},
        "team2": {"id": RED, "name": "Red Team", "side": "red"},
        "draft": [
            {"seq": 7, "type": "pick", "team_id": BLUE, "team_side": "blue", "champion": blue_pick},
            {"seq": 8, "type": "pick", "team_id": RED, "team_side": "red", "champion": red_pick},
            {"seq": 1, "type": "ban", "team_id": RED, "team_side": "red", "champion": "Ashe"},
        ],
    }


def test_rate_and_smoothing():
    assert ba.rate(1, 4) == 0.25
    assert ba.rate(0, 0) == 0.0
    stats = ba.champion_stats([game_row(1), game_row(2)], "all")
    skarner = next(s for s in stats if s["champion"] == "Skarner")
    assert skarner["picks"] == 2 and skarner["wins"] == 2
    assert skarner["smoothed_win_rate"] < 1.0  # prior keeps a 2-0 champion honest


def test_pick_bans_splits_sides():
    row = game_row(1)
    picks, own_bans, opp_bans = ba.pick_bans(row, BLUE)
    assert picks == ["Skarner"]
    assert own_bans == []
    assert opp_bans == ["Ashe"]
    picks_red, _, opp_bans_red = ba.pick_bans(row, RED)
    assert picks_red == ["Viktor"]
    assert opp_bans_red == []


def test_team_stats_counts_games_and_sides():
    rows = [game_row(1), game_row(2, winner=RED)]
    teams = {t["id"]: t for t in ba.team_stats(rows, "all")}
    blue = teams[BLUE]
    assert blue["games"] == 2 and blue["wins"] == 1
    assert blue["by_side"]["blue"]["games"] == 2
    assert blue["champions_picked"][0]["champion"] == "Skarner"
    assert blue["bans_against"][0]["champion"] == "Ashe"


def test_fearless_report_flags_repeats():
    two = [game_row(1), game_row(2, blue_pick="Yone", red_pick="Corki")]
    assert ba.fearless_report(two)[0]["series_3plus"] == 0   # only two games, not audited

    clean = [game_row(1), game_row(2, blue_pick="Yone", red_pick="Corki"),
             game_row(3, winner=RED, blue_pick="Rell", red_pick="Alistar")]
    report = ba.fearless_report(clean)[0]
    assert report["series_3plus"] == 1
    assert report["series_3plus_with_repeat"] == 0
    assert report["avg_unique_pick_ratio"] == 1.0

    repeat = [game_row(1), game_row(2, blue_pick="Yone", red_pick="Corki"),
              game_row(3, winner=RED, blue_pick="Skarner", red_pick="Alistar")]
    assert ba.fearless_report(repeat)[0]["series_3plus_with_repeat"] == 1


def test_symmetric_model_matrix():
    rows = [game_row(1), game_row(2, winner=RED)]
    x, y, champs = ba.build_matrix(rows)
    idx = {c: i for i, c in enumerate(champs)}
    # first example is blue team winning with Skarner against Viktor
    assert x[0][idx["Skarner"]] == 1.0
    assert x[0][idx["Viktor"]] == -1.0
    assert x[0][-1] == 1.0            # blue side sign
    assert x[1][idx["Viktor"]] == 1.0 or x[3][idx["Viktor"]] == 1.0
    assert y.sum() == 2 and len(y) == 4


def test_comfort_erosion_uses_own_pool():
    rows = [game_row(1), game_row(2, blue_pick="Yone"), game_row(3, blue_pick="Rell")]
    teams = {t["id"]: t for t in ba.team_stats(rows, "all")}
    erosion = teams[BLUE]["comfort_erosion"]
    assert erosion["g1"]["picks"] == 1
    # Skarner is the team's only pick, so it is always in the top-10 pool
    assert erosion["g1"]["top10_share"] == 1.0
    assert erosion["season"]["top10_share"] == 1.0


def test_artifact_shape_if_present():
    path = os.path.join(os.path.dirname(__file__), "..", "artifacts", "aggregates.json")
    if not os.path.exists(path):
        pytest.skip("no artifact built yet")
    data = json.load(open(path, encoding="utf-8"))
    assert data["meta"]["games"] > 1000
    assert "all" in data["scopes"] and "season_2026" in data["scopes"]
    model = data["model"]
    assert model["validation"]["accuracy"] > 0.5
    assert model["validation"]["logloss"] < 0.72
    assert len(model["coefficients"]) > 100
