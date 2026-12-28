import { useEffect, useState, type ReactNode } from "react";
import { ChevronRight, History, KeyRound, Link2, MonitorSmartphone, Search, Users } from "lucide-react";
import type { ApiState } from "../../hooks/useApi";
import type { Page, UserStatus } from "../../api/security";
import { STATUS_LABEL } from "../../api/security";
import type { Capabilities } from "../../auth/AuthProvider";
import { useAuth } from "../../auth/AuthProvider";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { DataTable, type Column } from "../../components/data/DataTable";
import { Pagination } from "../../components/data/Pagination";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { href, updateParams, type Route } from "../../router";

/** Pantallas de Seguridad y la capacidad que las muestra (el servidor vuelve a validar cada acción). */
export const SECURITY_NAV: { label: string; route: Route; icon: typeof Users; visible: (caps: Capabilities) => boolean }[] = [
  { label: "Usuarios", route: "/seguridad/usuarios", icon: Users, visible: (c) => c.manage_users || c.revoke_sessions },
  { label: "Roles y permisos", route: "/seguridad/roles", icon: KeyRound, visible: (c) => c.manage_roles || c.manage_users },
  { label: "Asignaciones", route: "/seguridad/asignaciones", icon: Link2, visible: (c) => c.manage_users },
  { label: "Sesiones", route: "/seguridad/sesiones", icon: MonitorSmartphone, visible: (c) => c.revoke_sessions },
  { label: "Auditoría", route: "/seguridad/auditoria", icon: History, visible: (c) => c.view_audit },
];

export const NO_CAPS: Capabilities = {
  manage_users: false, manage_roles: false, view_audit: false, export_audit: false, revoke_sessions: false, view_organization: false,
  view_catalog: false, manage_units: false, manage_categories: false, manage_materials: false, manage_products: false,
  import_catalog: false, export_catalog: false, view_catalog_history: false,
  view_resources: false, manage_equipment_types: false, manage_equipment: false, manage_devices: false, manage_signals: false,
  validate_configuration: false, publish_configuration: false, view_configuration_history: false, view_diagnostics: false,
  view_recipes: false, create_recipes: false, edit_recipe_drafts: false, submit_recipes: false, approve_recipes: false,
  obsolete_recipes: false, compare_recipes: false, manage_recipe_types: false, manage_recipe_policy: false,
  view_orders: false, create_orders: false, edit_orders: false, release_orders: false, hold_orders: false, cancel_orders: false,
  reschedule_orders: false, split_orders: false, manage_order_sequences: false, manage_planning: false,
  view_imports: false, upload_imports: false, confirm_imports: false, view_import_profiles: false, manage_import_profiles: false,
  approve_import_profiles: false, manage_code_mappings: false, manage_import_policy: false,
  view_execution: false, operate_line: false, supervise_execution: false, manage_execution_reasons: false, manage_execution_policy: false,
  manage_third_parties: false, view_inventory: false, move_inventory: false, adjust_inventory: false, manage_inventory_locations: false,
  manage_station_types: false, record_consumption: false, approve_consumption: false, view_traceability: false,
  view_quality: false, design_quality_plan: false, approve_quality_plan: false, inspect_quality: false, decide_quality: false,
  override_quality_block: false, manage_sequence_rules: false, record_cleaning: false,
  view_downtime: false, classify_downtime: false, correct_downtime: false, manage_downtime_reasons: false, manage_calendar: false,
  view_oee: false, recalculate_oee: false, manage_ideal_rates: false,
  view_edge_sync: false, manage_edge_tokens: false, resolve_edge_conflicts: false,
  view_integrations: false, manage_integrations: false, retry_integration_messages: false, view_integration_payload: false,
  view_dashboards: false, run_reports: false, export_reports: false, view_operations: false, manage_operations: false,
  view_release: false, manage_release: false, view_system_diagnostics: false, view_pilot: false, record_pilot: false, approve_pilot: false,
};

export const control =
  "ig-control min-h-11 w-full rounded-lg border border-line-strong bg-card px-3 text-sm text-fg focus:border-accent focus:outline-none focus:ring-3 focus:ring-accent/30";

