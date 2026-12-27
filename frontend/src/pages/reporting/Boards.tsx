import { useEffect, useState, type ReactNode } from "react";
import { BarChart3 } from "lucide-react";
import { ApiError } from "../../api/client";
import { getDashboard, type Block, type DashboardBody, type DashboardType, type Filters, type Kpi, type PeriodCode } from "../../api/reporting";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { StateView } from "../../components/StateView";
import { href, updateParams } from "../../router";
import { useCaps } from "../catalog/common";
import { NoAccess } from "../security/common";
import { FiltersBar, KpiGrid, Panel, RowsTable, SeriesChart, SourcesBar, filtersFrom, useTicker } from "./common";

export const BOARDS: { type: DashboardType; label: string; single: boolean; period: PeriodCode; ops?: boolean }[] = [
  { type: "executive", label: "Ejecutivo", single: false, period: "30d" },
  { type: "plant", label: "Planta", single: true, period: "today" },
  { type: "shift", label: "Turno y línea", single: true, period: "shift" },
  { type: "quality", label: "Calidad", single: false, period: "30d" },
  { type: "operations", label: "Operación", single: false, period: "today", ops: true },
];

/** Nombres de columna en español para las filas de los bloques. */
const LABELS: Record<string, string> = {
  name: "Nombre", minutes: "Minutos", count: "Eventos", plant: "Planta", line: "Línea", code: "Código", oee: "OEE",
  availability: "Disponibilidad", performance: "Rendimiento", quality: "Calidad", provisional: "Provisional", good_kg: "Bueno (kg)",
  rejected_kg: "Rechazado (kg)", batch: "Lote", order_no: "Orden", product: "Producto", status: "Estado", severity: "Severidad",
  opened_at: "Abierta", started_at: "Inicio", reason: "Motivo", quantity: "Cantidad", material: "Ingrediente", variance: "Variación",
  theoretical: "Teórico", actual: "Real", handover_pending: "Entrega pendiente", priority: "Prioridad", planned_end: "Fin planeado",
  progress: "Avance", uom: "Unidad", description: "Descripción", updated_at: "Actualizado", reject_rate: "Rechazo",
  first_quality: "Primera calidad", decided: "Decididos", accepted: "Aceptados", order: "Orden", good: "Bueno", rejected: "Rechazado",
  assigned: "Asignado", lot: "Lote", planned: "Planeado", produced: "Producido",
};
const RATIO_KEYS = new Set(["oee", "availability", "performance", "quality", "variance", "reject_rate", "first_quality"]);

function columnsOf(rows: Record<string, unknown>[]) {
  const keys = Object.keys(rows[0] ?? {}).filter((k) => k !== "id" && !k.endsWith("_id"));
  return keys.slice(0, 8).map((key) => ({ key, label: LABELS[key] ?? key, numeric: typeof rows[0][key] === "number" || /^-?\d+(\.\d+)?$/.test(String(rows[0][key] ?? "")) }));
}

/** Estados que llegan como código en las filas. */
const VALUE_LABELS: Record<string, string> = {
  running: "En marcha", paused: "En pausa", finished: "Terminada", released: "Liberada", in_progress: "En proceso", planned: "Planeada",
  open: "Abierta", minor: "Menor", major: "Mayor", critical: "Crítica",
};

function ratioRows(rows: Record<string, unknown>[]) {
  return rows.map((row) => {
    const copy: Record<string, unknown> = { ...row };
    for (const key of ["status", "severity"]) if (typeof copy[key] === "string") copy[key] = VALUE_LABELS[copy[key] as string] ?? copy[key];
    for (const key of Object.keys(copy)) {
      if (RATIO_KEYS.has(key) && copy[key] !== null && copy[key] !== undefined && copy[key] !== "") copy[key] = `${(Number(copy[key]) * 100).toFixed(1)} %`;
    }
    return copy;
  });
}

const LIST_TITLES: Record<string, string> = {
  by_reason: "Por motivo", by_equipment: "Por equipo", by_shift: "Por turno", lines: "Por línea", deviations: "Desviaciones de consumo",
  open_stops: "Paros abiertos", consumption: "Consumo fuera de tolerancia",
};

