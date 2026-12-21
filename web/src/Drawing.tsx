import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as pdfjs from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import type { Condition, Measurement, Project, Pt } from "./types";
import { polyLength } from "./quantities";
import { bbox } from "./review";
import { cycle, shapesAt, type HitShape } from "./hit";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

export type Tool = "select" | "linear" | "area" | "count" | "scale" | "pan";

interface Props {
  project: Project;
  pdfUrl: string;
  tool: Tool;
  readOnly: boolean;
  activeCondition: Condition | null;
  selectedId: string | null;
  /** Every selected shape when several are (Shift+click); empty otherwise. */
  selectedIds: string[];
  highlightIds: string[];
  focus: { ids: string[]; n: number } | null;
  showPlot2: boolean;
  /** Draw the outline of every room the agent found. */
  showRooms: boolean;
  onShowRooms: (on: boolean) => void;
  /** Turns the mirrored house (plot 2) on and off; absent while plot 2 is the plot being reviewed. */
  onShowPlot2?: (on: boolean) => void;
  onSelect: (id: string | null) => void;
  /** Shift+click: add the shape to the selection, or take it out. */
  onToggle: (id: string) => void;
  onAdd: (kind: Measurement["kind"], points: Pt[]) => void;
  onEditStart: (id: string) => void;
  onEditPoints: (id: string, points: Pt[]) => void;
  onScalePicked: (a: Pt, b: Pt) => void;
  onToolDone: () => void;
}

const MAX_SIDE = 8192;        // largest canvas side drawn for the whole page
const MAX_PIXELS = 16e6;      // and its pixel budget; deeper zoom draws only what is visible
const SNAP_PX = 8;

type Drag = null | { kind: "pan"; sx: number; sy: number; vx: number; vy: number } | { kind: "vertex"; id: string; idx: number };

