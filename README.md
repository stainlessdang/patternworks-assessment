# Takeoff: app and measuring agent

An estimator uploads a house-type drawing (vector PDF). The agent measures the drylining and screed conditions, checks its own work, and asks Claude to review it. The estimator then works through a review queue, worst first, and exports the quantities in their own spreadsheet layout.

- What the product is, the workflow and the confidentiality rules: [docs/README.md](docs/README.md)
- How each condition is measured: [docs/measuring-rules.md](docs/measuring-rules.md)
- The agent's stages, contracts and model boundary: [agent/README.md](agent/README.md)
- How accuracy is proven, and the eval: [docs/evaluation.md](docs/evaluation.md)
- Results: [results/sample-a.md](results/sample-a.md) and [results/eval/report.md](results/eval/report.md)
- Drawings to try by hand: `python scripts/edge_cases.py` builds the walkthrough houses and the edge cases into `scratch/test-drawings/`, runs the agent on each and writes a report there ([docs/evaluation.md](docs/evaluation.md#edge-cases))
- Deploying to Vercel: [docs/deploy.md](docs/deploy.md)
- Write-up and client questions: [docs/write-up.md](docs/write-up.md), [docs/client-questions.md](docs/client-questions.md)

## Run it

You need Python 3.11+, Node 18+, and for the browser tests, Microsoft Edge.

```powershell
python -m pip install -r requirements-dev.txt
```

```powershell
npm --prefix web install
```

```powershell
npm --prefix web run build
```

```powershell
python -m uvicorn server.app:app --port 8000
```

Open http://localhost:8000 and upload a drawing. The agent starts by itself.

For the Claude review, put `ANTHROPIC_API_KEY=...` in `.env` (copy `.env.example`), or sign in with `ant auth login`. Without credentials, the agent measures and checks as usual and skips the review. For front-end work, run `npm --prefix web run dev` alongside the server and open http://localhost:5173.

## Checks

The commands that prove a change are listed in [AGENTS.md](AGENTS.md#before-you-say-it-is-done).

## Layout

| Folder | Holds |
|---|---|
| `agent/` | The agent (`takeoff_agent`) and the recorded reviews used by the eval. See [agent/README.md](agent/README.md). |
| `server/` | The API that stores projects and runs the agent. See [server/README.md](server/README.md). |
| `api/` | Vercel's entry point for the server. See [docs/deploy.md](docs/deploy.md). |
| `web/` | The React app and its browser tests. See [web/README.md](web/README.md). |
| `tests/` | Python tests: unit, pipeline, review and merge, API. |
| `scripts/` | `check_docs.py` (docs against code) and `edge_cases.py` (the test drawings). |
| `docs/` | The product, the measuring rules, the evaluation, the research, deploying, the write-up. |
| `results/` | Sample A's results and the eval report and baseline. |

`pack/`, `data/`, `scratch/` and `*.pdf` are ignored: client drawings never enter the repository.
