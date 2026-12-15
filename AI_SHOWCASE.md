# AI-powered workflow story

This project was built with an AI coding agent doing the typing and a human doing the deciding. This is a short,
checkable account of how that split worked, what the agent was good at, and where it had to be corrected — because
the honest answer is partly "it saved two days of schema archaeology" and partly "it confidently produced something
wrong twice".

## The split

| Who | Did |
| --- | --- |
| Human (entrant) | Chose the category and the product shape, set the rules of engagement (aggregates only in the repo, no raw GRID data, no invented statistics), reviewed every screen, and pushed the result. |
| AI coding agent | Read the GRID starter documentation, wrote the streaming parser, the aggregation pass, the numpy model and the whole front end, and drafted this documentation from the artefacts it produced. |

## Where AI clearly accelerated the build

1. **Schema archaeology on an unfamiliar feed.** GRID's LoL series files nest the draft at
   `seriesState.games[].draftActions[]` inside 2,400 envelope events per match, with three different nesting depths
   depending on whether the event is a delta or a full state. The agent dumped event-type histograms, found
   `team-picked-character` / `team-banned-character`, and identified that the ordered draft is reconstructable from
   `sequenceNumber`. That discovery step is usually an afternoon of print statements; it took minutes.
2. **A parser that does not hold the file in memory.** The first version loaded each 1 GB uncompressed feed. The
   agent rewrote it to stream and to pre-filter lines on the bytes `"draftActions"` before calling `json.loads`, which
   is what turned a 743-series run into roughly 70 seconds.
3. **Design that could be checked.** Because the agent produced the artifact schema and the front end from the same
   document, "what the app shows" and "what the pipeline emits" could not drift apart; every table in the UI is a
   direct rendering of a field, so a wrong number is traceable to one aggregation function.
4. **Documentation from data.** The methodology text quotes its own validation numbers, which the agent read out of
   the artifact after the run rather than from memory.

## Where the agent was wrong, and the correction

- **The model was initially one-sided.** The first fit gave each team its own five picks and side, which is
  equivalent to ignoring the opponent's draft entirely. Reviewing the feature matrix exposed it; the symmetric
  version (own picks − opponent picks) is what ships, and it moved validation accuracy from 53.2 % to 54.4 %.
- **It claimed fearless behaviour before measuring it.** It described "the shrinking pool" as background, then the
  repeat-pick audit showed 0 repeats in 743 series. That measurement became a headline in the app instead of a
  footnote, which is a better outcome than the original guess — but it only happened because the number was checked.
- **First draft of the comfort metric was a tautology.** "Comfort picks are gone by Game 5" was being "proven" by
  counting picks, without a denominator. The shipped metric compares each pick against the team's own top-10 pool, so
  it can actually go down.

## Tooling notes

- The project is a PyCharm project with committed `.idea/` run configurations: `extract drafts`, `build artifacts`
  and `pytest`, so a reviewer can reproduce the pipeline with one click.
- The agent worked from the GRID starter README's agent notes (`AGENTS.md`), which is the sponsor's own intended
  path for AI-assisted builds — including its warning that the data must never be committed.
- Every published number is read straight out of `artifacts/aggregates.json`, which is the committed output of a clean
  run of `python scripts/extract_drafts.py && python scripts/build_artifacts.py`. Nothing in the app is typed in by hand.

## What this story is not

It is not a claim that AI wrote a winning tool by itself. The judgement that mattered — pick the category where the
data is clean, show the denominator on every rate, refuse to publish a win-rate as a prediction — came from the human
side, and it is the part the judges should weigh.
