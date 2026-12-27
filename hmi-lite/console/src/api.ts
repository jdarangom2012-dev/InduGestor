/** Cliente de la API local de HMI Lite. La sesión vive en una cookie HttpOnly. */

export type Quality = "good" | "uncertain" | "bad" | "stale" | "no_data";

export interface Me {
  username: string;
  role: "engineering" | "supervisor" | "operator" | "viewer";
  role_label: string;
  can_configure: boolean;
  can_acknowledge: boolean;
  /** Sprint 14: pedir comandos (Operador, Supervisor, Ingeniería) y aprobar los de riesgo alto. */
  can_command?: boolean;
  can_approve?: boolean;
  csrf_token: string;
}

export interface Page<T> {
  count: number;
  page: number;
  page_size: number;
  results: T[];
}

export interface Device {
  id: string;
  code: string;
  name: string;
  driver: string;
  endpoint_profile: Record<string, unknown>;
  enabled: boolean;
  state: string;
  last_error: string | null;
  tag_count: number | null;
  row_version: number;
  updated_at: string;
}

export interface Tag {
  id: string;
  device_id: string;
  device_code: string;
  code: string;
  name: string;
  address: string;
  data_type: "bool" | "int" | "float" | "string";
  access: string;
  scale: string;
  offset: string;
  unit: string | null;
  poll_interval_ms: number;
  deadband: string;
  min_value: string | null;
  max_value: string | null;
  enabled: boolean;
  row_version: number;
}

export interface Value {
  tag_id: string;
  tag_code: string;
  tag_name: string;
  device_code: string | null;
  unit: string | null;
  value: number | boolean | string | null;
  quality: Quality;
  reason: string | null;
  source_ts: string | null;
  received_ts: string | null;
  age_ms: number | null;
  sequence: number | null;
}

export interface Fault {
  target: string;
  start: number;
  duration: number;
  every?: number | null;
}

export interface Scenario {
  id: string;
  code: string;
  name: string;
  seed: number;
  epoch: string;
  faults: Fault[];
  row_version: number;
}

export interface GroupStat {
  device_code: string;
  interval_ms: number;
  tags: number;
  cycles: number;
  overruns: number;
  errors: number;
  last_ms: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
}

export interface DeviceHealth {
  id: string;
  code: string;
  state: string;
  failures: number;
  reconnects: number;
  backoff_s: number;
  last_error: string | null;
  last_ok: string | null;
}

export interface Diagnostics {
  running: boolean;
  ready: boolean;
  uptime_s: number;
  config_version: number;
  tags_total: number;
  tags_active: number;
  tags_by_quality: Record<Quality, number>;
  outbox_pending: number;
  totals: Record<string, number | null>;
  devices: DeviceHealth[];
  groups: GroupStat[];
  node: { name: string; version: string; installation_id: string; started_at: string; start_count: number };
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public fields: Record<string, string[]> = {},
  ) {
    super(message);
  }
}

let csrf = "";
export function setCsrf(token: string) {
  csrf = token;
}

export async function api<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = init.method ?? "GET";
  let response: Response;
  try {
    response = await fetch(`/api/local/v1${path}`, {
      method,
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(method !== "GET" ? { "X-CSRF-Token": csrf } : {}),
      },
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
    });
  } catch {
    throw new ApiError(0, "offline", "Sin conexión con el nodo HMI Lite.");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new ApiError(response.status, data.code ?? "error", data.message ?? "Error.", data.fields ?? {});
  }
  return data as T;
}

export const QUALITY: Record<Quality, { label: string; tone: Tone }> = {
  good: { label: "Bueno", tone: "success" },
  uncertain: { label: "Incierto", tone: "warning" },
  bad: { label: "Malo", tone: "danger" },
  stale: { label: "Viejo", tone: "neutral" },
  no_data: { label: "Sin datos", tone: "neutral" },
};

export const REASONS: Record<string, string> = {
  out_of_range: "Fuera del rango del tag",
  first_value_after_reconnect: "Primer valor tras reconectar",
  device_unreachable: "Dispositivo sin respuesta",
  no_update: "Más de 3 ciclos sin lectura",
  restored_after_restart: "Último valor antes del reinicio",
  read_timeout: "La lectura no terminó a tiempo",
  simulated_fault: "Falla simulada",
  disabled: "Deshabilitado",
};

export const DEVICE_STATE: Record<string, { label: string; tone: Tone }> = {
  connected: { label: "Conectado", tone: "success" },
  connecting: { label: "Conectando", tone: "info" },
  backoff: { label: "Reintentando", tone: "danger" },
  stopped: { label: "Detenido", tone: "neutral" },
  disabled: { label: "Deshabilitado", tone: "neutral" },
};

