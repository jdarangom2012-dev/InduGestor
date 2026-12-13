import type { ReactNode } from "react";
import { Activity, Database, Server } from "lucide-react";
import { StateView, type ViewState } from "../components/StateView";
import { connectionLabels } from "../components/ConnectionStatus";
import { useBackendStatus, type Readiness } from "../system/BackendStatusProvider";

const time = new Intl.DateTimeFormat("es-CO", { dateStyle: "medium", timeStyle: "medium", timeZone: "America/Bogota" });
const fmt = (date: Date | null) => (date ? `${time.format(date)} (Bogotá)` : "Sin datos");

const readinessText: Record<Readiness, string> = {
  ready: "Disponible",
  unavailable: "No disponible",
  restricted: "Solo desde la red interna",
  unknown: "Sin datos",
};

const catalog: { state: ViewState; label: string }[] = [
  { state: "loading", label: "Cargando" },
  { state: "empty", label: "Vacío" },
  { state: "offline", label: "Sin conexión" },
  { state: "forbidden", label: "Sin permiso" },
  { state: "error", label: "Error inesperado" },
  { state: "stale", label: "Datos obsoletos" },
];

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 py-3 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="m-0 text-sm font-medium text-fg sm:text-right">{children}</dd>
    </div>
  );
}

/** Página técnica: estado de Django y PostgreSQL vistos a través de la API, y catálogo de estados visuales. */
export function SystemStatus() {
  const { state, readiness, meta, checkedAt, lastOkAt, correlationId, checking, check } = useBackendStatus();
  const { label, icon: Icon, styles } = connectionLabels[state];

  return (
    <>
      <p className="text-sm font-semibold text-accent-text">Página técnica</p>
      <h1 className="mt-1 text-2xl font-bold tracking-tight text-heading sm:text-3xl">Estado del sistema</h1>
      <p className="mt-2 text-sm text-muted">Conexión del navegador con el servidor InduGestor. Se verifica cada 30 segundos.</p>

      <div className="mt-6 grid gap-6 xl:grid-cols-[1fr_1fr]">
        <section className="rounded-2xl border border-line bg-card p-5 shadow-sm sm:p-6" aria-labelledby="conn-title">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="conn-title" className="flex items-center gap-2 font-semibold text-heading"><Server size={19} aria-hidden="true" />Servidor</h2>
            <span className={`inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-sm font-semibold ${styles}`}>
              <Icon size={16} className={state === "checking" ? "animate-spin" : ""} aria-hidden="true" />{label}
            </span>
          </div>
          <dl className="mt-4 divide-y divide-line">
            <Row label="Proceso Django (/health/)">{state === "connected" || state === "error" ? "Responde" : state === "checking" ? "Verificando…" : "Sin respuesta"}</Row>
            <Row label="PostgreSQL (/ready/)">
              <span className="inline-flex items-center gap-1.5"><Database size={15} aria-hidden="true" />{readinessText[readiness]}</span>
            </Row>
            <Row label="Última verificación">{fmt(checkedAt)}</Row>
            <Row label="Última respuesta correcta">{fmt(lastOkAt)}</Row>
            {correlationId && <Row label="Código de seguimiento"><code className="font-technical text-xs">{correlationId}</code></Row>}
          </dl>
          <button
            type="button"
            onClick={() => void check()}
            disabled={checking}
            className="ig-touch mt-4 inline-flex min-h-11 items-center gap-2 rounded-xl border border-line-strong px-4 text-sm font-semibold text-fg hover:bg-subtle disabled:opacity-60"
          >
            <Activity size={17} aria-hidden="true" />{checking ? "Verificando…" : "Verificar ahora"}
          </button>
        </section>

        <section className="rounded-2xl border border-line bg-card p-5 shadow-sm sm:p-6" aria-labelledby="meta-title">
          <h2 id="meta-title" className="font-semibold text-heading">Versión desplegada (/meta/)</h2>
          {meta ? (
            <dl className="mt-4 divide-y divide-line">
              <Row label="Servicio">{meta.service}</Row>
              <Row label="Versión">{meta.version}</Row>
              <Row label="API">{meta.api_version}</Row>
              <Row label="Entorno">{meta.environment}</Row>
              <Row label="Zona horaria">{meta.time_zone}</Row>
              <Row label="Compilación"><code className="font-technical text-xs">{meta.build}</code></Row>
            </dl>
          ) : (
            <div className="mt-4">
              <StateView
                compact
                state={state === "checking" ? "loading" : state === "disconnected" ? "offline" : "forbidden"}
                description={state === "connected" ? "Los metadatos solo están disponibles desde la red interna en este entorno." : undefined}
              />
            </div>
          )}
        </section>
      </div>

      <section className="mt-6" aria-labelledby="catalog-title">
        <h2 id="catalog-title" className="font-semibold text-heading">Catálogo de estados visuales</h2>
        <p className="mt-1 text-xs text-muted">Referencia de los estados que usan todas las pantallas del MES.</p>
        <ul className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {catalog.map(({ state: example, label: name }) => (
            <li key={example}>
              <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">{name}</p>
              <StateView compact live={false} state={example} correlationId={example === "error" ? "ejemplo-0000" : undefined} />
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
