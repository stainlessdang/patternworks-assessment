import type { AgentJob, Project, ProjectListItem } from "./types";

async function j<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const b = await r.json();
      msg = b.error ?? b.detail ?? msg;
    } catch {
      /* not json */
    }
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}

export const api = {
  health: () => fetch("/api/health").then((r) => j<{ ok: boolean; review: string; store?: string; maxUploadMb?: number }>(r)),
  list: () => fetch("/api/projects").then((r) => j<ProjectListItem[]>(r)),
  get: (slug: string) => fetch(`/api/projects/${slug}`).then((r) => j<Project>(r)),
  save: (slug: string, p: Project) =>
    fetch(`/api/projects/${slug}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(p),
    }).then((r) => j<{ ok: boolean }>(r)),
  create: (name: string, file: File) => {
    const fd = new FormData();
    fd.append("name", name);
    fd.append("drawing", file);
    return fetch("/api/projects", { method: "POST", body: fd }).then((r) => j<{ slug: string }>(r));
  },
  remove: (slug: string) => fetch(`/api/projects/${slug}`, { method: "DELETE" }).then((r) => j<{ ok: boolean }>(r)),
  startAgent: (slug: string, review = true) =>
    fetch(`/api/projects/${slug}/agent?review=${review}`, { method: "POST" }).then((r) => j<AgentJob>(r)),
  agentStatus: (slug: string) => fetch(`/api/projects/${slug}/agent`).then((r) => j<AgentJob>(r)),
  pdfUrl: (slug: string) => `/api/projects/${slug}/drawing.pdf`,
  xlsxUrl: (slug: string, plot: string) => `/api/projects/${slug}/export.xlsx?plot=${encodeURIComponent(plot)}`,
};
