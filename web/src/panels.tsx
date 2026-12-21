import { useEffect, useRef } from "react";
import { fmt, plotsLabel, quantity, summary } from "./quantities";
import type { QueueItem } from "./review";
import type { Condition, Measurement, Project, RoomShape, Style } from "./types";

const UNIT: Record<Style, string> = { area: "m²", linear: "m", count: "EA" };
export const unitOf = (c: Condition) => UNIT[c.style] ?? c.unit;

const SEV_LABEL = { fail: "Check failed", warn: "Warning", review: "To check", proposal: "Proposal" } as const;

function qtyOf(p: Project, ids: string[], mPerPt: number | null) {
  if (!mPerPt || !ids.length) return null;
  const ms = p.measurements.filter((m) => ids.includes(m.id));
  const c = p.conditions.find((k) => k.id === ms[0]?.conditionId);
  if (!c || ms.some((m) => m.conditionId !== c.id)) return null;
  const v = ms.reduce((s, m) => s + quantity(m, mPerPt, p.settings.partitionsThroughDoors), 0);
  return `${fmt(v, unitOf(c))} ${unitOf(c)}`;
}

export function ReviewPanel({ project, queue, cursor, plots, mPerPt, readOnly, onGo, onDecide, onRun, onAcceptRest }: {
  project: Project; queue: QueueItem[]; cursor: number; plots: string[]; mPerPt: number | null; readOnly: boolean;
  onGo: (i: number) => void; onDecide: (how: "accept" | "reject" | "checked") => void; onRun: () => void; onAcceptRest: () => void;
}) {
  const a = project.agent;
  const listRef = useRef<HTMLUListElement>(null);
  useEffect(() => {
    // keep the current item in view inside the list; the list itself never moves
    listRef.current?.querySelector(`[data-i="${cursor}"]`)?.scrollIntoView({ block: "nearest" });
  }, [cursor]);
  if (!a) {
    return (
      <div className="pad empty">
        <p>The agent hasn't measured this drawing yet.</p>
        <button className="primary" onClick={onRun} disabled={readOnly}>{readOnly ? "Measuring…" : "Run agent"}</button>
        <p className="muted small">It finds the scale, the floor plans and the two plots, measures every condition, checks its own work and, with a key set, asks Claude to review it. Then everything it found comes here for you to decide.</p>
      </div>
    );
  }
  const done = queue.filter((q) => q.done).length;
  const cur = queue[cursor];
  const open = project.measurements.filter((m) => plots.includes(m.plot) && m.status === "proposed").length;
  const where = plotsLabel(plots, project.plots);
  const colors = new Map(project.conditions.map((c) => [c.id, c.color]));
  const swatches = (q: QueueItem) => (
    <span className="sws" aria-hidden>
      {q.conditionIds.slice(0, 3).map((id) => <span key={id} className="sw" style={{ background: colors.get(id) ?? "#bbb" }} />)}
    </span>
  );
  const allDone = done === queue.length && queue.length > 0;
  return (
    <div className="review">
      <div className="progress" aria-label="Review progress">
        <div className="bar"><span style={{ width: `${queue.length ? (100 * done) / queue.length : 100}%` }} /></div>
        <span className={`small ${allDone ? "ok-t" : ""}`}>
          <b>{done}</b> of {queue.length} decided · {where}{allDone ? " · all done, ready to export" : ""}
        </span>
      </div>
      <ul className="queue" ref={listRef}>
        {queue.map((q, i) => (
          <li key={q.key} data-i={i} className={`${q.severity} ${q.done ? "done" : ""} ${i === cursor ? "cur" : ""}`} onClick={() => onGo(i)}>
            <span className="mark">{q.done ? "✓" : q.severity === "proposal" ? "○" : "!"}</span>
            {swatches(q)}
            <span className="t">{q.title}</span>
            <span className="d muted">{q.kind === "flag" ? q.detail : q.detail.split(" · ").slice(0, 1).join("")}</span>
          </li>
        ))}
      </ul>
      <div className="dock">
        {cur ? (
          <div className={`card ${cur.severity} ${cur.done ? "done" : ""}`} data-testid="current">
            <div className="card-head">
              {swatches(cur)}
              <span className={`sev ${cur.severity}`}>{SEV_LABEL[cur.severity]}</span>
              {cur.source === "claude" && <span className="src">Claude</span>}
              <b className="ttl">{cur.title}</b>
              <span className="qty">{qtyOf(project, cur.ids, mPerPt)}</span>
            </div>
            <p className="small desc">{cur.detail}</p>
            <div className="row actions">
              {cur.ids.some((id) => project.measurements.find((m) => m.id === id)?.status === "proposed") ? (
                <>
                  <button className="primary" disabled={readOnly} onClick={() => onDecide("accept")}>Accept <kbd>A</kbd></button>
                  <button disabled={readOnly} onClick={() => onDecide("reject")}>Reject <kbd>R</kbd></button>
                </>
              ) : cur.kind === "flag" && !cur.done ? (
                <button className="primary" disabled={readOnly} onClick={() => onDecide("checked")}>Mark as checked <kbd>C</kbd></button>
              ) : <span className="muted small">Decided</span>}
              <button onClick={() => onGo(Math.min(queue.length - 1, cursor + 1))}>Next <kbd>J</kbd></button>
            </div>
          </div>
        ) : <div className="card empty-card muted small">Nothing to review on {where}.</div>}
        <div className="dock-foot">
          {open > 0
            ? <button className="link" disabled={readOnly} onClick={onAcceptRest}>Accept the remaining {open}…</button>
            : <span />}
          <span className="keys" tabIndex={0} role="note"
            title={"Keyboard: J / K next and previous · A accept · R reject · C mark checked · F zoom to it · Ctrl+Z undo"}
            aria-label="Keyboard: J and K next and previous, A accept, R reject, C mark checked, F zoom to it, Ctrl+Z undo">
            ⌨ <span className="small">Shortcuts</span>
          </span>
        </div>
      </div>
    </div>
  );
}

