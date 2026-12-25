/** Paros, calendario productivo y OEE (API v1, Sprint 10). Nada lee ni escribe un PLC. */
import type { UserRef } from "./execution";

export type { Page } from "./catalog";

type Ref = { id: string; code: string; name?: string };

export type LossCategory = "breakdown" | "setup" | "material" | "labor" | "quality" | "minor_stop" | "other";
export const CATEGORY_LABEL: Record<LossCategory, string> = {
  breakdown: "Avería", setup: "Cambio o ajuste", material: "Falta de material", labor: "Personal",
  quality: "Calidad", minor_stop: "Microparo", other: "Otra",
};

export type DowntimeSource = "run_pause" | "manual" | "automatic";
export const SOURCE_LABEL: Record<DowntimeSource, string> = { run_pause: "Pausa de ejecución", manual: "Registro manual", automatic: "Estado automático" };

export type ReasonRef = { id: string; code: string; name: string; planned: boolean; category: LossCategory };

export type DowntimeReason = ReasonRef & {
  company: string; parent: string | null; level: number; equipment_types: Ref[]; is_active: boolean;
  active_children: number | null; created_at: string; can_manage?: boolean;
};

export type DowntimeCaps = {
  view_downtime: boolean; classify_downtime: boolean; correct_downtime: boolean; manage_calendar: boolean;
  view_oee: boolean; recalculate_oee: boolean; manage_ideal_rates: boolean;
};

export type DowntimeEvent = {
  id: string; plant: string; line: Ref; equipment: Ref | null; run: { id: string; batch: string | null } | null;
  source: DowntimeSource; reason: ReasonRef | null; status: "unclassified" | "classified";
  started_at: string; ended_at: string | null; duration_seconds: number | null; comment: string;
  corrects: string | null; correction_reason: string; superseded_by: string | null; conflict: boolean;
  classified_by: UserRef; classified_at: string | null; created_by: UserRef; created_at: string;
  history?: DowntimeEvent[]; capabilities?: Partial<DowntimeCaps>;
};

export type PauseLink = {
  execution_reason: { id: string; code: string; name: string; is_active: boolean }; company: string; reason: ReasonRef | null;
};

export type ExceptionKind = "holiday" | "no_production" | "extra_shift";
export const EXCEPTION_LABEL: Record<ExceptionKind, string> = { holiday: "Festivo", no_production: "Sin producción", extra_shift: "Turno extra" };

export type ShiftBreak = { id: string; shift: Ref; name: string; start_time: string; minutes: number; added_in: number; removed_in: number | null };
export type CalendarException = {
  id: string; date: string; kind: ExceptionKind; shift: Ref | null; start_time: string | null; end_time: string | null;
  name: string; added_in: number; removed_in: number | null;
};
export type ProductionCalendar = {
  plant: Ref; timezone: string; version: number; current_version: number;
  shifts: { id: string; code: string; name: string; start_time: string; end_time: string; crosses_midnight: boolean }[];
  breaks: ShiftBreak[]; exceptions: CalendarException[]; capabilities: Partial<DowntimeCaps>;
};

export type Granularity = "shift" | "day" | "week" | "month";
export const GRANULARITY_LABEL: Record<Granularity, string> = { shift: "Turno", day: "Día", week: "Semana", month: "Mes" };

export type OeeFigures = {
  planned_seconds: number; run_seconds: number; unplanned_seconds: number; planned_stop_seconds: number; scheduled_seconds: number;
  ideal_seconds: string; total_qty: string; good_qty: string; rejected_qty: string; rework_qty: string;
  availability: string | null; performance: string | null; performance_over_100: boolean; quality: string | null; oee: string | null;
  provisional: boolean; missing_rates: string[];
};

export type OeePeriod = OeeFigures & { key: string; start: string; end: string; lines: (OeeFigures & { line: string; code: string })[] };

export type OeeReport = {
  scope: "line" | "plant"; plant: Ref; line: Ref | null; from: string; to: string; granularity: Granularity;
  formula: Record<string, string>; calendar_version: number; timezone: string; totals: OeeFigures; periods: OeePeriod[];
  sources: Record<string, string>; capabilities: Partial<DowntimeCaps>;
};

export type OeeSnapshot = {
  id: string; plant: string; line: Ref | null; scope: "line" | "plant"; granularity: Granularity; period_key: string;
  period_start: string; period_end: string; formula_version: string; calendar_version: number;
  planned_seconds: number; run_seconds: number; unplanned_seconds: number; planned_stop_seconds: number; ideal_seconds: string;
  total_qty: string; good_qty: string; availability: string | null; performance: string | null; quality: string | null; oee: string | null;
  provisional: boolean; inputs_hash: string; supersedes: string | null; superseded: boolean; reason: string;
  created_by: UserRef; created_at: string;
};

export type RecalcResult = { results: { after: OeeSnapshot; before: OeeSnapshot | null; changed: boolean }[] };

export type IdealRate = {
  id: string; plant: string; line: Ref; product: Ref; rate_per_hour: string; uom: Ref; effective_from: string;
  effective_to: string | null; reason: string; created_by: UserRef; created_at: string;
};

/** Porcentaje legible; N/A cuando el servidor no puede calcularlo (división por cero o sin velocidad). */
export const pct = (value: string | null | undefined) =>
  value === null || value === undefined ? "N/A" : `${(Number(value) * 100).toLocaleString("es-CO", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} %`;

/** Duración en horas y minutos: «1 h 05 min». */
export function duration(seconds: number | null | undefined) {
  if (seconds === null || seconds === undefined) return "En curso";
  const minutes = Math.round(seconds / 60);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h > 0 ? `${h} h ${String(m).padStart(2, "0")} min` : `${m} min`;
}
