import { useState } from "react";
import { Calculator, Info, Plus } from "lucide-react";
import {
  GRANULARITY_LABEL, duration, pct,
  type Granularity, type IdealRate, type OeeFigures, type OeeReport, type OeeSnapshot, type Page, type RecalcResult,
} from "../../api/downtime";
import { formatTime } from "../../api/execution";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { Picker, PlantSelect, useNotice, usePlant } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { ActionDialog, F, decimalText, qty } from "../execution/common";
import { Table, cell, num } from "../inventory/common";
import { Note, localInput, toIso } from "../quality/common";
import { NoAccess } from "../security/common";
import { DowntimeLayout, dayRange, today } from "./common";

const SPAN: Record<Granularity, number> = { shift: 1, day: 7, week: 28, month: 92 };

function useOeeQuery(params: URLSearchParams, plantId: string) {
  const line = params.get("linea") ?? "";
  const granularity = (params.get("granularidad") as Granularity | null) ?? "day";
  const until = params.get("hasta") ?? today();
  const start = new Date(`${until}T00:00:00`);
  start.setDate(start.getDate() - (SPAN[granularity] - 1));
  const from = start.toISOString().slice(0, 10);
  const range = { from: dayRange(from).from, to: dayRange(until).to };
  const scope = line ? `line:${line}` : plantId ? `plant:${plantId}` : "";
  return { line, granularity, until, range, scope };
}

/** Tablero OEE: disponibilidad × rendimiento × calidad, con la fórmula y la fuente de cada dato. */
export function OeePage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const q = useOeeQuery(params, plant.id);
  const { tick, done, view: notice } = useNotice();
  const [recalc, setRecalc] = useState(false);
  const [result, setResult] = useState<RecalcResult | null>(null);
  const query = new URLSearchParams({ scope: q.scope, granularity: q.granularity, from: q.range.from, to: q.range.to });
  const report = useApi<OeeReport>(caps.view_oee && q.scope ? `/oee/?${query.toString()}` : null, tick);
  const layout = { route: "/oee" as const, title: "OEE", description: "Disponibilidad × rendimiento × calidad por línea o planta, con la fórmula y las fuentes a la vista." };
  if (!caps.view_oee) return <DowntimeLayout {...layout}><NoAccess /></DowntimeLayout>;
  const data = report.data;
  return (
    <DowntimeLayout {...layout} actions={caps.recalculate_oee && <Button type="button" onClick={() => setRecalc(true)}><Calculator size={16} aria-hidden="true" />Guardar snapshot</Button>}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <F label="Línea" span={6}>
          <Picker id="oee-line" path={plant.id ? `/lines/?plant=${plant.id}&is_active=true&ordering=code` : null} value={q.line} onChange={(id) => updateParams({ linea: id })} empty="Toda la planta" searchLabel="Buscar línea" />
        </F>
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Agrupar por</span>
          <Select value={q.granularity} onChange={(e) => updateParams({ granularidad: e.target.value })}>
            {(Object.keys(GRANULARITY_LABEL) as Granularity[]).map((g) => <option key={g} value={g}>{GRANULARITY_LABEL[g]}</option>)}
          </Select></label>
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Hasta</span>
          <TextInput type="date" value={q.until} onChange={(e) => updateParams({ hasta: e.target.value || null })} /></label>
      </div>
      {result && <RecalcSummary result={result} onClose={() => setResult(null)} />}
      {report.error ? <ApiErrorView error={report.error} onRetry={report.reload} /> : !data ? <StateView state="loading" title="Calculando OEE" /> : (
        <div className="space-y-6">
          {data.totals.provisional && <Note tone="warning">Resultado provisional: hay paros abiertos o turnos que todavía no terminan.</Note>}
          {data.totals.missing_rates.length > 0 && <Note tone="warning">Hay productos sin velocidad ideal ni capacidad nominal compatible: el rendimiento queda N/A.</Note>}
          <Kpis figures={data.totals} />
          <Breakdown figures={data.totals} />
          <section>
            <h2 className="text-lg font-semibold text-heading">Por {GRANULARITY_LABEL[data.granularity].toLowerCase()}</h2>
            {data.periods.length === 0 ? <div className="mt-3"><StateView state="empty" title="Sin periodos" description="No hay turnos planificados en el rango." /></div> : (
              <div className="mt-3">
                <Table caption="OEE por periodo" head={["Periodo", "Planificado", "Paros no planificados", "Disponibilidad", "Rendimiento", "Calidad", "OEE"]} min="52rem">
                  {data.periods.map((p) => (
                    <tr key={p.key} className="border-t border-line">
                      <td className={cell}><span className="font-technical">{p.key}</span>{p.provisional && <div><StatusBadge tone="warning">Provisional</StatusBadge></div>}</td>
                      <td className={num}>{duration(p.planned_seconds)}</td>
                      <td className={num}>{duration(p.unplanned_seconds)}</td>
                      <td className={num}>{pct(p.availability)}</td>
                      <td className={num}>{pct(p.performance)}{p.performance_over_100 && " ⚠"}</td>
                      <td className={num}>{pct(p.quality)}</td>
                      <td className={`${num} font-semibold`}>{pct(p.oee)}</td>
                    </tr>
                  ))}
                </Table>
              </div>
            )}
          </section>
          <Formula report={data} />
        </div>
      )}
      {recalc && data && (
        <RecalcDialog
          scope={q.scope}
          granularity={q.granularity}
          range={q.range}
          onClose={() => setRecalc(false)}
          onDone={(r) => { setRecalc(false); setResult(r); done(`${r.results.length} snapshot(s) guardado(s).`); }}
        />
      )}
    </DowntimeLayout>
  );
}

