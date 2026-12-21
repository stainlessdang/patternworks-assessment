# How others solve this, and what this design takes

A survey of automated construction takeoff, from commercial tools and published work, made when the agent's architecture was set. It records why the design is what it is. The design itself is in [agent/README.md](../agent/README.md).

## Commercial tools

Bluebeam (Dynamic Fill), Kreo, Togal.AI and Beam AI all automate the first pass: room areas, wall lengths, counts. Every one of them keeps an estimator in the loop to review, correct and approve, and sells that review as the product. None of them claims unattended accuracy on an unseen drawing.

**Taken:** the agent proposes and the estimator decides. Review is the main screen, not an afterthought.

## Published approaches

- **Deterministic extraction first, a model second.** The closest published architecture (arXiv 2608.17237) extracts geometry deterministically from vector drawings. A vision-language model then proposes typed corrections over candidates the geometry built, and admission tests apply them as fail-closed transactions. It is evaluated on a seeded synthetic generator with exact answers. **Taken:** geometry measures, Claude judges, `review.admit` applies typed actions by fixed rules, `contracts.check_review_boundary` fails closed, and `synth.py` gives exact answers.
- **Vision models are poor at measuring and counting** from images: they lose scale, miscount repeated elements, and are confidently wrong about lengths. They are good at classifying and at noticing what is missing. **Taken:** the model never measures. It classifies rooms and flags issues.
- **Set-of-mark prompting.** Numbered labels drawn on the image let the model refer to elements exactly. **Taken:** every measurement and room id is drawn on the review images, and answers must use those ids. Unknown ids are dropped.
- **Image size and scale cues.** Models downscale large images, which loses linework. Crops should stay within the model's high-resolution limit and state their scale. **Taken:** one crop per floor of plot 1, within `MAX_IMAGE_PX`, with pixels per metre stated.
- **Snap scale to standard ratios.** Scale read from dimensions has noise; drawings use standard ratios. **Taken:** snap to a standard ratio within 1.5% when the title block gives none.

## Evaluating agents

- **Record and replay** model calls, keyed by a hash of the full request, with model and prompt version pinned. Tests and the eval then run offline and give the same result every time. **Taken:** `review.py` modes and `agent/eval-cassettes/`.
- **pass^k**: an agent is reliable when it passes the same case on all of k tries, not on average. **Taken:** the review suite reports pass^k.
- **Seeded faults**: inject known errors and measure whether the reviewer catches them, plus a clean case to measure false alarms. **Taken:** the review suite.
- **Room-level metrics** (IoU with Hungarian matching, edit cost) suit room segmentation. Here the client prices quantities, so the eval scores quantities per condition, which is what the estimator sees.
- **Property tests** for geometry: translation, mirror, scale linearity, duplicated strokes. **Taken:** translation, scale, duplicate and split strokes, split arcs and the mirror check are all tested.
