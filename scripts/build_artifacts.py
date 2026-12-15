"""Turn extracted drafts into the aggregate statistics the app reads.

Only aggregates (counts, rates, model coefficients) are written here, so the
artifact may live in the public repository. The per-game draft extract stays in
data/derived/ and is git-ignored, as the GRID license requires.
"""
from __future__ import annotations

import collections
import datetime as dt
import gzip
import json
import os

import numpy as np

SCOPES = ("all", "season_2026")


def load_drafts(path: str) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def is_2026(row: dict) -> bool:
    return row["started_at"][:4] == "2026"


def in_scope(row: dict, scope: str) -> bool:
    return scope == "all" or is_2026(row)


def team_games(rows: list[dict], scope: str) -> dict[str, list[dict]]:
    """Map team id -> rows, each row annotated with side/opponent/win."""
    out: dict[str, list[dict]] = collections.defaultdict(list)
    for row in rows:
        if not in_scope(row, scope) or not row["winner_team_id"]:
            continue
        for me, other in ((row["team1"], row["team2"]), (row["team2"], row["team1"])):
            out[me["id"]].append({
                "row": row, "me": me, "other": other,
                "win": row["winner_team_id"] == me["id"],
                "side": me["side"],
            })
    return out


def pick_bans(row: dict, team_id: str) -> tuple[list[str], list[str], list[str]]:
    """Return (own picks, own bans, opponent bans) in draft order."""
    picks = [a["champion"] for a in row["draft"]
             if a["type"] == "pick" and str(a["team_id"]) == str(team_id)]
    own_bans = [a["champion"] for a in row["draft"]
                if a["type"] == "ban" and str(a["team_id"]) == str(team_id)]
    opp_bans = [a["champion"] for a in row["draft"]
                if a["type"] == "ban" and str(a["team_id"]) != str(team_id)]
    return picks, own_bans, opp_bans


def rate(wins: int, n: int) -> float:
    return round(wins / n, 4) if n else 0.0


def champion_stats(rows: list[dict], scope: str) -> list[dict]:
    picks: collections.Counter = collections.Counter()
    bans: collections.Counter = collections.Counter()
    wins: collections.Counter = collections.Counter()
    for row in rows:
        if not in_scope(row, scope) or not row["winner_team_id"]:
            continue
        for action in row["draft"]:
            champ = action["champion"]
            if not champ:
                continue
            if action["type"] == "pick":
                picks[champ] += 1
                if str(action["team_id"]) == str(row["winner_team_id"]):
                    wins[champ] += 1
            else:
                bans[champ] += 1
    n_games = sum(1 for r in rows if in_scope(r, scope) and r["winner_team_id"])
    out = []
    for champ in sorted(set(picks) | set(bans)):
        p, w, b = picks[champ], wins[champ], bans[champ]
        # Beta(4,4) prior smooths small samples toward 50%
        smoothed = (w + 4) / (p + 8) if p else 0.5
        out.append({
            "champion": champ, "picks": p, "wins": w, "losses": p - w,
            "bans": b, "pick_rate": rate(p, n_games), "ban_rate": rate(b, n_games),
            "presence_rate": rate(p + b, n_games), "win_rate": rate(w, p),
            "smoothed_win_rate": round(smoothed, 4),
        })
    out.sort(key=lambda c: (-c["presence_rate"], c["champion"]))
    return out


def _comfort_erosion(buckets: dict[str, collections.Counter],
                     pick_count: collections.Counter) -> dict[str, dict]:
    """How much of a team's comfort pool survives as the fearless series goes on."""
    top10 = {c for c, _ in pick_count.most_common(10)}
    total_picks = sum(sum(b.values()) for b in buckets.values())
    out = {}
    for bucket, counter in buckets.items():
        picks = sum(counter.values())
        if not picks:
            continue
        hits = sum(k for c, k in counter.items() if c in top10)
        avg_count = sum(pick_count[c] * k for c, k in counter.items()) / picks
        out[bucket] = {"picks": picks, "top10_share": rate(hits, picks),
                       "avg_season_pick_count": round(avg_count, 2)}
    out["season"] = {"picks": total_picks, "top10_share": rate(
        sum(k for c, k in pick_count.items() if c in top10), total_picks), "avg_season_pick_count": 0}
    return out


