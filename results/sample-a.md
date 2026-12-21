# Sample A: agent vs estimator's reference (plot 1)

Measured by `python -m takeoff_agent run` with the model review off: these are the geometry's own numbers. The method and the other evaluations are in [docs/evaluation.md](../docs/evaluation.md).

| # | Condition | Unit | Agent GF | Agent FF | Agent total | Reference | Difference |
|---|---|---|---:|---:|---:|---:|---:|
| 1 | Ground floor ceilings | m² | 57.67 |  | 57.67 | 57.90 | -0.4% |
| 2 | Top floor ceilings | m² |  | 54.77 | 54.77 | 54.29 | +0.9% |
| 3 | MR ground floor ceilings | m² | 11.41 |  | 11.41 | 11.78 | -3.1% |
| 4 | MR top floor ceilings | m² |  | 5.12 | 5.12 | 5.23 | -2.2% |
| 5 | Ground floor screed area | m² | 59.01 |  | 59.01 | 59.22 | -0.3% |
| 6 | Ground floor screed perimeter | m | 34.45 |  | 34.45 | 34.57 | -0.3% |
| 7 | Timber partitions | m | 18.71 | 23.86 | 42.57 | 42.90 | -0.8% |
| 8 | Timber partitions MR | m | 8.08 | 7.63 | 15.71 | 15.62 | +0.6% |
| 9 | External walls | m | 22.51 | 20.93 | 43.44 | 43.52 | -0.2% |
| 10 | Party walls | m | 11.94 | 10.37 | 22.31 | 22.51 | -0.9% |

Partitions are measured through door openings.

With door openings left out instead, partitions are 33.60 m and MR partitions 13.87 m.

Agent 0.4.0, fingerprint `e01c6848b30d41e6`. Self-checks: Scale pass, Plans pass, GIA pass, Mirror pass, Doors pass, Rooms pass, Stair pass, MR share GF pass, MR share FF pass, Wet rooms pass.