export type Tone = "success" | "warning" | "danger" | "info" | "accent" | "neutral";

export function formatValue(value: Value["value"], unit: string | null): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "Activo" : "Inactivo";
  if (typeof value === "number") {
    const text = Number.isInteger(value) ? String(value) : value.toLocaleString("es-CO", { maximumFractionDigits: 3 });
    return unit ? `${text} ${unit}` : text;
  }
  return String(value);
}

/* Drivers industriales (Sprint 12) ------------------------------------------------------------ */

export interface ProfileField {
  key: string;
  label: string;
  type: "string" | "int" | "choice" | "secret" | "readonly";
  required?: boolean;
  default?: string | number;
  min?: number;
  max?: number;
  choices?: string[];
}

export interface DriverInfo {
  id: string;
  label: string;
  version: string;
  library: string;
  capabilities: string[];
  data_types: string[];
  address_help: string;
  profile_fields: ProfileField[];
  tested_against: string[];
  limits: Record<string, string | number>;
  write: boolean;
}

export interface ConnectionResult {
  ok: boolean;
  detail: string;
  latency_ms: number | null;
  server_certificate_sha256?: string;
}

export interface BrowseItem {
  node_id: string;
  browse_name: string;
  display_name: string;
  node_class: string;
  data_type: string | null;
  suggested_type: "bool" | "int" | "float" | "string" | null;
}

export interface ImportResult {
  rows: number;
  valid: boolean;
  imported: number;
  errors: { row: number | null; code: string | null; errors: string[] }[];
  preview: { code: string; name: string; address: string; data_type: string }[];
}

export interface DeviceDiagnostics {
  device: Device;
  driver_info: DriverInfo | null;
  qualities: Record<Quality, number>;
  last_read: string | null;
  state: string;
  failures: number;
  reconnects: number;
  backoff_s: number;
  last_error: string | null;
  last_ok: string | null;
  latency_ms: { p50: number | null; p95: number | null; samples: number };
  driver: { connected?: boolean; requests_total?: number; request_errors_total?: number; last_request_ms?: number | null; plan?: Record<string, number | string> };
  groups: { interval_ms: number; tags: number; cycles: number; overruns: number; errors: number; p95_ms: number | null }[];
  events: { at: string; kind: string; reason: string | null; retry_in_s: number | null }[];
}

export const DRIVER_LABEL: Record<string, string> = {
  simulator: "Simulador",
  modbus_tcp: "Modbus TCP",
  opcua: "OPC UA",
};

/** Motivos de error de los drivers, en palabras de planta. */
export const DRIVER_REASONS: Record<string, string> = {
  connected: "Conectado",
  connect_failed: "No se pudo conectar con el equipo",
  connect_timeout: "El equipo no respondió a tiempo",
  connection_lost: "Se perdió la conexión",
  read_timeout: "La lectura no terminó a tiempo",
  secret_env_missing: "Falta la variable de entorno del secreto",
  server_certificate_untrusted: "Falta aceptar el certificado del servidor",
  server_certificate_changed: "El certificado del servidor cambió: conexión bloqueada",
  security_not_offered: "El servidor no ofrece esa política de seguridad",
  client_certificate_invalid: "El certificado o la clave del cliente no son válidos",
  auth_failed: "Usuario o contraseña rechazados por el servidor",
  subscription_failed: "No se pudo crear la suscripción",
  invalid_value: "Dato inválido",
  type_mismatch: "El tipo del dato no coincide con el tag",
  invalid_address: "Dirección no válida",
  namespace_unknown: "Espacio de nombres desconocido",
  no_value: "Sin valor",
  modbus_exception_2: "Dirección fuera del mapa del equipo",
  simulated_device_fault: "Falla simulada del equipo",
};

export function driverReason(code: string | null | undefined): string {
  if (!code) return "—";
  return DRIVER_REASONS[code] ?? REASONS[code] ?? code;
}


/* Sprint 13: pantallas, alarmas y tendencias -------------------------------------------------- */

export type DataType = Tag["data_type"];

export interface Widget {
  id: string;
  type: string;
  x: number;
  y: number;
  w: number;
  h: number;
  z?: number;
  props?: Record<string, unknown>;
  bindings?: Record<string, string | string[]>;
  visibility?: { tag: string; equals?: boolean };
}

export interface Layout {
  schema: 1;
  columns: 24;
  rows: number;
  widgets: Widget[];
}

export interface PropSpec {
  kind: "text" | "choice" | "number" | "states";
  max?: number;
  min?: number;
  required?: boolean;
  options?: string[];
  default?: string | number | null;
}

