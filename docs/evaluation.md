# Evaluation

How we know the takeoff is right, stays right, and behaves the same way every time. The numbers from the last run are in [results/eval/report.md](../results/eval/report.md), and Sample A's table is in [results/sample-a.md](../results/sample-a.md).

## Ground truth

There is one real drawing with reference quantities (Sample A). One drawing can't show that the agent generalises, so `agent/takeoff_agent/synth.py` draws mirrored house pairs from a seed and knows their exact quantities. It varies:

- room sizes, layout, stair and door positions;
- drafting: door swings drawn in pieces, duplicated or split strokes, the drawing moved on the sheet, 1:50 instead of 1:100, the first floor drawn first, no scale in the title block, no printed dimensions, walls drawn as solid fills, openings with no door swing, wall lines as thin as door lines;
- naming: a WC called "LOO", a name the rules don't know.

The synthetic drawings are not client material, so they and everything recorded from them can be checked in.

## Tests

| Layer | Where | What it proves |
|---|---|---|
| Unit | `tests/test_units.py` | Quantity maths (from the shared fixture), geometry helpers, room rules, scale and title reading, door arcs, contracts. |
| Pipeline | `tests/test_pipeline.py` | Synthetic houses and every drafting variant within 0.5% of the truth on every condition and both plots; floors read from titles; the same input giving the same output across runs and hash seeds; translation invariance; openings with no door swing measured through and flagged; plans found after a cover sheet; raster, untitled and turned sheets stopping at the right stage; every room saved with its outline; Sample A within 5% (skipped without `pack/`). |
| Review and merge | `tests/test_merge_review.py` | The model boundary with a fake client: wet verdicts admit candidates, disagreements only flag, unknown ids are dropped, refusals, cut-offs, network failures and malformed answers leave the takeoff intact, and a boundary breach discards the review. Record then replay is identical and offline. Re-runs keep edited, deleted and hand-drawn work. The recorded answers still pass through today's prompt and admission code. |
| API | `tests/test_api.py` | Upload, run, review, save and re-run through the HTTP API; validation on save; bad uploads; a damaged project file; agent failures reported; the Excel export reading back as a reference sheet. |
| Storage | `tests/test_store.py` | The Blob store against an in-memory stand-in: versions written and read back newest first, pruning, a vanished version, run state, and missing credentials. The server as configured on Vercel: the agent run inside the request, saving, the streamed drawing, deleting, a run cut off by the host, the upload limit, and a clear 503 without a store. |
| Web units | `web/src/*.test.ts` | The TypeScript quantities pass the same fixture as the Python; the review queue's order, grouping, colours and progress; hit-testing every shape and room under the pointer, and stepping through them. |
| End to end | `web/e2e/` | The real server and app in Edge: upload, the stage banner, Claude's proposal accepted from the keyboard, quantities matching the truth, the door rule, Excel download, undo, decisions surviving a re-run, a drag panning without selecting, repeat clicks reaching stacked shapes, Shift+click selection, the rooms layer, plot 2, the checks tab, and the phone layout. The model review is replayed from the recorded answers. `E2E_INLINE_AGENT=1` runs the same tests with the agent inside the start request, as on Vercel. |

## The eval

`python -m takeoff_agent eval` from `agent/` runs these suites and writes `results/eval/report.md` and `results/eval/report.json`:

| Suite | Measures |
|---|---|
| `synth` | Seeded houses: worst and mean error per condition, share within 0.5%, failed checks, and determinism (each run twice, same fingerprint). |
| `variants` | The drafting variants on two seeds: worst error and failed checks. |
| `sample-a` | Sample A against the reference: worst and mean error, all within the client's 5%. Skipped without `pack/`. |
| `review` | Known errors seeded into synthetic takeoffs: a stair not deducted, a partition missing, a bathroom ceiling missing, an unknown wet room. Also a clean takeoff that should draw no warning. A case passes when the model flags the right condition, or for the wet room, when accepting its proposals makes MR exact. Reports the pass rate and pass^k, the share of cases passing on all of k trials. |

An injected error must change the takeoff, or the case fails. An injection must also leave the facts consistent with how a real miss would look. A stair the geometry missed has a note and a Stair check that say so, not a note claiming a deduction that isn't there.

The default replays the recorded answers in `agent/eval-cassettes/`, three trials per case, so it costs nothing, needs no key, and gives the same result every time. After changing the prompt, the schema or the facts, the replay test fails and asks for new recordings: `--review record --k 3` asks the model again and records its answers. `--review live` records only the missing ones.

### Baseline and regressions

`results/eval/baseline.json` holds the accepted metrics. The eval exits 1 when a metric is worse than the baseline: an error above it (with a small slack for floating noise), a rate or share below it, or determinism lost. After an intended change, review the report and accept the new numbers with `--update-baseline`, in the same commit as the change.

## Edge cases

`python scripts/edge_cases.py` builds every drawing used for testing by hand and runs the agent on each, with the model review off. That is the two walkthrough houses (Test house 1 - normal, and Test house 2 - LOO, checked once the LOO is confirmed wet) and the drawings real projects throw up: walls drawn as solid fills, openings with no door swings, thin wall lines, 100 mm partitions, 900 mm doors, unusual and mixed-case room names, furniture in the rooms, a wrong title-block scale, a half-size print, a rotated page, content turned 90 degrees, a cover sheet before the plans, a second sheet after them, a raster scan, no text, no scale information, a blank page and a file that is not a PDF. With `pack/` present it adds Sample A variants. Each case expects a takeoff within tolerance, or a stop at a named stage. It reports each as ok, stopped, flagged (wrong but a check says so), silent (wrong and nothing says so) or crashed, and exits 1 on any case that is not ok or stopped. All of them, and the report (`scratch/test-drawings/report.md`), go to one folder, `scratch/test-drawings/`, which git ignores, because the Sample A variants are client material. `--only` runs named cases.

## Known gaps

- Real-drawing coverage is one sheet. The synthetic generator covers drafting variation, not every architect's habits: walls split across line styles, more than one stud thickness, double doors and doors at the end of a run are not generated yet.
- Open-plan kitchens are flagged, not measured to the fitted wall.
- A sheet whose content is turned 90 degrees on the page stops at layout: plan titles are only read horizontally. A page turned by its rotation setting is fine.
- The review suite's cases are synthetic. On Sample A the review is judged by reading it, which [results/sample-a.md](../results/sample-a.md) does not cover.
