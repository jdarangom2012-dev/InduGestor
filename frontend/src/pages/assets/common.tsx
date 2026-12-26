import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Cable, ChevronRight, Cpu, GitBranch, Layers, Power, Radio, RefreshCw, Server, Stethoscope, Wrench } from "lucide-react";
import { TRANSITIONS, lifecycleLabel, type Lifecycle, type Page } from "../../api/assets";
import { ApiError, api } from "../../api/client";
import type { Capabilities } from "../../auth/AuthProvider";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Button, FormActions, Select, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { href, updateParams, type Route } from "../../router";
import { useCaps } from "../catalog/common";
import { control, rowButton } from "../security/common";

/** Pantallas de recursos y la capacidad que las muestra (el servidor valida cada acción). */
export const ASSETS_NAV: { label: string; route: Route; icon: typeof Cpu; visible: (caps: Capabilities) => boolean }[] = [
  { label: "Equipos", route: "/recursos/equipos", icon: Wrench, visible: (c) => c.view_resources },
  { label: "Tipos de equipo", route: "/recursos/tipos", icon: Layers, visible: (c) => c.view_resources },
  { label: "Nodos edge", route: "/recursos/nodos", icon: Server, visible: (c) => c.view_resources },
  { label: "Dispositivos", route: "/recursos/dispositivos", icon: Cpu, visible: (c) => c.view_resources },
  { label: "Señales", route: "/recursos/senales", icon: Radio, visible: (c) => c.view_resources },
  { label: "Asociaciones", route: "/recursos/asociaciones", icon: Cable, visible: (c) => c.view_resources },
  { label: "Configuración", route: "/recursos/configuracion", icon: GitBranch, visible: (c) => c.view_resources },
  { label: "Diagnóstico", route: "/recursos/diagnostico", icon: Stethoscope, visible: (c) => c.view_diagnostics },
  { label: "Sincronización edge", route: "/recursos/sincronizacion", icon: RefreshCw, visible: (c) => c.view_edge_sync },
];

type LayoutProps = { route: Route; title: string; description: string; params: URLSearchParams; context?: string; actions?: ReactNode; children: ReactNode };

