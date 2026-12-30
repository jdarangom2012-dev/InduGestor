import { API_BASE, ApiError, toApiError } from "./client";

export type IntegrationType = "erp" | "scada" | "file" | "bi" | "sqlserver";
export type Direction = "inbound" | "outbound" | "both";
export type MessageType = "order" | "material" | "product" | "scada_state" | "scada_alarm" | "production_result" | "consumption";
export type MessageStatus =
  | "processed" | "rejected" | "conflict" | "pending" | "retrying" | "available" | "delivered" | "confirmed" | "dead_letter" | "cancelled";

export type UserRef = { id: string; display_name?: string } | null;

export type IntegrationKey = { prefix: string; created_at: string; created_by: UserRef; last_used_at: string | null };

export type Integration = {
  id: string;
  company: { id: string; name: string };
  plant: { id: string; code: string } | null;
  code: string;
  name: string;
  type: IntegrationType;
  direction: Direction;
  contract_version: string;
  system: string;
  endpoint_url: string;
  auth_ref: string;
  secret_available: boolean;
  outbound_types: MessageType[];
  is_active: boolean;
  notes: string;
  key: IntegrationKey | null;
  last_24h: Partial<Record<MessageStatus, number>>;
  open_dead_letters: number;
  /** Solo en integraciones con SQL Server (se configuran en Jazzmin). */
  sql_reads?: { interval_minutes: number; last_run_at: string | null; last_status: string; last_error: string; next_run_at: string | null } | null;
  capabilities: { manage: boolean; test: boolean; retry: boolean; view_payload: boolean };
  created_at: string;
  updated_at: string;
};

export type MappingProfile = {
  id: string;
  message_type: MessageType;
  version_no: number;
  status: "draft" | "published" | "retired";
  definition: Record<string, unknown>;
  change_summary: string;
  created_at: string;
  published_at: string | null;
  published_by: UserRef;
  retired_at: string | null;
};

export type Problem = { field: string; code: string; message: string; row?: number };

export type Message = {
  id: string;
  seq: number;
  integration: { id: string; code: string };
  plant: { id: string; code: string } | null;
  direction: "inbound" | "outbound";
  message_type: MessageType;
  source: "api" | "webhook" | "file" | "mes";
  system: string;
  external_id: string;
  revision: number | null;
  status: MessageStatus;
  summary: Record<string, unknown>;
  errors: Problem[];
  mapping_version: number | null;
  entity: { type: string; id: string } | null;
  duplicate_of: string | null;
  correlation_id: string;
  attempts: number;
  next_attempt_at: string | null;
  received_at: string;
  processed_at: string | null;
  confirmed_at: string | null;
  cancelled_at: string | null;
  cancel_reason: string;
  payload_available: boolean;
};

export type Attempt = {
  number: number;
  outcome: string;
  http_status: number | null;
  error_code: string;
  error_message: string;
  duration_ms: number | null;
  mapping_version: number | null;
  actor: UserRef;
  started_at: string;
};

export type DeadLetter = {
  reason_code: string;
  reason: string;
  created_at: string;
  resolution: string;
  resolved_at: string | null;
  resolved_by: UserRef;
  resolution_reason: string;
};

export type MessageDetail = Message & { attempts_detail: Attempt[]; dead_letters: DeadLetter[] };

export type IntegrationFile = {
  id: string;
  integration: { id: string; code: string };
  message_type: MessageType;
  file_name: string;
  file_format: "csv" | "json";
  rows: number;
  status: "preview" | "imported" | "expired";
  counts: Record<string, unknown>;
  warnings: Problem[];
  correlation_id: string;
  created_at: string;
  imported_at: string | null;
  expires_at: string;
};

export type TraceStep = {
  at: string;
  kind: "message" | "order";
  label: string;
  status: string;
  message?: Message;
  order?: { id: string; order_no: string };
};

export type Trace = {
  correlation_id: string;
  orders: { id: string; order_no: string; external_no: string; status: string; plant: string; product: string }[];
  steps: TraceStep[];
};

export const TYPE_LABEL: Record<IntegrationType, string> = { erp: "ERP", scada: "SCADA existente", file: "Archivos", bi: "BI (solo lectura)", sqlserver: "SQL Server (solo lectura)" };
export const SQL_STATUS: Record<string, string> = { ok: "Correcta", partial: "Con observaciones", error: "Con error" };
export const DIRECTION_LABEL: Record<Direction, string> = { inbound: "Entrada", outbound: "Salida", both: "Entrada y salida" };
export const MESSAGE_TYPE_LABEL: Record<MessageType, string> = {
  order: "Orden de producción",
  material: "Material",
  product: "Producto",
  scada_state: "Estado de equipo",
  scada_alarm: "Alarma SCADA",
  production_result: "Resultado de producción",
  consumption: "Consumo",
};
export const INBOUND_TYPES: MessageType[] = ["order", "material", "product", "scada_state", "scada_alarm"];
export const OUTBOUND_TYPES: MessageType[] = ["production_result", "consumption"];
export const FILE_TYPES: MessageType[] = ["order", "material", "product"];

export const STATUS_LABEL: Record<MessageStatus, string> = {
  processed: "Procesado",
  rejected: "Rechazado",
  conflict: "Conflicto",
  pending: "Pendiente de envío",
  retrying: "Reintentando",
  available: "Disponible para el ERP",
  delivered: "Entregado",
  confirmed: "Confirmado",
  dead_letter: "Dead-letter",
  cancelled: "Cancelado",
};
export const STATUS_TONE: Record<MessageStatus, "success" | "danger" | "warning" | "info" | "neutral"> = {
  processed: "success",
  rejected: "danger",
  conflict: "danger",
  pending: "info",
  retrying: "warning",
  available: "info",
  delivered: "success",
  confirmed: "success",
  dead_letter: "danger",
  cancelled: "neutral",
};

function readCookie(name: string) {
  return document.cookie.split("; ").find((row) => row.startsWith(`${name}=`))?.split("=")[1];
}

/** Carga un archivo JSON/CSV para vista previa (multipart). La vista previa no escribe datos. */
export async function previewFile(integration: string, messageType: MessageType, file: File): Promise<IntegrationFile> {
  if (!readCookie("csrftoken")) await fetch(`${API_BASE}/auth/csrf/`, { credentials: "include" });
  const form = new FormData();
  form.append("message_type", messageType);
  form.append("file", file);
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/integrations/${integration}/files/preview/`, {
      method: "POST",
      body: form,
      credentials: "include",
      headers: { Accept: "application/json", "X-CSRFToken": readCookie("csrftoken") ?? "" },
    });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor.", "network");
  }
  const body: unknown = await response.json().catch(() => ({}));
  if (!response.ok) throw toApiError(response.status, body, response.headers.get("X-Request-ID"));
  return body as IntegrationFile;
}