def _bucket_rows(buckets: dict[str, collections.Counter],
                 bucket_wins: dict[str, collections.Counter]) -> dict[str, list[dict]]:
    out = {}
    for bucket, counter in buckets.items():
        rows = [{"champion": c, "count": k, "wins": bucket_wins[bucket][c],
                 "win_rate": rate(bucket_wins[bucket][c], k)} for c, k in counter.items()]
        rows.sort(key=lambda r: (-r["count"], r["champion"]))
        out[bucket] = rows
    return out


def _pocket_picks(buckets: dict[str, collections.Counter]) -> list[dict]:
    """Champions a team only brings out once the pool has shrunk (Game 3+)."""
    early = set(buckets.get("g1", {})) | set(buckets.get("g2", {}))
    late = collections.Counter()
    for bucket in ("g3", "g4plus"):
        late.update(buckets.get(bucket, {}))
    pocket = [{"champion": c, "count": k} for c, k in late.items() if c not in early]
    pocket.sort(key=lambda r: (-r["count"], r["champion"]))
    return pocket


def league_summary(rows: list[dict]) -> dict:
    """Game-number shape of the whole dataset: how the fearless pool shrinks."""
    by_number: dict[int, dict] = collections.defaultdict(
        lambda: {"games": 0, "champions": collections.Counter(), "series": set()})
    for row in rows:
        if not row["winner_team_id"]:
            continue
        num = int(row["game_number"])
        by_number[num]["games"] += 1
        by_number[num]["series"].add(row["series_id"])
        for action in row["draft"]:
            if action["type"] == "pick" and action["champion"]:
                by_number[num]["champions"][action["champion"]] += 1
    out = {}
    for num, data in sorted(by_number.items()):
        champs = data["champions"]
        out[str(num)] = {
            "games": data["games"],
            "series": len(data["series"]),
            "distinct_champions": len(champs),
            "picks": sum(champs.values()),
            "top_champions": [{"champion": c, "count": k}
                              for c, k in champs.most_common(10)],
        }
    return out


def team_stats(rows: list[dict], scope: str) -> list[dict]:
    games = team_games(rows, scope)
    out = []
    for team_id, entries in games.items():
        n = len(entries)
        wins = sum(1 for e in entries if e["win"])
        pick_count: collections.Counter = collections.Counter()
        pick_wins: collections.Counter = collections.Counter()
        first_picks: collections.Counter = collections.Counter()
        ban_made: collections.Counter = collections.Counter()
        ban_against: collections.Counter = collections.Counter()
        ban_against_wins: collections.Counter = collections.Counter()
        by_number: dict[int, dict] = collections.defaultdict(lambda: {"games": 0, "wins": 0})
        buckets: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        bucket_wins: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        by_side: dict[str, dict] = collections.defaultdict(lambda: {"games": 0, "wins": 0})
        events: collections.Counter = collections.Counter()
        picks_per_game = 0
        for e in entries:
            row = e["row"]
            picks, own_bans, opp_bans = pick_bans(row, team_id)
            picks_per_game += len(picks)
            for champ in picks:
                pick_count[champ] += 1
                if e["win"]:
                    pick_wins[champ] += 1
            if picks:
                first_picks[picks[0]] += 1
            for champ in own_bans:
                ban_made[champ] += 1
            for champ in opp_bans:
                ban_against[champ] += 1
                if e["win"]:
                    ban_against_wins[champ] += 1
            num = int(row["game_number"])
            bucket = "g1" if num == 1 else "g2" if num == 2 else "g3" if num == 3 else "g4plus"
            for champ in picks:
                buckets[bucket][champ] += 1
                if e["win"]:
                    bucket_wins[bucket][champ] += 1
            by_number[num]["games"] += 1
            by_number[num]["wins"] += 1 if e["win"] else 0
            by_side[e["side"]]["games"] += 1
            by_side[e["side"]]["wins"] += 1 if e["win"] else 0
            events[row["event"]] += 1

        picked = [{"champion": c, "count": p, "wins": pick_wins[c],
                   "win_rate": rate(pick_wins[c], p), "pick_rate": rate(p, n),
                   "first_picks": first_picks[c]}
                  for c, p in pick_count.items()]
        picked.sort(key=lambda c: (-c["count"], -c["wins"], c["champion"]))

        bans = [{"champion": c, "count": b} for c, b in ban_made.items()]
        bans.sort(key=lambda c: (-c["count"], c["champion"]))

        against = []
        for champ, b in ban_against.items():
            wins_banned = ban_against_wins[champ]
            available = [e for e in entries
                         if champ not in pick_bans(e["row"], team_id)[2]]
            wins_avail = sum(1 for e in available if e["win"])
            against.append({
                "champion": champ, "count": b,
                "win_rate_when_banned": rate(wins_banned, b),
                "games_when_available": len(available),
                "win_rate_when_available": rate(wins_avail, len(available)),
                "delta": round(rate(wins_banned, b) - rate(wins_avail, len(available)), 4)
                if b >= 2 and len(available) >= 2 else None,
            })
        against.sort(key=lambda c: (-c["count"], c["champion"]))

        out.append({
            "id": team_id,
            "name": entries[0]["me"]["name"],
            "games": n, "wins": wins, "win_rate": rate(wins, n),
            "first_pick_share": round(sum(first_picks.values()) / n, 4) if n else 0,
            "avg_picks_per_game": round(picks_per_game / n, 2) if n else 0,
            "events": sorted(events.items(), key=lambda kv: -kv[1]),
            "champions_picked": picked,
            "bans_made": bans,
            "bans_against": against,
            "position_picks": _bucket_rows(buckets, bucket_wins),
            "pocket_picks": _pocket_picks(buckets),
            "comfort_erosion": _comfort_erosion(buckets, pick_count),
            "first_picks": [{"champion": c, "count": k, "share": rate(k, n)}
                            for c, k in first_picks.most_common()],
            "by_game_number": {str(k): {"games": v["games"], "wins": v["wins"],
                                        "win_rate": rate(v["wins"], v["games"])}
                               for k, v in sorted(by_number.items())},
            "by_side": {k: {"games": v["games"], "wins": v["wins"],
                            "win_rate": rate(v["wins"], v["games"])}
                        for k, v in by_side.items()},
        })
    out.sort(key=lambda t: (-t["games"], t["name"]))
    return out


