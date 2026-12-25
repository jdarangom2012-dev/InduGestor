/** Calidad en proceso y liberación (API v1, Sprint 09). Nada lee ni escribe un PLC. */
import { API_BASE, ApiError, toApiError } from "./client";
import type { UserRef } from "./execution";

export type { Page } from "./catalog";

type Ref = { id: string; code: string; name?: string };

export type Stage = "in_process" | "finished";
export const STAGE_LABEL: Record<Stage, string> = { in_process: "En proceso", finished: "Producto terminado" };

export type PlanStatus = "draft" | "submitted" | "approved" | "obsolete";
export const PLAN_STATUS_LABEL: Record<PlanStatus, string> = { draft: "Borrador", submitted: "Enviada", approved: "Aprobada", obsolete: "Obsoleta" };
export const PLAN_STATUS_TONE: Record<PlanStatus, "info" | "warning" | "success" | "neutral"> = { draft: "info", submitted: "warning", approved: "success", obsolete: "neutral" };

export type Frequency = "per_batch" | "every_n_cycles" | "every_minutes" | "manual";
export const FREQUENCY_LABEL: Record<Frequency, string> = {
  per_batch: "Una vez por lote", every_n_cycles: "Cada N baches", every_minutes: "Cada X minutos", manual: "Manual",
};

export type DataType = "numeric" | "boolean" | "text" | "option";
export const DATA_TYPE_LABEL: Record<DataType, string> = { numeric: "Numérico", boolean: "Sí o no", text: "Texto", option: "Lista de opciones" };

export type Conformity = "pending" | "conform" | "nonconform" | "review";
export const CONFORMITY_LABEL: Record<Conformity, string> = { pending: "Pendiente", conform: "Conforme", nonconform: "No conforme", review: "Revisión humana" };
export const CONFORMITY_TONE: Record<Conformity, "neutral" | "success" | "danger" | "warning"> = { pending: "neutral", conform: "success", nonconform: "danger", review: "warning" };

export type QualityStatus = "pending" | "released" | "blocked" | "conditionally_released";
export const QUALITY_STATUS_LABEL: Record<QualityStatus, string> = {
  pending: "Pendiente de calidad", released: "Liberado", blocked: "Bloqueado", conditionally_released: "Liberado con condición",
};
export const QUALITY_STATUS_TONE: Record<QualityStatus, "warning" | "success" | "danger" | "info"> = {
  pending: "warning", released: "success", blocked: "danger", conditionally_released: "info",
};

export type Severity = "minor" | "major" | "critical";
export const SEVERITY_LABEL: Record<Severity, string> = { minor: "Menor", major: "Mayor", critical: "Crítica" };
export const SEVERITY_TONE: Record<Severity, "info" | "warning" | "danger"> = { minor: "info", major: "warning", critical: "danger" };

export type Disposition = "rework" | "scrap" | "use_as_is" | "return_to_supplier";
export const DISPOSITION_LABEL: Record<Disposition, string> = {
  rework: "Reproceso", scrap: "Desecho", use_as_is: "Uso con condición", return_to_supplier: "Devolución al proveedor",
};

export type NcStatus = "open" | "in_treatment" | "closed";
export const NC_STATUS_LABEL: Record<NcStatus, string> = { open: "Abierta", in_treatment: "En tratamiento", closed: "Cerrada" };
export const NC_STATUS_TONE: Record<NcStatus, "warning" | "info" | "neutral"> = { open: "warning", in_treatment: "info", closed: "neutral" };

export type RuleAction = "block" | "require_cleaning";
export const RULE_ACTION_LABEL: Record<RuleAction, string> = { block: "Bloquear", require_cleaning: "Exigir limpieza" };

export type Option = { value: string; conforming: boolean };

export type Parameter = {
  position: number; code: string; name: string; method: string; data_type: DataType;
  uom: { id: string; code: string; symbol: string } | null;
  target: string | null; min_value: string | null; max_value: string | null; min_inclusive: boolean; max_inclusive: boolean;
  expected_boolean: boolean | null; options: Option[]; required: boolean; critical: boolean;
};

export type VersionSummary = {
  id: string; version_no: number; status: PlanStatus; frequency: Frequency; frequency_value: number | null;
  effective_from: string; effective_to: string | null; approved_at: string | null;
};

export type PlanCaps = { design: boolean; approve: boolean };

export type Plan = {
  id: string; company: string; product: Ref; stage: Stage; code: string; name: string; is_active: boolean;
  approved_version: VersionSummary | null; open_version: VersionSummary | null; versions: VersionSummary[];
  created_at: string; updated_at: string; capabilities?: PlanCaps;
};

