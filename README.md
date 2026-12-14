# Draftbook

**A fearless-draft cockpit for League of Legends coaches.**
Feed it a series, and it tells you what the opponent drafts, what happens to them when you take it away, and what
the shrinking pool leaves them in Game 3, 4 and 5 — with the sample size behind every number.

Built for the **Cloud9 x JetBrains: Sky's The Limit Hackathon 2026**, Category 2 (LoL: Macro Scouting & Draft
Management System), following the *Modular Draft Organizer supporting Fearless Draft rules* blueprint.

![tabs](docs/draftbook-tabs.png)

## The problem this removes

A coach preparing for a best-of-five keeps the same three things in three different places: a spreadsheet of
pick/ban tendencies, a notes document of "target bans", and a mental model of which comfort champions are already
dead by Game 4. None of them carries a sample size, and none of them survives contact with the fearless rule — the
rule under which **every series in the available data was played**.

Draftbook puts those three in one screen:

| Question a coach asks | Where Draftbook answers it |
| --- | --- |
| "What do they draft first?" | Opponent board → *First-pick tendency* (count + share of games) |
| "Is banning Ziggs worth it?" | Opponent board → *Bans against them* — win rate while banned vs. available, with Δ |
| "What do they fall back to in Game 3?" | Opponent board → *Pocket picks* + *Pick profile by game number* |
| "What does our draft look like right now?" | Draft room → live board with the model's draft score |
| "How much pool is left in Game 4?" | Draft room → *Series pool*; Fearless lab → league-wide shrink |

## What is in the box

```
web/                       static front end (no build step, no CDN)
  index.html               four screens: draft room, opponent board, fearless lab, method
  app.js                   draft engine, picker, probability, tables
  styles.css               coach-console styling
scripts/
  extract_drafts.py        streams the GRID feeds → ordered draft per game (+ result)
  build_artifacts.py       aggregates + logistic model → artifacts/aggregates.json
artifacts/aggregates.json  what the app reads (aggregates and coefficients only)
tests/test_pipeline.py     pytest suite for the draft parser and the aggregates
.idea/                     PyCharm project: run configurations for both scripts and pytest
```

## Run it

Requirements: Python 3.10+, `zstandard`, `numpy` (see `requirements.txt`).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 1. get the data (licensed for hackathon use; never commit it)
git clone --filter=blob:none --sparse \
    https://github.com/cloud9esports/stl-hackathon-2026-grid-starter.git ../stl-hackathon-2026-grid-starter
cd ../stl-hackathon-2026-grid-starter && git sparse-checkout set lol meta && cd -

# 2. rebuild the artifact (≈90 s on a laptop)
export STL_DATA_DIR=../stl-hackathon-2026-grid-starter
python scripts/extract_drafts.py
python scripts/build_artifacts.py

# 3. open the app
python -m http.server 8000
# → http://localhost:8000/web/
```

The committed `artifacts/aggregates.json` means **the demo runs with no data download at all** — opening
`web/index.html` behind any static server is enough.

## Numbers in this build

- **1,736 games / 743 series**, 20 events (LCK, LEC, LCS, LTA North/South, cross-conference), 29 patches,
  2025-01-15 → 2026-… — every game with a full 20-action draft.
- **54 teams**, including Cloud9 Kia (142 games).
- Model (2025 train → 2026 validation, out of time): log loss **0.7005**, accuracy **54.4 %** against a 50 %
  baseline. It is a draft-shape indicator, not a match predictor — see *Method → Known limits* in the app.

## Data licence

Match data comes from the official GRID starter repository and is licensed **for building this project during the
hackathon only** — no redistribution, no commercial use. This repository therefore contains **no raw feeds**: the
pipeline reads them from `STL_DATA_DIR` at runtime, and only aggregates, derived rates and model coefficients are
committed. `.gitignore` blocks `*.zst`, `*.jsonl`, `*.parquet`, `*.duckdb` and the data directory itself.

## JetBrains tooling

A PyCharm project with committed `.idea/` configuration: run configurations for `extract_drafts.py`,
`build_artifacts.py` and `pytest`, the interpreter settings, and the inspection profile used while building the
parser. See `AI_SHOWCASE.md` for the AI-assisted part of the build and `METHODOLOGY.md` for the analysis design.

## Licence

MIT — see `LICENSE`.
