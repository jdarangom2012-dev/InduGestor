import { ArrowDown, ArrowUp, Copy, Eye, FilePlus2, MonitorPlay, Pencil, Plus, RotateCcw, Save, Send, Trash2, Undo2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { useSession } from "../App";
import {
  ApiError,
  api,
  formatTime,
  type Catalog,
  type Layout,
  type PropSpec,
  type Screen,
  type ScreenVersion,
  type Tone,
  type Widget,
  type WidgetType,
} from "../api";
import { TagPicker, useTagNames } from "../hmi/TagPicker";
import { useLive } from "../hmi/live";
import { PICTOGRAM_LABELS } from "../hmi/pictograms";
import { GridCanvas, ROW_PX, WidgetView, cellStyle, layoutTags } from "../hmi/widgets";
import { Badge, Button, Card, Confirm, Field, Modal, PageHeader, StateView, Table, inputClass, navigate, useParams, useQuery } from "../ui";

const VERSION_STATE: Record<ScreenVersion["state"], { label: string; tone: Tone }> = {
  draft: { label: "Borrador", tone: "info" },
  published: { label: "Publicada", tone: "success" },
  retired: { label: "Retirada", tone: "neutral" },
};

const TONE_LABEL: Record<string, string> = {
  neutral: "Neutro", info: "Información", success: "Correcto", warning: "Advertencia", danger: "Peligro", accent: "Marca",
};

export function Screens() {
  const [params] = useParams();
  const editing = params.get("editar");
  return editing ? <Editor screenId={editing} /> : <Library />;
}

/* Biblioteca --------------------------------------------------------------------------------- */

function Library() {
  const me = useSession();
  const [params, setParams] = useParams();
  const q = params.get("q") ?? "";
  const { data, error, loading, reload } = useQuery<{ count: number; results: Screen[] }>(`/screens${q ? `?q=${encodeURIComponent(q)}` : ""}`);
  const [creating, setCreating] = useState<null | { cloneOf?: Screen }>(null);
  const [deleting, setDeleting] = useState<Screen | null>(null);
  return (
    <>
      <PageHeader
        title="Pantallas"
        subtitle={me.can_configure ? "Diseña pantallas sobre una cuadrícula, publícalas y vuelve a una versión anterior si hace falta." : "Pantallas publicadas del nodo."}
        actions={me.can_configure && <Button variant="primary" icon={Plus} onClick={() => setCreating({})}>Nueva pantalla</Button>}
      />
      <Card>
        <input aria-label="Buscar pantalla" placeholder="Buscar pantalla" className={`${inputClass} mb-3 max-w-xs`}
          defaultValue={q} onChange={(e) => setParams({ q: e.target.value })} />
        <StateView loading={loading} error={error} empty={!data || data.count === 0}
          emptyText={me.can_configure ? "Aún no hay pantallas. Crea la primera." : "No hay pantallas publicadas."}>
          {data && (
            <Table head={["Pantalla", "Publicada", "Borrador", "Actualizada", ""]}>
              {data.results.map((s) => (
                <tr key={s.id}>
                  <td className="px-3 py-2"><span className="font-medium">{s.code}</span><br /><span className="text-xs text-muted">{s.name}</span></td>
                  <td className="px-3 py-2">{s.published ? <Badge tone="success">Versión {s.published.number} · {s.published.widgets} widgets</Badge> : <Badge tone="neutral">Sin publicar</Badge>}</td>
                  <td className="px-3 py-2">{s.draft ? <Badge tone="info">Versión {s.draft.number}</Badge> : "—"}</td>
                  <td className="px-3 py-2 text-muted">{formatTime(s.updated_at)}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap justify-end gap-1">
                      {s.published && <Button variant="ghost" icon={MonitorPlay} onClick={() => navigate(`/operacion?pantalla=${s.id}`)}>Operar</Button>}
                      {me.can_configure && (
                        <>
                          <Button variant="ghost" icon={Pencil} onClick={() => navigate(`/pantallas?editar=${s.id}`)}>Diseñar</Button>
                          <Button variant="ghost" icon={Copy} onClick={() => setCreating({ cloneOf: s })}>Clonar</Button>
                          {!s.published && <Button variant="ghost" icon={Trash2} onClick={() => setDeleting(s)}>Eliminar</Button>}
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </Table>
          )}
        </StateView>
      </Card>
      {creating && <ScreenForm cloneOf={creating.cloneOf} onClose={() => setCreating(null)} onDone={(s) => navigate(`/pantallas?editar=${s.id}`)} />}
      {deleting && (
        <Confirm title="Eliminar pantalla" danger confirm="Eliminar"
          text={`Se eliminará ${deleting.code}. Solo se puede porque nunca se publicó.`}
          onConfirm={async () => {
            await api(`/screens/${deleting.id}?row_version=${deleting.row_version}`, { method: "DELETE" });
            reload();
          }}
          onClose={() => setDeleting(null)} />
      )}
    </>
  );
}

function ScreenForm({ cloneOf, onClose, onDone }: { cloneOf?: Screen; onClose: () => void; onDone: (s: Screen) => void }) {
  const [code, setCode] = useState(cloneOf ? `${cloneOf.code}-COPIA` : "");
  const [name, setName] = useState(cloneOf ? `${cloneOf.name} (copia)` : "");
  const [errors, setErrors] = useState<ApiError | null>(null);
  async function save() {
    try {
      const body = { code, name };
      const screen = cloneOf
        ? await api<Screen>(`/screens/${cloneOf.id}/clone`, { method: "POST", body })
        : await api<Screen>("/screens", { method: "POST", body });
      onDone(screen);
    } catch (exc) {
      setErrors(exc as ApiError);
    }
  }
  return (
    <Modal title={cloneOf ? `Clonar ${cloneOf.code}` : "Nueva pantalla"} onClose={onClose}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>{cloneOf ? "Clonar" : "Crear"}</Button></>}>
      <div className="grid gap-3">
        <Field label="Código" error={errors?.fields.code}>{(id) => <input id={id} className={inputClass} value={code} onChange={(e) => setCode(e.target.value)} />}</Field>
        <Field label="Nombre" error={errors?.fields.name}>{(id) => <input id={id} className={inputClass} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        {errors && !Object.keys(errors.fields).length && <p role="alert" className="text-sm text-danger">{errors.message}</p>}
      </div>
    </Modal>
  );
}

/* Editor ------------------------------------------------------------------------------------- */

function clampWidget(widget: Widget, spec: WidgetType | undefined, rows: number): Widget {
  const minW = spec?.min_size.w ?? 1;
  const minH = spec?.min_size.h ?? 1;
  const w = Math.max(minW, Math.min(24, widget.w));
  const h = Math.max(minH, Math.min(rows, widget.h));
  return { ...widget, w, h, x: Math.max(0, Math.min(24 - w, widget.x)), y: Math.max(0, Math.min(rows - h, widget.y)) };
}

function defaultProps(spec: WidgetType): Record<string, unknown> {
  const props: Record<string, unknown> = {};
  for (const [key, prop] of Object.entries(spec.props)) {
    if (prop.kind === "text" && prop.required) props[key] = "Texto";
    else if (prop.default !== undefined && prop.default !== null && prop.kind !== "states") props[key] = prop.default;
  }
  return props;
}

function Editor({ screenId }: { screenId: string }) {
  const catalog = useQuery<Catalog>("/widget-types");
  const [screen, setScreen] = useState<Screen | null>(null);
  const [layout, setLayout] = useState<Layout | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [message, setMessage] = useState<{ tone: Tone; text: string } | null>(null);
  const [preview, setPreview] = useState(false);
  const [confirm, setConfirm] = useState<null | "publish" | "discard" | "retire" | { rollback: number }>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await api<Screen>(`/screens/${screenId}`);
      setScreen(data);
      setLayout((data.draft ?? data.published)!.layout!);
      setDirty(false);
    } catch (exc) {
      setLoadError(exc as ApiError);
    }
  }, [screenId]);
  useEffect(() => {
    void load();
  }, [load]);

  const specs = Object.fromEntries((catalog.data?.results ?? []).map((s) => [s.type, s]));
  const editable = !!screen?.draft && !preview;
  const [names, remember] = useTagNames(layout ? layoutTags(layout.widgets) : []);
  const live = useLive(preview && layout ? layoutTags(layout.widgets) : [], preview);

  function change(next: Layout) {
    setLayout(next);
    setDirty(true);
    setMessage(null);
  }
  function updateWidget(id: string, patch: Partial<Widget>) {
    if (!layout) return;
    change({
      ...layout,
      widgets: layout.widgets.map((w) => (w.id === id ? clampWidget({ ...w, ...patch }, specs[w.type], layout.rows) : w)),
    });
  }
  function addWidget(spec: WidgetType) {
    if (!layout) return;
    const bottom = layout.widgets.reduce((acc, w) => Math.max(acc, w.y + w.h), 0);
    let n = layout.widgets.length + 1;
    while (layout.widgets.some((w) => w.id === `${spec.type}-${n}`)) n += 1;
    const rows = Math.max(layout.rows, Math.min(catalog.data?.max_rows ?? 60, bottom + spec.min_size.h));
    const widget = clampWidget({
      id: `${spec.type}-${n}`, type: spec.type, x: 0, y: bottom, w: Math.max(spec.min_size.w, 4), h: spec.min_size.h,
      z: 0, props: defaultProps(spec), bindings: {},
    }, spec, rows);
    change({ ...layout, rows, widgets: [...layout.widgets, widget] });
    setSelected(widget.id);
  }
  function removeWidget(id: string) {
    if (!layout) return;
    change({ ...layout, widgets: layout.widgets.filter((w) => w.id !== id) });
    setSelected(null);
  }

  async function run(action: () => Promise<Screen>, done: string) {
    try {
      const data = await action();
      setScreen(data);
      setLayout((data.draft ?? data.published)!.layout!);
      setDirty(false);
      setErrors({});
      setMessage({ tone: "success", text: done });
    } catch (exc) {
      const error = exc as ApiError;
      setErrors(error.fields);
      setMessage({ tone: "danger", text: Object.keys(error.fields).length ? "Revisa los widgets marcados." : error.message });
      throw exc;
    }
  }
  const save = () => run(() => api<Screen>(`/screens/${screenId}/draft`, { method: "PUT", body: { row_version: screen!.row_version, layout } }), "Borrador guardado.");
  async function validate() {
    const result = await api<{ valid: boolean; errors: Record<string, string[]> }>("/screens/validate", { method: "POST", body: { layout } });
    setErrors(result.errors);
    setMessage(result.valid ? { tone: "success", text: "El layout es válido." } : { tone: "danger", text: "Revisa los widgets marcados." });
  }
  async function publish() {
    let version = screen!.row_version;
    if (dirty) {
      const saved = await api<Screen>(`/screens/${screenId}/draft`, { method: "PUT", body: { row_version: version, layout } });
      version = saved.row_version;
    }
    await run(() => api<Screen>(`/screens/${screenId}/publish`, { method: "POST", body: { row_version: version } }), "Pantalla publicada.");
  }

  if (loadError) return <StateView error={loadError} />;
  if (!screen || !layout || !catalog.data) return <StateView loading empty />;
  const selectedWidget = layout.widgets.find((w) => w.id === selected) ?? null;
  const selectedIndex = selectedWidget ? layout.widgets.indexOf(selectedWidget) : -1;
  const widgetErrors = (index: number) => Object.entries(errors).filter(([path]) => path.startsWith(`widgets.${index}.`) || path === `widgets.${index}`);
  const generalErrors = Object.entries(errors).filter(([path]) => !path.startsWith("widgets."));

  return (
    <>
      <PageHeader
        title={`Diseñar ${screen.code}`}
        subtitle={screen.draft ? `Borrador versión ${screen.draft.number}${screen.published ? ` · publicada versión ${screen.published.number}` : " · sin publicar"}` : `Versión publicada ${screen.published?.number}. Crea un borrador para cambiarla.`}
        actions={
          <>
            <Button icon={Undo2} onClick={() => navigate("/pantallas")}>Volver</Button>
            <Button icon={Eye} aria-pressed={preview} onClick={() => setPreview((p) => !p)}>{preview ? "Salir de vista previa" : "Vista previa"}</Button>
            {screen.draft ? (
              <>
                <Button icon={Save} disabled={!dirty} onClick={() => save().catch(() => undefined)}>Guardar borrador</Button>
                <Button onClick={() => validate().catch(() => undefined)}>Validar</Button>
                <Button variant="primary" icon={Send} onClick={() => setConfirm("publish")}>Publicar</Button>
              </>
            ) : (
              <Button variant="primary" icon={FilePlus2} onClick={() => run(() => api<Screen>(`/screens/${screenId}/draft`, { method: "POST", body: { row_version: screen.row_version } }), "Borrador creado desde la versión publicada.").catch(() => undefined)}>Crear borrador</Button>
            )}
          </>
        }
      />
      {message && <p role={message.tone === "danger" ? "alert" : "status"} className={`mb-3 text-sm ${message.tone === "danger" ? "text-danger" : "text-success"}`}>{message.text}</p>}
      {generalErrors.map(([path, list]) => <p key={path} className="mb-2 text-sm text-danger">{path}: {list.join(" ")}</p>)}
      {preview && !live.connected && live.stale && <p role="alert" className="mb-3 rounded-lg bg-danger-soft p-2 text-sm text-danger">Desconectado del nodo: los valores pueden estar viejos.</p>}
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
        <div>
          {editable && (
            <div role="toolbar" aria-label="Agregar widget" className="mb-2 flex flex-wrap items-center gap-1">
              {catalog.data.results.map((spec) => (
                <Button key={spec.type} icon={Plus} className="px-3" disabled={layout.widgets.length >= catalog.data!.max_widgets} onClick={() => addWidget(spec)}>{spec.label}</Button>
              ))}
              <span className="ml-1 text-xs text-muted">{layout.widgets.length} de {catalog.data.max_widgets} widgets</span>
            </div>
          )}
          <Canvas layout={layout} editable={editable} selected={selected} specs={specs}
            onSelect={setSelected} onMove={updateWidget} onRemove={removeWidget}
            ctx={{ values: live.values, alarms: live.alarms, stale: preview && live.stale, design: !preview }}
            invalid={new Set(Object.keys(errors).filter((p) => p.startsWith("widgets.")).map((p) => Number(p.split(".")[1])))} />
          {editable && (
            <label className="mt-2 flex items-center gap-2 text-sm text-muted">
              Filas
              <span className="w-24">
                <input type="number" min={1} max={catalog.data.max_rows} className={inputClass} value={layout.rows}
                  onChange={(e) => change({ ...layout, rows: Math.max(1, Math.min(catalog.data!.max_rows, Number(e.target.value) || 1)) })} />
              </span>
            </label>
          )}
        </div>
        <div className="grid content-start gap-4">
          {editable && selectedWidget && (
            <Properties key={selectedWidget.id} widget={selectedWidget} spec={specs[selectedWidget.type]} catalog={catalog.data}
              errors={widgetErrors(selectedIndex)} names={names} remember={remember}
              onChange={(patch) => updateWidget(selectedWidget.id, patch)} onRemove={() => removeWidget(selectedWidget.id)} />
          )}
          {editable && !selectedWidget && <Card title="Propiedades"><p className="text-sm text-muted">Elige un widget para ver sus propiedades. Muévelo con las flechas; con Mayús + flechas cambias su tamaño.</p></Card>}
          <Versions screen={screen} onRollback={(n) => setConfirm({ rollback: n })} onDiscard={() => setConfirm("discard")} onRetire={() => setConfirm("retire")} />
        </div>
      </div>
      {confirm === "publish" && (
        <Confirm title="Publicar pantalla" confirm="Publicar" onClose={() => setConfirm(null)} onConfirm={publish}
          text={`El borrador versión ${screen.draft?.number} pasará a ser la versión que ven los operadores${screen.published ? `; la versión ${screen.published.number} quedará retirada` : ""}. La versión publicada no se puede editar.`} />
      )}
      {confirm === "discard" && (
        <Confirm title="Descartar borrador" danger confirm="Descartar" onClose={() => setConfirm(null)}
          text="Se perderán los cambios del borrador. La versión publicada no cambia."
          onConfirm={() => run(() => api<Screen>(`/screens/${screenId}/draft/discard`, { method: "POST", body: { row_version: screen.row_version } }), "Borrador descartado.")} />
      )}
      {confirm === "retire" && (
        <Confirm title="Retirar pantalla" danger confirm="Retirar" onClose={() => setConfirm(null)}
          text="Los operadores dejarán de verla. Su historial de versiones se conserva."
          onConfirm={() => run(() => api<Screen>(`/screens/${screenId}/retire`, { method: "POST", body: { row_version: screen.row_version } }), "Pantalla retirada.")} />
      )}
      {confirm && typeof confirm === "object" && (
        <Confirm title={`Volver a la versión ${confirm.rollback}`} confirm="Publicar copia" onClose={() => setConfirm(null)}
          text={`Se publicará una copia de la versión ${confirm.rollback} como versión nueva. Las versiones anteriores no cambian.`}
          onConfirm={() => run(() => api<Screen>(`/screens/${screenId}/rollback`, { method: "POST", body: { row_version: screen.row_version, version: confirm.rollback } }), `Copia de la versión ${confirm.rollback} publicada.`)} />
      )}
    </>
  );
}

function Canvas({
  layout, editable, selected, specs, onSelect, onMove, onRemove, ctx, invalid,
}: {
  layout: Layout;
  editable: boolean;
  selected: string | null;
  specs: Record<string, WidgetType>;
  onSelect: (id: string | null) => void;
  onMove: (id: string, patch: Partial<Widget>) => void;
  onRemove: (id: string) => void;
  ctx: Parameters<typeof WidgetView>[0]["ctx"];
  invalid: Set<number>;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const drag = useRef<null | { id: string; mode: "move" | "resize"; startX: number; startY: number; origin: Widget }>(null);
  const [ghost, setGhost] = useState<Widget | null>(null);

  function cells(event: PointerEvent) {
    const box = ref.current!.getBoundingClientRect();
    const colW = box.width / 24;
    const rowH = ROW_PX + 4;
    return { dx: Math.round((event.clientX - drag.current!.startX) / colW), dy: Math.round((event.clientY - drag.current!.startY) / rowH) };
  }
  function start(event: PointerEvent, widget: Widget, mode: "move" | "resize") {
    if (!editable) return;
    event.stopPropagation();
    (event.target as HTMLElement).setPointerCapture(event.pointerId);
    drag.current = { id: widget.id, mode, startX: event.clientX, startY: event.clientY, origin: widget };
    onSelect(widget.id);
  }
  function moveTo(event: PointerEvent) {
    if (!drag.current) return;
    const { dx, dy } = cells(event);
    const o = drag.current.origin;
    setGhost(drag.current.mode === "move" ? { ...o, x: o.x + dx, y: o.y + dy } : { ...o, w: o.w + dx, h: o.h + dy });
  }
  function end() {
    if (drag.current && ghost) {
      const { x, y, w, h } = ghost;
      onMove(drag.current.id, { x, y, w, h });
    }
    drag.current = null;
    setGhost(null);
  }
  function onKey(event: KeyboardEvent, widget: Widget) {
    if (!editable) return;
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
    if (step) {
      event.preventDefault();
      if (event.shiftKey) onMove(widget.id, { w: widget.w + step[0], h: widget.h + step[1] });
      else onMove(widget.id, { x: widget.x + step[0], y: widget.y + step[1] });
    } else if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      onRemove(widget.id);
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onSelect(widget.id);
    }
  }
  const ordered = [...layout.widgets].sort((a, b) => (a.z ?? 0) - (b.z ?? 0));
  return (
    <div ref={ref} onPointerMove={moveTo} onPointerUp={end} onPointerCancel={end} onClick={() => editable && onSelect(null)}
      className={`overflow-x-auto rounded-xl border border-line p-1 ${editable ? "bg-[repeating-linear-gradient(90deg,var(--ig-subtle)_0,var(--ig-subtle)_1px,transparent_1px,transparent_calc(100%/24))] bg-canvas" : "bg-canvas"}`}
      style={{ minWidth: 0 }}>
      <GridCanvas rows={layout.rows} className="min-w-[720px]">
        {ordered.map((widget) => {
          const shown = ghost && ghost.id === widget.id ? clampWidget(ghost, specs[widget.type], layout.rows) : widget;
          const index = layout.widgets.indexOf(widget);
          const isSelected = editable && selected === widget.id;
          return (
            <div key={widget.id} style={cellStyle(shown)}
              role={editable ? "button" : undefined}
              tabIndex={editable ? 0 : undefined}
              aria-label={editable ? `${specs[widget.type]?.label ?? widget.type} ${widget.id}, columna ${widget.x + 1}, fila ${widget.y + 1}` : undefined}
              aria-pressed={editable ? isSelected : undefined}
              onKeyDown={(e) => onKey(e, widget)}
              onPointerDown={(e) => start(e, widget, "move")}
              onClick={(e) => e.stopPropagation()}
              className={`relative min-w-0 touch-none ${editable ? "cursor-move" : ""} ${isSelected ? "rounded-lg ring-2 ring-accent" : ""} ${invalid.has(index) ? "rounded-lg ring-2 ring-danger" : ""}`}>
              <div className={editable ? "pointer-events-none h-full" : "h-full"}><WidgetView widget={widget} ctx={ctx} /></div>
              {editable && isSelected && (
                <span aria-hidden="true" onPointerDown={(e) => start(e, widget, "resize")}
                  className="absolute -bottom-1 -right-1 h-6 w-6 cursor-se-resize rounded bg-accent" />
              )}
            </div>
          );
        })}
      </GridCanvas>
    </div>
  );
}

function PropInput({ id, name, spec, value, catalog, onChange }: { id: string; name: string; spec: PropSpec; value: unknown; catalog: Catalog; onChange: (v: unknown) => void }) {
  if (spec.kind === "choice") {
    const label = (option: string) => (name === "pictogram" ? PICTOGRAM_LABELS[option] ?? option : TONE_LABEL[option] ?? option);
    return (
      <select id={id} className={inputClass} value={String(value ?? spec.default ?? "")} onChange={(e) => onChange(e.target.value)}>
        {spec.options!.map((o) => <option key={o} value={o}>{label(o)}</option>)}
      </select>
    );
  }
  if (spec.kind === "number") {
    return <input id={id} type="number" className={inputClass} min={spec.min} max={spec.max} value={value === undefined || value === null ? "" : String(value)}
      onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))} />;
  }
  if (spec.kind === "states") {
    const states = (value as { value: number; text: string; tone?: string }[] | undefined) ?? [];
    const set = (next: typeof states) => onChange(next.length ? next : undefined);
    return (
      <div id={id} className="grid gap-1">
        {states.map((s, i) => (
          <div key={i} className="grid grid-cols-[64px_minmax(0,1fr)_minmax(0,1fr)_auto] gap-1">
            <input aria-label="Valor" type="number" className={inputClass} value={s.value}
              onChange={(e) => set(states.map((x, j) => (j === i ? { ...x, value: Number(e.target.value) } : x)))} />
            <input aria-label="Texto" className={inputClass} value={s.text} maxLength={30}
              onChange={(e) => set(states.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))} />
            <select aria-label="Tono" className={inputClass} value={s.tone ?? "neutral"}
              onChange={(e) => set(states.map((x, j) => (j === i ? { ...x, tone: e.target.value } : x)))}>
              {catalog.tones.map((t) => <option key={t} value={t}>{TONE_LABEL[t]}</option>)}
            </select>
            <Button variant="ghost" aria-label="Quitar estado" icon={Trash2} onClick={() => set(states.filter((_, j) => j !== i))} />
          </div>
        ))}
        <Button icon={Plus} disabled={states.length >= (spec.max ?? 16)} onClick={() => set([...states, { value: states.length, text: `Estado ${states.length}`, tone: "neutral" }])}>Agregar estado</Button>
      </div>
    );
  }
  return <input id={id} className={inputClass} maxLength={spec.max} value={String(value ?? "")} onChange={(e) => onChange(e.target.value || undefined)} />;
}

