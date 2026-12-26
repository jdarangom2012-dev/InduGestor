/** Cliente de la API local de HMI Lite. La sesión vive en una cookie HttpOnly. */

export type Quality = "good" | "uncertain" | "bad" | "stale" | "no_data";

export interface Me {
  username: string;
  role: "engineering" | "viewer";
  role_label: string;
  can_configure: boolean;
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
