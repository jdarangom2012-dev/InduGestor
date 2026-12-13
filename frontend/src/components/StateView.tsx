import type { ReactNode } from "react";
import { AlertOctagon, Clock3, Inbox, Loader2, Lock, RefreshCw, WifiOff, type LucideIcon } from "lucide-react";

/** Estados obligatorios del sistema visual: siempre texto + icono + color. */
export type ViewState = "loading" | "empty" | "offline" | "forbidden" | "error" | "stale";

const presets: Record<ViewState, { icon: LucideIcon; title: string; description: string; tone: string; role: "status" | "alert" }> = {
  loading: { icon: Loader2, title: "Cargando", description: "Estamos consultando la información.", tone: "text-accent-text", role: "status" },
  empty: { icon: Inbox, title: "Sin registros", description: "No hay información para mostrar con los filtros actuales.", tone: "text-muted", role: "status" },
  offline: { icon: WifiOff, title: "Sin conexión con el servidor", description: "No pudimos comunicarnos con InduGestor. Revisa la red o que el servidor esté en marcha.", tone: "text-warning", role: "alert" },
  forbidden: { icon: Lock, title: "Sin permiso", description: "Tu usuario no tiene permiso para ver esta información. Solicítalo a un administrador.", tone: "text-info", role: "alert" },
  error: { icon: AlertOctagon, title: "Ocurrió un error inesperado", description: "El servidor tuvo un problema. Inténtalo de nuevo; si continúa, comparte el código de seguimiento con soporte.", tone: "text-danger", role: "alert" },
  stale: { icon: Clock3, title: "Datos posiblemente desactualizados", description: "Se muestra la última información recibida; no se ha podido actualizar.", tone: "text-warning", role: "status" },
};

type Props = {
  state: ViewState;
  title?: string;
  description?: ReactNode;
  correlationId?: string | null;
  onRetry?: () => void;
  retrying?: boolean;
  compact?: boolean;
  /** false en ejemplos: no anuncia el estado a lectores de pantalla. */
  live?: boolean;
  children?: ReactNode;
};

export function StateView({ state, title, description, correlationId, onRetry, retrying, compact, live = true, children }: Props) {
  const { icon: Icon, title: defaultTitle, description: defaultDescription, tone, role } = presets[state];
  return (
    <div role={live ? role : undefined} className={`grid place-items-center rounded-2xl border border-dashed border-line-strong bg-card text-center ${compact ? "px-4 py-8" : "px-6 py-14"}`}>
      <Icon size={compact ? 26 : 32} className={`${tone} ${state === "loading" ? "animate-spin" : ""}`} aria-hidden="true" />
      <h2 className="mt-3 text-lg font-bold text-heading">{title ?? defaultTitle}</h2>
      <p className="mt-1.5 max-w-md text-sm text-muted">{description ?? defaultDescription}</p>
      {correlationId && (
        <p className="mt-3 text-xs text-muted">
          Código de seguimiento: <code className="font-technical text-fg">{correlationId}</code>
        </p>
      )}
      {children}
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          disabled={retrying}
          className="ig-touch mt-5 inline-flex min-h-11 items-center gap-2 rounded-xl bg-accent px-4 text-sm font-semibold text-on-accent hover:bg-accent-hover disabled:opacity-60"
        >
          <RefreshCw size={17} className={retrying ? "animate-spin" : ""} aria-hidden="true" />
          {retrying ? "Verificando…" : "Reintentar"}
        </button>
      )}
    </div>
  );
}
