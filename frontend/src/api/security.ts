/** Tipos y utilidades de la API de seguridad (Sprint 02): usuarios, roles, asignaciones, sesiones y auditoría. */
import { API_BASE, ApiError, toApiError } from "./client";

export type Page<T> = { count: number; page: number; page_size: number; total_pages: number; results: T[] };

export type UserRef = { id: string; username: string; display_name: string };
export type UserStatus = "invited" | "active" | "blocked";

export type AdminUser = {
  id: string;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  display_name: string;
  preferred_language: "es" | "en";
  timezone: string;
  status: UserStatus;
  roles: string[];
  invited_at: string | null;
  invited_by: UserRef | null;
  activated_at: string | null;
  blocked_at: string | null;
  blocked_by: UserRef | null;
  block_reason: string;
  last_login: string | null;
  date_joined: string;
  capabilities: { change: boolean; block: boolean; unblock: boolean; resend_invitation: boolean; revoke_sessions: boolean };
};

export type Role = {
  id: string;
  code: string;
  name: string;
  description: string;
  system_role: boolean;
  is_active: boolean;
  permissions: string[];
  assignments_count: number;
  created_at: string;
  updated_at: string;
  capabilities: { change: boolean; change_permissions: boolean; delete: boolean };
};

export type PermissionInfo = { code: string; app: string; name: string; scope_level: "plant" | "company" | "superuser" };

export type Assignment = {
  id: string;
  user: UserRef;
  role: { id: string; code: string; name: string };
  scope_type: "company" | "plant";
  company: string;
  company_name: string;
  plant: string | null;
  plant_name: string | null;
  scope_label: string;
  valid_from: string;
  valid_until: string | null;
  status: "active" | "revoked";
  effective: boolean;
  revoked_at: string | null;
  revoked_by: UserRef | null;
  revoke_reason: string;
  created_at: string;
  created_by: UserRef | null;
  updated_at: string;
  capabilities: { change_role: boolean };
};

export type AssignmentInput = { role: string; company?: string | null; plant?: string | null; valid_from?: string | null; valid_until?: string | null };

export type Session = {
  id: string;
  user: UserRef;
  created_at: string;
  last_seen_at: string;
  ip_address: string | null;
  user_agent: string;
  active: boolean;
  current: boolean;
  revoked_at: string | null;
  revoked_by: UserRef | null;
  revoke_reason: string;
};

export type AuditEvent = {
  id: string;
  created_at: string;
  action: string;
  action_label: string;
  outcome: "success" | "denied" | "failure";
  actor: UserRef | null;
  username: string;
  entity_type: string;
  entity_id: string;
  company_id: string | null;
  plant_id: string | null;
  correlation_id: string;
  ip_address: string | null;
  user_agent: string;
  details: Record<string, unknown>;
  changes: Record<string, { before?: unknown; after?: unknown }>;
};

export const STATUS_LABEL: Record<UserStatus, string> = { invited: "Invitado", active: "Activo", blocked: "Bloqueado" };
export const OUTCOME_LABEL: Record<AuditEvent["outcome"], string> = { success: "Éxito", denied: "Rechazado", failure: "Fallido" };

