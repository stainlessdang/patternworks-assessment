# Write-up

## Approach

Code measures, Claude checks, the estimator decides. The estimator uploads a house-type drawing and the agent measures all ten conditions in seconds. Everything lands in a review queue, worst first: failed checks and Claude's concerns before the routine proposals, each zoomed to on the drawing with its quantity. One key accepts or rejects. Re-runs keep every decision, and the export uses the estimator's own sheet layout. The workflow is in [docs/README.md](README.md).

The agent reads the PDF's vector linework, not an image: wall bodies, 89 mm stud pairs, door arcs, stair treads, room names, printed dimensions. It runs as fixed stages with a contract after each, so a drawing it can't handle stops at a named stage with a reason instead of giving wrong numbers. Ten self-checks compare the takeoff with what it wasn't built from: printed dimensions, the GIA, the mirrored plot, door swings, the stair. The same drawing always gives the same fingerprint. Details: [agent/README.md](../agent/README.md).

Claude never measures; vision models judge well and measure badly. It sees each floor with every item labelled, plus the derivations, and answers in typed actions. Fixed rules decide what each may do: a wet verdict on a room the rules can't name turns geometry-built MR items into proposals, anything else becomes a flag. Answers are recorded by a hash of the request, so tests replay them offline.

## Results

On Sample A all ten conditions are within the client's 5%, eight within 1%: [results/sample-a.md](../results/sample-a.md). The worst, MR ground floor ceilings at −3.1%, is where the open-plan kitchen zone ends. Most of the small negative gaps come from scale: the reference runs about 0.7% long against the printed dimensions, like a scale set by clicking.

One drawing proves little, so a generator draws seeded house pairs with exact answers and drafting variants (split arcs, duplicate strokes, 1:50, no title scale, no dimensions, floors swapped). Worst error 0.024%. Claude's review passes five seeded-error cases on all three trials. See [docs/evaluation.md](evaluation.md).

## Trade-offs

- **Trust over coverage.** Vector-only and stop-on-contract mean scanned drawings and odd layouts get a reason, not a takeoff.
- **Doors.** The client said leave openings out of partitions; the reference measures through them. The default matches the reference, and the other figure is one click away.
- **Whole floors.** Ceilings and screed are measured per floor, like the reference. Rooms show as a separate layer.
- **Privacy.** The review sends floor images to Anthropic. It can be turned off per run or for the server.

## Where it breaks, and next

- Scanned PDFs, untitled plans, detached houses, sheets turned 90 degrees and three storeys: refused with a reason. A script of edge-case drawings ([docs/evaluation.md](evaluation.md#edge-cases)) found three holes, now fixed: walls drawn as solid fills, plans after a cover sheet, and openings with no door swing (partitions came out 19% short with nothing flagged; now measured through and flagged).
- Open-plan kitchens: the MR zone is a judgement. Next: read the worktop run and take the wall behind it.
- Drafting habits not yet generated: walls split across line styles, two stud thicknesses, double doors. Next: add them to the generator so the eval covers them.

## How I used AI tools

Claude Code (Claude Opus 5.5) wrote most of the code, tests and docs, working to the rules in [AGENTS.md](../AGENTS.md): tests and docs in the same change, every check run before calling it done. It also researched how others approach automated takeoff, drove the app in a browser to check the UI at desktop and phone widths, and generated the synthetic drawings. Inside the agent, Claude Opus 5.5 is the reviewer, with structured output and a fixed boundary. I set the direction, the measuring rules and the review-first workflow, and checked the results against the reference.