const PROP_LABEL: Record<string, string> = {
  text: "Texto", size: "Tamaño", align: "Alineación", label: "Etiqueta", decimals: "Decimales", on_text: "Texto encendido",
  off_text: "Texto apagado", on_tone: "Tono encendido", off_tone: "Tono apagado", states: "Estados", default_text: "Texto por defecto",
  min: "Mínimo", max: "Máximo", orientation: "Orientación", pictogram: "Pictograma", window_minutes: "Ventana (minutos)", min_severity: "Severidad mínima",
};
const BINDING_LABEL: Record<string, string> = { tag: "Tag", level: "Nivel", running: "En marcha", fault: "Falla", open: "Abierta", tags: "Tags" };

function Properties({
  widget, spec, catalog, errors, names, remember, onChange, onRemove,
}: {
  widget: Widget;
  spec: WidgetType;
  catalog: Catalog;
  errors: [string, string[]][];
  names: ReturnType<typeof useTagNames>[0];
  remember: ReturnType<typeof useTagNames>[1];
  onChange: (patch: Partial<Widget>) => void;
  onRemove: () => void;
}) {
  const fieldErrors = (suffix: string) => errors.filter(([p]) => p.endsWith(suffix)).flatMap(([, list]) => list);
  const setProp = (key: string, value: unknown) => {
    const props = { ...(widget.props ?? {}) };
    if (value === undefined) delete props[key];
    else props[key] = value;
    onChange({ props });
  };
  const setBinding = (key: string, value: string | string[] | undefined) => {
    const bindings = { ...(widget.bindings ?? {}) };
    if (value === undefined || (Array.isArray(value) && value.length === 0)) delete bindings[key];
    else bindings[key] = value;
    onChange({ bindings });
  };
  return (
    <Card title={`${spec.label} · ${widget.id}`} actions={<Button variant="ghost" icon={Trash2} onClick={onRemove}>Quitar</Button>}>
      <div className="grid gap-3">
        <div className="grid grid-cols-4 gap-1">
          {(["x", "y", "w", "h"] as const).map((k) => (
            <label key={k} className="text-xs text-muted">{{ x: "Columna", y: "Fila", w: "Ancho", h: "Alto" }[k]}
              <input type="number" className={inputClass} value={k === "x" || k === "y" ? widget[k] + 1 : widget[k]}
                onChange={(e) => onChange({ [k]: Number(e.target.value) - (k === "x" || k === "y" ? 1 : 0) })} />
            </label>
          ))}
        </div>
        {fieldErrors(".position").concat(fieldErrors(".size")).map((m) => <p key={m} className="text-xs text-danger">{m}</p>)}
        <div className="flex items-center gap-2 text-sm">
          <span className="text-muted">Capa {widget.z ?? 0}</span>
          <Button variant="ghost" icon={ArrowUp} aria-label="Subir capa" onClick={() => onChange({ z: Math.min(99, (widget.z ?? 0) + 1) })} />
          <Button variant="ghost" icon={ArrowDown} aria-label="Bajar capa" onClick={() => onChange({ z: Math.max(0, (widget.z ?? 0) - 1) })} />
        </div>
        {Object.entries(spec.bindings).map(([key, binding]) => (
          <Field key={key} label={`${BINDING_LABEL[key] ?? key}${binding.required ? "" : " (opcional)"}`} error={fieldErrors(`.bindings.${key}`)}
            hint={`Acepta ${binding.types.join(", ")}${binding.multiple ? `, hasta ${binding.multiple}` : ""}.`}>
            {(id) => binding.multiple ? (
              <div className="grid gap-1">
                {((widget.bindings?.[key] as string[] | undefined) ?? []).map((tagId) => (
                  <span key={tagId} className="flex items-center justify-between rounded bg-subtle px-2 py-1 text-sm">
                    {names[tagId]?.code ?? tagId}
                    <Button variant="ghost" aria-label="Quitar tag" icon={Trash2} onClick={() => setBinding(key, ((widget.bindings?.[key] as string[]) ?? []).filter((t) => t !== tagId))} />
                  </span>
                ))}
                {((widget.bindings?.[key] as string[] | undefined) ?? []).length < binding.multiple && (
                  <TagPicker id={id} value={undefined} types={binding.types} names={names} onRemember={remember} allowEmpty
                    onChange={(tagId) => tagId && setBinding(key, [...(((widget.bindings?.[key] as string[]) ?? []).filter((t) => t !== tagId)), tagId])} />
                )}
              </div>
            ) : (
              <TagPicker id={id} value={widget.bindings?.[key] as string | undefined} types={binding.types} names={names} onRemember={remember}
                allowEmpty={!binding.required} onChange={(tagId) => setBinding(key, tagId)} />
            )}
          </Field>
        ))}
        {Object.entries(spec.props).map(([key, prop]) => (
          <Field key={key} label={PROP_LABEL[key] ?? key} error={fieldErrors(`.props.${key}`)}>
            {(id) => <PropInput id={id} name={key} spec={prop} value={widget.props?.[key]} catalog={catalog} onChange={(v) => setProp(key, v)} />}
          </Field>
        ))}
        <Field label="Mostrar solo si (opcional)" error={fieldErrors(".visibility")} hint="Un tag sí/no decide si el widget se ve.">
          {(id) => (
            <div className="grid gap-1">
              <TagPicker id={id} value={widget.visibility?.tag} types={["bool"]} names={names} onRemember={remember} allowEmpty
                onChange={(tagId) => onChange({ visibility: tagId ? { tag: tagId, equals: widget.visibility?.equals ?? true } : undefined })} />
              {widget.visibility && (
                <select aria-label="Valor que lo muestra" className={inputClass} value={String(widget.visibility.equals ?? true)}
                  onChange={(e) => onChange({ visibility: { ...widget.visibility!, equals: e.target.value === "true" } })}>
                  <option value="true">Cuando el tag está activo</option>
                  <option value="false">Cuando el tag está inactivo</option>
                </select>
              )}
            </div>
          )}
        </Field>
      </div>
    </Card>
  );
}