export interface WidgetType {
  type: string;
  label: string;
  min_size: { w: number; h: number };
  bindings: Record<string, { types: DataType[]; required: boolean; multiple: number | null }>;
  props: Record<string, PropSpec>;
}

export interface Catalog {
  columns: number;
  max_rows: number;
  max_widgets: number;
  tones: Tone[];
  pictograms: string[];
  results: WidgetType[];
}

export interface ScreenVersion {
  number: number;
  state: "draft" | "published" | "retired";
  based_on: number | null;
  created_at: string;
  created_by: string;
  published_at: string | null;
  published_by: string | null;
  retired_at: string | null;
  layout?: Layout;
  widgets?: number;
}

export interface Screen {
  id: string;
  code: string;
  name: string;
  description: string | null;
  row_version: number;
  updated_at: string;
  draft: ScreenVersion | null;
  published: ScreenVersion | null;
  versions?: ScreenVersion[];
}

export type Severity = "critical" | "high" | "medium" | "low";
export type AlarmState = "normal" | "active_unack" | "active_ack" | "returned_unack";

export interface AlarmItem {
  rule_id: string;
  rule_code: string;
  tag_id: string;
  tag_code: string;
  kind: "high" | "low" | "digital";
  severity: Severity;
  message: string;
  state: AlarmState;
  evaluable: boolean;
  since: string | null;
  last_change: string | null;
  value: unknown;
}

export interface AlarmSnapshot {
  summary: { active: number; unacknowledged: number; not_evaluable: number };
  results: AlarmItem[];
}

export interface AlarmRule {
  id: string;
  code: string;
  tag_id: string;
  tag_code: string;
  kind: "high" | "low" | "digital";
  threshold: string;
  hysteresis: string;
  delay_s: number;
  severity: Severity;
  message: string;
  enabled: boolean;
  row_version: number;
}

export interface AlarmEvent {
  id: number;
  rule_id: string;
  rule_code: string;
  tag_code: string;
  kind: "activated" | "acknowledged" | "returned" | "disabled";
  state_after: AlarmState;
  severity: Severity;
  message: string;
  value: unknown;
  actor: string | null;
  comment: string | null;
  at: string;
}

export interface TrendPoint {
  t: string;
  min: number;
  max: number;
  avg: number;
  last: number | null;
  count: number;
  bad: number;
}

export interface TrendSeries {
  tag_id: string;
  tag_code: string;
  tag_name: string;
  unit: string | null;
  initial: { value: number; quality: Quality } | null;
  points: TrendPoint[];
}

export interface TrendResult {
  from: string;
  to: string;
  bucket_s: number;
  series: TrendSeries[];
}

/** Severidad: siempre icono + texto + color. */
export const SEVERITY: Record<Severity, { label: string; tone: Tone }> = {
  critical: { label: "Crítica", tone: "danger" },
  high: { label: "Alta", tone: "warning" },
  medium: { label: "Media", tone: "info" },
  low: { label: "Baja", tone: "neutral" },
};

export const ALARM_STATE: Record<AlarmState, { label: string; tone: Tone }> = {
  active_unack: { label: "Activa sin reconocer", tone: "danger" },
  active_ack: { label: "Activa reconocida", tone: "warning" },
  returned_unack: { label: "Normalizada sin reconocer", tone: "info" },
  normal: { label: "Normal", tone: "success" },
};

export const ALARM_KIND: Record<AlarmRule["kind"], string> = {
  high: "Alta (sobre el umbral)",
  low: "Baja (bajo el umbral)",
  digital: "Digital (sí/no)",
};

export const EVENT_KIND: Record<AlarmEvent["kind"], string> = {
  activated: "Activada",
  acknowledged: "Reconocida",
  returned: "Volvió a normal",
  disabled: "Regla deshabilitada o cambiada",
};

export function formatTime(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("es-CO", { dateStyle: "short", timeStyle: "medium" });
}


/* Sprint 14: escritura segura y envío al MES ------------------------------------------------- */

export type Risk = "low" | "medium" | "high";
export type CommandRole = "operator" | "supervisor" | "engineering";
export type Scalar = boolean | number;

export const RISK: Record<Risk, { label: string; tone: Tone; help: string }> = {
  low: { label: "Riesgo bajo", tone: "info", help: "Confirma el valor antes de enviar." },
  medium: { label: "Riesgo medio", tone: "warning", help: "Escribe otra vez el valor para confirmar." },
  high: { label: "Riesgo alto", tone: "danger", help: "Escribe otra vez el valor; otra persona (Supervisor o Ingeniería) debe aprobarlo en 5 minutos." },
};

