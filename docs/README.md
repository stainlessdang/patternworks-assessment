# The product

A takeoff tool for a drylining and screed estimator. The estimator uploads a house-type drawing. An agent measures it and checks its own work. The estimator reviews what the agent found and exports the quantities to price from.

## Who it is for and what they do

The user is an estimator pricing drylining (ceilings, MR board, timber stud partitions, wall linings) and screed for a pair of mirrored houses. Their day is many house types, each measured once and priced. What they want from the tool:

1. **Numbers they can trust, quickly.** Upload, and the quantities are there in seconds; Claude's review adds up to a minute.
2. **To see only what needs them.** The agent says where it is unsure. Everything else should take one keystroke to accept.
3. **The numbers in their own layout.** The export is the same sheet they keep today: Condition | Style | Unit | floor columns | Total.

They do not want logs, model names or fingerprints in front of them. The app keeps those under *Checks → Technical details*.

## The workflow

| Step | What happens | Where |
|---|---|---|
| Upload | Drop a PDF, name the house type. The agent starts by itself. | Home |
| Measure | Stage by stage, shown as it goes: reading, scale, plans, doors, walls and rooms, measuring, checks, Claude's review. The drawing can be viewed but not edited until the run finishes. | Banner over the drawing |
| Review | A queue, worst first: failed checks, warnings, things Claude or the agent wants checked, then the agent's proposals, grouped by condition and floor. Each item is zoomed to on the drawing and shows its quantity. **A** accepts, **R** rejects, **C** marks a flag checked, **J**/**K** move, **Ctrl+Z** undoes. | Review tab |
| Correct | Click any shape to inspect it. The **Rooms** layer outlines and names every room the agent found, so a room with no measurement of its own (a bedroom's ceiling is inside the whole-floor ceiling) is still visible and can be clicked to see its area and whether it counts as wet. Shapes overlap (the floor ceiling covers the kitchen's MR ceiling), so clicking the same spot again moves to the next shape underneath, smallest first; **Tab** and **Shift+Tab** (or **Alt+click**) step through them too. **Shift+click** adds a shape to a selection or takes it out, and the selection can be accepted, rejected or deleted in one go. Drag corners, change the condition, floor or plot, or draw missing items by hand with the measure tools. | Drawing, inspector |
| Decide the door rule | Partitions can be measured through door openings or with them left out. The Quantities tab shows the other figure before you switch. | Quantities tab |
| Export | Excel in the reference layout, or CSV, for the plots shown: one house, or the pair together. The totals say how many items are still unreviewed. | Quantities tab |
| Re-run | Measuring again keeps everything the estimator accepted, edited, rejected, deleted or drew. Only untouched proposals are replaced. | Header |

On a phone the drawing sits above the review queue, so an estimator can work through a review away from the desk. Measuring by hand needs a mouse and stays on desktop.

## What the agent does and does not do

- It measures with geometry code from the PDF's vector linework. The same drawing gives the same numbers every time.
- It checks itself: scale against the title block, floor areas against the printed GIA, plot 1 against its mirror image, door swings against openings, the stair, the MR share and the room names it could not place.
- Claude reviews the finished takeoff like a second estimator would. It judges which rooms are wet and spots missing or wrong items. It never measures, and it never changes a quantity. Its view arrives as flags, plus, where the geometry already built them, proposals the estimator must accept. The boundary is in [agent/README.md](../agent/README.md#the-model-boundary).
- It does not read scanned drawings. A raster PDF stops at the first stage with a message saying so. In a set of sheets it reads the one with the plans, so a cover sheet is skipped.
- It is tried against drawings that break assumptions (filled walls, missing door swings, wrong scales, rotated or extra sheets): each must give a right takeoff or stop with a reason. See [evaluation.md](evaluation.md#edge-cases).

The measuring conventions are in [measuring-rules.md](measuring-rules.md). How accuracy is proven is in [evaluation.md](evaluation.md). How others solve this problem, and what this design takes from them, is in [research.md](research.md).

## Confidentiality

The client's drawings are confidential. They stay out of the repository: `pack/`, `data/` and `*.pdf` are ignored. So is anything rendered or recorded from them: recorded reviews of a client drawing live under `data/llm-cache/`.

When the model review runs, it sends rendered images of the drawing's plot 1, with the takeoff drawn on, to the Anthropic API under the key in `.env`. Turn the review off to keep a drawing on the machine: run with `--review off`, or start the server with `TAKEOFF_REVIEW=off`. The recorded reviews checked in under `agent/eval-cassettes/` come from synthetic drawings only.

A deployed copy keeps uploaded drawings in its own store and has no sign-in. Upload client drawings only to a deployment that is protected from everyone else ([deploy.md](deploy.md#before-sharing-the-link)).
