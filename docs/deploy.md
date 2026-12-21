# Deploying to Vercel

The app and its API deploy as one Vercel project. `vercel.json` builds the web app from `web/` and serves it as static files. Every `/api/*` request goes to one Python function, `api/index.py`, which runs the server from `server/`. The function's disk is temporary, so on Vercel the server keeps projects in a private Vercel Blob store and runs the agent inside the request that starts it. The settings behind this are in [server/README.md](../server/README.md#settings).

## Steps

1. **Put the code on GitHub.** Push this repository to a private GitHub repository. Client drawings can't go with it, because `.gitignore` keeps `pack/`, `data/`, `scratch/` and `*.pdf` out of git.
2. **Import it.** On vercel.com choose **Add New → Project** and import the repository. Leave the root directory at the repository root and change no build settings, because `vercel.json` sets them. Click **Deploy**. The first deployment builds, but it can't store projects yet.
3. **Create the store.** In the project, open **Storage → Create → Blob**. Choose **Private** access, which can't be changed later, and connect the store to every environment. Vercel adds the store's credentials to the project.
4. **Add the Claude key.** This step is optional. In **Settings → Environment Variables**, add `ANTHROPIC_API_KEY`. Without it the agent still measures and checks; it skips Claude's review. To keep drawings away from the Anthropic API even with a key, also set `TAKEOFF_REVIEW` to `off`.
5. **Redeploy.** Under **Deployments**, open the latest deployment and choose **Redeploy**, so it picks up the store and the key.
6. **Check it.** Open `https://<your-project>.vercel.app/api/health`. It should show `"ok": true` and `"store": "blob"`. Then open the site and upload a synthetic drawing from `scratch/test-drawings/` (built by `python scripts/edge_cases.py`).

If the app says *Project storage is not set up*, the Blob store is missing, isn't connected to that environment, or was created as public. Repeat step 3, then step 5.

To deploy from this folder without GitHub, install the Vercel CLI (`npm i -g vercel`), run `vercel` from the repository root, then do steps 3 to 5 and run `vercel --prod`. `.vercelignore` keeps drawings, `data/`, `.env` and build output from being uploaded.

## Limits on Vercel

| Limit | Value | Effect |
|---|---|---|
| Upload size | 4.5 MB | Vercel refuses larger request bodies. The app checks a file before uploading it and says so. |
| Run time | 300 s | Measuring takes seconds and Claude's review up to a minute. A run the host cuts off shows as stopped, and the drawing can be measured again. |
| Recorded reviews | Kept per running instance only | A re-run on an unchanged drawing may ask Claude again, at the cost of another review. |

## Before sharing the link

The app has no sign-in. Anyone with the address can open, change or delete every project, and see every uploaded drawing. Client drawings must not be uploaded to a deployment others can reach ([README.md](README.md#confidentiality)). Either keep the deployment behind Vercel's **Deployment Protection** (in the project's settings), or upload only synthetic drawings.
