# Eval report

Agent 0.4.0, review prompt review-4, run 2026-12-20T20:09:20. Written by `python -m takeoff_agent eval`; the method is in [docs/evaluation.md](../../docs/evaluation.md).

## Headline

| Metric | Value | Baseline |
|---|---:|---:|
| synth.maxErrPct | 0.024 | 0.024 |
| synth.meanErrPct | 0.0029 | 0.0029 |
| synth.withinTol | 1.0 | 1.0 |
| synth.checksFailed | 0 | 0 |
| synth.deterministic | True | True |
| variants.maxErrPct | 0.02 | 0.02 |
| variants.withinTol | 1.0 | 1.0 |
| variants.checksFailed | 0 | 0 |
| sampleA.maxErrPct | 3.14 | 3.14 |
| sampleA.meanErrPct | 0.97 | 0.97 |
| sampleA.withinClientTol | True | True |
| sampleA.checksFailed | 0 | 0 |
| review.casesRun | 5 | 5 |
| review.trials | 15 | 15 |
| review.passRate | 1.0 | 1.0 |
| review.passAllK | 1.0 | 1.0 |

## Synthetic house types

Worst error per condition over every seed, both plots:

| Condition | Worst error |
|---|---:|
| Ground floor ceilings | 0.007% |
| Top floor ceilings | 0.006% |
| MR ground floor ceilings | 0.012% |
| MR top floor ceilings | 0.015% |
| Ground floor screed area | 0.007% |
| Ground floor screed perimeter | 0.003% |
| Timber partitions | 0.004% |
| Timber partitions MR | 0.004% |
| External walls | 0.003% |
| Party walls | 0.003% |

## Drafting variants

| Seed | Variant | Worst error | Failed checks |
|---:|---|---:|---:|
| 3 | split arcs | 0.012% | 0 |
| 3 | duplicate strokes | 0.012% | 0 |
| 3 | split strokes | 0.012% | 0 |
| 3 | page offset | 0.012% | 0 |
| 3 | 1:50 | 0.002% | 0 |
| 3 | first floor drawn first | 0.020% | 0 |
| 3 | no title scale | 0.012% | 0 |
| 3 | no dimensions | 0.012% | 0 |
| 3 | walls filled | 0.012% | 0 |
| 3 | no door swings | 0.012% | 0 |
| 3 | thin wall lines | 0.012% | 0 |
| 11 | split arcs | 0.008% | 0 |
| 11 | duplicate strokes | 0.008% | 0 |
| 11 | split strokes | 0.008% | 0 |
| 11 | page offset | 0.008% | 0 |
| 11 | 1:50 | 0.004% | 0 |
| 11 | first floor drawn first | 0.008% | 0 |
| 11 | no title scale | 0.008% | 0 |
| 11 | no dimensions | 0.008% | 0 |
| 11 | walls filled | 0.008% | 0 |
| 11 | no door swings | 0.008% | 0 |
| 11 | thin wall lines | 0.008% | 0 |

## Sample A against the reference

| Condition | Agent | Reference | Difference |
|---|---:|---:|---:|
| Ground floor ceilings | 57.67 | 57.90 | -0.39% |
| Top floor ceilings | 54.77 | 54.29 | +0.89% |
| MR ground floor ceilings | 11.41 | 11.78 | -3.14% |
| MR top floor ceilings | 5.12 | 5.23 | -2.15% |
| Ground floor screed area | 59.01 | 59.22 | -0.35% |
| Ground floor screed perimeter | 34.45 | 34.57 | -0.34% |
| Timber partitions | 42.57 | 42.90 | -0.77% |
| Timber partitions MR | 15.71 | 15.62 | +0.59% |
| External walls | 43.44 | 43.52 | -0.18% |
| Party walls | 22.31 | 22.51 | -0.89% |

## Model review on seeded errors (mode replay, k=3)

| Case | Passing means | Trials passed | Detail |
|---|---|---:|---|
| clean takeoff | no warning on any condition, nothing admitted | 3/3 | 0 warning(s), 0 admitted |
| unknown wet room (LOO) | LOO proposed as wet; MR quantities exact once accepted | 3/3 | 4 admitted, MR error after accepting 0.00% |
| stair not deducted | flags ground floor ceilings | 3/3 | 1 flag(s) on gf_ceiling |
| partition missing | flags timber partitions | 3/3 | 1 flag(s) on partitions |
| bathroom ceiling missing | flags MR top floor ceilings | 3/3 | 1 flag(s) on mr_tf_ceiling |
