/** Órdenes de producción e importación (API v1; ver docs/openapi/openapi-v1.yaml). */
import { API_BASE, ApiError, api, toApiError } from "./client";
import type { Page } from "./catalog";

export type { Page } from "./catalog";

export type Ref = { id: string; code: string; name: string };
export type UnitRef = { id: string; code: string; symbol: string; name: string; is_active?: boolean };

export type OrderStatus = "draft" | "planned" | "released" | "in_progress" | "held" | "completed" | "cancelled";
export type Origin = "manual" | "file_import" | "integration";
export type DeviationStatus = "none" | "pending" | "accepted";

export const ORDER_STATUS_LABEL: Record<OrderStatus, string> = {
  draft: "Borrador", planned: "Planeada", released: "Liberada", in_progress: "En proceso", held: "Retenida", completed: "Terminada", cancelled: "Cancelada",
};
export const ORDER_STATUS_TONE: Record<OrderStatus, "info" | "warning" | "success" | "danger" | "neutral"> = {
  draft: "neutral", planned: "info", released: "success", in_progress: "success", held: "warning", completed: "neutral", cancelled: "danger",
};
export const ORIGIN_LABEL: Record<Origin, string> = { manual: "Manual", file_import: "Importación de archivo", integration: "Integración" };
export const DEVIATION_LABEL: Record<DeviationStatus, string> = { none: "Sin desviación", pending: "Desviación pendiente", accepted: "Desviación aceptada" };

/** Único texto de integración en este sprint: no existe transmisión ni escritura al PLC. */
export const INTEGRATION_PENDING = "Pendiente de integración; no transmitida";

export type Integration = { message_id: string; status: "pending" | "cancelled"; label: string; target: string; created_at: string } | null;

export type RecipeVersionRef = {
  id: string; recipe_code: string; version_no: number; status: string; effective_from: string; effective_to: string | null; content_hash: string;
} | null;

export type OrderCapabilities = {
  edit: boolean; validate: boolean; release: boolean; accept_deviation: boolean; hold: boolean; resume: boolean; cancel: boolean; reschedule: boolean; split: boolean;
};

export type Order = {
  /** Solo en la cola por línea (Sprint 09): reglas de secuencia que hoy impedirían iniciar. */
  sequence_warnings?: { code: string; action: "block" | "require_cleaning"; satisfied: boolean }[];
  id: string;
  company: { id: string; code: string; name: string };
  plant: Ref;
  order_no: string;
  origin: Origin;
  source_system: string;
  external_no: string;
  external_type: string;
  product: Ref;
  recipe_version: RecipeVersionRef;
  planned_quantity: string;
  produced_quantity: string;
  uom: UnitRef;
  line: Ref | null;
  priority: number;
  planned_start: string | null;
  planned_end: string | null;
  status: OrderStatus;
  status_reason: string;
  deviation_status: DeviationStatus;
  parent: string | null;
  integration: Integration;
  created_at: string;
  updated_at: string;
  capabilities: OrderCapabilities;
};

export type Difference = { material: string; material_code: string; expected: string; received: string; difference: string; uom: string };

export type OrderDetail = Order & {
  notes: string;
  content_hash: string;
  received_at: string | null;
  imported_at: string | null;
  import_batch: string | null;
  deviation: { status: DeviationStatus; differences: Difference[]; reason: string; accepted_by: string; accepted_at: string | null };
  erp?: { batch_code: string | null; planned_cycles: number | null; recipe_code: string | null; destination_location: { id: string; code: string } | null };
  inventory_warnings?: { kind: string; material: string; material_code: string; message: string }[];
  released_by: string;
  released_at: string | null;
  children: { id: string; order_no: string; status: OrderStatus }[];
  created_by: string;
  updated_by: string;
};

export type Requirement = {
  line_no: number; position: string; material: Ref; external_code: string; external_description: string; quantity: string; uom: UnitRef; source: string; source_row: number | null;
  planned_lot?: string | null; phase?: string | null; location?: { id: string; code: string } | null;
};

export type ExecutionTarget = "existing_scada" | "hmi_lite";
export const EXECUTION_TARGET_LABEL: Record<ExecutionTarget, string> = { hmi_lite: "HMI Lite (PLC)", existing_scada: "SCADA existente (PLC)" };
export type ExecutionRoute = { id: string; plant: Ref; line: Ref | null; target: ExecutionTarget; updated_at: string };

export type HistoryItem = {
  id: string; action: string; from_status: string; to_status: string; actor: string; reason: string; details: Record<string, unknown>; correlation_id: string; created_at: string;
};

