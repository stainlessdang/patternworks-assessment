// End-to-end: the real server and app in Edge, on a synthetic drawing (no client material), with
// the model review replayed from the recorded eval answers, so it runs offline and repeatably.
import { defineConfig, devices } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdirSync, rmSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));

const ROOT = resolve(HERE, "..");
const TMP = resolve(HERE, "e2e", ".tmp");
const API = 8765;
const WEB = 5175;

if (!process.env.E2E_PREPARED) {
  process.env.E2E_PREPARED = "1";
  rmSync(TMP, { recursive: true, force: true });
  mkdirSync(resolve(TMP, "projects"), { recursive: true });
  execFileSync("python", ["-c", [
    "import json, sys",
    "sys.path.insert(0, 'agent')",
    "from takeoff_agent.synth import Variant, make_drawing",
    `s = make_drawing(r'${resolve(TMP, "loo.pdf")}', 5, variant=Variant(wc_name='LOO'))`,
    `json.dump({c: v['total'] for c, v in s.truth.items()}, open(r'${resolve(TMP, "truth.json")}', 'w'))`,
  ].join("\n")], { cwd: ROOT, stdio: "inherit" });
}

export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: `http://127.0.0.1:${WEB}`, channel: "msedge", trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Edge"], channel: "msedge", viewport: { width: 1440, height: 900 } }, testIgnore: /phone/ },
    { name: "phone", use: { channel: "msedge", viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: false }, testMatch: /phone/ },
  ],
  webServer: [
    {
      command: `python -m uvicorn server.app:app --port ${API} --host 127.0.0.1`,
      cwd: ROOT,
      url: `http://127.0.0.1:${API}/api/health`,
      // E2E_INLINE_AGENT=1 runs the agent inside the start request, as it runs on Vercel
      env: {
        TAKEOFF_DATA: resolve(TMP, "projects"), TAKEOFF_REVIEW: "replay",
        TAKEOFF_LLM_CACHE: resolve(ROOT, "agent", "eval-cassettes", "trial0"),
        TAKEOFF_INLINE_AGENT: process.env.E2E_INLINE_AGENT ?? "0",
      },
      reuseExistingServer: false,
    },
    {
      command: `npx vite --port ${WEB} --strictPort --host 127.0.0.1`,
      url: `http://127.0.0.1:${WEB}`,
      env: { API_URL: `http://127.0.0.1:${API}` },
      reuseExistingServer: false,
    },
  ],
});
