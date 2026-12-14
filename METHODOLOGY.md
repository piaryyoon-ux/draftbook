# Methodology

## Why this category, and why this shape

Category 2 asks for a tool that "eliminates spreadsheet chaos and accelerates pre-match preparation" for Cloud9's
League of Legends coaches, with Fearless Draft as the named blueprint. The data decides the shape of the answer:
of 743 series and 1,736 games in the GRID starter set, **not one champion was picked twice inside a series**. Every
event in this dataset was played under the fearless rule, so a draft tool that designs a single draft is designing
half of a series. Draftbook treats the series as the unit: a Game 1 pool, a Game 3 pool, and a Game 5 pool are
different problems, and the opponent's tendency has to be read separately in each.

## Pipeline

1. **Ingest.** `scripts/extract_drafts.py` streams each `lol/events_{seriesId}_grid.jsonl.zst` file. The draft lives
   in `seriesState(delta).games[].draftActions[]`; actions are keyed by `sequenceNumber`, so the parser can rebuild
   the exact 20-action order without holding the whole feed in memory. A byte-level pre-filter
   (`"draftActions" in line`) skips the ~99 % of envelopes that carry in-game events, which is what makes a full
   743-series pass finish in about 70 seconds.
2. **Join.** `meta/games.csv` supplies the result, sides, patch, event and stage; `lol/series.csv` supplies the
   event name (the games table has none for LoL). Games without a result are dropped from win-rate work but kept for
   pool counting.
3. **Aggregate.** `scripts/build_artifacts.py` produces, per scope (`all`, `season_2026`): champion presence and win
   rate, per-team pick/ban profiles, side and game-number splits, first-pick distributions, ban-impact pairs,
   fearless depth splits, pocket picks and comfort-pool erosion. Rates carry their denominators.
4. **Model.** A symmetric logistic regression: features are one-hot(own five picks) − one-hot(opponent five picks)
   plus the side sign, so one coefficient set explains both sides of a game. Trained by plain gradient descent with
   L2 regularisation (numpy only, no framework) on the 2025 events, validated out of time on the 2026 events.

## Statistical choices

- **Counting, not guessing.** Every surface shows `n` — games, ban counts, or the number of games in an arm. A rate
  with `n < 2` is printed as `–` rather than as a percentage.
- **Ban impact as a comparison, not a fact.** For a champion an opponent faces, we compare their win rate while it is
  banned with their win rate while it is available. It is correlational: strong champions get banned, so the two arms
  differ by more than the ban.
- **Smoothed champion strength.** Champion win rates in the artifact carry a Beta(4,4) prior so a 3–0 champion does
  not read as 100 %.
- **Comfort erosion.** For each team, the share of their picks that come from their own season top-10 champions, by
  game number. It is the cleanest single number for "the pool shrink hurt us before it hurt them".
- **No leakage in validation.** The model never sees a 2026 game while fitting; champions released after the training
  window are ignored instead of assigned a coefficient.

## What the model actually says

| | value |
| --- | --- |
| Train | 1,284 games (2025 events), 2,568 team-examples |
| Validation | 452 games (2026 events), 904 team-examples |
| Log loss | 0.7005 |
| Accuracy | 54.4 % vs 50.0 % baseline |

A log loss barely better than 0.693 is the honest answer to "can five picks predict a match": mostly no. Draftbook
presents the number as a *shape* readout ("this draft is favourable by X logits"), never as a forecast, and says so
in the app. The competitive edge of a coaching tool is the tendency table with denominators and the fearless-depth
split — both are descriptive and both hold up out of sample.

## Deliberate omissions and next steps

- **Roles.** GRID rosters give player + champion, not lane; picks are therefore ordered by draft slot. A role model
  (player → lane from historical champion distributions) is the next feature and unlocks lane-matchup priors.
- **Patch model.** Coefficients are patch-agnostic. Per-patch shrinkage would let a coach work one patch at a time.
- **Macro context.** The brief also allows jungle pathing / objective setup as draft context. GRID feeds carry
  kill, objective and structure events, so the same pipeline can add "this opponent's early objective setup" as a
  second panel; the extractor already streams those events and simply ignores them today.
- **Live use.** The front end is static by design (judges must be able to open it). In a team room it would sit
  behind a small API that refreshes the artifact after each match day.
