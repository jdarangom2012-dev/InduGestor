import { cloneElement, useRef, useState, type ComponentProps, type FormEvent, type ReactElement, type ReactNode } from "react";
import { ChevronRight, Layers, ListTree, MonitorSmartphone, WifiOff } from "lucide-react";
import { ApiError } from "../../api/client";
import { RUN_STATUS_LABEL, RUN_STATUS_TONE, execute, isUncertain, newKey, type Reason, type RunStatus } from "../../api/execution";
import type { Capabilities } from "../../auth/AuthProvider";
import { Alert } from "../../components/Alert";
import { Button, Field, FormActions, Select } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StatusBadge } from "../../components/StatusBadge";
import { href, type Route } from "../../router";
import { useBackendStatus } from "../../system/BackendStatusProvider";
import { ErrorAlert, toApiError } from "../assets/common";
import { useCaps } from "../catalog/common";

export const EXECUTION_NAV: { label: string; route: Route; icon: typeof Layers; visible: (caps: Capabilities) => boolean }[] = [
  { label: "Terminal de línea", route: "/produccion", icon: MonitorSmartphone, visible: (c) => c.view_execution },
  { label: "Lotes", route: "/produccion/lotes", icon: Layers, visible: (c) => c.view_execution },
  { label: "Causas", route: "/produccion/causas", icon: ListTree, visible: (c) => c.view_execution || c.manage_execution_reasons },
];

type Crumb = { label: string; route?: Route; params?: Record<string, string> };

export function ExecutionLayout({ route, title, description, crumbs = [], actions, children }: {
  route: Route; title: string; description: string; crumbs?: Crumb[]; actions?: ReactNode; children: ReactNode;
}) {
  const caps = useCaps();
  const tabs = EXECUTION_NAV.filter((item) => item.visible(caps));
  return (
    <>
      <nav aria-label="Ruta de navegación" className="text-sm text-muted">
        <ol className="flex flex-wrap items-center gap-1">
          <li><a className="hover:text-fg hover:underline" href={href("/produccion")}>Producción</a></li>
          {crumbs.map((crumb) => (
            <li key={crumb.label} className="flex items-center gap-1">
              <ChevronRight size={14} aria-hidden="true" />
              {crumb.route ? <a className="hover:text-fg hover:underline" href={href(crumb.route, crumb.params)}>{crumb.label}</a> : <span aria-current="page" className="font-medium text-fg">{crumb.label}</span>}
            </li>
          ))}
        </ol>
      </nav>
      <div className="mt-2 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight text-heading sm:text-3xl">{title}</h1>
          <p className="mt-1 text-sm text-muted">{description}</p>
        </div>
        {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
      {tabs.length > 1 && (
        <nav aria-label="Secciones de producción" className="mt-5 overflow-x-auto border-b border-line">
          <ul className="flex min-w-max gap-1">
            {tabs.map(({ label, route: target, icon: Icon }) => (
              <li key={target}>
                <a
                  href={href(target)}
                  aria-current={target === route ? "page" : undefined}
                  className={`ig-touch -mb-px inline-flex min-h-11 items-center gap-2 border-b-2 px-3 text-sm font-medium ${target === route ? "border-accent text-accent-text" : "border-transparent text-muted hover:text-fg"}`}
                >
                  <Icon size={16} aria-hidden="true" />{label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      )}
      <div className="mt-5">{children}</div>
    </>
  );
}

export function RunStatusBadge({ status }: { status: RunStatus }) {
  return <StatusBadge tone={RUN_STATUS_TONE[status]}>{RUN_STATUS_LABEL[status]}</StatusBadge>;
}

/** Sin conexión no se ofrece ninguna acción: no hay modo fuera de línea ni cola local. */
export function useOnline() {
  const { state } = useBackendStatus();
  return state !== "disconnected";
}

export function OfflineBanner() {
  return (
    <div role="status" className="mb-4 flex items-center gap-2 rounded-xl border border-warning/40 bg-warning-soft px-4 py-3 text-sm font-medium text-warning">
      <WifiOff size={18} aria-hidden="true" />
      Sin conexión con el servidor. Las acciones se habilitan al reconectar; nada se guarda en este equipo.
    </div>
  );
}

/**
 * Diálogo de una acción de ejecución. La clave de idempotencia nace al abrirlo y se conserva
 * mientras el resultado sea incierto (red o 5xx): reintentar nunca duplica la acción.
 */
export function ActionDialog<T>({ title, description, submitLabel, destructive, path, body, onClose, onDone, children, disabled }: {
  title: string; description?: string; submitLabel: string; destructive?: boolean; path: string;
  body: () => unknown; onClose: () => void; onDone: (result: T) => void;
  children: (fields: Record<string, string[]>) => ReactNode; disabled?: boolean;
}) {
  const key = useRef(newKey());
  const online = useOnline();
  const [error, setError] = useState<ApiError | null>(null);
  const [uncertain, setUncertain] = useState(false);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await execute<T>(path, body(), key.current);
      onDone(result);
    } catch (reason) {
      const failure = toApiError(reason);
      setUncertain(isUncertain(failure));
      if (!isUncertain(failure)) key.current = newKey();
      setError(failure);
      setBusy(false);
    }
  };
  return (
    <Modal title={title} description={description} onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          {error && <ErrorAlert error={error} />}
          {uncertain && <Alert tone="danger">No sabemos si el servidor registró la acción. Reintentar es seguro: no se duplica.</Alert>}
          {children(error?.fields ?? {})}
        </div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy || !online || disabled} className={destructive ? "!bg-danger !text-white" : ""}>
            {busy ? "Enviando…" : uncertain ? "Reintentar" : submitLabel}
          </Button>
        </FormActions>
      </form>
    </Modal>
  );
}

export function ReasonSelect({ id, reasons, value, onChange, invalid, optional }: {
  id: string; reasons: Reason[] | undefined; value: string; onChange: (value: string) => void; invalid?: boolean; optional?: boolean;
}) {
  return (
    <Select id={id} value={value} invalid={invalid} onChange={(event) => onChange(event.target.value)}>
      <option value="">{optional ? "Sin causa" : "Elige la causa"}</option>
      {(reasons ?? []).map((r) => <option key={r.id} value={r.id}>{r.code} · {r.name}{r.requires_comment ? " (exige comentario)" : ""}</option>)}
    </Select>
  );
}

/** Cantidad para mostrar: sin ceros sobrantes, con separador local. */
export const qty = (value: string | null | undefined) => {
  if (value === null || value === undefined) return "—";
  const [whole, decimals = ""] = value.split(".");
  const trimmed = decimals.replace(/0+$/, "");
  const grouped = Number(whole).toLocaleString("es-CO");
  return trimmed ? `${grouped},${trimmed}` : grouped;
};

/** Texto decimal de la entrada (acepta coma) para enviarlo como cadena, nunca como float. */
export const decimalText = (value: string) => value.trim().replace(",", ".");

/** Campo con un solo control: le pasa el id, la descripción y el estado inválido. */
export function F({ children, ...props }: Omit<ComponentProps<typeof Field>, "children"> & { children: ReactElement<Record<string, unknown>> }) {
  return <Field {...props}>{({ id, describedBy, invalid }) => cloneElement(children, { id, "aria-describedby": describedBy, invalid })}</Field>;
}
