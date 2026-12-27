import { useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Clock3, Info, RefreshCw, WifiOff } from "lucide-react";
import type { Block, DashboardBody, Filters, Kpi, PeriodCode, Sources } from "../../api/reporting";
import { Select, TextInput } from "../../components/form/Form";
import { StatusBadge } from "../../components/StatusBadge";
import { useOrgContext } from "../../org/OrgContext";
import { updateParams } from "../../router";

export const PERIODS: { code: PeriodCode; label: string }[] = [
  { code: "shift", label: "Turno actual" },
  { code: "today", label: "Hoy" },
  { code: "yesterday", label: "Ayer" },
  { code: "7d", label: "Últimos 7 días" },
  { code: "30d", label: "Últimos 30 días" },
  { code: "month", label: "Mes en curso" },
  { code: "custom", label: "Rango personalizado" },
];

const number = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 1 });
const integer = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 0 });
const clock = new Intl.DateTimeFormat("es-CO", { dateStyle: "short", timeStyle: "short" });

/** Valor de un KPI con su unidad: las razones se muestran en porcentaje. */
export function kpiText(kpi: Pick<Kpi, "value" | "unit">): { value: string; unit: string } {
  if (kpi.value === null || kpi.value === undefined) return { value: "N/A", unit: "" };
  const value = Number(kpi.value);
  if (kpi.unit === "ratio") return { value: number.format(value * 100), unit: "%" };
  if (kpi.unit === "kg") return { value: integer.format(value), unit: "kg" };
  if (kpi.unit === "min") return { value: integer.format(value), unit: "min" };
  return { value: number.format(value), unit: kpi.unit };
}

export const formatDateTime = (value: string | null | undefined) => (value ? clock.format(new Date(value)) : "—");

