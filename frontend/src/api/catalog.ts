/** Tipos y utilidades del catálogo (API v1 /catalog/, ver docs/openapi/openapi-v1.yaml). */
import { API_BASE, ApiError, toApiError } from "./client";

export type Page<T> = { count: number; page: number; page_size: number; total_pages: number; results: T[] };
export type Ref = { id: string; code: string; name: string; is_active: boolean };
export type UnitRef = { id: string; code: string; symbol: string; name: string; is_active: boolean };
export type CompanyRef = { id: string; code: string; name: string };

export type Dimension = { code: string; name: string; minimum_base_value: string | null };

export type Unit = {
  id: string;
  code: string;
  name: string;
  symbol: string;
  dimension: string;
  dimension_name: string;
  factor: string;
  offset: string;
  display_decimals: number;
  is_base: boolean;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  capabilities: { change: boolean; change_status: boolean; view_history: boolean };
};

export type Conversion = { value: string; input_value: string; from_uom: string; to_uom: string; display_decimals: number; dimension: string };

export type Category = {
  id: string;
  company: string;
  company_detail: CompanyRef;
  code: string;
  name: string;
  description: string;
  parent: string | null;
  parent_detail: Ref | null;
  sort_order: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  capabilities: { change: boolean; change_status: boolean; view_history: boolean };
};

export type CategoryNode = { id: string; code: string; name: string; parent_id: string | null; sort_order: number; is_active: boolean; children: CategoryNode[] };
export type CategoryTree = { company: string; count: number; results: CategoryNode[] };

export type ItemCapabilities = { change: boolean; change_status: boolean; manage_alternate_codes: boolean; view_history: boolean };

export type CatalogItem = {
  id: string;
  company: string;
  company_detail: CompanyRef;
  code: string;
  name: string;
  description: string;
  category: string | null;
  category_detail: Ref | null;
  base_uom: string;
  base_uom_detail: UnitRef;
  lot_control: boolean;
  expiry_control: boolean;
  shelf_life_days: number | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  created_by: string;
  updated_by: string;
  capabilities: ItemCapabilities;
  // Materiales
  material_type?: MaterialType;
  material_type_label?: string;
  // Productos
  presentation_description?: string;
  presentation_quantity?: string | null;
  presentation_uom?: string | null;
  presentation_uom_detail?: UnitRef | null;
};

export type MaterialType = "raw_material" | "packaging" | "consumable" | "semi_finished" | "other";
export const MATERIAL_TYPES: [MaterialType, string][] = [
  ["raw_material", "Materia prima"],
  ["packaging", "Empaque"],
  ["consumable", "Consumible"],
  ["semi_finished", "Semielaborado"],
  ["other", "Otro"],
];

export type AlternateCode = {
  id: string;
  catalog_type: "material" | "product";
  owner: Ref;
  system: string;
  code: string;
  valid_from: string | null;
  valid_until: string | null;
  is_active: boolean;
  is_current: boolean;
  created_at: string;
  updated_at: string;
  capabilities: { change: boolean; change_status: boolean };
};

export type HistoryEvent = {
  id: string;
  created_at: string;
  action: string;
  action_label: string;
  outcome: "success" | "denied" | "failure";
  username: string;
  reason: string;
  changes: Record<string, { before?: unknown; after?: unknown }>;
  correlation_id: string;
  company_id: string | null;
};

export type SearchResult = {
  company: string;
  q: string;
  limit: number;
  truncated: boolean;
  results: { type: "material" | "product"; id: string; code: string; name: string; base_uom: UnitRef; is_active: boolean; match: { field: "code" | "name" | "alternate_code"; value: string } }[];
};

export type ImportStatus = "uploaded" | "validating" | "invalid" | "validated" | "executing" | "completed" | "failed" | "expired";
export type CatalogImport = {
  id: string;
  company: string;
  company_detail: CompanyRef;
  catalog_type: "materials" | "products";
  original_name: string;
  size: number;
  sha256: string;
  status: ImportStatus;
  status_label: string;
  total_rows: number;
  valid_rows: number;
  invalid_rows: number;
  created_rows: number;
  updated_rows: number;
  planned_creates: number;
  planned_updates: number;
  validated_at: string | null;
  executed_at: string | null;
  expires_at: string | null;
  created_by: string;
  executed_by: string;
  correlation_id: string;
  failure_code: string;
  failure_message: string;
  created_at: string;
  capabilities: { execute: boolean };
  replayed?: boolean;
};

export type ImportRow = {
  id: string;
  row_number: number;
  identifier: string;
  status: "valid" | "invalid" | "created" | "updated" | "skipped";
  operation: "" | "create" | "update";
  data: Record<string, unknown>;
  errors: { field: string; code: string; message: string }[];
};

export const IMPORT_COLUMNS: Record<CatalogImport["catalog_type"], { required: string[]; optional: string[] }> = {
  materials: {
    required: ["code", "name", "base_uom", "material_type", "lot_control", "expiry_control"],
    optional: ["description", "category_code", "shelf_life_days", "alternate_system", "alternate_code"],
  },
  products: {
    required: ["code", "name", "base_uom", "lot_control", "expiry_control"],
    optional: ["description", "category_code", "shelf_life_days", "presentation_description", "presentation_quantity", "presentation_uom", "alternate_system", "alternate_code"],
  },
};

/** Límite del servidor para validar un archivo (5 MiB). */
export const MAX_IMPORT_BYTES = 5 * 1024 * 1024;

function readCookie(name: string) {
  return document.cookie.split("; ").find((row) => row.startsWith(`${name}=`))?.split("=")[1];
}

/** Envía el CSV para validar (multipart). La validación no escribe datos maestros. */
export async function validateImport(company: string, kind: CatalogImport["catalog_type"], file: File): Promise<CatalogImport> {
  if (!readCookie("csrftoken")) await fetch(`${API_BASE}/auth/csrf/`, { credentials: "include" });
  const form = new FormData();
  form.append("company", company);
  form.append("catalog_type", kind);
  form.append("file", file);
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/catalog/imports/validate/`, {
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
  return body as CatalogImport;
}

/** Descarga un archivo de la API con la cookie de sesión. */
export async function downloadFile(path: string, fallbackName: string): Promise<string> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { credentials: "include", cache: "no-store" });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor.", "network");
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => ({}));
    throw toApiError(response.status, body, response.headers.get("X-Request-ID"));
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
  return filename;
}

/** Texto a enviar: vacío → null (campos opcionales). */
export const orNull = (value: string) => (value.trim() ? value.trim() : null);