/** Marco de recursos: migas, empresa y planta de trabajo, acciones y pestañas según las capacidades. */
export function AssetsLayout({ route, title, description, params, context, actions, children }: LayoutProps) {
  const caps = useCaps();
  const tabs = ASSETS_NAV.filter((item) => item.visible(caps));
  return (
    <>
      <nav aria-label="Ruta de navegación" className="text-sm text-muted">
        <ol className="flex flex-wrap items-center gap-1">
          <li>Recursos industriales</li>
          <li aria-hidden="true"><ChevronRight size={14} /></li>
          <li aria-current="page" className="font-medium text-fg">{title}</li>
        </ol>
      </nav>
      <div className="mt-2 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight text-heading sm:text-3xl">{title}</h1>
          <p className="mt-1 text-sm text-muted">{description}</p>
          {context && <p className="mt-1 text-sm font-medium text-fg" data-testid="assets-context">{context}</p>}
        </div>
        {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
      {tabs.length > 1 && (
        <nav aria-label="Secciones de recursos" className="mt-5 overflow-x-auto border-b border-line">
          <ul className="flex min-w-max gap-1">
            {tabs.map(({ label, route: target, icon: Icon }) => (
              <li key={target}>
                <a
                  href={href(target, { planta: params.get("planta") })}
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

/** Al cambiar de planta se olvidan los filtros y registros que pertenecen a la anterior. */
const OTHER_PLANT = { planta: null, area: null, linea: null, equipo: null, dispositivo: null, nodo: null, pagina: null, ver: null, version: null, con: null };

/** Planta de trabajo: la de la URL (`planta`) o la del contexto organizacional. */
export function usePlant(params: URLSearchParams) {
  const ctx = useOrgContext();
  const fromUrl = params.get("planta");
  // Cambiar la planta activa en el menú manda sobre la de la URL: la pantalla nunca muestra otra distinta.
  const active = ctx.plant?.id;
  const previous = useRef(active);
  useEffect(() => {
    const changed = previous.current !== undefined && previous.current !== active;
    previous.current = active;
    if (changed && fromUrl && fromUrl !== active) updateParams(OTHER_PLANT);
  }, [active, fromUrl]);
  const plant = ctx.plants.find((p) => p.id === fromUrl) ?? ctx.plants.find((p) => p.id === ctx.plant?.id) ?? ctx.plants[0] ?? null;
  const company = ctx.companies.find((c) => c.id === plant?.company) ?? null;
  return {
    id: plant?.id ?? "",
    company: company?.id ?? plant?.company ?? "",
    plants: ctx.plants,
    ready: ctx.status !== "loading",
    version: ctx.version,
    label: plant ? `${company ? `${company.name} · ` : ""}${plant.name}` : undefined,
  };
}

export function PlantSelect({ value, plants }: { value: string; plants: { id: string; name: string; company: string }[] }) {
  const { select } = useOrgContext();
  if (plants.length <= 1) return null;
  const choose = (id: string) => {
    updateParams({ ...OTHER_PLANT, planta: id });
    const company = plants.find((p) => p.id === id)?.company;
    // También pasa a ser la planta activa del menú; si falla, la URL conserva la elección.
    if (company) void Promise.resolve(select(company, id)).catch(() => undefined);
  };
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-medium text-fg">Planta</span>
      <select
        value={value}
        onChange={(event) => choose(event.target.value)}
        className={control}
      >
        {plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select>
    </label>
  );
}

const TONE: Record<Lifecycle, "success" | "warning" | "neutral" | "info"> = {
  draft: "info", planned: "info", active: "success", installed: "success", out_of_service: "warning", suspended: "warning", retired: "neutral",
};
/** Estado administrativo: nunca «conectado», porque no existe telemetría. */
export function LifecycleBadge({ status }: { status: Lifecycle }) {
  return <StatusBadge tone={TONE[status]}>{lifecycleLabel(status)}</StatusBadge>;
}

export const toApiError = (reason: unknown) => (reason instanceof ApiError ? reason : new ApiError(0, String(reason)));

/** Error de una operación. Un 409 se presenta como conflicto con el estado actual. */
export function ErrorAlert({ error }: { error: ApiError }) {
  const general = error.fields.non_field_errors ?? [];
  return (
    <Alert tone="danger">
      {error.status === 409 && <strong>Conflicto. </strong>}
      {error.message}
      {general.map((text) => <span key={text} className="block">{text}</span>)}
    </Alert>
  );
}

type RecordFormProps = {
  title: string;
  description?: string;
  submitLabel?: string;
  onClose: () => void;
  /** Guarda el registro; si lanza un ApiError, el formulario lo muestra y conserva lo escrito. */
  onSubmit: () => Promise<void>;
  children: (fields: Record<string, string[]>) => ReactNode;
};

/** Formulario en panel lateral con errores en línea por campo. */
export function RecordForm({ title, description, submitLabel = "Guardar", onClose, onSubmit, children }: RecordFormProps) {
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSubmit();
    } catch (reason) {
      setError(toApiError(reason));
      setBusy(false);
    }
  };
  return (
    <Modal title={title} description={description} onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        {error && <div className="px-5 pt-5 sm:px-6"><ErrorAlert error={error} /></div>}
        {children(error?.fields ?? {})}
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : submitLabel}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

type PickerProps<T> = {
  id: string;
  /** Lista de la API sin `search` ni `page_size`. null: todavía no se puede elegir. */
  path: string | null;
  value: string;
  onChange: (value: string, item: T | null) => void;
  itemLabel?: (item: T) => string;
  filter?: (item: T) => boolean;
  /** Texto del valor actual cuando no está entre los resultados. */
  current?: string;
  empty: string;
  searchLabel: string;
  invalid?: boolean;
  disabled?: boolean;
};

/** Selector con datos del servidor. Si hay más de 100 registros, permite buscar por código o nombre. */
export function Picker<T extends { id: string; code: string; name: string }>({
  id, path, value, onChange, itemLabel = (i) => `${i.code} · ${i.name}`, filter = () => true, current, empty, searchLabel, invalid, disabled,
}: PickerProps<T>) {
  const [text, setText] = useState("");
  const [search, setSearch] = useState("");
  const [chosen, setChosen] = useState(current);
  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(text.trim()), 350);
    return () => window.clearTimeout(timer);
  }, [text]);
  const list = useApi<Page<T>>(path ? `${path}${path.includes("?") ? "&" : "?"}page_size=100${search ? `&search=${encodeURIComponent(search)}` : ""}` : null);
  const options = path ? (list.data?.results ?? []).filter(filter) : [];
  const many = Boolean(search || text) || (list.data !== null && list.data.count > list.data.results.length);
  return (
    <div className="space-y-2">
      {many && path && (
        <TextInput type="search" value={text} onChange={(event) => setText(event.target.value)} aria-label={searchLabel} placeholder="Escribe para buscar" disabled={disabled} maxLength={100} />
      )}
      <Select
        id={id}
        value={value}
        invalid={invalid}
        disabled={disabled || !path}
        onChange={(event) => {
          const item = options.find((o) => o.id === event.target.value) ?? null;
          setChosen(item ? itemLabel(item) : undefined);
          onChange(event.target.value, item);
        }}
      >
        <option value="">{empty}</option>
        {value && !options.some((o) => o.id === value) && <option value={value}>{chosen ?? "Selección actual"}</option>}
        {options.map((o) => <option key={o.id} value={o.id}>{itemLabel(o)}</option>)}
      </Select>
      {list.error && <p role="alert" className="text-xs font-medium text-danger">No se pudieron cargar las opciones: {list.error.message}</p>}
    </div>
  );
}

const ACTION_TEXT: Record<string, { label: string; message: string }> = {
  active: { label: "Activar", message: "Pasa a estado administrativo activo y se incluirá en la próxima publicación. No establece ninguna conexión." },
  installed: { label: "Marcar instalado", message: "Registra que el nodo está instalado. No verifica ni establece ninguna conexión." },
  out_of_service: { label: "Fuera de servicio", message: "Queda registrado como fuera de servicio. No detiene el equipo físico." },
  suspended: { label: "Suspender", message: "Queda suspendido en la configuración. Puedes revertirlo después." },
  retired: { label: "Retirar", message: "El retiro es definitivo: el registro y su historial se conservan, pero no podrá volver a otro estado." },
};

/** Agrega al mensaje los problemas de configuración que impiden el cambio. */
function withDetails(reason: unknown): never {
  const error = toApiError(reason);
  if (error.fields.reason) throw error;
  const details = [...new Set(Object.values(error.fields).flat())];
  throw new ApiError(error.status, [error.message, ...details].join(" "), error.code, {}, error.correlationId);
}

type LifecycleRecord = { id: string; code: string; lifecycle_status: Lifecycle };

/** Botones de cambio de estado administrativo, con confirmación y motivo auditado. */
export function LifecycleActions({ kind, endpoint, item, onDone }: { kind: "equipment" | "node" | "device"; endpoint: string; item: LifecycleRecord; onDone: (message: string) => void }) {
  const [target, setTarget] = useState<string | null>(null);
  const targets = TRANSITIONS[kind][item.lifecycle_status] ?? [];
  const optional = kind === "equipment" && item.lifecycle_status === "draft" && target === "active";
  return (
    <>
      {targets.map((t) => (
        <button key={t} type="button" className={rowButton} onClick={() => setTarget(t)} aria-label={`${ACTION_TEXT[t].label} ${item.code}`}>
          <Power size={15} aria-hidden="true" />{ACTION_TEXT[t].label}
        </button>
      ))}
      {target && (
        <ConfirmDialog
          title={`${ACTION_TEXT[target].label}: ${item.code}`}
          message={ACTION_TEXT[target].message}
          confirmLabel={ACTION_TEXT[target].label}
          requireReason={!optional}
          minReason={10}
          destructive={target === "retired"}
          onClose={() => setTarget(null)}
          onConfirm={async (reason) => {
            await api(`${endpoint}${item.id}/transition/`, { method: "POST", body: { target_status: target, reason } }).catch(withDetails);
            setTarget(null);
            onDone(`${item.code}: ahora está en estado ${lifecycleLabel(target).toLowerCase()}.`);
          }}
        />
      )}
    </>
  );
}

/** Activar o desactivar un registro (con motivo). `canActivate=false`: la desactivación es definitiva. */
export function ActiveAction({ canActivate = true, activateLabel = "Activar", ...props }: Omit<ActiveDialogProps, "onClose" | "activateLabel"> & { canActivate?: boolean; activateLabel?: string }) {
  const [open, setOpen] = useState(false);
  const { item } = props;
  if (!item.is_active && !canActivate) return null;
  const label = item.is_active ? "Desactivar" : activateLabel;
  return (
    <>
      <button type="button" className={rowButton} onClick={() => setOpen(true)} aria-label={`${label} ${item.code}`}><Power size={15} aria-hidden="true" />{label}</button>
      {open && <ActiveDialog {...props} activateLabel={activateLabel} onClose={() => setOpen(false)} />}
    </>
  );
}

type ActiveDialogProps = {
  endpoint: string; item: { id: string; code: string; is_active: boolean }; message: string; activateLabel: string; onClose: () => void; onDone: (message: string) => void;
};

/** Confirmación, con motivo, para activar o desactivar. */
export function ActiveDialog({ endpoint, item, message, activateLabel, onClose, onDone }: ActiveDialogProps) {
  const label = item.is_active ? "Desactivar" : activateLabel;
  return (
    <ConfirmDialog
      title={`${label} ${item.code}`}
      message={item.is_active ? message : "El registro vuelve a estar disponible para la configuración."}
      confirmLabel={label}
      requireReason
      minReason={10}
      destructive={item.is_active}
      onClose={onClose}
      onConfirm={async (reason) => {
        await api(`${endpoint}${item.id}/${item.is_active ? "deactivate" : "activate"}/`, { method: "POST", body: { reason } });
        onClose();
        onDone(`${item.code} ${item.is_active ? "desactivado" : activateLabel === "Reactivar" ? "reactivado" : "activado"}.`);
      }}
    />
  );
}

/** Ficha de datos: pares etiqueta y valor. */
export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid gap-3 text-sm sm:grid-cols-2">
      {rows.map(([label, value]) => (
        <div key={label} className="min-w-0 rounded-xl border border-line px-4 py-3">
          <dt className="text-xs font-medium text-muted">{label}</dt>
          <dd className="mt-0.5 break-words font-medium text-fg">{value || "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Estado de una pantalla con registros: aviso de resultado y versión para volver a consultar. */
export function useNotice() {
  const [notice, setNotice] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const done = (message: string) => {
    setNotice(message);
    setTick((value) => value + 1);
  };
  return { tick, done, view: notice ? <div className="mb-4"><Alert tone="success">{notice}</Alert></div> : null };
}

/** Aviso obligatorio donde aparezca la solicitud de escritura. */
export const WRITE_NOTICE = "No habilita escritura PLC.";