export const COMMAND_ROLE: Record<CommandRole, string> = { operator: "Operador", supervisor: "Supervisor", engineering: "Ingeniería" };

export interface WritePolicy {
  id: string;
  tag_id: string;
  tag_code: string;
  number: number;
  state: "draft" | "published" | "retired";
  allowed_roles: CommandRole[];
  min_value: number | string | null;
  max_value: number | string | null;
  allowed_values: Scalar[] | null;
  risk: Risk;
  cooldown_s: number;
  verify_tag_id: string | null;
  verify_timeout_s: number;
  tolerance: number | string | null;
  note: string | null;
  created_at: string;
  created_by: string;
  published_at: string | null;
  published_by: string | null;
  retired_at: string | null;
}

export interface WritableTag extends WritePolicy {
  tag_name: string;
  data_type: "bool" | "int" | "float" | "string";
  unit: string | null;
  can_request: boolean;
  cooldown_left_s: number;
  in_flight: string | null;
}

export type CommandStatus = "pending_approval" | "queued" | "sent" | "verified" | "rejected" | "mismatch" | "unknown" | "denied" | "expired";

export interface Command {
  id: string;
  idempotency_id: string;
  tag_id: string;
  tag_code: string;
  policy_number: number;
  risk: Risk;
  value: Scalar;
  unit: string | null;
  status: CommandStatus;
  reason: string | null;
  requested_by: string;
  requested_role: string;
  requested_at: string;
  expires_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  sent_at: string | null;
  finished_at: string | null;
  read_back: Scalar | null;
  can_approve?: boolean;
  can_cancel?: boolean;
}

export const COMMAND_STATUS: Record<CommandStatus, { label: string; tone: Tone; final: boolean }> = {
  pending_approval: { label: "Espera aprobación", tone: "warning", final: false },
  queued: { label: "En cola", tone: "info", final: false },
  sent: { label: "Enviado, verificando", tone: "info", final: false },
  verified: { label: "Verificado", tone: "success", final: true },
  rejected: { label: "Rechazado por el equipo", tone: "danger", final: true },
  mismatch: { label: "No coincide", tone: "danger", final: true },
  unknown: { label: "Resultado desconocido", tone: "warning", final: true },
  denied: { label: "Denegado", tone: "neutral", final: true },
  expired: { label: "Vencido", tone: "neutral", final: true },
};

export const COMMAND_REASON: Record<string, string> = {
  approval_timeout: "Nadie lo aprobó en 5 minutos.",
  cancelled_by_requester: "Cancelado por quien lo pidió.",
  rejected_by_approver: "Rechazado por quien aprueba.",
  restart_before_send: "El nodo se reinició antes de enviarlo.",
  restart_during_command: "El nodo se reinició mientras se enviaba: revisa el equipo.",
  write_timeout: "El equipo no respondió a tiempo.",
  verify_timeout: "No se pudo leer el valor de vuelta a tiempo.",
  verify_tag_unavailable: "El tag de verificación no está disponible.",
  value_differs: "El valor leído de vuelta es distinto del pedido.",
  policy_retired: "La política se retiró antes de enviarlo.",
  policy_replaced: "Se publicó otra política para este tag.",
  device_unavailable: "El dispositivo no está disponible.",
  device_offline: "El dispositivo está desconectado.",
  connection_lost: "Se perdió la conexión durante la escritura.",
  simulated_interlock: "El equipo lo bloqueó (enclavamiento).",
  internal_error: "Error interno del nodo.",
};

export function commandReason(reason: string | null): string {
  if (!reason) return "";
  if (COMMAND_REASON[reason]) return COMMAND_REASON[reason];
  if (reason.startsWith("modbus_exception_")) return `El equipo respondió con la excepción Modbus ${reason.slice(17)}.`;
  if (reason.startsWith("opcua_")) return `El servidor OPC UA rechazó la escritura (${reason.slice(6)}).`;
  return reason;
}

export interface SyncState {
  configured: boolean;
  problem: string | null;
  acked_sequence: number;
  last_sequence: number;
  pending: number;
  delivered: number;
  failed: number;
  oldest_pending_at: string | null;
  last_attempt_at: string | null;
  last_success_at: string | null;
  last_error: string | null;
  consecutive_failures: number;
  next_attempt_at: string | null;
}

/** Identificador de idempotencia: el doble clic reenvía el mismo y el nodo no duplica. */
export function newIdempotencyId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  const hex = Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-4${hex.slice(13, 16)}-a${hex.slice(17, 20)}-${hex.slice(20, 32)}`;
}