export function bytes(size: number | null | undefined) {
  if (!size) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let value = size;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${number.format(value)} ${units[unit]}`;
}

/** Filtros del tablero guardados en la URL (empresa, planta, periodo y rango). */
export function filtersFrom(params: URLSearchParams): Filters {
  const filters: Filters = {};
  for (const key of ["company", "plant", "line", "period", "date_from", "date_to"] as const) {
    const value = params.get(key);
    if (value) filters[key] = value;
  }
  return filters;
}

export function FiltersBar({ filters, singlePlant, defaultPeriod }: { filters: Filters; singlePlant: boolean; defaultPeriod: PeriodCode }) {
  const { plants, companies } = useOrgContext();
  const period = (filters.period as PeriodCode | undefined) ?? defaultPeriod;
  const plantValue = filters.plant ?? (singlePlant ? "" : "");
  return (
    <div className="mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4" role="group" aria-label="Filtros del tablero">
      {companies.length > 1 && !singlePlant && (
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium text-fg">Empresa</span>
          <Select value={filters.company ?? ""} onChange={(e) => updateParams({ company: e.target.value || null, plant: null })}>
            <option value="">Todas mis empresas</option>
            {companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Select>
        </label>
      )}
      <label className="block">
        <span className="mb-1.5 block text-sm font-medium text-fg">Planta</span>
        <Select value={plantValue} onChange={(e) => updateParams({ plant: e.target.value || null })}>
          <option value="">{singlePlant ? "Elige una planta" : "Todas las plantas"}</option>
          {plants
            .filter((p) => !filters.company || p.company === filters.company)
            .map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </Select>
      </label>
      <label className="block">
        <span className="mb-1.5 block text-sm font-medium text-fg">Periodo</span>
        <Select value={period} onChange={(e) => updateParams({ period: e.target.value, date_from: null, date_to: null })}>
          {PERIODS.map((p) => <option key={p.code} value={p.code}>{p.label}</option>)}
        </Select>
      </label>
      {period === "custom" && (
        <div className="grid grid-cols-2 gap-2">
          <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Desde</span>
            <TextInput type="date" value={filters.date_from ?? ""} onChange={(e) => updateParams({ date_from: e.target.value || null })} /></label>
          <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Hasta</span>
            <TextInput type="date" value={filters.date_to ?? ""} onChange={(e) => updateParams({ date_to: e.target.value || null })} /></label>
        </div>
      )}
    </div>
  );
}

/** Reloj que avanza cada `seconds` para recalcular estados como «obsoleto». */
export function useTicker(seconds: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), seconds * 1000);
    return () => window.clearInterval(timer);
  }, [seconds]);
  return now;
}

export const isStale = (sources: Sources, now: number) => now - new Date(sources.as_of).getTime() > sources.stale_after_seconds * 1000;

/** Estado de las fuentes: «al corte de», obsoleto, nodos edge desconectados e integraciones degradadas. */
export function SourcesBar({ body, now, onRefresh, refreshing }: { body: DashboardBody; now: number; onRefresh: () => void; refreshing: boolean }) {
  const { sources } = body;
  const stale = isStale(sources, now);
  const offline = sources.edge_nodes.filter((n) => n.status === "disconnected");
  const degraded = sources.integrations.filter((i) => i.status === "degraded");
  return (
    <section aria-label="Estado de las fuentes" className="mb-5 space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {stale ? (
          <StatusBadge tone="warning">Datos obsoletos</StatusBadge>
        ) : sources.status === "partial" ? (
          <StatusBadge tone="warning">Fuentes parciales</StatusBadge>
        ) : (
          <StatusBadge tone="success">Fuentes al día</StatusBadge>
        )}
        <span className="inline-flex items-center gap-1.5 text-muted"><Clock3 size={14} aria-hidden="true" />Al corte de {formatDateTime(sources.as_of)}{body.cached ? " (en caché)" : ""}</span>
        <span className="text-muted">· {body.scope.label} ({body.scope.date_from}{body.scope.date_to !== body.scope.date_from ? ` a ${body.scope.date_to}` : ""}) · {body.scope.timezones.join(", ")}</span>
        <button type="button" onClick={onRefresh} disabled={refreshing} className="ig-touch ml-auto inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line-strong px-3 text-xs font-semibold text-fg hover:bg-subtle disabled:opacity-60">
          <RefreshCw size={14} className={refreshing ? "animate-spin" : ""} aria-hidden="true" />Actualizar
        </button>
      </div>
      {stale && (
        <p role="alert" className="flex items-start gap-2 rounded-xl border border-warning/40 bg-warning-soft px-3 py-2 text-sm text-warning">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
          No se ha podido actualizar en más de {Math.round(sources.stale_after_seconds / 60)} minutos: los valores pueden no reflejar lo que pasa ahora.
        </p>
      )}
      {offline.length > 0 && (
        <p role="status" className="flex items-start gap-2 rounded-xl border border-warning/40 bg-warning-soft px-3 py-2 text-sm text-warning">
          <WifiOff size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
          Nodo edge desconectado: {offline.map((n) => `${n.code} (${n.plant}, último envío ${formatDateTime(n.last_seen)})`).join("; ")}. Lo que registre todavía no llega al MES.
        </p>
      )}
      {degraded.length > 0 && (
        <p role="status" className="flex items-start gap-2 rounded-xl border border-warning/40 bg-warning-soft px-3 py-2 text-sm text-warning">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
          Integración degradada: {degraded.map((i) => `${i.code} (${i.open_dead_letters} en dead-letter)`).join("; ")}.
        </p>
      )}
    </section>
  );
}

export function KpiCard({ kpi }: { kpi: Kpi }) {
  const { value, unit } = kpiText(kpi);
  const other = (kpi.detail?.other_units as { uom: string; good: string }[] | undefined) ?? [];
  return (
    <article className="rounded-2xl border border-line bg-card p-4 shadow-sm">
      <h3 className="flex items-center gap-1.5 text-sm font-medium text-muted">
        {kpi.label}
        <span className="cursor-help text-muted" title={kpi.formula} aria-label={`Fórmula: ${kpi.formula}`}><Info size={13} aria-hidden="true" /></span>
      </h3>
      <p className="mt-2"><b className="text-2xl text-heading tabular-nums">{value}</b> <span className="text-sm text-muted">{unit}</span></p>
      {other.length > 0 && <p className="mt-1 text-xs text-muted">Además: {other.map((o) => `${o.good} ${o.uom}`).join(", ")}</p>}
    </article>
  );
}

export function KpiGrid({ kpis, label }: { kpis: Kpi[]; label: string }) {
  return (
    <section aria-label={label} className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {kpis.map((k) => <KpiCard key={k.code} kpi={k} />)}
    </section>
  );
}

export function Panel({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-card shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-5 py-4">
        <h2 className="font-semibold text-heading">{title}</h2>
        {actions}
      </div>
      <div className="p-5">{children}</div>
    </section>
  );
}

/** Serie de barras simple (producción por hora o por día) con tabla accesible. */
export function SeriesChart({ block }: { block: Block }) {
  const points = (block.points ?? []).map((p) => ({ bucket: p.key, value: p.good ?? "0" }));
  if (!points.length) return <p className="text-sm text-muted">Sin producción registrada en el periodo.</p>;
  const values = points.map((p) => Number(p.value));
  const max = Math.max(...values, 1);
  return (
    <figure className="m-0">
      <div className="flex h-48 items-end gap-1" aria-hidden="true">
        {points.map((p) => (
          <div key={p.bucket} className="group relative flex h-full max-w-16 flex-1 items-end">
            <div className="w-full rounded-t bg-accent/70 group-hover:bg-accent" style={{ height: `${(Number(p.value) / max) * 100}%` }} />
          </div>
        ))}
      </div>
      <figcaption className="sr-only">{block.title}</figcaption>
      <table className="sr-only">
        <thead><tr><th>Periodo</th><th>kg</th></tr></thead>
        <tbody>{points.map((p) => <tr key={p.bucket}><td>{p.bucket}</td><td>{p.value}</td></tr>)}</tbody>
      </table>
      <div className="mt-2 flex justify-between text-[11px] text-muted" aria-hidden="true">
        <span>{points[0].bucket.slice(0, 16).replace("T", " ")}</span>
        <span>{points[points.length - 1].bucket.slice(0, 16).replace("T", " ")}</span>
      </div>
    </figure>
  );
}

/** Tabla genérica de filas de un bloque (paros principales, por planta, ejecuciones…). */
export function RowsTable({ rows, columns }: { rows: Record<string, unknown>[]; columns: { key: string; label: string; numeric?: boolean }[] }) {
  if (!rows.length) return <p className="text-sm text-muted">Sin registros en el periodo.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-muted"><tr>{columns.map((c) => <th key={c.key} scope="col" className={`px-3 py-2 font-semibold ${c.numeric ? "text-right" : ""}`}>{c.label}</th>)}</tr></thead>
        <tbody className="divide-y divide-line">
          {rows.map((row, index) => (
            <tr key={index}>{columns.map((c) => <td key={c.key} className={`px-3 py-2 ${c.numeric ? "text-right tabular-nums" : ""}`}>{cellText(row[c.key])}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function cellText(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Sí" : "No";
  if (typeof value === "object") {
    const obj = value as Record<string, unknown>;
    return String(obj.code ?? obj.name ?? obj.label ?? JSON.stringify(obj));
  }
  const text = String(value);
  // Cantidades: como mucho 3 decimales en pantalla (el reporte conserva la precisión completa).
  if (/^-?\d+\.\d{4,}$/.test(text)) return Number(text).toFixed(3);
  return text;
}

export function HealthBadge({ status }: { status: "ok" | "degraded" | "down" }) {
  if (status === "ok") return <span className="inline-flex items-center gap-1 text-sm font-semibold text-success"><CheckCircle2 size={15} aria-hidden="true" />Operando</span>;
  if (status === "degraded") return <span className="inline-flex items-center gap-1 text-sm font-semibold text-warning"><AlertTriangle size={15} aria-hidden="true" />Degradado</span>;
  return <span className="inline-flex items-center gap-1 text-sm font-semibold text-danger"><WifiOff size={15} aria-hidden="true" />Caído</span>;
}