export type PlanVersion = VersionSummary & {
  plan: { id: string; code: string; name: string; stage: Stage }; product: Ref; change_summary: string; content_hash: string;
  parameters: Parameter[]; created_by: UserRef; submitted_by: UserRef; submitted_at: string | null; approved_by: UserRef;
  obsoleted_at: string | null; capabilities?: PlanCaps;
};

export type PlantCaps = { view: boolean; inspect: boolean; decide: boolean; override_block: boolean; manage_policy: boolean; record_cleaning: boolean };

export type BatchRef = { id: string; code: string; quality_status: QualityStatus; product: Ref };

export type Result = {
  parameter: string; name: string; data_type: DataType; value: string | boolean | null; uom: string | null;
  conformity: Conformity; recorded_by: UserRef; recorded_at: string;
};

export type Evidence = { id: string; file_name: string; content_type: string; size: number; sha256: string; uploaded_by: UserRef; uploaded_at: string };

export type Inspection = {
  id: string; plant: string; batch: BatchRef; run: string | null; stage: Stage;
  plan: { id: string; code: string; name: string; stage: Stage }; version: { id: string; version_no: number; content_hash: string };
  sample_code: string; cycle_no: number | null; sampling_time: string; inspector: UserRef;
  status: "open" | "completed"; conformity: Conformity; comment: string; completed_at: string | null;
  parameters?: (Parameter & { result: Result | null })[]; evidences?: Evidence[]; capabilities?: PlantCaps;
};

export type Decision = {
  id: string; batch: string; status: QualityStatus; previous_status: QualityStatus; reason: string; override: boolean; automatic: boolean;
  inspection: string | null; actor: UserRef; created_at: string;
};

export type NonConformance = {
  id: string; plant: string; code: string; batch: { id: string; code: string } | null; inspection: string | null;
  severity: Severity; description: string; disposition: Disposition | null; status: NcStatus; treatment: string; closing_comment: string;
  opened_by: UserRef; created_at: string; treated_at: string | null; closed_by: UserRef; closed_at: string | null; capabilities?: PlantCaps;
};

export type BatchQuality = {
  batch: BatchRef; release_problems: string[]; decisions: Decision[]; inspections: Inspection[]; non_conformances: NonConformance[];
  capabilities: PlantCaps;
};

export type PendingItem = {
  kind: "sample" | "decision"; stage: Stage | null; due: number; plan: { id: string; code: string } | null; batch: BatchRef;
  run: { id: string; status: string; started_at: string }; line: Ref; order: { id: string; order_no: string };
};

export type SequenceRule = {
  id: string; company: string; code: string; version_no: number; line: Ref | null; source_recipe: Ref | null; source_material: Ref | null;
  target_recipe: Ref; action: RuleAction; cleaning_valid_hours: number | null; description: string; is_active: boolean;
  created_by: UserRef; created_at: string; deactivated_at: string | null;
};

export type CleaningRecord = {
  id: string; plant: string; line: Ref; cleaning_type: string; started_at: string; ended_at: string; responsible: UserRef;
  observation: string; recorded_by: UserRef; created_at: string;
};

export type QualityPolicy = { plant: string; allow_pending_consumption: boolean; updated_at: string | null; capabilities?: PlantCaps };

/** Límites legibles: «≥ 10 y < 20 %». */
export function limitsText(p: Pick<Parameter, "min_value" | "max_value" | "min_inclusive" | "max_inclusive" | "uom">) {
  const unit = p.uom ? ` ${p.uom.symbol || p.uom.code}` : "";
  const low = p.min_value !== null ? `${p.min_inclusive ? "≥" : ">"} ${Number(p.min_value).toLocaleString("es-CO")}` : "";
  const high = p.max_value !== null ? `${p.max_inclusive ? "≤" : "<"} ${Number(p.max_value).toLocaleString("es-CO")}` : "";
  if (!low && !high) return "Sin límites";
  return `${[low, high].filter(Boolean).join(" y ")}${unit}`;
}

const cookie = (name: string) => document.cookie.split("; ").find((row) => row.startsWith(`${name}=`))?.split("=")[1];

/** Carga una evidencia (PDF, JPG o PNG hasta 10 MB) a una inspección abierta. */
export async function uploadEvidence(inspection: string, file: File): Promise<Evidence> {
  if (!cookie("csrftoken")) await fetch(`${API_BASE}/auth/csrf/`, { credentials: "include" });
  const form = new FormData();
  form.append("file", file);
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/inspections/${inspection}/evidences/`, {
      method: "POST",
      body: form,
      credentials: "include",
      headers: { Accept: "application/json", "X-CSRFToken": cookie("csrftoken") ?? "" },
    });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor.", "network");
  }
  const body: unknown = await response.json().catch(() => ({}));
  if (!response.ok) throw toApiError(response.status, body, response.headers.get("X-Request-ID"));
  return body as Evidence;
}

export const evidenceUrl = (id: string) => `${API_BASE}/inspection-evidences/${id}/download/`;
