import { api } from "./client";
import { downloadFile } from "./catalog";
import type { Page } from "./catalog";
import type { HealthSummary } from "./reporting";

/** Liberación, respaldos, diagnóstico y piloto (Sprint 17). */
const idem = () => crypto.randomUUID();
const post = <T,>(path: string, body: unknown, method = "POST") => api<T>(path, { method, body, headers: { "Idempotency-Key": idem() } });

export type UserRef = { id: string; display_name: string } | null;

export type Manifest = {
  id: string; version: string; build: string; api_version: string; sha256: string; created_at: string;
  migrations: { count: number; sha256: string; applied_count: number; applied_sha256: string; pending: number };
  frontend: { version: string; digest: string; files: number } | null;
  components: { python: string; django: string; postgresql: string };
  compatibility: Compatibility;
};
export type Compatibility = {
  api_versions: string[]; postgresql: { required_major: number; found: string }; postgresql_ok: boolean;
  hmi_lite_min: string; frontend_version: string;
  edge_nodes?: { version: string | null; count: number; supported: boolean }[];
};
export type ReleaseInfo = {
  running: { version: string; build: string }; manifest: Manifest | null; matches: boolean; pending_migrations: number;
  history: { id: string; version: string; build: string; sha256: string; created_at: string }[];
};
export type RestoreRef = { id: string; status: "passed" | "failed"; target_label: string; checks: Record<string, unknown>; duration_ms: number; error: string; created_at: string };
export type Backup = {
  id: string; kind: string; kind_label: string; status: "succeeded" | "failed"; file_name: string; size_bytes: number; sha256: string;
  app_version: string; server_version: string; migrations_count: number; tables: number; rows: number; error: string;
  started_at: string; finished_at: string; pruned_at: string | null; verified: boolean; last_restore: RestoreRef | null;
};
export type LastVerified = RestoreRef & { backup: { id: string; file_name: string; started_at: string; app_version: string; size_bytes: number } };
export type Backups = Page<Backup> & { last_verified: LastVerified | null; stale: boolean };
export type DiagnosticError = { source: "job" | "report" | "integration" | "import"; code: string; at: string; plant: string | null };
export type Diagnostics = {
  generated_at: string;
  version: { running: string; build: string; api_version: string; environment: string; time_zone: string; manifest: Manifest | null; manifest_matches: boolean };
  migrations: { count: number; applied: number; pending: string[] };
  config: Record<string, boolean>;
  health: HealthSummary;
  backups: { last: Backup | null; last_verified: LastVerified | null; stale: boolean };
  errors: DiagnosticError[];
};

export const getRelease = () => api<ReleaseInfo>("/meta/release/");
export const getCompatibility = () => api<Compatibility>("/meta/compatibility/");
export const listBackups = () => api<Backups>("/operations/backups/");
export const getDiagnostics = () => api<Diagnostics>("/operations/diagnostics/");
export const downloadDiagnostics = () => downloadFile("/operations/diagnostics/?download=true", "indugestor-diagnostico.json");

// --- Piloto -------------------------------------------------------------------------------

export type ResultStatus = "passed" | "failed" | "blocked";
export type Severity = "S1" | "S2" | "S3" | "S4";
export type Scenario = { id: string; code: string; role: string; component: string; component_label: string; title: string; steps: string[]; expected: string };
export type PilotResult = {
  id: string; scenario: string; status: ResultStatus; status_label: string; evidence: string; notes: string;
  incident: { id: string; code: string } | null; recorded_by: UserRef; created_at: string;
};
export type Counts = { passed: number; failed: number; blocked: number; pending: number };
export type RunSummary = Counts & {
  scenarios: number; open_incidents: Record<Severity, number>; blocking_incidents: number; known_issues_open: number;
  by_role: Record<string, Counts>;
};
export type PilotRun = {
  id: string; name: string; version: string; segment: string; status: "open" | "accepted"; status_label: string;
  company: { id: string; code: string; name: string }; plant: { id: string; code: string; name: string };
  created_by: UserRef; created_at: string;
};
export type PilotRunDetail = PilotRun & {
  summary: RunSummary; go_blockers: string[]; can_record: boolean; can_approve: boolean;
  scenarios: (Scenario & { result: PilotResult | null })[];
};
export type IncidentEvent = { id: string; kind: string; text: string; data: Record<string, string>; actor: UserRef; created_at: string };
export type Incident = {
  id: string; code: string; run: string; severity: Severity; severity_label: string; component: string; component_label: string;
  title: string; description: string; status: "open" | "in_progress" | "resolved"; status_label: string; resolution: string;
  opened_by: UserRef; opened_at: string; resolved_at: string | null; events?: IncidentEvent[];
};
export type KnownIssue = {
  id: string; code: string; title: string; description: string; workaround: string; severity: Severity; severity_label: string;
  component: string; component_label: string; status: "open" | "fixed"; status_label: string; fixed_in: string;
  incident: { id: string; code: string } | null; created_by: UserRef; created_at: string; updated_at: string;
};
export type Acceptance = {
  id: string; decision: "go" | "no_go" | "postpone"; decision_label: string; reason: string; conditions: string;
  summary: RunSummary; version: string; manifest: { id: string; sha256: string } | null; approved_by: UserRef; created_at: string;
};
export type Option = { code: string; label: string };

export const listScenarios = () => api<{ items: Scenario[]; components: Option[]; severities: Option[] }>("/pilot/scenarios/");
export const createRun = (body: { plant: string; name: string; version?: string; segment?: string }) => post<PilotRun>("/pilot/runs/", body);
export const recordResult = (body: { run: string; scenario: string; status: ResultStatus; evidence: string; notes?: string; incident?: string | null }) =>
  post<PilotResult>("/pilot/results/", body);
export const openIncident = (run: string, body: { severity: Severity; component: string; title: string; description: string }) =>
  post<Incident>(`/pilot/runs/${run}/incidents/`, body);
export const incidentEvent = (id: string, body: { action: string; text?: string; status?: string; severity?: string }) =>
  post<Incident>(`/pilot/incidents/${id}/events/`, body);
export const signAcceptance = (run: string, body: { decision: Acceptance["decision"]; reason: string; conditions?: string }) =>
  post<Acceptance>(`/pilot/runs/${run}/acceptance/`, body);
export const createKnownIssue = (body: Partial<KnownIssue> & { incident?: string | null }) => post<KnownIssue>("/pilot/known-issues/", body);
export const updateKnownIssue = (id: string, body: Partial<Pick<KnownIssue, "title" | "description" | "workaround" | "severity" | "status" | "fixed_in">>) =>
  post<KnownIssue>(`/pilot/known-issues/${id}/`, body, "PATCH");