export function QuantitiesPanel({ project, plots, readOnly, onDoors, onExport, onCsv, onPick }: {
  project: Project; plots: string[]; readOnly: boolean; onDoors: (through: boolean) => void; onExport: () => void; onCsv: () => void;
  onPick: (conditionId: string) => void;
}) {
  const through = project.settings.partitionsThroughDoors;
  const s = summary(project, plots);
  const alt = summary({ ...project, settings: { ...project.settings, partitionsThroughDoors: !through } }, plots);
  const pending = (cid: string) => project.measurements.filter((m) => m.conditionId === cid && plots.includes(m.plot) && m.status === "proposed").length;
  const totalPending = project.measurements.filter((m) => plots.includes(m.plot) && m.status === "proposed").length;
  const hasDoors = project.measurements.some((m) => m.doorGaps?.length);
  if (!project.scale) return <p className="pad muted">Set the scale (or run the agent) to see quantities.</p>;
  return (
    <div className="quantities">
      <table>
        <thead><tr><th>Condition</th>{project.floors.map((f) => <th key={f}>{f}</th>)}<th>Total</th></tr></thead>
        <tbody>
          {project.conditions.map((c) => {
            const r = s[c.id] ?? {};
            const other = alt[c.id]?.total ?? 0;
            const doorsMatter = hasDoors && Math.abs(other - (r.total ?? 0)) > 0.005;
            const n = pending(c.id);
            return (
              <tr key={c.id} onClick={() => onPick(c.id)} title="Show on the drawing">
                <td>
                  <span className="sw" style={{ background: c.color }} />{c.name}
                  {n > 0 && <span className="pending" title={`${n} not yet reviewed`}> · {n} to review</span>}
                  {doorsMatter && <div className="muted small alt">{through ? "Excluding" : "Through"} doors: {fmt(other, unitOf(c))} {unitOf(c)}</div>}
                </td>
                {project.floors.map((f) => <td key={f}>{fmt(r[f], unitOf(c))}</td>)}
                <td><b>{fmt(r.total ?? 0, unitOf(c))}</b> <span className="muted">{unitOf(c)}</span></td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {hasDoors && (
        <div className="seg" role="group" aria-label="Door openings in partitions">
          <span className="small">Partitions at doors:</span>
          <button className={through ? "on" : ""} disabled={readOnly} onClick={() => onDoors(true)}>Measured through</button>
          <button className={!through ? "on" : ""} disabled={readOnly} onClick={() => onDoors(false)}>Left out</button>
        </div>
      )}
      <p className="muted small">
        {plots.length === 1 ? `Plot ${plots[0]}, one house of the pair.` : `Totals for ${plotsLabel(plots, project.plots)} together.`} Rejected items are left out.
        {totalPending > 0 && <> <b className="warn-t">{totalPending} item{totalPending > 1 ? "s" : ""} not yet reviewed</b> are in these totals.</>}
      </p>
      <div className="row">
        <button className="primary" onClick={onExport}>Download Excel</button>
        <button onClick={onCsv}>CSV</button>
      </div>
    </div>
  );
}

export function ChecksPanel({ project, onShow }: { project: Project; onShow: (ids: string[]) => void }) {
  const a = project.agent;
  if (!a) return <p className="pad muted">Run the agent to see its checks.</p>;
  const icon = { pass: "✓", warn: "!", fail: "✕" } as const;
  const info = a.flags.filter((f) => f.severity === "info");
  return (
    <div className="checks-panel">
      {a.claude?.summary && (
        <div className="claude-sum">
          <h4>Claude's read of the takeoff</h4>
          <p className="small">{a.claude.summary}</p>
        </div>
      )}
      <h4>Self-checks</h4>
      <ul className="checks">
        {a.checks.map((c) => <li key={c.name} className={c.status}><b>{icon[c.status]} {c.name}</b> <span>{c.detail}</span></li>)}
      </ul>
      {info.length > 0 && (
        <>
          <h4>Notes</h4>
          <ul className="flags">
            {info.map((f, i) => (
              <li key={i} className="info" onClick={() => onShow(f.measurementIds)}>
                {f.source === "claude" && <span className="src">Claude</span>} {f.message}
              </li>
            ))}
          </ul>
        </>
      )}
      <h4>Rooms</h4>
      <table className="rooms">
        <tbody>
          {a.rooms.map((r, i) => (
            <tr key={i}>
              <td>{r.floor}</td><td>{r.room}</td><td>{r.areaM2.toFixed(2)} m²</td>
              <td>{r.wet ? <span className="chip warn">wet · MR</span> : r.known === false ? <span className="chip">unknown name</span> : r.merged ? <span className="chip fail">merged</span> : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <details className="tech">
        <summary>Technical details</summary>
        <p className="small">
          Agent {a.version ?? ""} · ran {a.ranAt?.replace("T", " ").slice(0, 16)}<br />
          Fingerprint <code>{a.fingerprint}</code>
          {a.review && <><br />Model review: {a.review.status}{a.review.model ? ` (${a.review.model})` : ""}{a.claude?.promptVersion ? `, prompt ${a.claude.promptVersion}` : ""}</>}
        </p>
        {a.trace && (
          <table className="trace">
            <tbody>
              {a.trace.map((t) => <tr key={t.stage}><td>{t.stage}</td><td>{t.status}</td><td>{t.ms.toFixed(0)} ms</td></tr>)}
            </tbody>
          </table>
        )}
        <ul className="log">{[...(a.review?.notes ?? []), ...a.log].map((l, i) => <li key={i}>{l}</li>)}</ul>
      </details>
    </div>
  );
}

export function Inspector({ m, project, mPerPt, readOnly, onChange, onDelete, onClose }: {
  m: Measurement; project: Project; mPerPt: number | null; readOnly: boolean;
  onChange: (f: (m: Measurement) => Measurement) => void; onDelete: () => void; onClose: () => void;
}) {
  const c = project.conditions.find((q) => q.id === m.conditionId);
  const q = mPerPt ? quantity(m, mPerPt, project.settings.partitionsThroughDoors) : null;
  const doors = m.doorGaps?.length ?? 0;
  const by = m.source === "manual" ? "Measured by you" : m.source === "claude" ? "Proposed by Claude's review" : "Measured by the agent";
  return (
    <div className="inspector">
      <div className="panel-head"><span>Measurement</span><button className="link" onClick={onClose} aria-label="Close">✕</button></div>
      <div className="big">{q === null ? "no scale" : `${fmt(q, c ? unitOf(c) : "")} ${c ? unitOf(c) : ""}`}</div>
      <p className="muted small">
        {by} · {m.status}
        {m.confidence !== undefined && m.source !== "manual" ? ` · confidence ${(m.confidence * 100).toFixed(0)}%` : ""}
        {doors ? ` · ${doors} door opening${doors > 1 ? "s" : ""} (${project.settings.partitionsThroughDoors ? "measured through" : "left out"})` : ""}
      </p>
      {m.note && <p className="note">{m.note}</p>}
      <label>Condition
        <select disabled={readOnly} value={m.conditionId} onChange={(e) => onChange((x) => ({ ...x, conditionId: e.target.value }))}>
          {project.conditions.filter((k) => (k.style === "area") === (m.kind === "polygon")).map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
        </select>
      </label>
      <div className="row">
        <label>Floor
          <select disabled={readOnly} value={m.floor} onChange={(e) => onChange((x) => ({ ...x, floor: e.target.value }))}>
            {project.floors.map((f) => <option key={f}>{f}</option>)}
          </select>
        </label>
        <label>Plot
          <select disabled={readOnly} value={m.plot} onChange={(e) => onChange((x) => ({ ...x, plot: e.target.value }))}>
            {project.plots.map((p) => <option key={p}>{p}</option>)}
          </select>
        </label>
      </div>
      <div className="row">
        {m.status !== "accepted" && <button className="primary" disabled={readOnly} onClick={() => onChange((x) => ({ ...x, status: "accepted" }))}>Accept</button>}
        {m.status !== "rejected"
          ? <button disabled={readOnly} onClick={() => onChange((x) => ({ ...x, status: "rejected" }))}>Reject</button>
          : <button disabled={readOnly} onClick={() => onChange((x) => ({ ...x, status: "proposed" }))}>Restore</button>}
        <button className="danger" disabled={readOnly} onClick={onDelete}>Delete</button>
      </div>
      <p className="muted small">Drag the square handles to move corners. Shift keeps edges square.</p>
    </div>
  );
}

export function SelectionPanel({ project, ids, mPerPt, readOnly, onStatus, onDelete, onClear }: {
  project: Project; ids: string[]; mPerPt: number | null; readOnly: boolean;
  onStatus: (status: "accepted" | "rejected") => void; onDelete: () => void; onClear: () => void;
}) {
  const ms = project.measurements.filter((m) => ids.includes(m.id));
  const rows = project.conditions
    .map((c) => {
      const mine = ms.filter((m) => m.conditionId === c.id);
      const q = mPerPt ? mine.reduce((s, m) => s + quantity(m, mPerPt, project.settings.partitionsThroughDoors), 0) : null;
      return { c, n: mine.length, q };
    })
    .filter((r) => r.n > 0);
  const pending = ms.filter((m) => m.status === "proposed").length;
  return (
    <div className="inspector selection">
      <div className="panel-head"><span>{ms.length} selected</span><button className="link" onClick={onClear} aria-label="Clear the selection">✕</button></div>
      <table className="rooms">
        <tbody>
          {rows.map(({ c, n, q }) => (
            <tr key={c.id}>
              <td><span className="sw" style={{ background: c.color }} />{c.name}</td>
              <td className="muted">{n}×</td>
              <td style={{ textAlign: "right" }}>{q === null ? "" : `${fmt(q, unitOf(c))} ${unitOf(c)}`}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">{pending ? `${pending} not yet reviewed. ` : ""}Shift+click a shape on the drawing to add it or take it out.</p>
      <div className="row">
        <button className="primary" disabled={readOnly} onClick={() => onStatus("accepted")}>Accept all <kbd>A</kbd></button>
        <button disabled={readOnly} onClick={() => onStatus("rejected")}>Reject all <kbd>R</kbd></button>
        <button className="danger" disabled={readOnly} onClick={onDelete}>Delete</button>
      </div>
    </div>
  );
}

/** A room the agent found: what it is, and how the takeoff treats it. Rooms are not quantities;
 *  their ceilings are inside the whole-floor ceiling, and wet rooms also get MR items. */
export function RoomPanel({ project, room, onClose }: { project: Project; room: RoomShape; onClose: () => void }) {
  const a = project.agent!;
  // Claude judged plot 1's rooms; plot 2 is the same house mirrored, so match by floor and name.
  const twin = room.plot === "1" ? room : a.roomShapes?.find((r) => r.plot === "1" && r.floor === room.floor && r.room === room.room);
  const verdict = twin ? a.claude?.rooms?.find((v) => v.room_id === twin.id) : undefined;
  const mrCond = room.floor === project.floors[0] ? "mr_gf_ceiling" : "mr_tf_ceiling";
  const mrIds = project.measurements.filter((m) => m.conditionId === mrCond && m.plot === room.plot && m.status !== "rejected" && m.roomId === room.id);
  const floorName = (f: string) => (f === "GF" ? "Ground floor" : f === "FF" ? "First floor" : f);
  return (
    <div className="inspector">
      <div className="panel-head"><span>Room</span><button className="link" onClick={onClose} aria-label="Close">✕</button></div>
      <h3 className="room-name">{room.room === "?" ? "Unnamed space" : room.room}</h3>
      <table className="rooms">
        <tbody>
          <tr><td>Where</td><td>{floorName(room.floor)} · plot {room.plot}</td></tr>
          <tr><td>Area</td><td>{room.areaM2.toFixed(2)} m²</td></tr>
          <tr><td>Rules</td><td>{room.wet ? <span className="chip warn">wet · MR board</span> : room.known === false ? <span className="chip">name not in the rules</span> : "dry"}</td></tr>
          {verdict && <tr><td>Claude</td><td>{verdict.wet ? "wet" : "dry"} <span className="muted small">· {verdict.reason}</span></td></tr>}
        </tbody>
      </table>
      <p className="muted small">
        A room is not measured on its own: its ceiling is part of the whole-floor ceiling
        {room.floor === project.floors[0] ? " and screed" : ""}.
        {(room.wet || verdict?.wet) && (mrIds.length
          ? " As a wet room it also has an MR ceiling and MR partition faces."
          : " As a wet room it should also have MR items; none are measured yet.")}
      </p>
    </div>
  );
}
