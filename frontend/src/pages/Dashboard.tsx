import { Activity, AlertTriangle, Clock3, FlaskConical, Gauge, Info, Layers, PackageCheck, PauseCircle, PlayCircle, Plus, RefreshCw, WifiOff } from "lucide-react";
import { batchSummary, hourlyKg, lines, metrics, orders, runningBatches, type OrderStatus, type Tone } from "../data/mock";
import { StatusBadge, toneBar, toneSoft, toneText } from "../components/StatusBadge";
import { href } from "../router";
import { useBackendStatus } from "../system/BackendStatusProvider";
import { PlantContextCard } from "../org/PlantContextCard";

const icons = { package: PackageCheck, gauge: Gauge, activity: Activity, alert: AlertTriangle };
const orderTone: Record<OrderStatus, Tone> = { "En proceso": "accent", "Por liberar": "info", Programada: "neutral", Detenida: "danger" };
const kg = new Intl.NumberFormat("es-CO");

function ProductionChart() {
  const max = Math.max(...hourlyKg);
  const now = new Date();
  const hours = hourlyKg.map((_, index) => {
    const date = new Date(now.getTime() - (hourlyKg.length - 1 - index) * 3_600_000);
    return `${String(date.getHours()).padStart(2, "0")}h`;
  });
  return (
    <figure className="m-0 px-4 pb-5 pt-6 sm:px-6">
      <div className="flex h-56 items-end gap-1.5 sm:h-64 sm:gap-2" aria-hidden="true">
        {hourlyKg.map((value, index) => (
          <div key={index} className="group relative flex h-full flex-1 items-end">
            <div className="w-full rounded-t bg-accent/70 transition-colors group-hover:bg-accent" style={{ height: `${(value / max) * 100}%` }} />
            <span className="pointer-events-none absolute -top-7 left-1/2 hidden -translate-x-1/2 whitespace-nowrap rounded bg-heading px-1.5 py-0.5 text-[11px] font-semibold text-canvas group-hover:block">
              {kg.format(value)} kg
            </span>
          </div>
        ))}
      </div>
      <div className="mt-2 flex gap-1.5 text-[11px] text-muted sm:gap-2" aria-hidden="true">
        {hours.map((hour, index) => (
          <span key={index} className={`flex-1 text-center ${index % 2 ? "max-sm:invisible" : ""}`}>{hour}</span>
        ))}
      </div>
      <figcaption className="sr-only">Producción por hora en las últimas 12 horas.</figcaption>
      <table className="sr-only">
        <thead><tr><th>Hora</th><th>Kilogramos</th></tr></thead>
        <tbody>{hourlyKg.map((value, index) => <tr key={index}><td>{hours[index]}</td><td>{kg.format(value)}</td></tr>)}</tbody>
      </table>
    </figure>
  );
}

