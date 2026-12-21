# Measuring rules

How each condition is measured, per plot (one house of the mirrored pair). The rules come from the client's brief, their answers to our questions, and the Sample A reference quantities. Open questions are in [client-questions.md](client-questions.md).

The condition list (ids, names, units and colours) lives in `agent/takeoff_agent/rules.py` as `CONDITIONS`. `scripts/check_docs.py` fails if the table below names a different set.

| Condition | Id | Unit | Rule |
|---|---|---|---|
| Ground floor ceilings | `gf_ceiling` | m² | The whole ground floor inside the wall faces, through partitions, less the stair flight. |
| Top floor ceilings | `tf_ceiling` | m² | The whole top floor inside the wall faces, through partitions. |
| MR ground floor ceilings | `mr_gf_ceiling` | m² | Ceilings of the ground floor's wet rooms. |
| MR top floor ceilings | `mr_tf_ceiling` | m² | Ceilings of the top floor's wet rooms. |
| Ground floor screed area | `gf_screed` | m² | The whole ground floor inside the wall faces. Screed goes down before partitions, so it runs under them. |
| Ground floor screed perimeter | `gf_screed_perimeter` | m | The perimeter of that area. |
| Timber partitions | `partitions` | m | Stud partitions on their centreline, from wall face to wall face, through T and L junctions. |
| Timber partitions MR | `partitions_mr` | m | The wet-room faces of partitions: each face of a wet room that is a partition. |
| External walls | `external_walls` | m | The inside face of the external walls, per floor. |
| Party walls | `party_walls` | m | The inside face of the party wall, per floor. |

## Rules that need judgement

- **Door openings.** The client said to leave door openings out of partitions. The Sample A reference measures through them. The agent records every opening, so either answer is a setting (`partitionsThroughDoors`). It defaults to through-doors to match the reference. This is the first client question. A door-width gap (0.6 to 1.0 m) in a partition with no swing drawn counts as an opening too, and is flagged for the estimator to confirm.
- **Wet rooms.** Bathrooms, en-suites, shower rooms, WCs, utilities and kitchens. The name patterns are `WET` in `rules.py`, and the names known to be dry are `KNOWN_DRY`. A room whose name the rules don't know is not guessed. The agent builds its MR items as candidates and flags the room, and the model review may judge it wet. If so, those candidates become proposals for the estimator.
- **Open-plan kitchens.** "MR board goes on the back wall of a kitchen, wherever it is fitted." An enclosed kitchen is a wet room. In an open-plan room, the kitchen zone is measured and flagged for the estimator, because the fitted wall is not read from the drawing yet.
- **Stairs.** The ground floor ceiling leaves out the flight as drawn on the ground floor plan: the treads below the cut line, between the two stringers. This matches the Sample A reference to within its rounding. The rest of the stairwell is not deducted.
- **Screed under partitions.** Confirmed by the client: screed area is the whole floor.
- **Tolerance.** "Depends on item, within 5% is ok." The eval holds Sample A to 5% on every condition, and synthetic drawings, whose answers are exact, to 0.5%. See [evaluation.md](evaluation.md).
