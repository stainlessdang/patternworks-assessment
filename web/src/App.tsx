import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Drawing, { type Tool } from "./Drawing";
import { api } from "./api";
import { IconArea, IconCount, IconLine, IconPan, IconScale, IconSelect, IconUndo } from "./icons";
import { fmt, plotsLabel, polyLength, summary } from "./quantities";
import { buildQueue, health, markChecked, nextOpen, progress, remove, setStatus, type QueueItem } from "./review";
import type { AgentJob, Condition, Measurement, Project, ProjectListItem, Pt, Style } from "./types";
import { ChecksPanel, Inspector, QuantitiesPanel, ReviewPanel, RoomPanel, SelectionPanel, unitOf } from "./panels";

type Tab = "review" | "quantities" | "checks";

export default function App() {
  const [slug, setSlug] = useState<string | null>(() => new URLSearchParams(location.search).get("p"));
  const [autorun, setAutorun] = useState(false);
  useEffect(() => {
    const u = new URL(location.href);
    if (slug) u.searchParams.set("p", slug);
    else u.searchParams.delete("p");
    window.history.replaceState(null, "", u);
  }, [slug]);
  if (!slug) return <Home onOpen={(s, run) => { setAutorun(run); setSlug(s); }} />;
  return <Workspace key={slug} slug={slug} autorun={autorun} onClose={() => { setAutorun(false); setSlug(null); }} />;
}

// --- home -------------------------------------------------------------------------------------

