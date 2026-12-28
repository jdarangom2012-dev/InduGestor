/** Ejecución manual, lotes y terminal de planta (API v1, Sprint 07). Nada escribe en un PLC. */
import { ApiError, api } from "./client";

export type { Page } from "./catalog";

type Ref = { id: string; code: string; name: string };
export type UserRef = { id: string; username: string; display_name?: string } | null;

export type RunStatus = "running" | "paused" | "completed" | "aborted";
export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  running: "En curso", paused: "En pausa", completed: "Terminada", aborted: "Abortada",
};
export const RUN_STATUS_TONE: Record<RunStatus, "success" | "warning" | "neutral" | "danger"> = {
  running: "success", paused: "warning", completed: "neutral", aborted: "danger",
};
export const EXTERNAL_MODE = "Control externo; solo consulta.";

export type ReasonCategory = "pause" | "reject" | "rework" | "abort" | "correction";
export const REASON_CATEGORY_LABEL: Record<ReasonCategory, string> = {
  pause: "Pausa", reject: "Rechazo", rework: "Reproceso", abort: "Aborto", correction: "Corrección",
};
export type Reason = { id: string; company: string; category: ReasonCategory; code: string; name: string; requires_comment: boolean; is_active: boolean };

export type Summary = {
  assigned: string; good: string; rejected: string; rework: string; uom: string; shortfall: string; shortfall_percent: string;
  short_close_tolerance: string; overproduction_tolerance: string; max_good: string; within_short_close_tolerance: boolean;
  declarations: number; open_pause: boolean;
  cycles: { planned: number; declared: number; declared_numbers: number[]; capacity: string } | null;
};

export type Pause = { id: string; reason: { id: string; code: string; name: string } | null; comment: string; started_at: string; ended_at: string | null; handover_pending: boolean };

export type Run = {
  id: string; run_no: number; status: RunStatus; owner_mode: string; line_mode: "continuous" | "cycles"; planned_cycles: number | null;
  order: { id: string; order_no: string; status: string };
  batch: { id: string; code: string; quality_status: string };
  line: Ref; plant: string; product: Ref | null;
  assigned_quantity: string; uom: { id: string; code: string; symbol: string; name: string };
  shift: { code: string; name: string; date: string }; current_shift: { code: string; name: string; date: string };
  handover_required: boolean; started_at: string; started_by: UserRef; ended_at: string | null;
  short_closed: boolean; deviation: boolean; end_reason: { id: string; code: string; name: string } | null; end_comment: string;
  open_pause: Pause | null;
  operators: { user: UserRef; assigned_from: string; assigned_to: string | null }[];
  summary: Summary;
  snapshot?: Record<string, unknown>;
};

export type QueueItem = {
  id: string; order_no: string; status: string; priority: number; product: Ref;
  planned_quantity: string; produced_quantity: string; pending_quantity: string; uom: { id: string; code: string };
  planned_start: string | null; recipe: { code: string; version_no: number } | null;
};

export type TerminalCaps = { operate_line: boolean; supervise: boolean; correct_declaration: boolean; abort: boolean; assign_operators: boolean; view_timeline: boolean };

export type TerminalState = {
  line: { id: string; code: string; name: string; plant: { id: string; code: string; name: string; timezone: string }; area: { id: string; code: string } };
  owner_mode: "manual_terminal" | "existing_scada" | "hmi_lite"; manual: boolean; mode_label: string;
  line_config: { mode: "continuous" | "cycles"; cycle_capacity: string | null; cycle_capacity_uom: string | null };
  server_time: string;
  current_shift: { id: string; code: string; name: string; date: string } | null;
  shifts: { id: string; code: string; name: string }[];
  active_run: Run | null; assigned: boolean; queue: QueueItem[];
  reasons: Partial<Record<ReasonCategory, Reason[]>>;
  policy: { short_close_tolerance: string; overproduction_tolerance: string; allow_external_batch_code: boolean };
  capabilities: TerminalCaps;
};

export type TerminalLine = {
  id: string; code: string; name: string; plant: Ref; area: { id: string; code: string };
  owner_mode: string; active_run: { id: string; status: RunStatus } | null;
};

export type Declaration = {
  id: string; kind: "normal" | "correction"; corrects: string | null; cycle_no: number | null;
  good_qty: string; rejected_qty: string; rework_qty: string; uom: string; entered_uom: string;
  reject_reason: Ref | null; rework_reason: Ref | null; correction_reason: Ref | null; comment: string; shift: string;
  actor: UserRef; created_at: string;
};

export type ExecutionEvent = {
  id: string; seq: number; type: string; label: string; occurred_at: string; device_time: string | null;
  actor: UserRef; source: string; payload: Record<string, unknown>;
};

export type Batch = {
  id: string; code: string; external_code: string; plant: string; product: Ref; manufacturing_date: string; expiry_date: string | null;
  quality_status: string; run: string | null; order: { id: string; order_no: string } | null; created_at: string;
};

/** Clave de idempotencia por intención del usuario: se conserva si la red falla y se reintenta. */
export function newKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

/** POST de ejecución con `Idempotency-Key`. */
export function execute<T>(path: string, body: unknown, key: string): Promise<T> {
  return api<T>(path, { method: "POST", body, headers: { "Idempotency-Key": key } });
}

/** Un error de red no confirma si el servidor aplicó la acción: se reintenta con la misma clave. */
export const isUncertain = (error: unknown) => error instanceof ApiError && (error.status === 0 || error.status >= 500);

export const formatTime = (value: string | null | undefined) =>
  value ? new Intl.DateTimeFormat("es-CO", { dateStyle: "short", timeStyle: "medium" }).format(new Date(value)) : "—";