def fearless_report(rows: list[dict]) -> list[dict]:
    """Repeat-pick analysis: how often a series reused a champion."""
    by_series: dict[str, list[dict]] = collections.defaultdict(list)
    for row in rows:
        if row["winner_team_id"]:
            by_series[row["series_id"]].append(row)
    per_event: dict[str, dict] = collections.defaultdict(
        lambda: {"series": 0, "series_3plus": 0, "series_with_repeat": 0,
                 "games": 0, "unique_ratio": []})
    for games in by_series.values():
        games.sort(key=lambda r: int(r["game_number"]))
        event = games[0]["event"]
        bucket = per_event[event]
        bucket["series"] += 1
        bucket["games"] += len(games)
        picked_split = []
        for g in games:
            picked_split.append([a["champion"] for a in g["draft"] if a["type"] == "pick"])
        flat = [c for gp in picked_split for c in gp]
        if flat:
            bucket["unique_ratio"].append(len(set(flat)) / len(flat))
        repeat = False
        seen: set[str] = set()
        for gp in picked_split:
            if seen & set(gp):
                repeat = True
            seen |= set(gp)
        if len(games) >= 3:
            bucket["series_3plus"] += 1
            bucket["series_with_repeat"] += 1 if repeat else 0
    out = []
    for event, b in per_event.items():
        out.append({
            "event": event, "series": b["series"], "games": b["games"],
            "series_3plus": b["series_3plus"],
            "series_3plus_with_repeat": b["series_with_repeat"],
            "repeat_share_of_3plus": rate(b["series_with_repeat"], b["series_3plus"]),
            "avg_unique_pick_ratio": round(float(np.mean(b["unique_ratio"])), 4)
            if b["unique_ratio"] else None,
        })
    out.sort(key=lambda e: (e["repeat_share_of_3plus"], e["event"]))
    return out


