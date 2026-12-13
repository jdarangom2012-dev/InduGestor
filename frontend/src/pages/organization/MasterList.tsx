import { useEffect, useMemo, useState } from "react";
import { Eye, Pencil, Plus, Search } from "lucide-react";
import type { Area, Master, Page, Site } from "../../api/organization";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { DataTable } from "../../components/data/DataTable";
import { Pagination } from "../../components/data/Pagination";
import { Button } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { updateParams } from "../../router";
import { DetailPanel } from "./DetailPanel";
import { ENTITIES, type EntityKey } from "./entities";
import { MasterForm } from "./MasterForm";
import { OrganizationLayout } from "./OrganizationLayout";

const STATUS: Record<string, string | null> = { activos: "true", inactivos: "false", todos: null };
const DESCRIPTIONS: Record<EntityKey, string> = {
  companies: "Empresas a las que tienes acceso. Cada una delimita sus datos, permisos y operaciones.",
  sites: "Sedes de la empresa activa.",
  plants: "Plantas de la empresa activa, con su zona horaria local.",
  areas: "Áreas de la planta activa; pueden anidarse en un área superior.",
  lines: "Líneas de producción de la planta activa. Cada línea pertenece a una sola área.",
  shifts: "Turnos de la planta activa. Los turnos vigentes no pueden solaparse.",
};

const today = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
};