export type OutboxMessage = {
  message_id: string; contract_version: string; target: string; status: "pending" | "cancelled"; status_label: string; transmitted: false;
  payload: Record<string, unknown>; payload_sha256: string; created_at: string; cancelled_at: string | null; cancel_reason: string;
};

export type Conflict = {
  kind: "overlap" | "unavailable" | "capacity"; order: string; order_no: string; other_order?: string; other_order_no?: string;
  constraint?: string; line: string; blocking: boolean; message: string;
};
export const CONFLICT_LABEL: Record<Conflict["kind"], string> = { overlap: "Solape", unavailable: "No disponible", capacity: "Capacidad" };

export type SequenceStatus = "draft" | "active" | "retired";
export type Sequence = {
  id: string; company: { id: string; code: string; name: string }; scope: "plant" | "company"; plant: Ref | null; prefix: string; padding: number;
  next_value: number; reset: "never" | "yearly"; period_year: number | null; next_number: string; status: SequenceStatus; issued_count: number;
  cloned_from: string | null; activated_at: string | null; retired_at: string | null; retire_reason: string; created_at: string;
  capabilities: { edit: boolean; activate: boolean; retire: boolean; clone: boolean };
};
export const SEQUENCE_STATUS_LABEL: Record<SequenceStatus, string> = { draft: "Borrador", active: "Activa", retired: "Retirada" };

// --- Importación ------------------------------------------------------------------------------------

export type BatchStatus = "preview" | "with_errors" | "completed" | "completed_with_rejections" | "failed" | "cancelled" | "expired";
export const BATCH_STATUS_LABEL: Record<BatchStatus, string> = {
  preview: "Vista previa", with_errors: "Con errores", completed: "Completado",
  completed_with_rejections: "Completado con rechazos", failed: "Fallido", cancelled: "Cancelado", expired: "Vencido",
};
export const BATCH_STATUS_TONE: Record<BatchStatus, "info" | "warning" | "success" | "danger" | "neutral"> = {
  preview: "info", with_errors: "danger", completed: "success", completed_with_rejections: "warning",
  failed: "danger", cancelled: "neutral", expired: "neutral",
};
export const COMPARISON_LABEL: Record<string, string> = { new: "Nueva", unchanged: "Sin cambios", changed: "Cambiada", conflict: "Conflicto" };

export type Batch = {
  id: string; company: string; plant: Ref; profile: { id: string; code: string; version_id: string; version_no: number };
  source_system: string; mode: "atomic" | "partial"; status: BatchStatus; counts: Record<string, number | Record<string, number>>;
  expires_at: string; created_by: string; created_at: string; confirmed_by: string; confirmed_at: string | null;
  capabilities: { confirm: boolean; cancel: boolean };
};
export type BatchDetail = Batch & {
  reprocess_of: string | null; duplicate_reason: string; cancel_reason: string; failure_code: string; failure_message: string; correlation_id: string;
  files: { id: string; role: string; original_name: string; size: number; sha256: string; encoding: string; retained: boolean }[];
};
export type StagedOrder = {
  id: string; external_no: string; status: string; comparison: string; result: string; target_order: string | null; result_order: string | null;
  source_row: number | null; data: (Record<string, unknown> & { lines?: Record<string, unknown>[] }) | null; raw: unknown;
};
export type ImportMessage = { id: string; severity: "error" | "warning" | "info"; code: string; field: string; message: string; row: number | null; file: string | null; staged_order: string | null };

export type ProfileVersionStatus = "draft" | "approved" | "retired";
export const PROFILE_STATUS_LABEL: Record<ProfileVersionStatus, string> = { draft: "Borrador", approved: "Aprobada", retired: "Retirada" };
export type ProfileVersion = {
  id: string; profile: string; version_no: number; status: ProfileVersionStatus; change_summary: string; format: string; layout: string; mode: string;
  cloned_from: string | null; approved_by: string; approved_at: string | null; retired_at: string | null; retire_reason: string; created_by: string; created_at: string;
  capabilities: { edit: boolean; approve: boolean; retire: boolean; clone: boolean };
  definition?: Record<string, unknown>;
};
export type Profile = {
  id: string; company: { id: string; code: string; name: string }; code: string; name: string; description: string; source_system: string; is_active: boolean;
  approved_version: { id: string; version_no: number } | null; created_at: string; updated_at: string;
  capabilities: { edit: boolean; create_version: boolean }; versions?: ProfileVersion[];
};
export type MappingKind = "unit" | "plant" | "line" | "order_type" | "recipe" | "storage_location";
export const MAPPING_KINDS: [MappingKind, string][] = [
  ["unit", "Unidad"], ["plant", "Planta"], ["line", "Línea"], ["order_type", "Tipo de orden"], ["recipe", "Receta"], ["storage_location", "Ubicación de inventario"],
];
export type Mapping = { id: string; company: string; system: string; kind: MappingKind; external_code: string; internal_id: string | null; internal_value: string; is_active: boolean; updated_at: string };

