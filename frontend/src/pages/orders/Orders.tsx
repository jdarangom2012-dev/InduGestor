import { CalendarDays, Eye, List, Plus } from "lucide-react";
import { ORDER_STATUS_LABEL, ORIGIN_LABEL, type Order, type OrderStatus, type Origin, type Page } from "../../api/orders";
import type { Column } from "../../components/data/DataTable";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { PlantSelect, usePlant } from "../assets/common";
import { useCaps } from "../catalog/common";
import { formatQty } from "../recipes/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";
import { IntegrationBadge, OrderNo, OrderStatusBadge, OrdersLayout, formatRange } from "./common";

const ENDPOINT = "/production-orders/";
const STATUS_OPTIONS = Object.entries(ORDER_STATUS_LABEL) as [OrderStatus, string][];
const ORIGIN_OPTIONS = Object.entries(ORIGIN_LABEL) as [Origin, string][];

/** Día AAAA-MM-DD (local) a ISO con zona: inicio o fin del día. */
export const dayToIso = (day: string, end = false) => (day ? new Date(`${day}T${end ? "23:59:59" : "00:00:00"}`).toISOString() : "");

/** Tablero de órdenes de la planta: filtros en la URL, lista paginada o agenda por día. */
export function Orders({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const filters = {
    search: params.get("buscar") ?? "", status: params.get("estado") ?? "", origin: params.get("origen") ?? "", line: params.get("linea") ?? "",
    from: params.get("desde") ?? "", to: params.get("hasta") ?? "",
  };
  const agenda = params.get("vista") === "agenda";
  const paging = agenda ? { page: 1, pageSize: 100, ordering: "planned_start" } : listParams(params, "-created_at");
  const lines = useApi<Page<{ id: string; code: string; name: string }>>(caps.view_orders && plant.id ? `/lines/?plant=${plant.id}&page_size=100` : null, plant.version);
  const query = { plant: plant.id, search: filters.search, status: filters.status, origin: filters.origin, line: filters.line, from: dayToIso(filters.from), to: dayToIso(filters.to, true) };
  const list = useApi<Page<Order>>(caps.view_orders && plant.id ? buildQuery(ENDPOINT, query, paging) : null, plant.version);
  const layout = { route: "/ordenes", title: "Órdenes de producción" } as const;
  if (!caps.view_orders) return <OrdersLayout {...layout} description="Planeación de órdenes."><NoAccess /></OrdersLayout>;
  const columns: Column<Order>[] = [
    { key: "order_no", label: "Orden", sort: "order_no", render: (o) => <a className="hover:underline" href={href("/ordenes/detalle", { id: o.id })}><OrderNo orderNo={o.order_no} plant={o.plant} /></a> },
    { key: "product", label: "Producto", render: (o) => `${o.product.code} · ${o.product.name}` },
    { key: "quantity", label: "Cantidad", render: (o) => `${formatQty(o.planned_quantity)} ${o.uom.symbol}` },
    { key: "line", label: "Línea", render: (o) => o.line?.name ?? <span className="text-muted">Sin línea</span> },
    { key: "start", label: "Programación", sort: "planned_start", render: (o) => formatRange(o.planned_start, o.planned_end) },
    { key: "priority", label: "Prioridad", sort: "priority", render: (o) => String(o.priority) },
    { key: "origin", label: "Origen", render: (o) => o.origin === "file_import" ? `${o.source_system} · ${o.external_no}` : "Manual" },
    { key: "status", label: "Estado", sort: "status", render: (o) => <OrderStatusBadge status={o.status} /> },
    { key: "integration", label: "Integración", render: (o) => <IntegrationBadge integration={o.integration} /> },
  ];
  const filtered = Object.values(filters).some(Boolean);
  const lineOptions: [string, string][] = (lines.data?.results ?? []).map((l) => [l.id, l.name]);
  return (
    <OrdersLayout
      {...layout}
      description="Órdenes manuales e importadas. Liberar crea un mensaje pendiente de integración; en este sprint nada se transmite ni se escribe al PLC."
      actions={caps.create_orders && plant.id && <a href={href("/ordenes/nueva", { planta: plant.id })} className="ig-touch inline-flex min-h-11 items-center gap-2 rounded-lg bg-accent px-4 text-sm font-semibold text-on-accent hover:bg-accent-hover"><Plus size={17} aria-hidden="true" />Nueva orden</a>}
    >
      <FilterBar label="Filtrar órdenes">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <SearchField value={filters.search} placeholder="Número, externo o producto" />
        <FilterSelect label="Estado" param="estado" value={filters.status} options={STATUS_OPTIONS} />
        <FilterSelect label="Origen" param="origen" value={filters.origin} options={ORIGIN_OPTIONS} />
        <FilterSelect label="Línea" param="linea" value={filters.line} options={lineOptions} all="Todas" />
        <DayFilter label="Desde" param="desde" value={filters.from} />
        <DayFilter label="Hasta" param="hasta" value={filters.to} />
        <div className="flex gap-1" role="group" aria-label="Vista">
          <button type="button" className={rowButton} aria-pressed={!agenda} onClick={() => updateParams({ vista: null, pagina: null })}><List size={15} aria-hidden="true" />Lista</button>
          <button type="button" className={rowButton} aria-pressed={agenda} onClick={() => updateParams({ vista: "agenda", pagina: null, orden: null })}><CalendarDays size={15} aria-hidden="true" />Calendario</button>
        </div>
      </FilterBar>
      {!plant.id && plant.ready ? <StateView state="empty" description="No tienes plantas en tu alcance." /> : agenda ? <Agenda state={list} /> : (
        <ListSection
          label="Órdenes"
          state={list}
          columns={columns}
          ordering={paging.ordering}
          defaultOrdering="-created_at"
          rowKey={(o) => o.id}
          filtered={filtered}
          emptyText="Aún no hay órdenes en esta planta."
          actions={(o) => <a className={rowButton} href={href("/ordenes/detalle", { id: o.id })} aria-label={`Ver ${o.order_no}`}><Eye size={15} aria-hidden="true" />Ver</a>}
        />
      )}
    </OrdersLayout>
  );
}

function DayFilter({ label, param, value }: { label: string; param: string; value: string }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-medium text-fg">{label}</span>
      <input type="date" value={value} onChange={(e) => updateParams({ [param]: e.target.value, pagina: null })} className="ig-control min-h-11 w-full rounded-lg border border-line-strong bg-card px-3 text-sm text-fg" />
    </label>
  );
}