export default function Drawing(p: Props) {
  const { project } = p;
  const W = project.drawing.widthPt;
  const H = project.drawing.heightPt;
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [view, setView] = useState({ z: 1, x: 0, y: 0 });
  const [draft, setDraft] = useState<Pt[]>([]);
  const [hover, setHover] = useState<Pt | null>(null);
  const [drag, setDrag] = useState<Drag>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [stack, setStack] = useState<{ ids: string[]; at: number } | null>(null);
  const touches = useRef(new Map<number, { x: number; y: number }>());
  const pinch = useRef<{ d: number; mx: number; my: number } | null>(null);
  const tool: Tool = p.readOnly && p.tool !== "pan" ? "select" : p.tool;

  // Load the page once; drawing it is done by the render effect below.
  const pageRef = useRef<pdfjs.PDFPageProxy | null>(null);
  const pageNo = project.drawing?.page ?? 0;
  const [pageReady, setPageReady] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    pageRef.current = null;
    (async () => {
      try {
        const doc = await pdfjs.getDocument(p.pdfUrl).promise;
        // the page the agent measured: a drawing set may open with a cover or issue sheet
        const page = await doc.getPage(Math.min(doc.numPages, pageNo + 1));
        if (cancelled) return;
        pageRef.current = page;
        setPageReady((n) => n + 1);
      } catch (e) {
        if (!cancelled) setError(String(e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [p.pdfUrl, pageNo]);

  const fitBox = useCallback((b: [number, number, number, number], maxZ = 40) => {
    const el = wrapRef.current;
    if (!el || !el.clientWidth) return;
    const bw = b[2] - b[0], bh = b[3] - b[1];
    const pad = Math.max(12, 0.25 * Math.max(bw, bh));
    const z = Math.min(maxZ, Math.max(0.2, Math.min(el.clientWidth / (bw + 2 * pad), el.clientHeight / (bh + 2 * pad))));
    setView({ z, x: el.clientWidth / 2 - ((b[0] + b[2]) / 2) * z, y: el.clientHeight / 2 - ((b[1] + b[3]) / 2) * z });
  }, []);
  const fit = useCallback(() => fitBox([0, 0, W, H]), [fitBox, W, H]);
  useEffect(() => {
    fit();
    const el = wrapRef.current;
    if (!el) return;
    let first = true;
    const ro = new ResizeObserver(() => {
      if (first) first = false;
      else fit();
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [fit]);

  // Draw the page at the resolution the screen needs, once zooming or panning settles. A canvas
  // drawn at one fixed resolution and shrunk by the browser loses thin lines when zoomed out, and
  // goes soft when zoomed in. The whole page is drawn up to a pixel budget; beyond that, a second
  // canvas draws just the visible part at full sharpness.
  const detailRef = useRef<HTMLCanvasElement>(null);
  const baseScale = useRef(0);
  const tasks = useRef<{ cancel: () => void }[]>([]);
  const [detail, setDetail] = useState<null | { x: number; y: number; w: number; h: number }>(null);
  useEffect(() => {
    const page = pageRef.current;
    const el = wrapRef.current;
    if (!page || !el || !el.clientWidth) return;
    const t = window.setTimeout(async () => {
      tasks.current.forEach((k) => k.cancel());
      tasks.current = [];
      const dpr = window.devicePixelRatio || 1;
      const want = view.z * dpr;
      const maxFull = Math.min(MAX_SIDE / W, MAX_SIDE / H, Math.sqrt(MAX_PIXELS / (W * H)));
      const full = Math.max(0.25, Math.min(want, maxFull));
      const draw = async (canvas: HTMLCanvasElement, scale: number, x0 = 0, y0 = 0, w = W, h = H) => {
        const off = document.createElement("canvas");
        off.width = Math.ceil(w * scale);
        off.height = Math.ceil(h * scale);
        const vp = page.getViewport({ scale, offsetX: -x0 * scale, offsetY: -y0 * scale });
        const task = page.render({ canvasContext: off.getContext("2d")!, viewport: vp });
        tasks.current.push(task);
        await task.promise;
        canvas.width = off.width;
        canvas.height = off.height;
        canvas.getContext("2d")!.drawImage(off, 0, 0);
      };
      try {
        if (Math.abs(full / (baseScale.current || 1) - 1) > 0.12 || !baseScale.current) {
          await draw(canvasRef.current!, full);
          baseScale.current = full;
          setLoading(false);
        }
        if (want > maxFull * 1.05) {
          const x0 = Math.max(0, -view.x / view.z), y0 = Math.max(0, -view.y / view.z);
          const x1 = Math.min(W, (el.clientWidth - view.x) / view.z), y1 = Math.min(H, (el.clientHeight - view.y) / view.z);
          if (x1 > x0 && y1 > y0) {
            await draw(detailRef.current!, want, x0, y0, x1 - x0, y1 - y0);
            setDetail({ x: x0, y: y0, w: x1 - x0, h: y1 - y0 });
          }
        } else setDetail(null);
      } catch (e) {
        if ((e as Error)?.name !== "RenderingCancelledException") setError(String(e));
      }
    }, 120);
    return () => window.clearTimeout(t);
  }, [view, pageReady, W, H]);

  // zoom to the item under review
  useEffect(() => {
    if (!p.focus?.ids.length) return;
    const ms = project.measurements.filter((m) => p.focus!.ids.includes(m.id));
    const b = bbox(ms);
    if (b) fitBox(b, 12);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.focus?.n]);

  useEffect(() => setDraft([]), [tool, p.activeCondition?.id]);

  const toPt = useCallback((e: { clientX: number; clientY: number }): Pt => {
    const r = wrapRef.current!.getBoundingClientRect();
    return [(e.clientX - r.left - view.x) / view.z, (e.clientY - r.top - view.y) / view.z];
  }, [view]);

  const vertices = useMemo(() => project.measurements.flatMap((m) => m.points), [project.measurements]);

  const snap = useCallback((pt: Pt, shift: boolean): Pt => {
    let q = pt;
    const last = draft[draft.length - 1];
    if (shift && last) q = Math.abs(pt[0] - last[0]) > Math.abs(pt[1] - last[1]) ? [pt[0], last[1]] : [last[0], pt[1]];
    const tol = SNAP_PX / view.z;
    let best: Pt | null = null;
    let bd = tol;
    for (const v of vertices) {
      const d = Math.hypot(v[0] - q[0], v[1] - q[1]);
      if (d < bd) {
        bd = d;
        best = v;
      }
    }
    if (draft.length > 2 && Math.hypot(draft[0][0] - q[0], draft[0][1] - q[1]) < tol) best = draft[0];
    return best ? [best[0], best[1]] : q;
  }, [draft, vertices, view.z]);

  const finish = useCallback(() => {
    const pts = draft.filter((q, i) => i === 0 || Math.hypot(q[0] - draft[i - 1][0], q[1] - draft[i - 1][1]) > 0.01);
    if (tool === "linear" && pts.length >= 2) p.onAdd("polyline", pts);
    if (tool === "area" && pts.length >= 3) p.onAdd("polygon", pts);
    setDraft([]);
  }, [draft, p, tool]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest("input,textarea,select")) return;
      if (e.key === "Escape") { setDraft([]); setStack(null); }
      if (e.key === "Tab" && stack && stack.ids.length > 1 && p.selectedId && stack.ids.includes(p.selectedId)) {
        e.preventDefault();
        const next = cycle(stack, stack.ids, p.selectedId, e.shiftKey ? -1 : 1)!;
        setStack(next);
        p.onSelect(next.ids[next.at]);
      }
      if (e.key === "Enter" && draft.length) finish();
      if (e.key === "Backspace" && draft.length) {
        e.preventDefault();
        setDraft((d) => d.slice(0, -1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [finish, draft.length, stack, p]);

  const zoomAt = (mx: number, my: number, f: number) =>
    setView((v) => {
      const z = Math.min(40, Math.max(0.2, v.z * f));
      const k = z / v.z;
      return { z, x: mx - (mx - v.x) * k, y: my - (my - v.y) * k };
    });

  const onWheel = (e: React.WheelEvent) => {
    const r = wrapRef.current!.getBoundingClientRect();
    zoomAt(e.clientX - r.left, e.clientY - r.top, Math.exp(-e.deltaY * 0.0015));
  };

  const conds = useMemo(() => Object.fromEntries(project.conditions.map((c) => [c.id, c])), [project.conditions]);
  const startPan = (e: React.PointerEvent) => {
    setDrag({ kind: "pan", sx: e.clientX, sy: e.clientY, vx: view.x, vy: view.y });
    wrapRef.current?.setPointerCapture?.(e.pointerId);
  };

  // Selecting: a click offers every shape under the pointer, not just the top one. Clicking the
  // same spot again moves to the next shape in that stack; Alt+click or Shift+Tab goes back, Tab on.
  const downAt = useRef<{ x: number; y: number; alt: boolean; shift: boolean; pt: Pt } | null>(null);
  const shown = (m: Measurement) =>
    conds[m.conditionId]?.visible !== false && m.status !== "rejected" && (p.showPlot2 || m.plot !== "2" || m.id === p.selectedId || p.selectedIds.includes(m.id));
  // Room outlines are selectable too, as "room:<id>"; after a measurement of the same footprint.
  const rooms = (project.agent?.roomShapes ?? []).filter(
    (r) => p.showRooms && (p.showPlot2 || r.plot !== "2" || p.selectedId === `room:${r.id}`));
  const hitShapes = (): HitShape[] => [
    ...project.measurements.filter(shown),
    ...rooms.map((r) => ({ id: `room:${r.id}`, kind: "polygon" as const, points: r.points, rank: 1 })),
  ];
  const pick = (pt: Pt, step: 1 | -1) => {
    const ids = shapesAt(hitShapes(), pt, 6 / view.z);
    const next = cycle(stack, ids, p.selectedId, step);
    setStack(next);
    p.onSelect(next ? next.ids[next.at] : null);
  };
  // Shift+click toggles the shape a click lands on (the smallest one there): in if it is out,
  // out if it is in, as in most drawing apps.
  const toggleAt = (pt: Pt) => {
    const ids = shapesAt(project.measurements.filter(shown), pt, 6 / view.z);  // rooms are not quantities
    if (ids.length) p.onToggle(ids[0]);
  };

  const onPointerDown = (e: React.PointerEvent) => {
    touches.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (touches.current.size === 2) {
      const [a, b] = [...touches.current.values()];
      const r = wrapRef.current!.getBoundingClientRect();
      pinch.current = { d: Math.hypot(a.x - b.x, a.y - b.y), mx: (a.x + b.x) / 2 - r.left, my: (a.y + b.y) / 2 - r.top };
      setDrag(null);
      return;
    }
    // the drawing is never text to select or drag away: without this a drag highlights the room
    // tags and a drag that starts on highlighted text picks it up instead of moving the view
    if (e.pointerType === "mouse") e.preventDefault();
    getSelection()?.removeAllRanges();
    const pt = toPt(e);
    downAt.current = { x: e.clientX, y: e.clientY, alt: e.altKey, shift: e.shiftKey, pt };
    if (e.button === 1 || tool === "pan" || (e.button === 0 && e.altKey)) return startPan(e);
    if (e.button !== 0) return;
    const sp = snap(pt, e.shiftKey);
    if (tool === "linear" || tool === "area") return setDraft((d) => [...d, sp]);
    if (tool === "count") return p.onAdd("point", [sp]);
    if (tool === "scale") {
      const d = [...draft, sp];
      if (d.length === 2) {
        p.onScalePicked(d[0], d[1]);
        setDraft([]);
        p.onToolDone();
      } else setDraft(d);
      return;
    }
    startPan(e);  // a drag from anywhere moves the drawing; a click (no drag) selects, on release
  };

  const onPointerMove = (e: React.PointerEvent) => {
    if (touches.current.has(e.pointerId)) touches.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch.current && touches.current.size === 2) {
      const [a, b] = [...touches.current.values()];
      const r = wrapRef.current!.getBoundingClientRect();
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      const mx = (a.x + b.x) / 2 - r.left, my = (a.y + b.y) / 2 - r.top;
      const prev = pinch.current;
      setView((v) => ({ ...v, x: v.x + mx - prev.mx, y: v.y + my - prev.my }));
      zoomAt(mx, my, d / prev.d);
      pinch.current = { d, mx, my };
      return;
    }
    const pt = toPt(e);
    if (tool !== "select" && tool !== "pan") setHover(snap(pt, e.shiftKey));
    if (!drag) return;
    if (drag.kind === "pan") {
      setView((v) => ({ ...v, x: drag.vx + e.clientX - drag.sx, y: drag.vy + e.clientY - drag.sy }));
    } else {
      const m = project.measurements.find((m) => m.id === drag.id);
      if (!m) return;
      const pts = m.points.map((q, i) => (i === drag.idx ? snapVertex(pt, e.shiftKey, m.points, i) : q)) as Pt[];
      p.onEditPoints(m.id, pts);
    }
  };

  const snapVertex = (pt: Pt, shift: boolean, pts: Pt[], idx: number): Pt => {
    if (!shift) return pt;
    const prev = pts[idx - 1] ?? pts[pts.length - 1];
    return Math.abs(pt[0] - prev[0]) > Math.abs(pt[1] - prev[1]) ? [pt[0], prev[1]] : [prev[0], pt[1]];
  };

  const onPointerUp = (e: React.PointerEvent) => {
    const d = downAt.current;
    downAt.current = null;
    // a click that did not drag selects: the next shape under the pointer, the previous with Alt,
    // or adds and removes with Shift. A drag only pans and leaves the selection alone.
    if (d && tool === "select" && e.button === 0 && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 4) {
      if (d.shift) toggleAt(d.pt);
      else pick(d.pt, d.alt ? -1 : 1);
    }
    touches.current.delete(e.pointerId);
    if (touches.current.size < 2) pinch.current = null;
    setDrag(null);
  };

  const sel = project.measurements.find((m) => m.id === p.selectedId) ?? null;
  const visible = project.measurements.filter(shown);
  const area = (m: Measurement) => (m.kind === "polygon" ? polyLength(m.points, true) : 0);
  const ordered = [...visible].sort((a, b) => (a.kind === "polygon" ? 0 : 1) - (b.kind === "polygon" ? 0 : 1) || area(b) - area(a));

  // Stroke sizes in screen pixels. The zoom is a CSS transform on the stage, which SVG's
  // non-scaling-stroke does not undo, so sizes are divided by the zoom here.
  const px = (n: number) => n / view.z;

  const liveLength = hover && draft.length && project.scale && (tool === "linear" || tool === "scale")
    ? (polyLength([...draft, hover]) * project.scale.mmPerPt) / 1000 : null;

  return (
    <div
      ref={wrapRef}
      className={`drawing tool-${tool}${p.readOnly ? " readonly" : ""}`}
      data-testid="drawing"
      onWheel={onWheel}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onPointerLeave={() => setHover(null)}
      onDoubleClick={() => (tool === "linear" || tool === "area") && finish()}
      onContextMenu={(e) => e.preventDefault()}
    >
      <div className="stage" style={{ width: W, height: H, transform: `translate(${view.x}px, ${view.y}px) scale(${view.z})` }}>
        <canvas ref={canvasRef} style={{ width: W, height: H }} />
        <canvas ref={detailRef} className="detail"
          style={detail ? { left: detail.x, top: detail.y, width: detail.w, height: detail.h } : { display: "none" }} />
        <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H}>
          {rooms.map((r) => {
            const isSel = p.selectedId === `room:${r.id}`;
            const xs = r.points.map((q) => q[0]), ys = r.points.map((q) => q[1]);
            return (
              <g key={r.id} className={`room ${isSel ? "sel" : ""}`} opacity={r.plot === "2" && !isSel ? 0.5 : 1} pointerEvents="none">
                <polygon points={r.points.map((q) => q.join(",")).join(" ")} fill={isSel ? "#334155" : "none"} fillOpacity={0.12}
                  stroke="#334155" strokeWidth={px(isSel ? 2.5 : 1)} strokeDasharray={isSel ? undefined : `${px(4)} ${px(3)}`} />
                <text x={Math.min(...xs) + px(4)} y={Math.min(...ys) + px(12)} fontSize={px(10)} className="room-tag">
                  {r.room === "?" ? "unnamed" : r.room.toLowerCase()}
                </text>
              </g>
            );
          })}
          {ordered.map((m) => {
            const color = conds[m.conditionId]?.color ?? "#888";
            const isSel = m.id === p.selectedId || p.selectedIds.includes(m.id);
            const hl = p.highlightIds.includes(m.id);
            const proposed = m.status === "proposed";
            const common = {
              className: `shape ${isSel ? "sel" : ""} ${hl ? "hl" : ""} ${m.source === "claude" ? "claude" : ""}`,
              opacity: m.plot === "2" && !isSel ? 0.45 : 1,
              "data-id": m.id,
            };
            if (m.kind === "polygon") {
              const d = "M" + m.points.map((q) => q.join(",")).join("L") + "Z" +
                (m.holes ?? []).map((h) => "M" + h.map((q) => q.join(",")).join("L") + "Z").join("");
              return (
                <path key={m.id} d={d} fill={color} fillOpacity={isSel ? 0.35 : 0.18} fillRule="evenodd" stroke={color}
                  strokeWidth={px(isSel ? 2.5 : 1.5)} strokeDasharray={proposed ? `${px(6)} ${px(3)}` : undefined} {...common} />
              );
            }
            if (m.kind === "polyline") {
              return (
                <g key={m.id}>
                  <polyline points={(m.closed ? [...m.points, m.points[0]] : m.points).map((q) => q.join(",")).join(" ")}
                    fill="none" stroke={color} strokeWidth={px(isSel ? 5 : 3)} strokeOpacity={0.85}
                    strokeDasharray={proposed ? `${px(8)} ${px(4)}` : undefined} strokeLinecap="butt" strokeLinejoin="round" {...common} />
                  {!project.settings.partitionsThroughDoors && (m.doorGaps ?? []).map((g, i) => (
                    <polyline key={i} points={g.map((q) => q.join(",")).join(" ")} stroke="#fff" strokeWidth={px(3)} pointerEvents="none" />
                  ))}
                </g>
              );
            }
            return <circle key={m.id} cx={m.points[0][0]} cy={m.points[0][1]} r={px(5)} fill={color} stroke="#fff" strokeWidth={px(1)} {...common} />;
          })}
          {sel && tool === "select" && !p.readOnly && p.selectedIds.length < 2 && sel.points.map((q, i) => (
            <rect key={i} x={q[0] - px(4)} y={q[1] - px(4)} width={px(8)} height={px(8)} className="handle" strokeWidth={px(1.5)}
              onPointerDown={(e) => {
                e.stopPropagation();
                p.onEditStart(sel.id);
                wrapRef.current?.setPointerCapture?.(e.pointerId);
                setDrag({ kind: "vertex", id: sel.id, idx: i });
              }} />
          ))}
          {draft.length > 0 && (
            <g className="draft">
              <polyline points={[...draft, ...(hover ? [hover] : [])].map((q) => q.join(",")).join(" ")}
                fill={tool === "area" ? (p.activeCondition?.color ?? "#000") + "33" : "none"}
                stroke={tool === "scale" ? "#e11" : (p.activeCondition?.color ?? "#000")} strokeWidth={px(2)} />
              {draft.map((q, i) => (
                <circle key={i} cx={q[0]} cy={q[1]} r={px(3)} fill="#fff" stroke="#000" strokeWidth={px(1)} />
              ))}
            </g>
          )}
          {hover && tool !== "select" && tool !== "pan" && (
            <circle cx={hover[0]} cy={hover[1]} r={px(2.5)} fill="none" stroke="#e11" strokeWidth={px(1)} />
          )}
        </svg>
      </div>
      {loading && !error && <div className="overlay-msg">Loading drawing…</div>}
      {error && <div className="overlay-msg err">Could not open the drawing: {error}</div>}
      {stack && stack.ids.length > 1 && p.selectedIds.length < 2 && p.selectedId && stack.ids.includes(p.selectedId) && (
        <div className="stackhint" role="status" onPointerDown={(e) => e.stopPropagation()}>
          <b>{stack.ids.indexOf(p.selectedId) + 1} of {stack.ids.length}</b> shapes here
          <span className="muted"> · {p.selectedId.startsWith("room:")
            ? `Room: ${rooms.find((r) => `room:${r.id}` === p.selectedId)?.room ?? ""}`
            : conds[project.measurements.find((m) => m.id === p.selectedId)?.conditionId ?? ""]?.name}</span>
          <span className="muted small"> · click again for the next</span>
        </div>
      )}
      <div className="zoombar" onPointerDown={(e) => e.stopPropagation()}>
        {liveLength !== null && <span className="live">{liveLength.toFixed(3)} m</span>}
        {(project.agent?.roomShapes?.length ?? 0) > 0 && (
          <button className={`plot2 ${p.showRooms ? "on" : ""}`} aria-pressed={p.showRooms} onClick={() => p.onShowRooms(!p.showRooms)}
            title="Show or hide the outline of every room the agent found">
            Rooms
          </button>
        )}
        <button className={`plot2 ${p.showPlot2 ? "on" : ""}`} aria-pressed={p.showPlot2} disabled={!p.onShowPlot2}
          onClick={() => p.onShowPlot2?.(!p.showPlot2)}
          title={p.onShowPlot2 ? "Show or hide the mirrored house (plot 2) on the drawing" : "Plot 2 is shown while you review it"}>
          {p.showPlot2 ? "Plot 2 shown" : "Show plot 2"}
        </button>
        <button onClick={() => { const el = wrapRef.current!; zoomAt(el.clientWidth / 2, el.clientHeight / 2, 1.25); }} title="Zoom in" aria-label="Zoom in">+</button>
        <button onClick={() => { const el = wrapRef.current!; zoomAt(el.clientWidth / 2, el.clientHeight / 2, 0.8); }} title="Zoom out" aria-label="Zoom out">−</button>
        <button onClick={fit} title="Fit drawing">Fit</button>
      </div>
    </div>
  );
}