function Versions({ screen, onRollback, onDiscard, onRetire }: { screen: Screen; onRollback: (n: number) => void; onDiscard: () => void; onRetire: () => void }) {
  return (
    <Card title="Versiones">
      <ul className="grid gap-2 text-sm">
        {(screen.versions ?? []).map((v) => (
          <li key={v.number} className="flex flex-wrap items-center justify-between gap-1">
            <span className="flex flex-col">
              <span className="flex items-center gap-2">Versión {v.number} <Badge tone={VERSION_STATE[v.state].tone}>{VERSION_STATE[v.state].label}</Badge></span>
              <span className="text-xs text-muted">
                {v.state === "draft" ? `Creada por ${v.created_by}` : `Publicada por ${v.published_by} · ${formatTime(v.published_at)}`}
                {v.based_on ? ` · basada en la ${v.based_on}` : ""}
              </span>
            </span>
            {v.state === "retired" && <Button variant="ghost" icon={RotateCcw} onClick={() => onRollback(v.number)}>Volver a esta</Button>}
            {v.state === "draft" && screen.published && <Button variant="ghost" icon={Trash2} onClick={onDiscard}>Descartar</Button>}
            {v.state === "published" && <Button variant="ghost" onClick={onRetire}>Retirar</Button>}
          </li>
        ))}
      </ul>
    </Card>
  );
}