/** Marco de Seguridad: migas, título, acciones y pestañas visibles según las capacidades del usuario. */
export function SecurityLayout({ route, title, description, actions, children }: { route: Route; title: string; description: string; actions?: ReactNode; children: ReactNode }) {
  const caps = useAuth().user?.capabilities ?? NO_CAPS;
  const tabs = SECURITY_NAV.filter((item) => item.visible(caps));
  return (
    <>
      <nav aria-label="Ruta de navegación" className="text-sm text-muted">
        <ol className="flex flex-wrap items-center gap-1">
          <li>Seguridad</li>
          <li aria-hidden="true"><ChevronRight size={14} /></li>
          <li aria-current="page" className="font-medium text-fg">{title}</li>
        </ol>
      </nav>
      <div className="mt-2 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight text-heading sm:text-3xl">{title}</h1>
          <p className="mt-1 text-sm text-muted">{description}</p>
        </div>
        {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
      {tabs.length > 1 && (
        <nav aria-label="Secciones de seguridad" className="mt-5 overflow-x-auto border-b border-line">
          <ul className="flex min-w-max gap-1">
            {tabs.map(({ label, route: target, icon: Icon }) => (
              <li key={target}>
                <a
                  href={href(target)}
                  aria-current={target === route ? "page" : undefined}
                  className={`ig-touch -mb-px inline-flex min-h-11 items-center gap-2 border-b-2 px-3 text-sm font-medium ${target === route ? "border-accent text-accent-text" : "border-transparent text-muted hover:text-fg"}`}
                >
                  <Icon size={16} aria-hidden="true" />{label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      )}
      <div className="mt-5">{children}</div>
    </>
  );
}

/** Pantalla completa sin permiso (el menú ya la oculta; esto cubre un enlace directo). */
export function NoAccess() {
  return <StateView state="forbidden" />;
}

/** Búsqueda que se guarda en la URL (`buscar`) tras una pausa, sin perder el foco. */
export function SearchField({ value, label = "Buscar", placeholder }: { value: string; label?: string; placeholder?: string }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  useEffect(() => {
    if (text === value) return;
    const timer = window.setTimeout(() => updateParams({ buscar: text, pagina: null }, { replace: true }), 350);
    return () => window.clearTimeout(timer);
  }, [text, value]);
  return (
    <label className="relative block lg:w-72">
      <span className="mb-1.5 block text-sm font-medium text-fg">{label}</span>
      <Search size={17} className="pointer-events-none absolute bottom-3.5 left-3 text-muted" aria-hidden="true" />
      <input type="search" value={text} onChange={(event) => setText(event.target.value)} placeholder={placeholder} className={`${control} pl-9`} />
    </label>
  );
}

/** Filtro de lista: cambia un parámetro de la URL y vuelve a la primera página. */
export function FilterSelect({ label, param, value, options, all = "Todos" }: { label: string; param: string; value: string; options: [string, string][]; all?: string }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-medium text-fg">{label}</span>
      <select value={value} onChange={(event) => updateParams({ [param]: event.target.value, pagina: null })} className={control}>
        <option value="">{all}</option>
        {options.map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select>
    </label>
  );
}

export function FilterBar({ label, children }: { label: string; children: ReactNode }) {
  return (
    <form role="search" aria-label={label} onSubmit={(event) => event.preventDefault()} className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:flex lg:flex-wrap lg:items-end">
      {children}
    </form>
  );
}

const STATUS_TONE = { invited: "info", active: "success", blocked: "danger" } as const;
export function UserStatusBadge({ status }: { status: UserStatus }) {
  return <StatusBadge tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</StatusBadge>;
}

/** Página, tamaño y orden desde la URL (`pagina`, `por_pagina`, `orden`). */
export function listParams(params: URLSearchParams, defaultOrdering: string) {
  return {
    page: Math.max(1, Number(params.get("pagina")) || 1),
    pageSize: Number(params.get("por_pagina")) || 25,
    ordering: params.get("orden") ?? defaultOrdering,
  };
}

/** Consulta del servidor con paginación (y orden si se indica). Omite valores vacíos. */
export function buildQuery(endpoint: string, values: Record<string, string | null | undefined>, paging: { page: number; pageSize: number; ordering?: string }) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value) query.set(key, value);
  if (paging.ordering) query.set("ordering", paging.ordering);
  query.set("page", String(paging.page));
  query.set("page_size", String(paging.pageSize));
  return `${endpoint}?${query.toString()}`;
}

type ListProps<T> = {
  label: string;
  state: ApiState<Page<T>>;
  columns: Column<T>[];
  ordering?: string;
  defaultOrdering?: string;
  rowKey: (row: T) => string;
  actions?: (row: T) => ReactNode;
  filtered: boolean;
  emptyText: string;
};

/** Listado con los estados obligatorios: cargando, vacío, error, sin permiso y sin conexión. */
export function ListSection<T>({ label, state, columns, ordering = "", defaultOrdering = "", rowKey, actions, filtered, emptyText }: ListProps<T>) {
  const { data, error, loading, reload } = state;
  return (
    <section aria-label={label} aria-busy={loading} className="overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
      {error && <ApiErrorView error={error} onRetry={reload} />}
      {!error && loading && !data && <StateView state="loading" />}
      {!error && data && data.count === 0 && <StateView state="empty" description={filtered ? "No hay registros con los filtros actuales." : emptyText} />}
      {!error && data && data.count > 0 && (
        <>
          <DataTable
            caption={label}
            columns={columns}
            rows={data.results}
            ordering={ordering}
            onSort={(value) => updateParams({ orden: value === defaultOrdering ? null : value, pagina: null })}
            rowKey={rowKey}
            actions={actions}
          />
          <Pagination
            page={data.page}
            pageSize={data.page_size}
            count={data.count}
            totalPages={data.total_pages}
            onPage={(value) => updateParams({ pagina: value > 1 ? String(value) : null })}
            onPageSize={(value) => updateParams({ por_pagina: value === 25 ? null : String(value), pagina: null })}
          />
        </>
      )}
    </section>
  );
}

export const rowButton =
  "ig-touch inline-flex min-h-10 items-center gap-1 rounded-lg px-2.5 text-sm font-semibold text-accent-text hover:bg-accent-soft disabled:opacity-50";
export const dangerRowButton = "ig-touch inline-flex min-h-10 items-center gap-1 rounded-lg px-2.5 text-sm font-semibold text-danger hover:bg-danger-soft";
