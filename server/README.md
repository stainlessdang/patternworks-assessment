# The server

A FastAPI app that stores projects, runs the agent, and serves the built web app. Locally it keeps projects on disk and runs the agent as a background job. On Vercel it keeps them in a private Vercel Blob store and runs the agent inside the request that starts it ([docs/deploy.md](../docs/deploy.md)).

```powershell
python -m uvicorn server.app:app --port 8000
```

Run it from the repository root. `server/store.py` holds the two stores:

- **Disk:** each project is `<TAKEOFF_DATA>/<slug>/drawing.pdf` and `<TAKEOFF_DATA>/<slug>/project.json`. The agent's run state is kept in the server's memory.
- **Blob:** the drawing is `projects/<slug>/drawing.pdf`, written once. The project and the run state are written as new versions under `projects/<slug>/project/` and `projects/<slug>/job/`, and read back as the newest, because a blob overwritten in place can be served stale for up to a minute. Older versions are pruned. `api/index.py` is the entry point Vercel runs.

## Settings

| Environment variable | Default | Meaning |
|---|---|---|
| `TAKEOFF_STORE` | `blob` on Vercel, else `disk` | Where projects are stored. `blob` needs a private Vercel Blob store connected to the project. |
| `TAKEOFF_DATA` | `data/projects` | The folder for the disk store. |
| `TAKEOFF_INLINE_AGENT` | `1` on Vercel, else `0` | `1` runs the agent inside the request that starts it, for hosts where a thread does not outlive its request. |
| `TAKEOFF_MAX_UPLOAD_MB` | `4.5` on Vercel, else `60` | The largest drawing accepted. Vercel refuses request bodies over 4.5 MB. |
| `TAKEOFF_REVIEW` | `live` when credentials exist, else `off` | The model review mode (see [agent/README.md](../agent/README.md#record-and-replay)). |
| `TAKEOFF_LLM_CACHE` | `data/llm-cache`, or a temporary folder on Vercel | Where recorded reviews are read and written. |
| `ANTHROPIC_API_KEY` | read from `.env` | Credentials for the model review. An `ant auth login` profile also works. |

If the Blob store is missing or not connected, every request answers 503 with a message saying so.

## API

| Method and path | Does |
|---|---|
| `GET /api/health` | Liveness, the review mode, the store in use and the largest upload accepted (`maxUploadMb`). The app checks a file's size against it before uploading. |
| `GET /api/projects` | The projects, newest first, with how many items are left to review. A damaged project file is listed as damaged; the rest still load. |
| `POST /api/projects` | Upload a drawing (form fields `name`, `drawing`). It is checked as a PDF in memory before anything is written; over `TAKEOFF_MAX_UPLOAD_MB` is refused. |
| `GET /api/projects/{slug}` | The project. |
| `PUT /api/projects/{slug}` | Save. Checked by `contracts.check_project` (422 when broken). Refused with 409 while the agent runs. |
| `DELETE /api/projects/{slug}` | Delete the project and its drawing. |
| `GET /api/projects/{slug}/drawing.pdf` | The drawing, streamed and never cached. Vercel limits a function's response to 4.5 MB unless it is streamed. |
| `GET /api/projects/{slug}/export.xlsx?plot=1` | The quantities in the reference layout, plus a measurement list and notes. |
| `POST /api/projects/{slug}/agent?review=true` | Start the agent. It returns the job at once (`wait=true` blocks, for tests). With `TAKEOFF_INLINE_AGENT=1` it returns when the run ends, and the app follows the stages by polling meanwhile. |
| `GET /api/projects/{slug}/agent` | The job: running, stage, a label for the estimator, error. A job still running after 15 minutes was cut off by its host, and is reported as stopped. |

When the run ends, the job merges the fresh takeoff into the project as it is stored at that moment, so nothing saved during the run is lost. Saves are refused while the run is going. The merge rules are in [agent/README.md](../agent/README.md#re-runs).
