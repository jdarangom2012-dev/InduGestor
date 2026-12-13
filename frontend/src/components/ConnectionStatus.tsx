import { AlertOctagon, CheckCircle2, Loader2, WifiOff, type LucideIcon } from "lucide-react";
import { useBackendStatus, type ConnectionState } from "../system/BackendStatusProvider";
import { href } from "../router";

export const connectionLabels: Record<ConnectionState, { label: string; icon: LucideIcon; styles: string }> = {
  checking: { label: "Verificando servidor", icon: Loader2, styles: "border-line bg-subtle text-muted" },
  connected: { label: "Servidor conectado", icon: CheckCircle2, styles: "border-success/30 bg-success-soft text-success" },
  disconnected: { label: "Sin conexión", icon: WifiOff, styles: "border-warning/40 bg-warning-soft text-warning" },
  error: { label: "Error del servidor", icon: AlertOctagon, styles: "border-danger/40 bg-danger-soft text-danger" },
};

/** Indicador del encabezado: texto + icono + color; enlaza a la página técnica de estado. */
export function ConnectionStatus() {
  const { state } = useBackendStatus();
  const { label, icon: Icon, styles } = connectionLabels[state];
  return (
    <a
      href={href("/sistema")}
      role="status"
      aria-live="polite"
      title={`${label}. Ver estado del sistema`}
      className={`ig-touch inline-flex min-h-11 items-center gap-2 rounded-xl border px-3 text-xs font-semibold ${styles}`}
    >
      <Icon size={16} className={state === "checking" ? "animate-spin" : ""} aria-hidden="true" />
      <span className="max-sm:sr-only">{label}</span>
    </a>
  );
}