function Kpis({ figures }: { figures: OeeFigures }) {
  const items: [string, string | null, string][] = [
    ["OEE", figures.oee, "Disponibilidad × rendimiento × calidad"],
    ["Disponibilidad", figures.availability, "Marcha ÷ planificado"],
    ["Rendimiento", figures.performance, "Tiempo ideal ÷ marcha"],
    ["Calidad", figures.quality, "Buena ÷ total"],
  ];
  return (
    <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {items.map(([label, value, hint]) => (
        <div key={label} className="rounded-2xl border border-line bg-surface p-4">
          <dt className="text-sm font-medium text-muted">{label}</dt>
          <dd className="mt-1 text-3xl font-bold tabular-nums text-heading">{pct(value)}</dd>
          <dd className="mt-1 text-xs text-muted">{hint}</dd>
          {label === "Rendimiento" && figures.performance_over_100 && <dd className="mt-2"><StatusBadge tone="warning">Mayor a 100 %: revisa la velocidad ideal</StatusBadge></dd>}
        </div>
      ))}
    </dl>
  );
}

function Breakdown({ figures }: { figures: OeeFigures }) {
  const rows: [string, string][] = [
    ["Tiempo de turnos (sin descansos)", duration(figures.scheduled_seconds)],
    ["Paros planificados", duration(figures.planned_stop_seconds)],
    ["Tiempo planificado", duration(figures.planned_seconds)],
    ["Paros no planificados", duration(figures.unplanned_seconds)],
    ["Tiempo de marcha", duration(figures.run_seconds)],
    ["Tiempo ideal de la producción", duration(Math.round(Number(figures.ideal_seconds)))],
    ["Cantidad total", qty(figures.total_qty)],
    ["Cantidad buena", qty(figures.good_qty)],
    ["Rechazo", qty(figures.rejected_qty)],
    ["Reproceso (no cuenta como bueno)", qty(figures.rework_qty)],
  ];
  return (
    <section className="rounded-2xl border border-line bg-surface p-4">
      <h2 className="text-lg font-semibold text-heading">Cómo se llega al resultado</h2>
      <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
        {rows.map(([label, value]) => (
          <div key={label} className="flex justify-between gap-4 border-b border-line py-1"><dt className="text-muted">{label}</dt><dd className="tabular-nums font-medium text-fg">{value}</dd></div>
        ))}
      </dl>
    </section>
  );
}

function Formula({ report }: { report: OeeReport }) {
  const { version, ...steps } = report.formula;
  return (
    <section className="rounded-2xl border border-line bg-surface p-4 text-sm">
      <h2 className="flex items-center gap-2 text-lg font-semibold text-heading"><Info size={18} aria-hidden="true" />Fórmula {version} y fuentes</h2>
      <ul className="mt-3 space-y-1">
        {Object.entries(steps).map(([key, text]) => <li key={key}><span className="font-technical text-muted">{key}</span> = {text}</li>)}
      </ul>
      <ul className="mt-3 space-y-1 text-muted">
        {Object.entries(report.sources).map(([key, text]) => <li key={key}>{text}</li>)}
        <li>Calendario versión {report.calendar_version} · zona horaria {report.timezone}. Una división por cero se muestra N/A.</li>
      </ul>
    </section>
  );
}

