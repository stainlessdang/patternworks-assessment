# The agent

`takeoff_agent` measures a house-type drawing (vector PDF) and writes a project the app opens. It is a fixed pipeline of stages. Each stage has a contract, every run leaves a trace, and the same drawing always gives the same takeoff. The model's part is a bounded review at the end.

```powershell
python -m takeoff_agent run DRAWING.pdf [--name NAME] [--projects DIR] [--reference REF.xlsx] [--review off|replay|live|record] [--exclude-doors]
```

```powershell
python -m takeoff_agent eval [--suite synth,variants,sample-a,review] [--review replay|live|record] [--k N] [--update-baseline]
```

```powershell
python -m takeoff_agent synth OUT.pdf --seed N
```

Run these from `agent/`. `run` prints each stage, the self-checks, the flags and a results table, and writes `<projects>/<slug>/project.json`. `eval` is described in [docs/evaluation.md](../docs/evaluation.md).

## Stages

`pipeline.run` runs these in order (`pipeline.STAGES`). After each stage it calls the contract in `contracts.py`. A breach stops the run with `StageFailed(stage, message)`, which names the stage in words the estimator can act on. Nothing half-measured is written.

| Stage | Module | What it does | Contract (stops the run when broken) |
|---|---|---|---|
| ingest | `pdfvec` | Reads segments, curves, styles and words from the page with the most line work, so an issue sheet or cover before the plans is skipped. The app opens the same page (`drawing.page`). | Enough vector linework (`check_page`); a scanned sheet stops here. |
| scale | `scale` | Pairs each printed dimension with the line it labels and takes the median. It cross-checks the title block's `1:N` and snaps to a standard ratio when there is no title. | Between 1:10 and 1:1000 (`check_scale`). |
| layout | `plans` | Finds the wall layer (the style whose lines close into rooms: stroked outlines, or the edges of solid-filled walls), the plan titles, the wall linework under each, and the mirror axis between the pair. Floors come from the titles, not from where plans sit on the sheet. Titles must run horizontally: a sheet whose content is turned 90 degrees stops here. | At least one titled plan, no floor twice, a mirror axis found (`check_layout`). |
| doors | `partitions` | Finds door swing arcs, including arcs drafted in pieces, and gives each a hinge, leaf and width. | — |
| houses | `envelope`, `partitions`, `rooms`, `stairs` | Per floor and plot: the wall envelope, partition centrelines (bridged across door openings, and across door-width gaps with no swing drawn, which are flagged for a look), rooms (split at doors, named from the text) and stair flights. | Every plan has a pair of houses with an envelope (`check_houses`). |
| measure | `measure`, `project` | Turns the geometry into measurements, flags, room ids, and MR candidates for rooms whose names the rules don't know. Every room on both plots is also saved with its outline (`agent.roomShapes`) for the app's rooms layer; rooms are not quantities. | A well-formed project (`check_project`). |
| checks | `project.run_checks` | The self-checks an estimator would do by eye. | — |
| review | `review` | The model review (below). | `check_review_boundary`: if broken, the whole review is discarded. |
| finalize | `pipeline` | Stamps the agent version, input hash, rules, trace and fingerprint. | — |

Every measurement carries `source` (`agent`, `claude` or `manual`), `status` (`proposed`, `accepted`, `edited` or `rejected`), a note saying how it was derived, and an `agentKey` that keeps its lineage across re-runs.

## Determinism

- Geometry uses tolerances in metres, converted through the scale, never fixed page units. Grouping uses tolerance clustering (`geom.cluster_1d`), never rounding to a page grid. Moving a drawing on the sheet does not change its quantities, and a test proves it.
- `fingerprint` is a hash of the canonical JSON of the deterministic outputs: scale, plans, measurements, rooms, candidates, flags and checks. A test runs the pipeline under different `PYTHONHASHSEED`s and requires the same fingerprint.
- The model review does not feed the fingerprint, so a review can never change the takeoff's identity.

## The model boundary

Quantities come from geometry code. The model gives judgement in typed actions, and fixed admission rules in `review.admit` decide what each action may do:

| The model says | Admission |
|---|---|
| A room is wet or dry, and the rules know its name | Agrees: nothing happens. Disagrees: a review flag. It never changes a quantity. |
| A room is wet, and the rules don't know its name | The MR candidates the geometry built for that room, in both plots, become proposals marked `source: claude`, for the estimator to accept. |
| A room is dry, and the rules don't know its name | An info flag. |
| An issue on a condition, naming measurement ids | A flag linked to those ids. Ids that don't exist are dropped and counted as rejected. |
| An estimate of a condition's total | Stated in the flag with the difference. Under 2% the flag drops to info. |

The model cannot edit, remove or measure anything. After the stage, `contracts.check_review_boundary` compares the measurements with a snapshot. Existing ones must be byte-identical, and any added one must be `source: claude, status: proposed`. If not, the pipeline throws the review away. A review that fails, is refused, is cut off or is malformed leaves the takeoff as it was and says why in `agent.review.notes`.

The request (`review.build_request`) is one structured-output call to `review.MODEL`. Its schema is `review.SCHEMA`. It carries one image per floor: plot 1 with the takeoff drawn on, every measurement and room labelled with its id (set-of-mark), at most `MAX_IMAGE_PX` on the long side, with the pixels-per-metre stated. It also carries a facts JSON: rooms, totals, each measurement's quantity and derivation, and the self-checks. The system prompt states the measuring conventions, so the model does not report a convention as an error.

## Record and replay

Every call is recorded under a key that hashes everything sent: model, prompt version, effort, system prompt, schema, facts and image bytes. `ReviewConfig.mode` decides what happens:

| Mode | Behaviour |
|---|---|
| `off` | No review. |
| `replay` | Recorded answers only. A miss skips the review. Used in tests, CI and offline demos. |
| `live` | The recorded answer if there is one, else call the model and record. The default when credentials exist. |
| `record` | Always call, and overwrite the record. Used to measure consistency (pass^k). |

Records of real drawings go to `data/llm-cache/` (ignored). Records of the eval's synthetic cases are checked in under `eval-cassettes/`. Changing `PROMPT_VERSION`, the schema or the facts changes every key, and the replay test then asks for a re-record.

## Re-runs

`merge.merge(current, fresh)` keeps the estimator's work. Hand-drawn items stay, and so do agent items that were accepted, edited or rejected. Fresh proposals replace untouched ones, except where the estimator already dealt with the same item: the same `agentKey`, a key in `project.dismissed` (deleted items), or a kept item in the same place. Ids that collide are renamed, and flags follow the rename. A manual scale, the conditions and the door setting are kept. The server merges against the project as it is on disk when the run ends, under a lock.

## Files

| File | Holds |
|---|---|
| `pipeline.py` | The stages, trace, fingerprint and `run()`. |
| `contracts.py` | The checks between stages and on every save. |
| `review.py` | The model review: request, record/replay, admission. |
| `merge.py` | Merging a re-run into reviewed work. |
| `rules.py` | Conditions, wet and dry room names, the door setting. |
| `quantities.py` | Quantity per measurement, and per plot or summed over several. Its twin is `web/src/quantities.ts`, and both pass `tests/fixtures/quantity_cases.json`. |
| `export.py` | The Excel export in the reference layout. |
| `compare.py` | Reads a reference sheet and writes a results table. |
| `synth.py` | The seeded synthetic drawing generator with exact answers. |
| `evaluate.py` | The eval suites, report and baseline. |
| `pdfvec`, `scale`, `plans`, `envelope`, `partitions`, `rooms`, `stairs`, `measure`, `project`, `geom` | The geometry. |
