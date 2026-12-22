/** Tipos y etiquetas de recetas (API v1 /recipe-types/, /recipes/, /recipe-versions/; ver docs/openapi/openapi-v1.yaml). */
import type { CompanyRef, Ref, UnitRef } from "./catalog";
import { API_BASE, ApiError, toApiError } from "./client";

export type { Page, Ref, UnitRef } from "./catalog";

export type SumRule = "none" | "equal_base";
export type VersionStatus = "draft" | "in_review" | "approved" | "rejected" | "obsolete";
export type ToleranceMode = "percentage" | "absolute";
export type DocumentType = "specification" | "procedure" | "safety" | "quality" | "other";

export const SUM_RULES: [SumRule, string][] = [
  ["equal_base", "Los componentes suman la cantidad base"],
  ["none", "Sin regla de suma"],
];
export const STATUS_LABEL: Record<VersionStatus, string> = {
  draft: "Borrador", in_review: "En revisión", approved: "Aprobada", rejected: "Rechazada", obsolete: "Obsoleta",
};
export const STATUS_TONE: Record<VersionStatus, "info" | "warning" | "success" | "danger" | "neutral"> = {
  draft: "info", in_review: "warning", approved: "success", rejected: "danger", obsolete: "neutral",
};
export const TOLERANCE_MODES: [ToleranceMode, string][] = [["percentage", "Porcentaje"], ["absolute", "Absoluta"]];
export const DOCUMENT_TYPES: [DocumentType, string][] = [
  ["specification", "Especificación"], ["procedure", "Procedimiento"], ["safety", "Hoja de seguridad"], ["quality", "Calidad"], ["other", "Otro"],
];

type Audit = { created_at: string; updated_at: string; created_by: string; updated_by: string };

export type RecipeType = Audit & {
  id: string;
  company: string;
  company_detail: CompanyRef;
  code: string;
  name: string;
  description: string;
  is_active: boolean;
  sum_rule: SumRule;
  sum_tolerance_percent: string;
  allow_repeated_materials: boolean;
  capabilities: { change: boolean };
};

/** Política única de recetas de la empresa (GET/PATCH /recipe-policies/{empresa}/). */
export type RecipePolicy = {
  company: string;
  require_dual_control: boolean;
  is_default: boolean;
  updated_at: string | null;
  updated_by: string;
  capabilities: { edit: boolean };
};

export type VersionRef = { id: string; version_no: number; status: VersionStatus };

export type Recipe = Audit & {
  id: string;
  company: string;
  company_detail: CompanyRef;
  code: string;
  name: string;
  description: string;
  product: string;
  product_detail: Ref;
  recipe_type: string;
  recipe_type_detail: Ref;
  is_active: boolean;
  versions_count: number;
  approved_count: number;
  latest_version: VersionRef | null;
  capabilities: { change: boolean; create_version: boolean };
};

export type Version = {
  id: string;
  recipe: { id: string; code: string; name: string; is_active: boolean; recipe_type: Ref; company: CompanyRef };
  product: Ref;
  version_no: number;
  status: VersionStatus;
  status_label: string;
  base_quantity: string;
  base_uom: UnitRef;
  expected_yield_percent: string | null;
  min_scale_quantity: string | null;
  max_scale_quantity: string | null;
  effective_from: string;
  effective_to: string | null;
  change_summary: string;
  content_hash: string;
  hash_schema: number | null;
  cloned_from: VersionRef | null;
  created_at: string;
  updated_at: string;
  created_by: string;
  submitted_by: string;
  submitted_at: string | null;
  approved_by: string;
  approved_at: string | null;
  obsoleted_by: string;
  obsoleted_at: string | null;
};

export type Component = {
  id: string;
  line_no: number;
  sequence: number;
  phase: string;
  material: Ref & { base_uom: string };
  quantity: string;
  uom: UnitRef;
  percent: string | null;
  tolerance_mode: ToleranceMode;
  lower_tolerance: string;
  upper_tolerance: string;
  optional: boolean;
  is_balance: boolean;
};

export type Parameter = {
  id: string;
  code: string;
  name: string;
  equipment_type: Ref | null;
  target: string;
  min_value: string;
  max_value: string;
  uom: UnitRef | null;
};

