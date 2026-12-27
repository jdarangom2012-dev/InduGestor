/** Tableros, reportes, notificaciones y operación (Sprint 16). */
import { api } from "./client";
import { downloadFile } from "./catalog";

export type DashboardType = "executive" | "plant" | "shift" | "quality" | "operations";
export type PeriodCode = "shift" | "today" | "yesterday" | "7d" | "30d" | "month" | "custom";

export type Kpi = {
  code: string;
  label: string;
  value: string | null;
  unit: string;
  formula: string;
  period: { from: string; to: string };
  timezones: string[];
  detail: Record<string, unknown>;
};

export type EdgeNodeState = {
  id: string;
  code: string;
  name: string;
  plant: string;
  status: "online" | "disconnected";
  last_seen: string | null;
  pending_ack: number;
};

export type IntegrationState = { id: string; code: string; type: string; status: "ok" | "degraded"; open_dead_letters: number };

export type Sources = {
  as_of: string;
  refresh_seconds: number;
  stale_after_seconds: number;
  status: "ok" | "partial";
  edge_nodes: EdgeNodeState[];
  integrations: IntegrationState[];
  warnings: string[];
};

export type ScopeWindow = {
  plant: { id: string; code: string; name: string };
  lines: string[] | null;
  from: string;
  to: string;
  timezone: string;
  shift: string | null;
};

export type DashboardScope = {
  period: PeriodCode;
  label: string;
  date_from: string;
  date_to: string;
  timezones: string[];
  windows: ScopeWindow[];
  filters: Record<string, string>;
};

/** Un bloque: KPIs, una serie, filas o datos libres según su código. */
export type Block = {
  code: string;
  title: string;
  kpis?: Kpi[];
  points?: { key: string; good: string | null }[];
  rows?: Record<string, unknown>[];
  [key: string]: unknown;
};

export type DashboardBody = {
  type: DashboardType;
  label: string;
  scope: DashboardScope;
  sources: Sources;
  blocks: Block[];
  generated_at: string;
  cached: boolean;
};

export type DashboardInfo = { type: DashboardType; label: string; single_plant: boolean; default_period: PeriodCode };
export type DashboardCatalog = { dashboards: DashboardInfo[]; periods: { code: PeriodCode; label: string }[] };

export type Filters = Partial<Record<"company" | "plant" | "line" | "period" | "date_from" | "date_to", string>>;

const query = (params: Record<string, string | undefined | null>) => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) search.set(key, value);
  const text = search.toString();
  return text ? `?${text}` : "";
};

export const listDashboards = () => api<DashboardCatalog>("/dashboards/");
export const getDashboard = (type: DashboardType, filters: Filters, refresh = false) =>
  api<DashboardBody>(`/dashboards/${type}/${query({ ...filters, refresh: refresh ? "true" : undefined })}`);
export const getPreferences = (type: DashboardType) =>
  api<{ type: DashboardType; filters: Filters; layout: string[]; updated_at: string | null }>(`/dashboards/${type}/preferences/`);
export const savePreferences = (type: DashboardType, filters: Filters, layout: string[] = []) =>
  api(`/dashboards/${type}/preferences/`, { method: "PUT", body: { filters, layout } });

// --- Reportes -------------------------------------------------------------------------------------

export type ReportParam = { name: string; type: "uuid" | "choice" | "date" | "bool"; label: string; choices?: string[] };
export type ReportDefinition = {
  code: string;
  version: number;
  name: string;
  description: string;
  params: ReportParam[];
  columns: { key: string; label: string }[];
  snapshot: boolean;
};

export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled" | "expired";
export type ReportJob = {
  id: string;
  report: { code: string; version: number; name: string };
  format: "csv" | "xlsx";
  status: JobStatus;
  status_label: string;
  filters: Record<string, unknown>;
  period: { date_from: string | null; date_to: string | null; label: string | null; timezones: string[] };
  plants: string[];
  row_count: number | null;
  output_name: string | null;
  output_size: number | null;
  error: { code: string; message: string } | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  expires_at: string | null;
  downloads: number;
};

export type Page<T> = { count: number; next: string | null; previous: string | null; results: T[] };

const idem = () => crypto.randomUUID();

