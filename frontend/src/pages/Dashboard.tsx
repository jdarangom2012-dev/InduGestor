import { AlertTriangle, BarChart3, FileSpreadsheet, Plus, RefreshCw, WifiOff } from "lucide-react";
import { useAuth } from "../auth/AuthProvider";
import { StateView } from "../components/StateView";
import { href } from "../router";
import { useBackendStatus } from "../system/BackendStatusProvider";
import { useOrgContext } from "../org/OrgContext";
import { PlantContextCard } from "../org/PlantContextCard";
import { NO_CAPS } from "./security/common";
import { DashboardView } from "./reporting/Boards";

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

/** Resumen: el tablero de la planta activa con datos reales (hoy, zona horaria de la planta). */
export function Dashboard() {
  const caps = useAuth().user?.capabilities ?? NO_CAPS;
  const { plant } = useOrgContext();
  const empty = new URLSearchParams();
  return (
    <>
      <DegradedBanner />
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="text-sm font-semibold text-accent-text">Centro de operaciones</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-heading sm:text-3xl">Resumen de planta</h1>
          <p className="mt-2 text-sm text-muted">Indicadores de hoy en la planta activa, calculados con los registros del MES.</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {caps.view_dashboards && (
            <a href={href("/tableros")} className="ig-touch inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-line-strong px-4 text-sm font-semibold text-fg hover:bg-subtle">
              <BarChart3 size={18} aria-hidden="true" />Tableros
            </a>
          )}
          {caps.run_reports && (
            <a href={href("/reportes")} className="ig-touch inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-line-strong px-4 text-sm font-semibold text-fg hover:bg-subtle">
              <FileSpreadsheet size={18} aria-hidden="true" />Reportes
            </a>
          )}
          <a href={href("/ordenes/nueva")} className="ig-touch inline-flex min-h-11 flex-1 items-center justify-center gap-2 rounded-xl bg-accent px-4 text-sm font-semibold text-on-accent hover:bg-accent-hover sm:flex-none">
            <Plus size={18} aria-hidden="true" />Nueva orden
          </a>
        </div>
      </div>

      <PlantContextCard />

      <div className="mt-6">
        {!caps.view_dashboards ? (
          <StateView state="forbidden" title="Sin indicadores" description="Tu rol no incluye tableros. Usa el menú para ir a tus tareas." />
        ) : !plant ? (
          <StateView state="empty" title="Elige una planta" description="Selecciona la planta activa en el menú para ver sus indicadores." />
        ) : (
          <DashboardView key={plant.id} type="plant" params={empty} compact fixed={{ plant: plant.id, period: "today" }} />
        )}
      </div>
    </>
  );
}