export type Attachment = {
  id: string;
  file_name: string;
  document_type: DocumentType;
  document_type_label: string;
  content_type: string;
  size: number;
  sha256: string;
  is_binding: boolean;
  created_at: string;
  created_by: string;
};

export type Decision = {
  id: string;
  decision: "submit" | "approve" | "return" | "reject" | "obsolete";
  decision_label: string;
  actor: string;
  comment: string;
  content_hash: string;
  created_at: string;
};

export type Issue = { code: string; message: string; line_no: number | null };

export type Policy = {
  sum_rule: SumRule;
  sum_tolerance_percent: string;
  allow_repeated_materials: boolean;
  require_dual_control: boolean;
  source: "snapshot" | "current";
};

export type VersionDetail = Version & {
  policy: Policy;
  total: string;
  components: Component[];
  parameters: Parameter[];
  attachments: Attachment[];
  decisions: Decision[];
  issues: Issue[];
  capabilities: { edit: boolean; submit: boolean; approve: boolean; return: boolean; reject: boolean; obsolete: boolean; clone: boolean; compare: boolean };
};

export type ScaledLine = {
  line_no: number;
  sequence: number;
  phase: string;
  material: { id: string; code: string; name: string };
  uom: UnitRef;
  base_quantity: string;
  percent: string;
  exact_quantity: string;
  quantity: string;
  adjustment: string;
  tolerance_mode: ToleranceMode;
  min_quantity: string;
  max_quantity: string;
  optional: boolean;
  is_balance: boolean;
};

export type ScaleResult = {
  version: { id: string; version_no: number; status: VersionStatus; content_hash: string };
  requested_quantity: string;
  requested_uom: UnitRef;
  quantity: string;
  base_quantity: string;
  base_uom: UnitRef;
  factor: string;
  exact_total: string;
  total: string;
  residual: string;
  residual_tolerance: string;
  balance_line: number | null;
  lines: ScaledLine[];
};

export type DiffRow<K extends string> = { change: "added" | "removed" | "changed" | "unchanged"; before: Record<string, unknown> | null; after: Record<string, unknown> | null; fields: string[] } & Record<K, string | number>;

export type Comparison = {
  base: Version;
  other: Version;
  same_content: boolean;
  summary: { header: number; lines: number; materials: number; parameters: number; attachments: number };
  header: { field: string; before: string | null; after: string | null }[];
  lines: DiffRow<"line_no">[];
  materials: DiffRow<"material">[];
  parameters: DiffRow<"code">[];
  attachments: DiffRow<"sha256">[];
};

export type Eligible = { product: { id: string; code: string; name: string }; date: string; results: Version[] };

export const FIELD_LABEL: Record<string, string> = {
  base_quantity: "Cantidad base", base_uom: "Unidad base", expected_yield_percent: "Rendimiento esperado (%)",
  min_scale_quantity: "Cantidad mínima a escalar", max_scale_quantity: "Cantidad máxima a escalar",
  effective_from: "Vigente desde", effective_to: "Vigente hasta", sequence: "Secuencia", phase: "Fase", material: "Material",
  material_name: "Nombre del material", quantity: "Cantidad", uom: "Unidad", tolerance_mode: "Modo de tolerancia",
  lower_tolerance: "Tolerancia inferior", upper_tolerance: "Tolerancia superior", optional: "Opcional", is_balance: "Línea de balance",
  name: "Nombre", equipment_type: "Tipo de equipo", target: "Objetivo", min: "Mínimo", max: "Máximo", lines: "Líneas",
  file_name: "Archivo", document_type: "Tipo de documento", is_binding: "Vinculante",
};

export const shortHash = (hash: string) => (hash ? `${hash.slice(0, 12)}…` : "—");


/** Límite del servidor para un adjunto (10 MB). */
export const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;

const cookie = (name: string) => document.cookie.split("; ").find((row) => row.startsWith(`${name}=`))?.split("=")[1];

/** Carga un adjunto a una versión en borrador (multipart). */
export async function uploadAttachment(version: string, file: File, documentType: DocumentType, binding: boolean): Promise<Attachment> {
  if (!cookie("csrftoken")) await fetch(`${API_BASE}/auth/csrf/`, { credentials: "include" });
  const form = new FormData();
  form.append("file", file);
  form.append("document_type", documentType);
  form.append("is_binding", binding ? "true" : "false");
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/recipe-versions/${version}/attachments/`, {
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
  return body as Attachment;
}