function RecalcDialog({ scope, granularity, range, onClose, onDone }: {
  scope: string; granularity: Granularity; range: { from: string; to: string }; onClose: () => void; onDone: (r: RecalcResult) => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <ActionDialog<RecalcResult>
      title="Guardar snapshot OEE"
      description="Guarda el resultado de cada periodo con la versión de la fórmula, el calendario y un hash de los datos. El snapshot anterior se conserva."
      submitLabel="Guardar"
      path="/oee/recalculate/"
      body={() => ({ scope, granularity, from: range.from, to: range.to, reason: reason.trim() })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => <F label="Motivo" hint="Mínimo 10 caracteres." error={fieldError(fields, "reason")} span={6} required><TextInput value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></F>}
    </ActionDialog>
  );
}

function RecalcSummary({ result, onClose }: { result: RecalcResult; onClose: () => void }) {
  return (
    <section className="mb-5 rounded-2xl border border-line bg-surface p-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-heading">Antes y después</h2>
        <Button type="button" variant="secondary" onClick={onClose}>Cerrar</Button>
      </div>
      <Table caption="Snapshots guardados" head={["Periodo", "OEE antes", "OEE después", "Datos"]} min="36rem">
        {result.results.map(({ after, before, changed }) => (
          <tr key={after.id} className="border-t border-line">
            <td className={cell}><span className="font-technical">{after.period_key}</span></td>
            <td className={num}>{before ? pct(before.oee) : "Primer cálculo"}</td>
            <td className={`${num} font-semibold`}>{pct(after.oee)}</td>
            <td className={cell}>{changed ? <StatusBadge tone="info">Cambiaron</StatusBadge> : <StatusBadge tone="neutral">Sin cambios</StatusBadge>}</td>
          </tr>
        ))}
      </Table>
    </section>
  );
}

// --- Snapshots ------------------------------------------------------------------------------------

export function SnapshotsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const current = params.get("vigentes") ?? "true";
  const page = params.get("page") ?? "1";
  const list = useApi<Page<OeeSnapshot>>(caps.view_oee && plant.id ? `/oee-snapshots/?plant=${plant.id}&page=${page}${current ? `&current=${current}` : ""}` : null);
  const layout = { route: "/oee/snapshots" as const, title: "Snapshots OEE", description: "Resultados guardados: inmutables, con versión de fórmula y calendario y un hash de los datos de entrada." };
  if (!caps.view_oee) return <DowntimeLayout {...layout}><NoAccess /></DowntimeLayout>;
  return (
    <DowntimeLayout {...layout}>
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Mostrar</span>
          <Select value={current} onChange={(e) => updateParams({ vigentes: e.target.value || null, page: null })}>
            <option value="true">Solo vigentes</option><option value="">Todos, incluidos los reemplazados</option>
          </Select></label>
      </div>
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" title="Cargando snapshots" /> : list.data.results.length === 0 ? (
        <StateView state="empty" title="Sin snapshots" description="Guarda uno desde el tablero OEE." />
      ) : (
        <Table caption="Snapshots OEE" head={["Periodo", "Alcance", "OEE", "Fórmula", "Guardado", "Motivo"]} min="56rem">
          {list.data.results.map((s) => (
            <tr key={s.id} className="border-t border-line">
              <td className={cell}><span className="font-technical">{s.period_key}</span>{s.superseded && <div><StatusBadge tone="neutral">Reemplazado</StatusBadge></div>}</td>
              <td className={cell}>{s.line ? `Línea ${s.line.code}` : "Planta"}</td>
              <td className={`${num} font-semibold`}>{pct(s.oee)}</td>
              <td className={cell}>{s.formula_version} · cal. v{s.calendar_version}<div className="font-technical text-xs text-muted" title={s.inputs_hash}>{s.inputs_hash.slice(0, 12)}</div></td>
              <td className={cell}>{formatTime(s.created_at)}<div className="text-xs text-muted">{s.created_by?.display_name ?? ""}</div></td>
              <td className={cell}>{s.reason}</td>
            </tr>
          ))}
        </Table>
      )}
    </DowntimeLayout>
  );
}

