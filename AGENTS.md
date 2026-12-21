# AGENTS.md

The entry file for every coding tool in this repository. Every session loads it, so it holds pointers and rules, not facts. Facts live in the `README.md` and `docs/` files, one place per fact. Read the file rather than guess.

## What this repository is

A takeoff tool for a drylining and screed estimator. An agent measures house-type drawings (vector PDF), and a web app lets the estimator review, correct and export the result. `agent/` is the Python agent, `server/` the API that stores projects and runs the agent, and `web/` the React app. `docs/` holds what the product is, the measuring rules and how it is evaluated.

## Read before you touch

| Touching | Read first |
|---|---|
| Any project folder | That folder's own `AGENTS.md` where it has one, else its `README.md`, before the first change |
| What the product is and why | `docs/README.md` |
| How a condition is measured | `docs/measuring-rules.md` |
| The agent's stages, contracts and model boundary | `agent/README.md` |
| Accuracy, tests and the eval | `docs/evaluation.md` |
| Any doc | "Docs" below |

## Rules

- A nested folder's `AGENTS.md` governs work inside that folder. This file does not override it.
- Build only what the docs describe. If a task conflicts with a doc, stop and say so. Don't guess.
- Keep secrets, `.env` files and credentials out of the repository, out of logs and out of replies.
- Keep client drawings, and anything rendered or recorded from them, out of the repository: `pack/`, `data/` and `*.pdf` stay ignored.
- Quantities come from geometry code. A model may flag, or choose between candidates the geometry built; it never measures.
- Ask before you do anything that is hard to undo or that others can see: deleting data, force-pushing, merging, publishing, sending messages.

## Branches and commits

- Work on a branch made from an up-to-date `main`, never on `main` itself. A branch reaches `main` through a pull request once the checks pass.
- Name a branch `<type>/<short-name>`, for example `fix/stair-stringers`. There is no ticket tracker.
- Write each commit subject as `<type>(<project>): <what it does>`, where the project is `agent`, `server`, `web` or `docs`, for example `fix(agent): bound the stair flight by both stringers`.
- Types: `feat` for new behaviour, `fix` for a bug, `docs` for docs only, `refactor` for the same behaviour rebuilt, `test` for tests only, `chore` for tooling, dependencies and pipelines.
- Commit only when the user asks. Merge only when the user says to.

## Docs

- **Congruence.** What you build agrees with the docs. If a change alters what a doc says, fix the doc in the same commit.
- **Find every copy.** When behaviour changes, `git grep` the docs and UI text for the old claim (a number, a field, a rule, a piece of wording), and fix each match. In your reply, name each fix as "self-corrected file: what, why".
- **Staleness is a bug.** Fix a doc that doesn't match reality as soon as you notice it, even when it's off your task.
- **One fact, one place.** A fact lives in the file whose question it answers. Every other file links there.
- **Present state only.** A doc says what is true now. History lives in commits. A plan is a doc clearly marked Draft.
- **No counts in prose.** Point at the folder or file instead. Counts go stale.
- **Fix corrections in place.** Repair a wrong line where it stands. A check that a machine runs beats a rule.
- **The shape of a rule.** Write it as an imperative that states the final state. Leave out dates, commit hashes and incident stories.
- **Team knowledge is checked in.** Anything another person or session would need goes in a file in this repository, not in one tool's private memory.

| A fact about | Goes in |
|---|---|
| How one project works | That project's `README.md` |
| What the product does, across projects | `docs/` |
| A trap that only bites in one project | That project's `AGENTS.md` |
| A rule for every project | This file, one line at most |

## Build velocity

Code is cheap: an agent writes production-grade code and its tests in minutes, in as many parallel pieces as there is independent work. Never price work in human-team time. The scarce things are a person's attention (ask early, in one batch), outside clocks (start them first), and evidence about what is worth building (build a throwaway rather than estimate).

Speed waives no gate: tests come with the change, docs change in the same commit, and the checks pass.

## Reflect as you work

Watch for what the docs didn't predict: a bug that reveals a misunderstanding, a tool that behaves differently from its documentation, a test that catches something the guidance should have covered. When one happens, say so in your reply, fix the file that owns the fact, and check whether the same claim appears anywhere else.

## Before you say it is done

You need objective proof, or it is not done. Run the checks, read their output, and report failures as failures.

- **Any doc:** `python scripts/check_docs.py`.
- **The agent and server:** `python -m pytest`.
- **The web app:** `npm --prefix web run typecheck`, `npm --prefix web test` and `npm --prefix web run build`.
- **Accuracy:** `python -m takeoff_agent eval` from `agent/`; it fails on a regression against the baseline.
- **A UI change:** also `npm --prefix web run e2e`, and look at it running in a browser at desktop and phone widths.