/** Acciones de auditoría (mismo catálogo que apps/audit/models.py). */
export const AUDIT_ACTIONS: [string, string][] = [
  ["auth.login", "Inicio de sesión"],
  ["auth.login_failed", "Inicio de sesión fallido"],
  ["auth.login_locked", "Bloqueo temporal por intentos"],
  ["auth.logout", "Cierre de sesión"],
  ["auth.logout_failed", "Cierre de sesión rechazado"],
  ["auth.session_refreshed", "Sesión renovada"],
  ["auth.password_changed", "Cambio de contraseña"],
  ["auth.password_change_failed", "Cambio de contraseña rechazado"],
  ["auth.password_reset_requested", "Solicitud de recuperación"],
  ["auth.password_reset_done", "Contraseña restablecida"],
  ["auth.password_reset_failed", "Restablecimiento rechazado"],
  ["auth.invitation_accepted", "Invitación aceptada"],
  ["auth.invitation_failed", "Activación rechazada"],
  ["auth.profile_updated", "Perfil propio modificado"],
  ["security.user_invited", "Usuario invitado"],
  ["security.user_updated", "Usuario modificado"],
  ["security.user_blocked", "Usuario bloqueado"],
  ["security.user_unblocked", "Usuario desbloqueado"],
  ["security.role_created", "Rol creado"],
  ["security.role_updated", "Rol modificado"],
  ["security.role_deleted", "Rol eliminado"],
  ["security.role_permissions_changed", "Permisos de rol cambiados"],
  ["security.assignment_created", "Rol asignado"],
  ["security.assignment_updated", "Asignación modificada"],
  ["security.assignment_revoked", "Asignación retirada"],
  ["security.session_revoked", "Sesión revocada"],
  ["audit.viewed", "Consulta de auditoría"],
  ["audit.exported", "Exportación de auditoría"],
  ["organization.created", "Maestro creado"],
  ["organization.updated", "Maestro modificado"],
  ["organization.activated", "Maestro activado"],
  ["organization.deactivated", "Maestro desactivado"],
  ["organization.deleted", "Maestro eliminado"],
  ["organization.denied", "Operación organizacional rechazada"],
  ["organization.context_changed", "Cambio de contexto"],
  ["catalog.unit_created", "Unidad creada"],
  ["catalog.unit_updated", "Unidad modificada"],
  ["catalog.unit_activated", "Unidad activada"],
  ["catalog.unit_deactivated", "Unidad desactivada"],
  ["catalog.category_created", "Categoría creada"],
  ["catalog.category_updated", "Categoría modificada"],
  ["catalog.category_activated", "Categoría activada"],
  ["catalog.category_deactivated", "Categoría desactivada"],
  ["catalog.material_created", "Material creado"],
  ["catalog.material_updated", "Material modificado"],
  ["catalog.material_activated", "Material activado"],
  ["catalog.material_deactivated", "Material desactivado"],
  ["catalog.product_created", "Producto creado"],
  ["catalog.product_updated", "Producto modificado"],
  ["catalog.product_activated", "Producto activado"],
  ["catalog.product_deactivated", "Producto desactivado"],
  ["catalog.alternate_code_created", "Código alterno creado"],
  ["catalog.alternate_code_updated", "Código alterno modificado"],
  ["catalog.alternate_code_deactivated", "Código alterno desactivado"],
  ["catalog.import_validated", "Importación validada"],
  ["catalog.import_executed", "Importación ejecutada"],
  ["catalog.import_failed", "Importación fallida"],
  ["catalog.exported", "Exportación de catálogo"],
  ["catalog.denied", "Operación de catálogo rechazada"],
  ["assets.equipment_type_created", "Tipo de equipo creado"],
  ["assets.equipment_type_updated", "Tipo de equipo modificado"],
  ["assets.equipment_type_activated", "Tipo de equipo activado"],
  ["assets.equipment_type_deactivated", "Tipo de equipo desactivado"],
  ["assets.equipment_type_deleted", "Tipo de equipo eliminado"],
  ["assets.type_capability_created", "Definición de capacidad creada"],
  ["assets.type_capability_updated", "Definición de capacidad modificada"],
  ["assets.type_capability_activated", "Definición de capacidad activada"],
  ["assets.type_capability_deactivated", "Definición de capacidad desactivada"],
  ["assets.type_capability_deleted", "Definición de capacidad eliminada"],
  ["assets.equipment_created", "Equipo creado"],
  ["assets.equipment_updated", "Equipo modificado"],
  ["assets.equipment_transitioned", "Cambio de estado de equipo"],
  ["assets.edge_node_created", "Nodo edge creado"],
  ["assets.edge_node_updated", "Nodo edge modificado"],
  ["assets.edge_node_transitioned", "Cambio de estado de nodo edge"],
  ["assets.device_created", "Dispositivo lógico creado"],
  ["assets.device_updated", "Dispositivo lógico modificado"],
  ["assets.device_transitioned", "Cambio de estado de dispositivo lógico"],
  ["assets.capabilities_replaced", "Capacidades de equipo reemplazadas"],
  ["assets.device_association_created", "Asociación de dispositivo creada"],
  ["assets.device_association_updated", "Asociación de dispositivo modificada"],
  ["assets.device_association_deactivated", "Asociación de dispositivo desactivada"],
  ["assets.signal_created", "Señal lógica creada"],
  ["assets.signal_updated", "Señal lógica modificada"],
  ["assets.signal_activated", "Señal lógica activada"],
  ["assets.signal_deactivated", "Señal lógica desactivada"],
  ["assets.state_mapping_created", "Mapeo de estado creado"],
  ["assets.state_mapping_updated", "Mapeo de estado modificado"],
  ["assets.state_mapping_deactivated", "Mapeo de estado desactivado"],
  ["assets.configuration_validated", "Configuración de planta validada"],
  ["assets.configuration_published", "Configuración de planta publicada"],
  ["assets.denied", "Operación de recursos rechazada"],
];

const dateTime = new Intl.DateTimeFormat("es-CO", { dateStyle: "medium", timeStyle: "short" });
export const formatDateTime = (value: string | null | undefined) => (value ? dateTime.format(new Date(value)) : "—");

/** Valor de <input type="datetime-local"> (hora local) a ISO; vacío → null. */
export const localToIso = (value: string) => (value ? new Date(value).toISOString() : null);
/** ISO a valor de <input type="datetime-local"> en hora local. */
export const isoToLocal = (value: string | null | undefined) => {
  if (!value) return "";
  const date = new Date(value);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
};

/** Navegador y sistema a partir del user agent (solo para mostrar). */
export function describeAgent(agent: string) {
  if (!agent) return "Desconocido";
  const browser = /Edg\//.test(agent) ? "Edge" : /Firefox\//.test(agent) ? "Firefox" : /Chrome\//.test(agent) ? "Chrome" : /Safari\//.test(agent) ? "Safari" : "Navegador";
  const os = /Windows/.test(agent) ? "Windows" : /Android/.test(agent) ? "Android" : /iPhone|iPad/.test(agent) ? "iOS" : /Mac OS X/.test(agent) ? "macOS" : /Linux/.test(agent) ? "Linux" : "";
  return os ? `${browser} en ${os}` : browser;
}

/** Descarga el CSV de auditoría con la cookie de sesión. Los errores vuelven en el formato estándar. */
export async function downloadAuditCsv(query: string): Promise<{ blob: Blob; filename: string }> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/audit/events/export/?${query}`, { credentials: "include", cache: "no-store" });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor.", "network");
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => ({}));
    throw toApiError(response.status, body, response.headers.get("X-Request-ID"));
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? "auditoria.csv";
  return { blob: await response.blob(), filename };
}