# ---------------------------------------------------------------- model
def build_matrix(rows: list[dict], keep_side: bool = True, champs: list[str] | None = None):
    """Symmetric design: one-hot(our picks) - one-hot(opponent picks) + side sign.

    A team is credited for the champions it drafted and debited for the ones it
    handed over, so the same coefficient set explains both sides of a game.
    """
    usable = [r for r in rows if r["winner_team_id"]]
    if champs is None:
        champs = sorted({a["champion"] for r in usable for a in r["draft"]
                         if a["type"] == "pick" and a["champion"]})
    index = {c: i for i, c in enumerate(champs)}
    rows_x, ys = [], []
    for r in usable:
        for me, other in ((r["team1"], r["team2"]), (r["team2"], r["team1"])):
            x = np.zeros(len(champs) + (1 if keep_side else 0))
            for a in r["draft"]:
                if a["type"] != "pick" or not a["champion"]:
                    continue
                if a["champion"] not in index:
                    continue  # champion released after the training window
                if str(a["team_id"]) == str(me["id"]):
                    x[index[a["champion"]]] += 1.0
                elif str(a["team_id"]) == str(other["id"]):
                    x[index[a["champion"]]] -= 1.0
            if keep_side:
                x[-1] = 1.0 if me["side"] == "blue" else -1.0
            rows_x.append(x)
            ys.append(1.0 if str(r["winner_team_id"]) == str(me["id"]) else 0.0)
    return np.array(rows_x), np.array(ys), champs


def fit_logistic(x: np.ndarray, y: np.ndarray, l2: float = 8.0,
                 iters: int = 400, lr: float = 0.5) -> np.ndarray:
    """Plain gradient descent on the L2-regularised log loss (no sklearn needed)."""
    w = np.zeros(x.shape[1])
    n = x.shape[0]
    for _ in range(iters):
        z = x @ w
        p = 1 / (1 + np.exp(-z))
        grad = x.T @ (p - y) / n + l2 * w / n
        w -= lr * grad
    return w


def evaluate(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> dict:
    p = 1 / (1 + np.exp(-(x @ w)))
    p = np.clip(p, 1e-6, 1 - 1e-6)
    logloss = float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
    acc = float(np.mean((p > 0.5) == (y > 0.5)))
    return {"logloss": round(logloss, 4), "accuracy": round(acc, 4), "n": int(len(y))}


def main() -> None:
    drafts_path = os.environ.get("DRAFTS", "data/derived/drafts.jsonl.gz")
    rows = load_drafts(drafts_path)
    for_scope = {scope: [r for r in rows if in_scope(r, scope)] for scope in SCOPES}

    train = [r for r in rows if r["started_at"][:4] == "2025"]
    valid = [r for r in rows if r["started_at"][:4] == "2026"]
    x_tr, y_tr, champs = build_matrix(train)
    w = fit_logistic(x_tr, y_tr)
    x_va, y_va, _ = build_matrix(valid, champs=champs)
    base = max(y_va.mean(), 1 - y_va.mean())

    artifact = {
        "meta": {
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "source": "GRID esports data — Sky's The Limit 2026 hackathon starter "
                      "(cloud9esports/stl-hackathon-2026-grid-starter)",
            "data_license": "GRID hackathon license: project use only, not redistributable. "
                            "This file holds aggregates and model coefficients only.",
            "games": len([r for r in rows if r["winner_team_id"]]),
            "series": len({r["series_id"] for r in rows}),
            "events": sorted({r["event"] for r in rows}),
            "patches": sorted({r["patch"] for r in rows}),
            "date_range": [min((r["started_at"] for r in rows if r["started_at"]), default=""),
                           max((r["started_at"] for r in rows if r["started_at"]), default="")],
        },
        "scopes": {},
        "model": {
            "type": "L2-regularised logistic regression (numpy gradient descent)",
            "features": "one-hot(own five picks) minus one-hot(opponent five picks), "
                        "plus side (+1 blue / -1 red) — symmetric, no intercept",
            "coefficients": {c: round(float(v), 4) for c, v in zip(champs, w)},
            "side_coefficient": round(float(w[-1]), 4),
            "train": {"games": len(train), "examples": int(x_tr.shape[0]),
                      "period": "2025 events"},
            "validation": {"games": len(valid), "examples": int(x_va.shape[0]),
                           "period": "2026 events",
                           "baseline_accuracy": round(float(base), 4),
                           **evaluate(x_va, y_va, w)},
        },
        "fearless_by_event": fearless_report(rows),
        "league_summary": league_summary(rows),
    }
    for scope in SCOPES:
        artifact["scopes"][scope] = {
            "games": sum(1 for r in for_scope[scope] if r["winner_team_id"]),
            "champions": champion_stats(rows, scope),
            "teams": team_stats(rows, scope),
        }

    out = "artifacts/aggregates.json"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(artifact, f, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps({"out": out, "bytes": os.path.getsize(out),
                      "model_validation": artifact["model"]["validation"]}))


if __name__ == "__main__":
    main()
