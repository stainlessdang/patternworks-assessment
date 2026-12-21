# The server

A FastAPI app that stores projects on disk, runs the agent as a background job, and serves the built web app.

```powershell
python -m uvicorn server.app:app --port 8000
```

Run it from the repository root. Each project is stored as `<TAKEOFF_DATA>/<slug>/drawing.pdf` and `<TAKEOFF_DATA>/<slug>/project.json`.

## Settings

| Environment variable | Default | Meaning |
|---|---|---|
| `TAKEOFF_DATA` | `data/projects` | Where projects are stored. |
| `TAKEOFF_REVIEW` | `live` when credentials exist, else `off` | The model review mode (see [agent/README.md](../agent/README.md#record-and-replay)). |
| `TAKEOFF_LLM_CACHE` | `data/llm-cache` | Where recorded reviews are read and written. |
| `ANTHROPIC_API_KEY` | read from `.env` | Credentials for the model review. An `ant auth login` profile also works. |

## API

| Method and path | Does |
|---|---|
| `GET /api/health` | Liveness, and the review mode in use. |
| `GET /api/projects` | The projects, newest first, with how many items are left to review. A damaged project file is listed as damaged; the rest still load. |
| `POST /api/projects` | Upload a drawing (form fields `name`, `drawing`). It is checked as a PDF in memory before anything is written; over 60 MB is refused. |
| `GET /api/projects/{slug}` | The project. |
| `PUT /api/projects/{slug}` | Save. Checked by `contracts.check_project` (422 when broken). Refused with 409 while the agent runs. |
| `DELETE /api/projects/{slug}` | Delete the project folder. |
| `GET /api/projects/{slug}/drawing.pdf` | The drawing. |
| `GET /api/projects/{slug}/export.xlsx?plot=1` | The quantities in the reference layout, plus a measurement list and notes. |
| `POST /api/projects/{slug}/agent?review=true` | Start the agent. It returns the job at once (`wait=true` blocks, for tests). |
| `GET /api/projects/{slug}/agent` | The job: running, stage, a label for the estimator, error. |

When the run ends, the job merges the fresh takeoff into the project as it is on disk at that moment, under a lock, so nothing saved during the run is lost. The merge rules are in [agent/README.md](../agent/README.md#re-runs).