function Home({ onOpen }: { onOpen: (slug: string, autorun: boolean) => void }) {
  const [list, setList] = useState<ProjectListItem[] | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [maxMb, setMaxMb] = useState<number | null>(null);
  const refresh = useCallback(() => api.list().then(setList).catch((e) => setError(String(e))), []);
  useEffect(() => void refresh(), [refresh]);
  useEffect(() => void api.health().then((h) => setMaxMb(h.maxUploadMb ?? null)).catch(() => {}), []);
  const tooBig = file && maxMb !== null && file.size > maxMb * 1024 * 1024;

  const pick = (f: File | undefined) => {
    if (!f) return;
    setFile(f);
    setName(f.name.replace(/\.pdf$/i, ""));
  };
  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file || !name.trim() || tooBig) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api.create(name.trim(), file);
      onOpen(r.slug, true);
    } catch (err) {
      setError(String(err));
      setBusy(false);
    }
  };

  return (
    <div className="home">
      <h1>Takeoff</h1>
      <p className="muted">Upload a house-type drawing. The agent measures every condition in about a minute; you check what it flags and export the quantities.</p>
      <form className="upload" onSubmit={create}
        onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); pick(e.dataTransfer.files[0]); }}>
        {!file ? (
          <label className="drop">
            <strong>Choose a drawing (PDF)</strong>
            <span className="muted small">or drop it here</span>
            <input type="file" accept="application/pdf" hidden data-testid="file" onChange={(e) => pick(e.target.files?.[0])} />
          </label>
        ) : (
          <>
            <label>House type name<input value={name} onChange={(e) => setName(e.target.value)} autoFocus data-testid="name" /></label>
            <div className="row">
              <button className="primary" type="submit" disabled={busy || !name.trim() || !!tooBig}>{busy ? "Uploading…" : "Upload and measure"}</button>
              <button type="button" onClick={() => setFile(null)} disabled={busy}>Cancel</button>
            </div>
            <p className="muted small">{file.name} · {(file.size / 1e6).toFixed(1)} MB</p>
            {tooBig && <p className="err small">That drawing is over {maxMb} MB, the most this server accepts.</p>}
          </>
        )}
      </form>
      {error && <p className="err">{error}</p>}
      <h3>Drawings</h3>
      {list === null ? <p className="muted">Loading…</p> : list.length === 0 ? <p className="muted">None yet.</p> : (
        <ul className="projects">
          {list.map((p) => (
            <li key={p.slug}>
              <button className="open" onClick={() => onOpen(p.slug, false)} disabled={p.damaged}>{p.name}</button>
              <span className={`chip ${p.damaged ? "fail" : !p.agentRan ? "" : p.toReview ? "warn" : "pass"}`}>
                {p.damaged ? "File damaged" : !p.agentRan ? "Not measured" : p.toReview ? `${p.toReview} to review` : "Reviewed"}
              </span>
              <span className="muted small">{p.updated.replace("T", " ").slice(0, 16)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// --- workspace ----------------------------------------------------------------------------------

function Workspace({ slug, autorun, onClose }: { slug: string; autorun: boolean; onClose: () => void }) {
  const [project, setProject] = useState<Project | null>(null);
  const projRef = useRef<Project | null>(null);
  const [history, setHistory] = useState<Project[]>([]);
  const [tool, setTool] = useState<Tool>("select");
  const [activeId, setActiveId] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // Several shapes selected with Shift+click; empty when one or none is.
  const [multi, setMulti] = useState<string[]>([]);
  const selectOne = useCallback((id: string | null) => {
    setMulti([]);
    setSelectedId(id);
  }, []);
  const [highlight, setHighlight] = useState<string[]>([]);
  const [focus, setFocus] = useState<{ ids: string[]; n: number } | null>(null);
  // The plots shown and worked on: the drawing, the queue, the quantities and the export all
  // follow it. The dropdown sets it (all plots, or one); the toggles on the drawing change one
  // plot at a time, and the dropdown then reads All, that plot, or Mixed.
  const [plots, setPlots] = useState<string[]>(["1"]);
  const plotKey = plots.join(",");
  const [showRooms, setShowRooms] = useState(() => localStorage.getItem("takeoff.showRooms") !== "0");
  useEffect(() => localStorage.setItem("takeoff.showRooms", showRooms ? "1" : "0"), [showRooms]);
  const [tab, setTab] = useState<Tab>("review");
  const [cursor, setCursor] = useState(0);
  const [job, setJob] = useState<AgentJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<"saved" | "dirty" | "saving">("saved");
  const [scalePick, setScalePick] = useState<{ a: Pt; b: Pt } | null>(null);
  const [inspect, setInspect] = useState(false);
  const readOnly = !!job?.running;
  const readOnlyRef = useRef(false);
  readOnlyRef.current = readOnly;

  // Decisions read live state (refs), not the last render, so fast key presses act on the right item.
  const cursorRef = useRef(0);
  const show = useCallback((q: QueueItem[], i: number) => {
    const it = q[i];
    if (!it) return;
    cursorRef.current = i;
    setCursor(i);
    setInspect(false);
    setHighlight(it.ids);
    selectOne(it.ids[0] ?? null);
    if (it.ids.length) setFocus((f) => ({ ids: it.ids, n: (f?.n ?? 0) + 1 }));
  }, []);
  // load
  const load = useCallback(async () => {
    const p = await api.get(slug);
    projRef.current = p;
    setProject(p);
    setActiveId((a) => a ?? p.conditions[0]?.id ?? null);
    return p;
  }, [slug]);
  useEffect(() => {
    let live = true;
    load().then((p) => {
      // open on the first thing to decide, zoomed to it
      if (!live || !p.agent) return;
      const q = buildQueue(p, plots);
      const i = nextOpen(q, -1);
      if (i >= 0) window.setTimeout(() => live && show(q, i), 50);
    }).catch((e) => live && setError(String(e)));
    api.agentStatus(slug).then((j) => live && j.running && setJob(j)).catch(() => {});
    return () => {
      live = false;
    };
  }, [load, slug]);

  // saving: debounced, one request at a time, always the latest state
  const saving = useRef(false);
  const again = useRef(false);
  const timer = useRef<number>();
  const flush = useCallback(async () => {
    window.clearTimeout(timer.current);
    if (saving.current) {
      again.current = true;
      return;
    }
    saving.current = true;
    setSaved("saving");
    try {
      do {
        again.current = false;
        if (projRef.current) await api.save(slug, projRef.current);
      } while (again.current);
      setSaved("saved");
    } catch (e) {
      setSaved("dirty");
      setError("Not saved: " + (e as Error).message);
    } finally {
      saving.current = false;
    }
  }, [slug]);

  const commit = useCallback((next: Project, undoable: boolean) => {
    const cur = projRef.current;
    if (undoable && cur) setHistory((h) => [...h.slice(-80), cur]);
    projRef.current = next;
    setProject(next);
    setSaved("dirty");
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void flush(), 500);
  }, [flush]);

  const update = useCallback((f: (p: Project) => Project, undoable = true) => {
    const cur = projRef.current;
    if (!cur || job?.running) return;
    commit(f(cur), undoable);
  }, [commit, job?.running]);

  const undo = useCallback(() => {
    if (!history.length || job?.running) return;
    const prev = history[history.length - 1];
    setHistory((h) => h.slice(0, -1));
    commit(prev, false);
  }, [history, commit, job?.running]);

  // agent runs
  const finished = useCallback(async (j: AgentJob) => {
    setJob(j);
    if (j.error) setError(j.error);
    const p = await load();
    setHistory([]);
    setSaved("saved");
    setTab("review");
    selectOne(null);
    setHighlight([]);
    setInspect(false);
    cursorRef.current = Math.max(0, nextOpen(buildQueue(p, plots), -1));
    setCursor(cursorRef.current);
  }, [load, plotKey]);
  // On a serverless host the start request runs the whole agent before it answers, so progress
  // shows from the moment it is sent, and the poll leaves the finish to that request.
  const starting = useRef(false);
  const runAgent = useCallback(async () => {
    setError(null);
    try {
      await flush();
      starting.current = true;
      setJob({ running: true, stage: "queued", label: "Starting", error: null });
      const j = await api.startAgent(slug);
      starting.current = false;
      if (j.running) setJob(j);
      else await finished(j);
    } catch (e) {
      starting.current = false;
      setJob(null);
      setError(String(e));
    }
  }, [flush, slug, finished]);
  const started = useRef(false);
  useEffect(() => {
    if (autorun && !started.current) {
      started.current = true;
      void runAgent();
    }
  }, [autorun, runAgent]);
  useEffect(() => {
    if (!job?.running) return;
    const t = window.setInterval(async () => {
      try {
        const j = await api.agentStatus(slug);
        if (starting.current) {
          if (j.running) setJob(j);
          return;
        }
        if (j.running) setJob(j);
        else await finished(j);
      } catch (e) {
        setError(String(e));
      }
    }, 700);
    return () => window.clearInterval(t);
  }, [job?.running, slug, finished]);

  const queue = useMemo(() => (project ? buildQueue(project, plots) : []), [project, plotKey]);
  const prog = progress(queue);
  const current = queue[cursor] ?? null;

  const liveQueue = useCallback(() => (projRef.current ? buildQueue(projRef.current, plots) : []), [plotKey]);
  const goTo = useCallback((i: number) => show(liveQueue(), i), [show, liveQueue]);
  const step = useCallback((dir: 1 | -1) => {
    const q = liveQueue();
    const i = nextOpen(q, cursorRef.current, dir);
    show(q, i >= 0 ? i : Math.min(q.length - 1, Math.max(0, cursorRef.current + dir)));
  }, [liveQueue, show]);

  const decide = useCallback((how: "accept" | "reject" | "checked") => {
    const cur = projRef.current;
    if (!cur || readOnlyRef.current) return;
    const q = buildQueue(cur, plots);
    const it = q[cursorRef.current];
    if (!it) return;
    const open = it.ids.filter((id) => cur.measurements.find((m) => m.id === id)?.status === "proposed");
    let next = cur;
    if (how !== "checked" && open.length) next = setStatus(next, open, how === "accept" ? "accepted" : "rejected");
    if (it.kind === "flag" && !(cur.checkedFlags ?? []).includes(it.key) && (how === "checked" || open.length)) next = markChecked(next, it.key);
    if (next !== cur) commit(next, true);  // nothing to decide is not an edit, and not an undo step
    const q2 = buildQueue(next, plots);
    const i = nextOpen(q2, cursorRef.current);
    if (i >= 0) show(q2, i);
  }, [plotKey, commit, show]);
  const changePlots = (next: string[]) => {
    setPlots(project ? project.plots.filter((p) => next.includes(p)) : next);
    cursorRef.current = 0;
    setCursor(0);
    setInspect(false);
  };
  const plotChoice = !project ? "1" : plots.length === project.plots.length ? "all" : plots.length === 1 ? plots[0] : "mixed";

  const conds = project?.conditions ?? [];
  const active = conds.find((c) => c.id === activeId) ?? null;
  const sel = project?.measurements.find((m) => m.id === selectedId) ?? null;
  const selRoom = selectedId?.startsWith("room:")
    ? project?.agent?.roomShapes?.find((r) => `room:${r.id}` === selectedId) ?? null : null;
  const mPerPt = project?.scale ? project.scale.mmPerPt / 1000 : null;

  // keyboard
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest("input,textarea,select")) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        undo();
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const k = e.key.toLowerCase();
      const liveSel = projRef.current?.measurements.find((m) => m.id === selectedId) ?? null;
      const reviewing = tab === "review" && !inspect;
      if (k === "j" || e.key === "ArrowDown") { e.preventDefault(); step(1); }
      else if (k === "k" || e.key === "ArrowUp") { e.preventDefault(); step(-1); }
      else if (k === "a" && multi.length > 1) update((p) => setStatus(p, multi, "accepted", false));
      else if (k === "r" && multi.length > 1) update((p) => setStatus(p, multi, "rejected", false));
      else if (k === "a") reviewing ? decide("accept") : liveSel && update((p) => setStatus(p, [liveSel.id], "accepted", false));
      else if (k === "r") reviewing ? decide("reject") : liveSel && update((p) => setStatus(p, [liveSel.id], "rejected", false));
      else if (k === "c" && reviewing) decide("checked");
      else if (k === "f" && current?.ids.length) setFocus((f) => ({ ids: current.ids, n: (f?.n ?? 0) + 1 }));
      else if (k === "v") setTool("select");
      else if (k === "h") setTool("pan");
      else if (k === "m" && active && !readOnly) setTool(active.style === "area" ? "area" : active.style === "count" ? "count" : "linear");
      else if (e.key === "Delete" && (multi.length > 1 || sel)) { update((p) => remove(p, multi.length > 1 ? multi : [sel!.id])); selectOne(null); setInspect(false); }
      else if (e.key === "Escape") { selectOne(null); setHighlight([]); setInspect(false); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (!project) {
    return <div className="home">{error ? <p className="err">{error} <button className="link" onClick={onClose}>Back</button></p> : <p className="muted">Loading…</p>}</div>;
  }

  const placeOf = (pt: Pt): { floor: string; plot: string } => {
    const pl = project.plans?.find((q) => pt[0] >= q.bbox[0] - 15 && pt[0] <= q.bbox[2] + 15 && pt[1] >= q.bbox[1] - 15 && pt[1] <= q.bbox[3] + 15);
    if (!pl) return { floor: project.floors[0] ?? "GF", plot: plots[0] };
    const left = pl.plotLeft ?? "1";
    return { floor: pl.floor, plot: pt[0] < pl.axisX ? left : left === "1" ? "2" : "1" };
  };
  const onAdd = (kind: Measurement["kind"], points: Pt[]) => {
    if (!active) return setError("Pick a condition first");
    const id = `u${Date.now().toString(36)}`;
    update((p) => ({ ...p, measurements: [...p.measurements, { id, conditionId: active.id, kind, points, source: "manual", status: "accepted", ...placeOf(points[0]) }] }));
    selectOne(id);
    setInspect(true);
  };

  const h = health(project);
  const agent = project.agent;

  return (
    <div className={`app ${readOnly ? "running" : ""}`}>
      <header>
        <button className="link back" onClick={async () => { await flush(); onClose(); }} aria-label="Back to drawings">◂ <span className="lbl">Drawings</span></button>
        <strong className="title" title={project.name}>{project.name}</strong>
        {agent && (
          <button className={`badge ${h.fail ? "fail" : h.warn ? "warn" : "pass"}`} onClick={() => { selectOne(null); setTab("checks"); }}
            title="Self-checks the agent ran on its own takeoff">
            {h.fail ? `✕ ${h.fail} check${h.fail > 1 ? "s" : ""} failed` : h.warn ? `! ${h.warn} to look at` : `✓ ${h.total} checks pass`}
          </button>
        )}
        <div className="tools desktop" role="toolbar" aria-label="Drawing tools">
          <div className="group">
            <button className={`icon ${tool === "select" ? "on" : ""}`} onClick={() => setTool("select")} title="Select and edit (V)" aria-label="Select"><IconSelect /></button>
            <button className={`icon ${tool === "pan" ? "on" : ""}`} onClick={() => setTool("pan")} title="Pan (H, or Alt-drag)" aria-label="Pan"><IconPan /></button>
          </div>
          <div className="group">
            <button className={`icon measure ${["linear", "area", "count"].includes(tool) ? "on" : ""}`} disabled={!active || !project.scale || readOnly}
              title={!project.scale ? "Set the scale first" : `Measure ${active?.name ?? "the chosen condition"} (M)`}
              aria-label={`Measure${active ? ` ${active.name}` : ""}`}
              onClick={() => active && setTool(active.style === "area" ? "area" : active.style === "count" ? "count" : "linear")}>
              {active?.style === "area" ? <IconArea /> : active?.style === "count" ? <IconCount /> : <IconLine />}
              {active && <span className="cond"><span className="sw" style={{ background: active.color }} />{active.name}</span>}
            </button>
            <button className={`icon ${tool === "scale" ? "on" : ""}`} disabled={readOnly} onClick={() => setTool("scale")}
              title="Scale: click both ends of a known dimension" aria-label="Scale"><IconScale /></button>
          </div>
          {multi.length > 1 && (
            <div className="group selcount" role="status">
              <span><b>{multi.length}</b> selected</span>
              <button className="icon" onClick={() => { selectOne(null); setInspect(false); }} title="Clear the selection (Esc)" aria-label="Clear the selection">✕</button>
            </div>
          )}
          <div className="group">
            <button className="icon" onClick={undo} disabled={!history.length || readOnly} title="Undo (Ctrl+Z)" aria-label="Undo"><IconUndo /></button>
          </div>
        </div>
        <span className="scale desktop" title={(project.scale?.notes ?? []).join("\n")}>
          {project.scale ? <>1:{(project.scale.mmPerPt / (25.4 / 72)).toFixed(0)} <span className="muted">{project.scale.method}</span></> : <span className="err">No scale</span>}
        </span>
        <button className="primary run" onClick={runAgent} disabled={readOnly}
          title={agent ? "Measure again. Your accepted, edited, rejected, deleted and hand-drawn items are kept." : "Measure every condition"}>
          {readOnly ? "Measuring…" : agent ? "Re-run agent" : "Run agent"}
        </button>
        <span className={`saved ${saved}`} data-testid="saved">{saved === "saved" ? "Saved" : saved === "saving" ? "Saving…" : "Unsaved"}</span>
      </header>

      <aside className="left desktop">
        <div className="panel-head"><span>Measure</span></div>
        <ul className="conds">
          {conds.map((c) => (
            <li key={c.id} className={c.id === activeId ? "active" : ""} onClick={() => setActiveId(c.id)}>
              <input type="checkbox" checked={c.visible} title="Show on the drawing" onClick={(e) => e.stopPropagation()}
                onChange={(e) => update((p) => ({ ...p, conditions: p.conditions.map((q) => (q.id === c.id ? { ...q, visible: e.target.checked } : q)) }), false)} />
              <span className="sw" style={{ background: c.color }} />
              <span className="nm">{c.name}</span>
            </li>
          ))}
        </ul>
        <AddCondition disabled={readOnly} onAdd={(c) => { update((p) => ({ ...p, conditions: [...p.conditions, c] })); setActiveId(c.id); }} />
        <p className="muted small hint">
          Pick a condition, then Measure (M). Lines: click points, double-click to finish. Areas: click corners, double-click to close.
          Shift keeps lines square. Esc cancels, Backspace removes the last point.
        </p>
      </aside>

      <main>
        <Drawing project={project} pdfUrl={api.pdfUrl(slug)} tool={tool} readOnly={readOnly} activeCondition={active}
          selectedId={selectedId} selectedIds={multi} highlightIds={highlight}
          showRooms={showRooms}
          onShowRooms={(on) => {
            setShowRooms(on);
            if (!on && selectedId?.startsWith("room:")) { selectOne(null); setInspect(false); }
          }}
          onToggle={(id) => {
            const base = multi.length ? multi : selectedId ? [selectedId] : [];
            const next = base.includes(id) ? base.filter((x) => x !== id) : [...base, id];
            setMulti(next.length > 1 ? next : []);
            setSelectedId(next[next.length - 1] ?? null);
            setInspect(next.length > 0);
          }} focus={focus} plots={plots}
          onTogglePlot={(pl) => {
            const next = plots.includes(pl) ? plots.filter((x) => x !== pl) : [...plots, pl];
            if (next.length) changePlots(next);   // at least one plot stays shown
          }}
          onSelect={(id) => {
            selectOne(id);
            setInspect(!!id);
            const m = id ? project.measurements.find((q) => q.id === id) : null;
            if (m) {
              setActiveId(m.conditionId);
              const i = queue.findIndex((q) => q.ids.includes(m.id));
              if (i >= 0) { cursorRef.current = i; setCursor(i); if (tab === "review") setInspect(false); }
            }
          }}
          onAdd={onAdd}
          onEditStart={() => projRef.current && setHistory((hs) => [...hs.slice(-80), projRef.current!])}
          onEditPoints={(id, pts) => update((p) => ({ ...p, measurements: p.measurements.map((m) => (m.id === id ? { ...m, points: pts, status: m.source === "manual" ? m.status : "edited" } : m)) }), false)}
          onScalePicked={(a, b) => setScalePick({ a, b })}
          onToolDone={() => setTool("select")} />
        {job?.running && (
          <div className="banner" role="status">
            <span className="spinner" /> {job.label || "Working"}…
            <span className="muted small"> You can look around; editing waits until it finishes.</span>
          </div>
        )}
        {error && <div className="toast err" role="alert" onClick={() => setError(null)}>{error} <span aria-hidden>✕</span></div>}
        {scalePick && (
          <ScaleDialog pick={scalePick} current={project.scale?.mmPerPt ?? null} onCancel={() => setScalePick(null)}
            onSet={(mm) => {
              const L = polyLength([scalePick.a, scalePick.b]);
              update((p) => ({ ...p, scale: { mmPerPt: mm / L, method: "manual", notes: [`set from a ${mm} mm dimension`] } }));
              setScalePick(null);
            }} />
        )}
      </main>

      <aside className="right">
        <div className="tabs" role="tablist">
          <button role="tab" className={tab === "review" ? "on" : ""} onClick={() => { setInspect(false); setTab("review"); }}>
            Review {agent ? <span className="count">{prog.left}</span> : null}
          </button>
          <button role="tab" className={tab === "quantities" ? "on" : ""} onClick={() => { setInspect(false); setTab("quantities"); }}>Quantities</button>
          <button role="tab" className={tab === "checks" ? "on" : ""} onClick={() => { setInspect(false); setTab("checks"); }}>Checks</button>
          <select value={plotChoice} onChange={(e) => changePlots(e.target.value === "all" ? project.plots : [e.target.value])}
            title="Plots shown" aria-label="Plots shown">
            <option value="all">All plots</option>
            {project.plots.map((p) => <option key={p} value={p}>Plot {p}</option>)}
            {plotChoice === "mixed" && <option value="mixed" disabled>Mixed</option>}
          </select>
        </div>
        {multi.length > 1 ? (
          <SelectionPanel project={project} ids={multi} mPerPt={mPerPt} readOnly={readOnly}
            onStatus={(st) => update((p) => setStatus(p, multi, st, false))}
            onDelete={() => { update((p) => remove(p, multi)); selectOne(null); setInspect(false); }}
            onClear={() => { selectOne(null); setInspect(false); }} />
        ) : selRoom && inspect ? (
          <RoomPanel project={project} room={selRoom} onClose={() => { setInspect(false); selectOne(null); }} />
        ) : sel && inspect ? (
          <Inspector m={sel} project={project} mPerPt={mPerPt} readOnly={readOnly}
            onChange={(f) => update((p) => ({ ...p, measurements: p.measurements.map((m) => (m.id === sel.id ? f(m) : m)) }))}
            onDelete={() => { update((p) => remove(p, [sel.id])); selectOne(null); setInspect(false); }}
            onClose={() => { setInspect(false); selectOne(null); }} />
        ) : tab === "review" ? (
          <ReviewPanel project={project} queue={queue} cursor={cursor} plots={plots} mPerPt={mPerPt} readOnly={readOnly}
            onGo={goTo} onDecide={decide} onRun={runAgent}
            onAcceptRest={() => {
              const ids = project.measurements.filter((m) => plots.includes(m.plot) && m.status === "proposed").map((m) => m.id);
              if (ids.length && window.confirm(`Accept all ${ids.length} remaining proposals for ${plotsLabel(plots, project.plots)} without looking at them?`)) {
                update((p) => setStatus(p, ids, "accepted"));
              }
            }} />
        ) : tab === "quantities" ? (
          <QuantitiesPanel project={project} plots={plots} readOnly={readOnly}
            onDoors={(v) => update((p) => ({ ...p, settings: { ...p.settings, partitionsThroughDoors: v } }))}
            onExport={async () => { await flush(); window.location.href = api.xlsxUrl(slug, plotKey); }}
            onCsv={() => exportCsv(project, plots)}
            onPick={(cid) => { setActiveId(cid); const ids = project.measurements.filter((m) => m.conditionId === cid && plots.includes(m.plot) && m.status !== "rejected").map((m) => m.id); setHighlight(ids); if (ids.length) setFocus((f) => ({ ids, n: (f?.n ?? 0) + 1 })); }} />
        ) : (
          <ChecksPanel project={project} onShow={(ids) => { setHighlight(ids); selectOne(ids[0] ?? null); if (ids.length) setFocus((f) => ({ ids, n: (f?.n ?? 0) + 1 })); }} />
        )}
      </aside>
    </div>
  );
}

function exportCsv(p: Project, plots: string[]) {
  const s = summary(p, plots);
  const rows = [["Condition", "Style", "Unit", ...p.floors, plots.length === 1 ? "Total (one plot)" : `Total (${plotsLabel(plots, p.plots)})`]];
  for (const c of p.conditions) {
    const r = s[c.id] ?? {};
    rows.push([c.name, c.style, unitOf(c), ...p.floors.map((f) => fmt(r[f] ?? 0, unitOf(c))), fmt(r.total ?? 0, unitOf(c))]);
  }
  const blob = new Blob([rows.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(",")).join("\n")], { type: "text/csv" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${p.name} - quantities ${plotsLabel(plots, p.plots)}.csv`;
  a.click();
}

function AddCondition({ onAdd, disabled }: { onAdd: (c: Condition) => void; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [style, setStyle] = useState<Style>("linear");
  const [color, setColor] = useState("#e67e22");
  if (!open) return <button className="link" disabled={disabled} onClick={() => setOpen(true)}>+ Add condition</button>;
  return (
    <form className="addcond" onSubmit={(e) => {
      e.preventDefault();
      if (!name.trim()) return;
      onAdd({ id: `c${Date.now().toString(36)}`, name: name.trim(), style, unit: { area: "m2", linear: "m", count: "EA" }[style], color, visible: true });
      setName("");
      setOpen(false);
    }}>
      <input autoFocus placeholder="Name, e.g. Bulkheads" value={name} onChange={(e) => setName(e.target.value)} />
      <select value={style} onChange={(e) => setStyle(e.target.value as Style)}>
        <option value="linear">Linear (m)</option><option value="area">Area (m²)</option><option value="count">Count (EA)</option>
      </select>
      <input type="color" value={color} onChange={(e) => setColor(e.target.value)} />
      <button type="submit">Add</button>
      <button type="button" className="link" onClick={() => setOpen(false)}>Cancel</button>
    </form>
  );
}

function ScaleDialog({ pick, current, onSet, onCancel }: { pick: { a: Pt; b: Pt }; current: number | null; onSet: (mm: number) => void; onCancel: () => void }) {
  const [mm, setMm] = useState("");
  const L = polyLength([pick.a, pick.b]);
  const now = current ? (L * current).toFixed(0) : null;
  return (
    <div className="dialog">
      <form onSubmit={(e) => { e.preventDefault(); const v = parseFloat(mm); if (v > 0) onSet(v); }}>
        <h3>Scale</h3>
        {now && <p className="muted">At the current scale this line is {now} mm. Type its real length to change the scale, or close to just check.</p>}
        <label>Real length (mm)<input autoFocus value={mm} onChange={(e) => setMm(e.target.value)} placeholder="e.g. 11465" inputMode="decimal" /></label>
        <div className="row">
          <button type="submit" className="primary">Set scale</button>
          <button type="button" onClick={onCancel}>{now ? "Close" : "Cancel"}</button>
        </div>
      </form>
    </div>
  );
}