/** Listado con búsqueda, filtros, ordenamiento y paginación del servidor; todo se conserva en la URL. */
export function MasterList({ entity, params }: { entity: EntityKey; params: URLSearchParams }) {
  const config = ENTITIES[entity];
  const ctx = useOrgContext();
  const [notice, setNotice] = useState<string | null>(null);
  const [listVersion, setListVersion] = useState(0);

  const search = params.get("buscar") ?? "";
  const status = params.get("estado") ?? "activos";
  const ordering = params.get("orden") ?? config.defaultOrdering;
  const page = Math.max(1, Number(params.get("pagina")) || 1);
  const pageSize = Number(params.get("por_pagina")) || 25;
  const parentValue = config.parentFilter ? params.get(config.parentFilter.param === "site" ? "sede" : "area") ?? "" : "";
  const date = params.get("fecha") ?? "";
  const viewId = params.get("ver");
  const editId = params.get("editar");

  const scopeId = config.scope === "company" ? params.get("empresa") ?? ctx.company?.id : config.scope === "plant" ? params.get("planta") ?? ctx.plant?.id : null;
  const missingScope = config.scope !== null && !scopeId;

  const [text, setText] = useState(search);
  useEffect(() => setText(search), [search]);
  useEffect(() => {
    if (text === search) return;
    const timer = window.setTimeout(() => updateParams({ buscar: text, pagina: null }, { replace: true }), 350);
    return () => window.clearTimeout(timer);
  }, [text, search]);

  const query = useMemo(() => {
    const q = new URLSearchParams();
    if (config.scope && scopeId) q.set(config.scope, scopeId);
    if (search) q.set("search", search);
    const active = STATUS[status];
    if (active) q.set("is_active", active);
    if (config.parentFilter && parentValue) q.set(config.parentFilter.param, parentValue);
    if (config.dateFilter && date) q.set("date", date);
    q.set("ordering", ordering);
    q.set("page", String(page));
    q.set("page_size", String(pageSize));
    return `${config.endpoint}?${q.toString()}`;
  }, [config, scopeId, search, status, parentValue, date, ordering, page, pageSize]);

  const list = useApi<Page<Master>>(missingScope || ctx.status !== "ready" ? null : query, ctx.version + listVersion);
  const sites = useApi<Page<Site>>(config.parentFilter?.param === "site" && scopeId ? `/sites/?company=${scopeId}&page_size=100` : null, ctx.version);
  const areas = useApi<Page<Area>>(config.parentFilter?.param === "area" && scopeId ? `/areas/?plant=${scopeId}&page_size=100&ordering=sort_order` : null, ctx.version);
  const parentOptions = config.parentFilter?.param === "site" ? sites.data?.results : areas.data?.results;

  const listed = editId && editId !== "nuevo" ? list.data?.results.find((row) => row.id === editId) : undefined;
  const fetched = useApi<Master>(editId && editId !== "nuevo" && !listed ? `${config.endpoint}${editId}/` : null);
  const editRecord = listed ?? (fetched.data?.id === editId ? fetched.data : null);
  const canCreate = config.createPerms.some((perm) => ctx.can(perm)) && !missingScope;
  const defaults = {
    company: ctx.company?.id ?? "",
    site: config.parentFilter?.param === "site" ? parentValue : "",
    plant: ctx.plant?.id ?? "",
    area: config.parentFilter?.param === "area" ? parentValue : "",
    effective_from: today(),
    sort_order: "0",
  };

  const control = "ig-control min-h-11 rounded-lg border border-line-strong bg-card px-3 text-sm text-fg focus:border-accent focus:outline-none focus:ring-3 focus:ring-accent/30";

  return (
    <OrganizationLayout
      route={config.route}
      title={config.title}
      description={DESCRIPTIONS[entity]}
      actions={canCreate && <Button type="button" onClick={() => updateParams({ editar: "nuevo", ver: null })}><Plus size={17} aria-hidden="true" />{config.newLabel}</Button>}
    >
      {notice && <div className="mb-4"><Alert tone="success">{notice}</Alert></div>}
      <form role="search" aria-label={`Filtrar ${config.title.toLowerCase()}`} onSubmit={(event) => event.preventDefault()} className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:flex lg:flex-wrap lg:items-end">
        <label className="relative block lg:w-80">
          <span className="mb-1.5 block text-sm font-medium text-fg">Buscar</span>
          <Search size={17} className="pointer-events-none absolute bottom-3.5 left-3 text-muted" aria-hidden="true" />
          <input type="search" value={text} onChange={(event) => setText(event.target.value)} placeholder="Código o nombre" className={`${control} w-full pl-9`} />
        </label>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium text-fg">Estado</span>
          <select value={status} onChange={(event) => updateParams({ estado: event.target.value === "activos" ? null : event.target.value, pagina: null })} className={`${control} w-full`}>
            <option value="activos">Activos</option>
            <option value="inactivos">Inactivos</option>
            <option value="todos">Todos</option>
          </select>
        </label>
        {config.parentFilter && (
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-fg">{config.parentFilter.label}</span>
            <select
              value={parentValue}
              onChange={(event) => updateParams({ [config.parentFilter!.param === "site" ? "sede" : "area"]: event.target.value, pagina: null })}
              className={`${control} w-full`}
            >
              <option value="">Todas</option>
              {parentOptions?.map((option) => <option key={option.id} value={option.id}>{option.code} · {option.name}</option>)}
            </select>
          </label>
        )}
        {config.dateFilter && (
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-fg">Vigentes el</span>
            <input type="date" value={date} onChange={(event) => updateParams({ fecha: event.target.value, pagina: null })} className={`${control} w-full`} />
          </label>
        )}
        {(search || status !== "activos" || parentValue || date) && (
          <Button type="button" variant="ghost" onClick={() => { setText(""); updateParams({ buscar: null, estado: null, sede: null, area: null, fecha: null, pagina: null }); }}>
            Limpiar filtros
          </Button>
        )}
      </form>

      <section aria-label={`Listado de ${config.title.toLowerCase()}`} aria-busy={list.loading} className="overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
        {missingScope && (
          <StateView
            state="empty"
            title={config.scope === "plant" ? "Selecciona una planta" : "Selecciona una empresa"}
            description={`Elige la ${config.scope === "plant" ? "planta" : "empresa"} activa en el selector de contexto del menú lateral. Si no aparece ninguna, solicita acceso a un administrador.`}
          />
        )}
        {!missingScope && ctx.status === "error" && ctx.error && <ApiErrorView error={ctx.error} onRetry={() => void ctx.refresh()} />}
        {!missingScope && list.error && <ApiErrorView error={list.error} onRetry={list.reload} />}
        {!missingScope && !list.error && list.loading && !list.data && <StateView state="loading" />}
        {!missingScope && !list.error && list.data && list.data.count === 0 && (
          <StateView state="empty" description={search || status !== "activos" || parentValue || date ? "No hay registros con los filtros actuales." : `Aún no hay ${config.title.toLowerCase()} registradas en este contexto.`} />
        )}
        {!missingScope && !list.error && list.data && list.data.count > 0 && (
          <>
            <DataTable
              caption={config.title}
              columns={config.columns}
              rows={list.data.results}
              ordering={ordering}
              onSort={(value) => updateParams({ orden: value === config.defaultOrdering ? null : value, pagina: null })}
              rowKey={(row) => row.id}
              actions={(row) => (
                <span className="inline-flex gap-1">
                  <a href={`#${config.route}?${new URLSearchParams({ ...Object.fromEntries(params), ver: row.id }).toString()}`} className="ig-touch inline-flex min-h-10 items-center gap-1 rounded-lg px-2.5 text-sm font-semibold text-accent-text hover:bg-accent-soft" aria-label={`Ver ${config.label(row)}`}>
                    <Eye size={16} aria-hidden="true" />Ver
                  </a>
                  {row.capabilities.change && (
                    <button type="button" onClick={() => updateParams({ editar: row.id, ver: null })} className="ig-touch inline-flex min-h-10 items-center gap-1 rounded-lg px-2.5 text-sm font-semibold text-accent-text hover:bg-accent-soft" aria-label={`Editar ${config.label(row)}`}>
                      <Pencil size={16} aria-hidden="true" />Editar
                    </button>
                  )}
                </span>
              )}
            />
            <Pagination
              page={list.data.page}
              pageSize={list.data.page_size}
              count={list.data.count}
              totalPages={list.data.total_pages}
              onPage={(value) => updateParams({ pagina: value > 1 ? String(value) : null })}
              onPageSize={(value) => updateParams({ por_pagina: value === 25 ? null : String(value), pagina: null })}
            />
          </>
        )}
      </section>

      {viewId && (
        <DetailPanel
          config={config}
          id={viewId}
          version={ctx.version}
          onEdit={(record) => updateParams({ ver: null, editar: record.id })}
          onChanged={() => {
            setListVersion((value) => value + 1);
            if (entity !== "lines" && entity !== "shifts") void ctx.refresh();
          }}
          onClose={() => updateParams({ ver: null })}
        />
      )}
      {editId && (editId === "nuevo" || editRecord) && (
        <MasterForm
          key={editId}
          config={config}
          record={editRecord}
          defaults={defaults}
          onSaved={(saved) => {
            setNotice(editId === "nuevo" ? `${config.label(saved)} se creó correctamente.` : `${config.label(saved)} se actualizó.`);
            setListVersion((value) => value + 1);
            if (entity === "companies" || entity === "plants" || entity === "sites") void ctx.refresh();
            updateParams({ editar: null, ver: saved.id });
          }}
          onClose={() => updateParams({ editar: null })}
        />
      )}
    </OrganizationLayout>
  );
}