// --- Velocidades ideales --------------------------------------------------------------------------

export function RatesPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const [creating, setCreating] = useState(false);
  const allowed = caps.view_oee || caps.manage_ideal_rates;
  const list = useApi<Page<IdealRate>>(allowed && plant.id ? `/ideal-rates/?plant=${plant.id}&page_size=200` : null, tick);
  const layout = { route: "/oee/velocidades" as const, title: "Velocidades ideales", description: "Unidades por hora por línea y producto. Sin velocidad se usa la capacidad nominal de la línea si su unidad coincide." };
  if (!allowed) return <DowntimeLayout {...layout}><NoAccess /></DowntimeLayout>;
  return (
    <DowntimeLayout {...layout} actions={caps.manage_ideal_rates && <Button type="button" onClick={() => setCreating(true)}><Plus size={16} aria-hidden="true" />Nueva velocidad</Button>}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2"><PlantSelect value={plant.id} plants={plant.plants} /></div>
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" title="Cargando velocidades" /> : list.data.results.length === 0 ? (
        <StateView state="empty" title="Sin velocidades ideales" description="Sin velocidad ni capacidad nominal compatible, el rendimiento queda N/A." />
      ) : (
        <Table caption="Velocidades ideales" head={["Línea", "Producto", "Velocidad", "Vigencia", "Motivo"]} min="52rem">
          {list.data.results.map((r) => (
            <tr key={r.id} className="border-t border-line">
              <td className={cell}><span className="font-technical font-semibold">{r.line.code}</span></td>
              <td className={cell}>{r.product.code} · {r.product.name}</td>
              <td className={num}>{qty(r.rate_per_hour)} {r.uom.code}/h</td>
              <td className={cell}>{formatTime(r.effective_from)} → {r.effective_to ? formatTime(r.effective_to) : "vigente"}</td>
              <td className={cell}>{r.reason}</td>
            </tr>
          ))}
        </Table>
      )}
      {creating && <RateDialog plant={plant.id} company={plant.company} onClose={() => setCreating(false)} onDone={() => { setCreating(false); done("Velocidad guardada; la anterior queda cerrada en el historial."); }} />}
    </DowntimeLayout>
  );
}

function RateDialog({ plant, company, onClose, onDone }: { plant: string; company: string; onClose: () => void; onDone: () => void }) {
  const [line, setLine] = useState("");
  const [product, setProduct] = useState("");
  const [rate, setRate] = useState("");
  const [uom, setUom] = useState("");
  const [from, setFrom] = useState(localInput(new Date()));
  const [reason, setReason] = useState("");
  return (
    <ActionDialog<IdealRate>
      title="Nueva velocidad ideal"
      description="Si ya hay una vigente para la línea y el producto, se cierra donde empieza esta. Cambiarla exige motivo."
      submitLabel="Guardar"
      path="/ideal-rates/"
      body={() => ({ line, product, rate_per_hour: decimalText(rate), uom, effective_from: toIso(from), ...(reason.trim() ? { reason: reason.trim() } : {}) })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Línea" error={fieldError(fields, "line")} span={3} required>
            <Picker id="rate-line" path={plant ? `/lines/?plant=${plant}&is_active=true&ordering=code` : null} value={line} onChange={(id) => setLine(id)} empty="Elige la línea" searchLabel="Buscar línea" />
          </F>
          <F label="Producto" error={fieldError(fields, "product")} span={3} required>
            <Picker id="rate-product" path={company ? `/catalog/products/?company=${company}` : null} value={product} onChange={(id) => setProduct(id)} empty="Elige el producto" searchLabel="Buscar producto" />
          </F>
          <F label="Unidades por hora" error={fieldError(fields, "rate_per_hour")} span={3} required><TextInput inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} /></F>
          <F label="Unidad" error={fieldError(fields, "uom")} span={3} required>
            <Picker id="rate-uom" path="/catalog/units/?is_active=true" value={uom} onChange={(id) => setUom(id)} empty="Elige la unidad" searchLabel="Buscar unidad" />
          </F>
          <F label="Vigente desde" error={fieldError(fields, "effective_from")} span={3}><TextInput type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)} /></F>
          <F label="Motivo" error={fieldError(fields, "reason")} span={3}><TextInput value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}