export const listReports = () => api<{ reports: ReportDefinition[] }>("/reports/");
export const requestReport = (code: string, format: "csv" | "xlsx", params: Record<string, unknown>) =>
  api<ReportJob>(`/reports/${code}/jobs/`, { method: "POST", body: { format, params }, headers: { "Idempotency-Key": idem() } });
export const listJobs = (page = 1) => api<Page<ReportJob>>(`/report-jobs/${query({ page: String(page) })}`);
export const cancelJob = (id: string) =>
  api<ReportJob>(`/report-jobs/${id}/cancel/`, { method: "POST", body: {}, headers: { "Idempotency-Key": idem() } });
export const downloadJob = (job: ReportJob) => downloadFile(`/report-jobs/${job.id}/download/`, job.output_name ?? `${job.report.code}.${job.format}`);

// --- Notificaciones -------------------------------------------------------------------------------

export type NotificationKind = "report_ready" | "report_failed" | "integration_dead_letter" | "edge_disconnected" | "nonconformance_critical";
export type Notification = {
  id: string;
  kind: NotificationKind;
  kind_label: string;
  severity: "info" | "warning" | "critical";
  title: string;
  body: string;
  link: string | null;
  created_at: string;
  read_at: string | null;
  emailed: boolean;
};
export type Subscription = { kind: NotificationKind; label: string; in_app: boolean; email: boolean };

export const listNotifications = (unread = false) =>
  api<Page<Notification> & { unread: number }>(`/notifications/${query({ unread: unread ? "true" : undefined, page_size: "20" })}`);
export const readNotification = (id: string) => api<Notification>(`/notifications/${id}/read/`, { method: "POST", body: {} });
export const readAll = () => api<{ marked: number }>("/notifications/read-all/", { method: "POST", body: {} });
export const getSubscriptions = () => api<{ has_email: boolean; items: Subscription[] }>("/notifications/subscriptions/");
export const saveSubscriptions = (items: Pick<Subscription, "kind" | "in_app" | "email">[]) =>
  api<{ has_email: boolean; items: Subscription[] }>("/notifications/subscriptions/", { method: "PUT", body: { items } });

// --- Operación ------------------------------------------------------------------------------------

export type Health = "ok" | "degraded" | "down";
export type HealthSummary = {
  status: Health;
  as_of: string;
  database: { status: Health; latency_ms?: number; size_bytes?: number; detail?: string };
  migrations?: { status: Health; pending: number | null; names?: string[] };
  storage?: { status: Health; files: number; bytes: number; due_for_purge: number; by_use: { use: string; label: string; files: number; bytes: number }[] };
  queues?: {
    status: Health;
    integrations: { pending: number; retrying: number; dead_letter: number };
    reports: { queued: number; running: number; failed_24h: number; oldest_wait_seconds: number };
    imports: { open_previews: number };
    emails: { pending: number };
  };
  jobs?: {
    status: Health;
    commands: { name: string; label: string; expected_every_seconds: number; last_finished_at: string | null; last_duration_ms: number | null; state: "ok" | "late" | "error" | "never" }[];
  };
  edge?: { status: Health; nodes: EdgeNodeState[] };
  version?: { app: string; build: string; environment: string; time_zone: string };
};

export type MaintenanceDef = { code: string; label: string; description: string; params: string[]; system_wide: boolean };
export type MaintenanceRun = {
  id: string;
  code: string;
  label: string;
  actor: { id: string; display_name?: string } | null;
  reason: string;
  params: Record<string, string>;
  preview: Record<string, unknown>;
  result: Record<string, unknown>;
  status: "succeeded" | "failed";
  created_at: string;
};
export type MaintenancePreview = { action: string; label: string; params: Record<string, string>; preview: Record<string, unknown>; confirm_with: string; system_wide: boolean };

export const getHealth = () => api<HealthSummary>("/operations/health/");
export const listMaintenance = () => api<{ can_manage: boolean; actions: MaintenanceDef[]; recent: MaintenanceRun[] }>("/operations/maintenance/");
export const previewMaintenance = (code: string, params: Record<string, string>) =>
  api<MaintenancePreview>(`/operations/maintenance/${code}/preview/`, { method: "POST", body: { params } });
export const executeMaintenance = (code: string, params: Record<string, string>, reason: string, confirm: string) =>
  api<MaintenanceRun>(`/operations/maintenance/${code}/execute/`, {
    method: "POST",
    body: { params, reason, confirm },
    headers: { "Idempotency-Key": idem() },
  });
