import type { ReactNode } from "react";
import { Boxes, ChevronRight, FolderTree, Handshake, Package, Ruler, Search, Upload } from "lucide-react";
import type { HistoryEvent, Page } from "../../api/catalog";
import type { Capabilities } from "../../auth/AuthProvider";
import { useAuth } from "../../auth/AuthProvider";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Select } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { href, updateParams, type Route } from "../../router";
import { formatDateTime } from "../../api/security";
import { NO_CAPS, control } from "../security/common";

/** Pantallas del catálogo y la capacidad que las muestra (el servidor valida cada acción). */
export const CATALOG_NAV: { label: string; route: Route; icon: typeof Boxes; visible: (caps: Capabilities) => boolean }[] = [
  { label: "Materiales", route: "/catalogos/materiales", icon: Boxes, visible: (c) => c.view_catalog },
  { label: "Productos", route: "/catalogos/productos", icon: Package, visible: (c) => c.view_catalog },
  { label: "Categorías de materiales", route: "/catalogos/categorias-materiales", icon: FolderTree, visible: (c) => c.view_catalog },
  { label: "Categorías de productos", route: "/catalogos/categorias-productos", icon: FolderTree, visible: (c) => c.view_catalog },
  { label: "Unidades y conversor", route: "/catalogos/unidades", icon: Ruler, visible: (c) => c.view_catalog },
  { label: "Importaciones", route: "/catalogos/importaciones", icon: Upload, visible: (c) => c.import_catalog },
  { label: "Terceros", route: "/catalogos/terceros", icon: Handshake, visible: (c) => c.view_catalog },
  { label: "Búsqueda", route: "/catalogos/busqueda", icon: Search, visible: (c) => c.view_catalog },
];

export const useCaps = () => useAuth().user?.capabilities ?? NO_CAPS;

/** Marco del catálogo: migas, título, acciones y pestañas según las capacidades. */
export function CatalogLayout({ route, title, description, actions, children }: { route: Route; title: string; description: string; actions?: ReactNode; children: ReactNode }) {
  const caps = useCaps();
  const tabs = CATALOG_NAV.filter((item) => item.visible(caps));
  return (
    <>
      <nav aria-label="Ruta de navegación" className="text-sm text-muted">
        <ol className="flex flex-wrap items-center gap-1">
          <li>Catálogos</li>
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
        <nav aria-label="Secciones del catálogo" className="mt-5 overflow-x-auto border-b border-line">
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

/** Empresa de trabajo: la de la URL (`empresa`) o la del contexto organizacional. */
export function useCompany(params: URLSearchParams) {
  const ctx = useOrgContext();
  const fromUrl = params.get("empresa") ?? "";
  const valid = ctx.companies.some((c) => c.id === fromUrl);
  const id = valid ? fromUrl : ctx.company?.id ?? ctx.companies[0]?.id ?? "";
  return { id, companies: ctx.companies, ready: ctx.status !== "loading", version: ctx.version };
}

export function CompanySelect({ value, companies, all }: { value: string; companies: { id: string; name: string }[]; all?: string }) {
  if (companies.length <= 1 && !all) return null;
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-medium text-fg">Empresa</span>
      <select value={value} onChange={(event) => updateParams({ empresa: event.target.value, pagina: null, ver: null })} className={control}>
        {all && <option value="">{all}</option>}
        {companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
      </select>
    </label>
  );
}

/** Selector de estado activo/inactivo (`estado` en la URL). */
export function StatusFilter({ value }: { value: string }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-medium text-fg">Estado</span>
      <Select value={value} onChange={(event) => updateParams({ estado: event.target.value, pagina: null })}>
        <option value="">Todos</option>
        <option value="true">Activos</option>
        <option value="false">Inactivos</option>
      </Select>
    </label>
  );
}

const show = (value: unknown) => (value === null || value === undefined || value === "" ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value));

/** Historial de auditoría de un registro (solo con `catalog.view_history`). */
export function HistoryList({ path }: { path: string }) {
  const history = useApi<Page<HistoryEvent>>(`${path}?page_size=20`);
  return (
    <section aria-labelledby="catalog-history">
      <h3 id="catalog-history" className="text-base font-semibold text-heading">Historial</h3>
      {history.error && <ApiErrorView error={history.error} onRetry={history.reload} compact />}
      {!history.data && !history.error && <StateView state="loading" compact />}
      {history.data && history.data.results.length === 0 && <p className="mt-2 text-sm text-muted">Sin eventos registrados.</p>}
      <ol className="mt-2 space-y-3">
        {history.data?.results.map((event) => (
          <li key={event.id} className="rounded-xl border border-line px-4 py-3 text-sm">
            <p className="font-medium text-fg">{event.action_label}</p>
            <p className="text-xs text-muted">{formatDateTime(event.created_at)} · {event.username || "Sistema"} · <span className="font-technical">{event.correlation_id}</span></p>
            {event.reason && <p className="mt-1 text-sm">Motivo: {event.reason}</p>}
            {Object.keys(event.changes ?? {}).length > 0 && (
              <ul className="mt-2 space-y-0.5 text-xs">
                {Object.entries(event.changes).map(([field, change]) => (
                  <li key={field} className="break-all"><span className="font-technical text-muted">{field}</span>: {show(change?.before)} → {show(change?.after)}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Mensaje de un campo devuelto por la API. */
export const fieldError = (fields: Record<string, string[]>, name: string) => fields[name]?.[0];
