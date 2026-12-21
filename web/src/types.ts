export type Pt = [number, number];
export type Style = "area" | "linear" | "count";
export type Kind = "polygon" | "polyline" | "point";
export type Status = "proposed" | "accepted" | "edited" | "rejected";
export type Source = "agent" | "manual" | "claude";

export interface Condition {
  id: string;
  name: string;
  style: Style;
  unit: string;
  color: string;
  visible: boolean;
}

export interface Measurement {
  id: string;
  conditionId: string;
  floor: string;
  plot: string;
  kind: Kind;
  points: Pt[];
  holes?: Pt[][];
  closed?: boolean;
  doorGaps?: Pt[][];
  source: Source;
  status: Status;
  confidence?: number;
  note?: string;
  agentKey?: string;
  roomId?: string;
}

export interface Check {
  name: string;
  status: "pass" | "warn" | "fail";
  detail: string;
}

export interface Flag {
  severity: "info" | "review" | "warn";
  message: string;
  measurementIds: string[];
  source?: string;
  conditionId?: string | null;
}

export interface PlanInfo {
  floor: string;
  title: string;
  bbox: [number, number, number, number];
  axisX: number;
  plotLeft?: string;
}

export interface Room {
  id: string;
  floor: string;
  room: string;
  areaM2: number;
  wet: boolean;
  known?: boolean;
  merged?: boolean;
}

/** A room the agent found, on either plot: what the drawing's rooms layer shows. */
export interface RoomShape {
  id: string;
  floor: string;
  plot: string;
  room: string;
  areaM2: number;
  wet: boolean;
  known?: boolean;
  points: Pt[];
}

export interface StageRecord {
  stage: string;
  status: string;
  ms: number;
  summary?: Record<string, unknown>;
  notes?: string[];
}

export interface AgentInfo {
  ranAt: string;
  version?: string;
  fingerprint?: string;
  log: string[];
  rooms: Room[];
  roomShapes?: RoomShape[];
  flags: Flag[];
  checks: Check[];
  trace?: StageRecord[];
  review?: { mode: string; status: string; notes?: string[]; flags?: number; admitted?: number; model?: string | null };
  claude?: { model: string; summary: string; promptVersion?: string; rooms?: { room_id: string; wet: boolean; reason: string }[] };
}

export interface Project {
  schema: string;
  name: string;
  drawing: { file: string; page: number; widthPt: number; heightPt: number };
  scale: { mmPerPt: number; method: string; notes?: string[]; titleRatio?: number | null } | null;
  conditions: Condition[];
  plots: string[];
  floors: string[];
  plans?: PlanInfo[];
  settings: { partitionsThroughDoors: boolean };
  measurements: Measurement[];
  dismissed?: string[];
  checkedFlags?: string[];
  agent: AgentInfo | null;
}

export interface ProjectListItem {
  slug: string;
  name: string;
  updated: string;
  measurements: number;
  toReview?: number;
  agentRan?: boolean;
  damaged?: boolean;
}

export interface AgentJob {
  running: boolean;
  stage: string;
  label: string;
  error: string | null;
  review?: string;
}