const dayFormat = new Intl.DateTimeFormat("es-CO", { weekday: "long", day: "numeric", month: "long" });
const timeFormat = new Intl.DateTimeFormat("es-CO", { hour: "2-digit", minute: "2-digit" });

/** Agenda por día de inicio planeado (página actual, ordenada por inicio). */
function Agenda({ state }: { state: { data: Page<Order> | null; error: import("../../api/client").ApiError | null; loading: boolean; reload: () => void } }) {
  if (state.error) return <ApiErrorView error={state.error} onRetry={state.reload} />;
  if (!state.data) return <StateView state="loading" />;
  const days = new Map<string, Order[]>();
  const unscheduled: Order[] = [];
  for (const order of state.data.results) {
    if (!order.planned_start) { unscheduled.push(order); continue; }
    const key = new Date(order.planned_start).toDateString();
    days.set(key, [...(days.get(key) ?? []), order]);
  }
  if (state.data.count === 0) return <StateView state="empty" description="No hay órdenes en el rango." />;
  const groups = [...days.entries()];
  return (
    <div className="space-y-4">
      {groups.map(([key, orders]) => (
        <section key={key} aria-label={dayFormat.format(new Date(key))} className="rounded-2xl border border-line bg-card p-4">
          <h2 className="text-sm font-semibold capitalize text-heading">{dayFormat.format(new Date(key))}</h2>
          <ul className="mt-2 space-y-2">
            {orders.map((o) => (
              <li key={o.id}>
                <a href={href("/ordenes/detalle", { id: o.id })} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line px-3 py-2 text-sm hover:border-accent">
                  <span className="flex items-center gap-2"><span className="font-technical">{timeFormat.format(new Date(o.planned_start!))}</span><OrderNo orderNo={o.order_no} plant={o.plant} /> {o.product.name}</span>
                  <span className="flex items-center gap-2">{o.line?.name ?? "Sin línea"} <OrderStatusBadge status={o.status} /></span>
                </a>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {unscheduled.length > 0 && (
        <section aria-label="Sin programar" className="rounded-2xl border border-line bg-card p-4">
          <h2 className="text-sm font-semibold text-heading">Sin programar</h2>
          <ul className="mt-2 space-y-2">{unscheduled.map((o) => <li key={o.id}><a className="hover:underline" href={href("/ordenes/detalle", { id: o.id })}><OrderNo orderNo={o.order_no} plant={o.plant} /> {o.product.name}</a></li>)}</ul>
        </section>
      )}
      {state.data.total_pages > 1 && <p className="text-sm text-muted">Se muestran {state.data.results.length} de {state.data.count}. Acota el rango de fechas para ver el resto.</p>}
    </div>
  );
}