/** Bloque genérico: KPIs, serie, filas y listas o cifras sueltas. */
export function BlockView({ block }: { block: Block }) {
  const parts: ReactNode[] = [];
  if (block.kpis?.length) parts.push(<KpiGrid key="kpis" kpis={block.kpis as Kpi[]} label={block.title} />);
  if (Array.isArray(block.points)) parts.push(<SeriesChart key="series" block={block} />);
  if (Array.isArray(block.rows)) parts.push(<RowsTable key="rows" rows={ratioRows(block.rows)} columns={columnsOf(block.rows)} />);
  const stats: [string, string][] = [];
  for (const [key, value] of Object.entries(block)) {
    if (["code", "title", "kpis", "points", "rows", "kpi", "granularity", "unit", "formula_version"].includes(key)) continue;
    if (Array.isArray(value) && value.length && typeof value[0] === "object") {
      parts.push(
        <div key={key} className="mt-3">
          <h3 className="mb-1 text-sm font-semibold text-heading">{LIST_TITLES[key] ?? key}</h3>
          <RowsTable rows={ratioRows(value as Record<string, unknown>[])} columns={columnsOf(value as Record<string, unknown>[])} />
        </div>,
      );
    } else if (typeof value === "number" || typeof value === "string") {
      stats.push([key, String(value)]);
    } else if (value && typeof value === "object" && !Array.isArray(value) && "total" in (value as object)) {
      stats.push([key, String((value as { total: unknown }).total)]);
    }
  }
  if (stats.length)
    parts.push(
      <dl key="stats" className="grid gap-3 sm:grid-cols-3">
        {stats.map(([key, value]) => (
          <div key={key} className="rounded-xl border border-line p-3">
            <dt className="text-xs text-muted">{STAT_LABELS[key] ?? key}</dt>
            <dd className="mt-1 text-xl font-bold text-heading tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>,
    );
  return <Panel title={block.title}>{parts.length ? <div className="space-y-4">{parts}</div> : <p className="text-sm text-muted">Sin datos.</p>}</Panel>;
}

const STAT_LABELS: Record<string, string> = {
  blocked_batches: "Lotes bloqueados", pending_batches: "Lotes pendientes de decisión", open_inspections: "Inspecciones abiertas",
  open_nonconformances: "No conformidades abiertas", opened_in_period: "NC abiertas en el periodo", unclassified_stops: "Paros sin clasificar",
  handover_pending: "Entregas de turno pendientes", status: "Estado", as_of: "Al corte de",
};

/** Tablero con filtros en la URL, refresco cada 60 s y estado de fuentes. */
export function DashboardView({ type, params, compact, fixed }: { type: DashboardType; params: URLSearchParams; compact?: boolean; fixed?: Filters }) {
  const info = BOARDS.find((b) => b.type === type)!;
  const filters = fixed ?? filtersFrom(params);
  const needsPlant = info.single && !filters.plant;
  const now = useTicker(15);
  const [tick, setTick] = useState(0);
  const [body, setBody] = useState<DashboardBody | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const key = JSON.stringify(filters);
  useEffect(() => {
    if (needsPlant) return;
    let alive = true;
    const load = (refresh: boolean) => {
      setRefreshing(true);
      getDashboard(type, filters, refresh)
        .then((value) => alive && (setBody(value), setError(null)))
        .catch((reason: unknown) => alive && setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason))))
        .finally(() => alive && setRefreshing(false));
    };
    load(tick > 0);
    // Refresco cada 60 s; si falla, los datos anteriores quedan marcados como obsoletos.
    const timer = window.setInterval(() => load(false), 60_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [type, key, tick, needsPlant]);
  return (
    <>
      {!compact && <FiltersBar filters={filters} singlePlant={info.single} defaultPeriod={info.period} />}
      {needsPlant ? (
        <StateView state="empty" title="Elige una planta" description="Este tablero muestra una planta a la vez." />
      ) : error && !body ? (
        <ApiErrorView error={error} onRetry={() => setTick((t) => t + 1)} />
      ) : !body ? (
        <StateView state="loading" title="Calculando indicadores" />
      ) : (
        <>
          <SourcesBar body={body} now={error ? Number.MAX_SAFE_INTEGER : now} onRefresh={() => setTick((t) => t + 1)} refreshing={refreshing} />
          <div className="space-y-5">{body.blocks.map((block) => <BlockView key={block.code} block={block} />)}</div>
        </>
      )}
    </>
  );
}

export function BoardsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const visible = BOARDS.filter((b) => (b.ops ? caps.view_operations : caps.view_dashboards));
  const current = (params.get("tablero") as DashboardType | null) ?? visible[0]?.type;
  if (!visible.length) return <NoAccess />;
  const active = visible.find((b) => b.type === current) ?? visible[0];
  return (
    <>
      <div className="mb-5">
        <p className="flex items-center gap-2 text-sm font-semibold text-accent-text"><BarChart3 size={16} aria-hidden="true" />Indicadores</p>
        <h1 className="mt-1 text-2xl font-bold tracking-tight text-heading sm:text-3xl">Tableros</h1>
        <p className="mt-2 text-sm text-muted">Cada indicador trae su fórmula, periodo, zona horaria y unidad. Los datos se consultan en vivo y se actualizan cada minuto.</p>
      </div>
      <nav aria-label="Tableros" className="mb-5 flex flex-wrap gap-2 border-b border-line pb-3">
        {visible.map((b) => (
          <a
            key={b.type}
            href={href("/tableros", { tablero: b.type })}
            aria-current={b.type === active.type ? "page" : undefined}
            onClick={(event) => {
              event.preventDefault();
              updateParams({ tablero: b.type, period: null, date_from: null, date_to: null });
            }}
            className={`ig-touch inline-flex min-h-10 items-center rounded-lg px-3 text-sm font-semibold ${b.type === active.type ? "bg-accent text-on-accent" : "text-fg hover:bg-subtle"}`}
          >
            {b.label}
          </a>
        ))}
      </nav>
      <DashboardView key={active.type} type={active.type} params={params} />
    </>
  );
}
