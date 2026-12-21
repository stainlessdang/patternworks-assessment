# The web app

React and pdf.js. The drawing is a canvas with an SVG overlay. The workflow it serves is in [docs/README.md](../docs/README.md#the-workflow).

| File | Holds |
|---|---|
| `src/App.tsx` | Home (upload, list) and the workspace: state, saving, undo, the agent job, the keyboard. |
| `src/Drawing.tsx` | The drawing: render, pan, zoom (wheel and pinch), zoom to an item, select, edit corners, measure tools, scale pick. |
| `src/panels.tsx` | The Review panel (progress on top, the list scrolling in the middle, the current item docked at a fixed height below, so nothing moves as text changes), the Quantities and Checks panels, and the measurement inspector. |
| `src/hit.ts` | What is under the pointer: every shape there, ordered for selection, and stepping through them on repeat clicks. Pure functions. |
| `src/review.ts` | The review queue: order, grouping, progress, decisions. Pure functions. |
| `src/quantities.ts` | Quantities. Twin of `agent/takeoff_agent/quantities.py`; both pass `tests/fixtures/quantity_cases.json`. |

## Behaviour worth knowing

- Saving is debounced, one request at a time, always sending the latest state. Decisions read live state, so fast key presses act on the right item. A keypress that decides nothing is not an undo step.
- While the agent runs, the app is read-only and shows the stage. When the run ends, it reloads and opens the review at the first open item.
- Deleting an agent item records its `agentKey` in `dismissed`, so a re-run does not bring it back.
- On the drawing a drag always moves the view and a click without a drag selects, so panning never changes the selection or highlights text.
- The **Rooms** button beside the zoom controls shows or hides the outline and name of every room the agent found; the choice is remembered. A room is selectable like a shape (after a measurement of the same footprint) and opens the room panel.
- One setting says which plots are shown and worked on; it starts at plot 1. The drawing, the review queue, the quantities and the exports all follow it. The dropdown in the panel sets it to **All plots** or one plot. The **Plot 1** and **Plot 2** toggles beside the zoom controls change one plot at a time, and the dropdown then reads All, that plot, or **Mixed** (more than one plot, but not all). The last plot shown can't be switched off. With several plots shown, the quantities and exports are their sum.
- Below 1100 px the measure panel is hidden. Below 760 px the drawing sits above the panel and the measure tools are hidden.

## Scripts

`npm run dev` serves on port 5173 and proxies `/api` to `API_URL` (default `http://127.0.0.1:8000`). `npm run typecheck`, `npm test` (vitest) and `npm run build` are the checks. `npm run e2e` runs Playwright in the installed Edge. It starts its own server on a temporary data folder, with the model review replayed from `agent/eval-cassettes/`, and needs no key.