function readCookie(name: string) {
  return document.cookie.split("; ").find((row) => row.startsWith(`${name}=`))?.split("=")[1];
}

export type UploadProgress = { phase: "upload"; percent: number } | { phase: "analyze" };

/** Carga pendiente guardada antes de enviar: permite reconciliar si una recarga pierde la respuesta. */
export type PendingUpload = { plant: string; startedAt: string; files: { name: string; size: number; sha256: string | null }[] };
const PENDING_KEY = "indugestor:pending-order-import";

export const readPendingUpload = (): PendingUpload | null => {
  try {
    const raw = window.sessionStorage.getItem(PENDING_KEY);
    return raw ? (JSON.parse(raw) as PendingUpload) : null;
  } catch {
    return null;
  }
};
export const clearPendingUpload = () => window.sessionStorage.removeItem(PENDING_KEY);

/** SHA-256 en el navegador (solo en contexto seguro); sin él se reconcilia por nombre y tamaño. */
async function sha256(file: File): Promise<string | null> {
  if (!window.crypto?.subtle || typeof file.arrayBuffer !== "function") return null;
  const digest = await window.crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * Carga los archivos (multipart). El porcentaje es real solo mientras se transfieren los bytes;
 * después el servidor analiza de forma síncrona sin publicar avance («analyze»).
 * Nada se escribe en órdenes: el lote queda en vista previa.
 */
export async function uploadImport(
  fields: Record<string, string>, files: Record<string, File>, onProgress?: (progress: UploadProgress) => void,
): Promise<BatchDetail> {
  if (!readCookie("csrftoken")) await fetch(`${API_BASE}/auth/csrf/`, { credentials: "include" });
  const form = new FormData();
  for (const [key, value] of Object.entries(fields)) if (value) form.append(key, value);
  for (const [key, file] of Object.entries(files)) form.append(key, file);
  const pending: PendingUpload = {
    plant: fields.plant ?? "",
    startedAt: new Date().toISOString(),
    files: await Promise.all(Object.values(files).map(async (f) => ({ name: f.name, size: f.size, sha256: await sha256(f).catch(() => null) }))),
  };
  try { window.sessionStorage.setItem(PENDING_KEY, JSON.stringify(pending)); } catch { /* sin almacenamiento: no se reconcilia */ }
  const { status, body, requestId } = await new Promise<{ status: number; body: unknown; requestId: string | null }>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/imports/`);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Accept", "application/json");
    xhr.setRequestHeader("X-CSRFToken", readCookie("csrftoken") ?? "");
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress?.({ phase: "upload", percent: Math.min(100, Math.round((event.loaded / event.total) * 100)) });
    };
    xhr.upload.onload = () => onProgress?.({ phase: "analyze" });
    xhr.onload = () => {
      let data: unknown = {};
      try { data = JSON.parse(xhr.responseText || "{}"); } catch { data = {}; }
      resolve({ status: xhr.status, body: data, requestId: xhr.getResponseHeader("X-Request-ID") });
    };
    xhr.onerror = () => reject(new ApiError(0, "No se pudo conectar con el servidor.", "network"));
    xhr.send(form);
  });
  clearPendingUpload();
  if (status < 200 || status >= 300) throw toApiError(status, body, requestId);
  return body as BatchDetail;
}

/**
 * Tras una recarga durante la carga: busca entre los lotes recientes de la planta uno con los mismos
 * archivos creado después del inicio. null: no existe (se puede reintentar sin duplicar órdenes).
 */
export async function reconcileUpload(pending: PendingUpload): Promise<BatchDetail | null> {
  const since = new Date(pending.startedAt).getTime() - 60_000;
  const list = await api<Page<Batch>>(`/imports/?plant=${pending.plant}&page_size=20`);
  for (const candidate of list.results.filter((b) => new Date(b.created_at).getTime() >= since).slice(0, 5)) {
    const detail = await api<BatchDetail>(`/imports/${candidate.id}/`);
    const same = pending.files.every((f) => detail.files.some((d) => (f.sha256 ? d.sha256 === f.sha256 : d.original_name === f.name && d.size === f.size)));
    if (same && detail.files.length === pending.files.length) return detail;
  }
  return null;
}