function BatchPanel() {
  const { processed, planned, blocked, avgCycleMin, targetCycleMin } = batchSummary;
  const pct = Math.round((processed / planned) * 100);
  const running = runningBatches.length;
  const pending = planned - processed - running;
  const slow = avgCycleMin > targetCycleMin;
  const tiles: { label: string; value: string; hint: string; tone: Tone; icon: typeof Layers }[] = [
    { label: "Habilitados", value: String(running), hint: "ejecutándose ahora", tone: "accent", icon: PlayCircle },
    { label: "En espera", value: String(blocked), hint: "falta material o aprobación", tone: blocked ? "warning" : "neutral", icon: PauseCircle },
    { label: "Ciclo promedio", value: `${avgCycleMin} min`, hint: `meta ${targetCycleMin} min`, tone: slow ? "warning" : "success", icon: Clock3 },
  ];
  return (
    <section className="mt-6 rounded-2xl border border-line bg-card shadow-sm" aria-labelledby="batch-title">
      <div className="grid gap-6 p-5 sm:p-6 lg:grid-cols-[minmax(0,17rem)_minmax(0,1fr)]">
        <div>
          <div className="flex items-center gap-2">
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-accent-soft text-accent-text" aria-hidden="true"><Layers size={19} /></span>
            <h2 id="batch-title" className="font-semibold text-heading">Batches del turno</h2>
          </div>
          <p className="mt-4"><b className="text-4xl text-heading tabular-nums">{processed}</b> <span className="text-sm text-muted">de {planned} procesados</span></p>
          <div className="mt-3 h-2.5 rounded-full bg-subtle" role="progressbar" aria-label="Batches procesados" aria-valuenow={processed} aria-valuemin={0} aria-valuemax={planned}>
            <div className="h-full rounded-full bg-accent" style={{ width: `${pct}%` }} />
          </div>
          <p className="mt-2 text-xs text-muted">{pct}% del plan · {pending} pendientes</p>
        </div>

        <div className="min-w-0 space-y-5">
          <ul className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-3">
            {tiles.map(({ label, value, hint, tone, icon: Icon }) => (
              <li key={label} className="rounded-xl border border-line p-3.5">
                <p className="flex items-center gap-1.5 text-xs font-medium text-muted"><Icon size={14} className={toneText[tone]} aria-hidden="true" />{label}</p>
                <p className="mt-1.5 text-2xl font-bold text-heading tabular-nums">{value}</p>
                <p className={`mt-0.5 text-xs ${tone === "warning" ? "text-warning" : "text-muted"}`}>{hint}</p>
              </li>
            ))}
          </ul>
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Batches habilitados</h3>
            <ul className="mt-2 divide-y divide-line rounded-xl border border-line">
              {runningBatches.map((b) => (
                <li key={b.order} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:gap-4">
                  <div className="flex min-w-0 items-center gap-3 sm:w-72">
                    <FlaskConical size={18} className="shrink-0 text-accent-text" aria-hidden="true" />
                    <div className="min-w-0">
                      <p className="text-sm font-semibold text-heading">Batch {b.of}</p>
                      <p className="truncate text-xs text-muted"><span className="font-technical">{b.order}</span> · {b.line}</p>
                    </div>
                  </div>
                  <div className="flex flex-1 items-center gap-3">
                    <ol className="flex flex-1 gap-1" aria-label={`Paso ${b.stepIndex} de ${b.steps}: ${b.step}`}>
                      {Array.from({ length: b.steps }, (_, i) => (
                        <li key={i} className={`h-1.5 flex-1 rounded-full ${i < b.stepIndex - 1 ? "bg-accent" : i === b.stepIndex - 1 ? "bg-energy" : "bg-subtle"}`} />
                      ))}
                    </ol>
                    <span className="w-28 shrink-0 text-right text-xs font-medium text-fg">{b.step} <span className="text-muted">{b.stepIndex}/{b.steps}</span></span>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}

const clock = new Intl.DateTimeFormat("es-CO", { timeStyle: "short", timeZone: "America/Bogota" });

/** Aviso de servidor degradado: los datos visibles pueden estar desactualizados. */
function DegradedBanner() {
  const { state, lastOkAt, checking, check } = useBackendStatus();
  if (state !== "disconnected" && state !== "error") return null;
  const offline = state === "disconnected";
  return (
    <div role="alert" className={`mb-6 flex flex-col gap-3 rounded-2xl border px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between ${offline ? "border-warning/40 bg-warning-soft text-warning" : "border-danger/40 bg-danger-soft text-danger"}`}>
      <p className="flex items-start gap-2.5 text-sm font-medium">
        {offline ? <WifiOff size={18} className="mt-px shrink-0" aria-hidden="true" /> : <AlertTriangle size={18} className="mt-px shrink-0" aria-hidden="true" />}
        <span>
          <b>{offline ? "Sin conexión con el servidor." : "El servidor no está disponible por completo."}</b>{" "}
          La información puede estar desactualizada{lastOkAt ? ` (última respuesta correcta a las ${clock.format(lastOkAt)})` : ""}.
        </span>
      </p>
      <button type="button" onClick={() => void check()} disabled={checking} className="ig-touch inline-flex min-h-11 shrink-0 items-center justify-center gap-2 rounded-xl border border-current px-4 text-sm font-semibold disabled:opacity-60">
        <RefreshCw size={16} className={checking ? "animate-spin" : ""} aria-hidden="true" />{checking ? "Verificando…" : "Reintentar"}
      </button>
    </div>
  );
}

export function Dashboard() {
  return (
    <>
      <DegradedBanner />
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="text-sm font-semibold text-accent-text">Centro de operaciones</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-heading sm:text-3xl">Resumen de planta</h1>
          <p className="mt-2 text-sm text-muted">Estado operativo consolidado del turno actual.</p>
          <p className="mt-2 inline-flex items-center gap-1.5 rounded-lg bg-info-soft px-2.5 py-1 text-xs font-semibold text-info">
            <Info size={14} aria-hidden="true" />Datos de demostración: los indicadores se conectarán a la API en sprints posteriores.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <p className="flex items-center gap-2 rounded-xl border border-success/30 bg-success-soft px-4 py-2.5 text-sm font-semibold text-success" role="status">
            <span className="h-2.5 w-2.5 rounded-full bg-success" aria-hidden="true" />HMI Lite conectado
          </p>
          <a href={href("/ordenes/nueva")} className="ig-touch inline-flex min-h-11 flex-1 items-center justify-center gap-2 rounded-xl bg-accent px-4 text-sm font-semibold text-on-accent hover:bg-accent-hover sm:flex-none">
            <Plus size={18} aria-hidden="true" />Nueva orden
          </a>
        </div>
      </div>

      <PlantContextCard />

      <section className="mt-6 grid gap-4 sm:mt-7 sm:grid-cols-2 xl:grid-cols-4" aria-label="Indicadores del turno">
        {metrics.map(({ label, value, unit, delta, deltaTone, tone, icon }) => {
          const Icon = icons[icon];
          return (
            <article key={label} className="rounded-2xl border border-line bg-card p-5 shadow-sm">
              <div className="flex justify-between gap-3">
                <div>
                  <h2 className="text-sm font-medium text-muted">{label}</h2>
                  <p className="mt-3"><b className="text-3xl text-heading">{value}</b> <span className="text-sm text-muted">{unit}</span></p>
                </div>
                <span className={`grid h-11 w-11 shrink-0 place-items-center rounded-xl ${toneSoft[tone]} ${toneText[tone]}`} aria-hidden="true"><Icon size={22} /></span>
              </div>
              <p className="mt-4 text-xs text-muted"><b className={toneText[deltaTone]}>{delta}</b> frente al turno anterior</p>
            </article>
          );
        })}
      </section>

      <BatchPanel />

      <div className="mt-6 grid gap-6 xl:grid-cols-[1.45fr_.75fr]">
        <section className="rounded-2xl border border-line bg-card shadow-sm" aria-labelledby="chart-title">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-5 py-5 sm:px-6">
            <div>
              <h2 id="chart-title" className="font-semibold text-heading">Avance de producción</h2>
              <p className="mt-1 text-xs text-muted">Últimas 12 horas · kg por hora</p>
            </div>
            <a href={href("/produccion")} className="ig-touch inline-flex min-h-9 items-center rounded-lg border border-line-strong px-3 text-xs font-semibold text-fg hover:bg-subtle">Ver detalle</a>
          </div>
          <ProductionChart />
        </section>

        <section className="rounded-2xl border border-line bg-card p-5 shadow-sm sm:p-6" aria-labelledby="lines-title">
          <div className="flex justify-between">
            <div>
              <h2 id="lines-title" className="font-semibold text-heading">Estado de líneas</h2>
              <p className="mt-1 text-xs text-muted">Actualización en tiempo real</p>
            </div>
            <Activity className="text-accent-text" size={20} aria-hidden="true" />
          </div>
          <ul className="mt-6 space-y-5">
            {lines.map((line) => (
              <li key={line.name}>
                <div className="flex items-center justify-between gap-3 text-sm">
                  <b className="text-fg">{line.name}</b>
                  <StatusBadge tone={line.tone}>{line.state}</StatusBadge>
                </div>
                <div className="mt-2 h-2 rounded-full bg-subtle" role="progressbar" aria-label={`Rendimiento ${line.name}`} aria-valuenow={line.value} aria-valuemin={0} aria-valuemax={100}>
                  <div className={`h-full rounded-full ${toneBar[line.tone]}`} style={{ width: `${line.value}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <section className="mt-6 overflow-hidden rounded-2xl border border-line bg-card shadow-sm" aria-labelledby="orders-title">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-5 sm:px-6">
          <div>
            <h2 id="orders-title" className="font-semibold text-heading">Órdenes del turno</h2>
            <p className="mt-1 text-xs text-muted">Seguimiento de ejecución y liberación</p>
          </div>
          <a href={href("/ordenes")} className="ig-touch inline-flex min-h-11 items-center rounded-xl border border-line-strong px-4 text-sm font-semibold text-fg hover:bg-subtle">Ver órdenes</a>
        </div>

        {/* Móvil: tarjetas. Desde 768 px: tabla. */}
        <ul className="divide-y divide-line md:hidden">
          {orders.map((order) => (
            <li key={order.code} className="space-y-2 px-5 py-4">
              <div className="flex items-center justify-between gap-3">
                <span className="font-technical text-xs font-semibold text-heading">{order.code}</span>
                <StatusBadge tone={orderTone[order.status]}>{order.status}</StatusBadge>
              </div>
              <p className="text-sm font-medium text-fg">{order.product} <span className="font-normal text-muted">· {order.line} · batch {order.batches[0]} de {order.batches[1]}</span></p>
              <div className="flex items-center gap-3">
                <div className="h-2 flex-1 rounded-full bg-subtle"><div className="h-full rounded-full bg-accent" style={{ width: `${order.progress}%` }} /></div>
                <small className="w-10 text-right tabular-nums text-muted">{order.progress}%</small>
              </div>
            </li>
          ))}
        </ul>
        <div className="hidden overflow-x-auto md:block">
          <table className="w-full text-left text-sm">
            <thead className="bg-subtle text-xs text-muted">
              <tr>{["Orden", "Producto", "Línea", "Batches", "Avance", "Estado"].map((x) => <th key={x} scope="col" className="px-6 py-3 font-semibold">{x}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-line">
              {orders.map((order) => (
                <tr key={order.code} className="hover:bg-subtle/60">
                  <td className="px-6 py-4 font-technical text-xs font-semibold text-heading">{order.code}</td>
                  <td className="px-6 py-4 font-medium text-fg">{order.product}</td>
                  <td className="px-6 py-4 text-muted">{order.line}</td>
                  <td className="px-6 py-4 tabular-nums text-fg">{order.batches[0]} <span className="text-muted">de {order.batches[1]}</span></td>
                  <td className="px-6 py-4">
                    <div className="flex items-center gap-3">
                      <div className="h-2 w-24 rounded-full bg-subtle"><div className="h-full rounded-full bg-accent" style={{ width: `${order.progress}%` }} /></div>
                      <small className="tabular-nums text-muted">{order.progress}%</small>
                    </div>
                  </td>
                  <td className="px-6 py-4"><StatusBadge tone={orderTone[order.status]}>{order.status}</StatusBadge></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
