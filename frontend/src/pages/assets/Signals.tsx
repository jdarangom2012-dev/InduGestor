import { useState } from "react";
import { Eye, Pencil, Plus, TriangleAlert } from "lucide-react";
import { api } from "../../api/client";
import { PURPOSES, SIGNAL_TYPES, labelOf, needsUnit, type Association, type Equipment, type Page, type Signal, type SignalType, type StateDefinition, type StateMapping, type Unit } from "../../api/assets";
import { orNull } from "../../api/catalog";
import { formatDateTime } from "../../api/security";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, Switch, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { HistoryList, StatusFilter, fieldError, useCaps } from "../catalog/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";
import { ActiveAction, AssetsLayout, Facts, Picker, PlantSelect, RecordForm, WRITE_NOTICE, useNotice, usePlant } from "./common";

const ENDPOINT = "/assets/logical-signals/";
const MAPPINGS = "/assets/signal-state-mappings/";

/** Aviso junto a cada solicitud de escritura. */
export function WriteNotice() {
  return <span className="inline-flex items-center gap-1 whitespace-nowrap text-xs font-semibold text-warning"><TriangleAlert size={13} className="shrink-0" aria-hidden="true" />{WRITE_NOTICE}</span>;
}

/** Resumen de una señal para la ficha del equipo. */
export function SignalSummary({ signal: s }: { signal: Signal }) {
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="min-w-0 font-medium text-fg"><span className="font-technical">{s.code}</span> · {s.name}</p>
        <ActiveBadge active={s.is_active} />
      </div>
      <p className="mt-1 text-xs text-muted">{[labelOf(PURPOSES, s.purpose), labelOf(SIGNAL_TYPES, s.data_type), s.uom_detail?.symbol ?? "sin unidad", s.device_detail ? `dispositivo ${s.device_detail.code}` : "sin dispositivo", s.is_required_for_operation && "requerida"].filter(Boolean).join(" · ")}</p>
      {s.writable_requested && <p className="mt-1">Escritura solicitada. <WriteNotice /></p>}
    </>
  );
}

/** Señales lógicas de la planta: significado, unidad y dispositivo previsto, sin dirección PLC. */
export function Signals({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<Signal | "new" | null>(null);
  const filters = {
    search: params.get("buscar") ?? "",
    purpose: params.get("proposito") ?? "",
    data_type: params.get("dato") ?? "",
    writable_requested: params.get("escritura") ?? "",
    is_active: params.get("estado") ?? "",
    equipment: params.get("equipo") ?? "",
    device: params.get("dispositivo") ?? "",
  };
  const paging = listParams(params, "code");
  const viewId = params.get("ver");
  const ready = caps.view_resources && plant.id !== "";
  const list = useApi<Page<Signal>>(ready ? buildQuery(ENDPOINT, { plant: plant.id, ...filters }, paging) : null, plant.version + tick);
  const layout = { route: "/recursos/senales", title: "Señales lógicas", params } as const;
  if (!caps.view_resources) return <AssetsLayout {...layout} description="Recursos industriales."><NoAccess /></AssetsLayout>;
  const columns: Column<Signal>[] = [
    { key: "code", label: "Código", sort: "code", render: (s) => <span className="font-technical">{s.code}</span> },
    { key: "name", label: "Nombre", sort: "name", render: (s) => s.name },
    { key: "equipment", label: "Equipo", sort: "equipment", render: (s) => s.equipment_detail.code },
    { key: "purpose", label: "Propósito", sort: "purpose", render: (s) => labelOf(PURPOSES, s.purpose) },
    { key: "type", label: "Dato", sort: "data_type", render: (s) => `${labelOf(SIGNAL_TYPES, s.data_type)}${s.uom_detail ? ` (${s.uom_detail.symbol})` : ""}` },
    { key: "device", label: "Dispositivo", render: (s) => s.device_detail?.code ?? "—" },
    { key: "write", label: "Escritura", render: (s) => (s.writable_requested ? <span>Solicitada<span className="block"><WriteNotice /></span></span> : "No") },
    { key: "status", label: "Estado", sort: "is_active", render: (s) => <ActiveBadge active={s.is_active} /> },
  ];
  const filtered = Object.values(filters).some(Boolean);
  const scoped = filters.equipment || filters.device;
  return (
    <AssetsLayout
      {...layout}
      description="Qué representa cada señal del equipo. No contiene direcciones, valores actuales ni lecturas."
      context={plant.label}
      actions={caps.manage_signals && plant.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nueva señal</Button>}
    >
      {notice}
      <FilterBar label="Filtrar señales">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <SearchField value={filters.search} placeholder="Señal o equipo" />
        <FilterSelect label="Propósito" param="proposito" value={filters.purpose} options={PURPOSES} />
        <FilterSelect label="Tipo de dato" param="dato" value={filters.data_type} options={SIGNAL_TYPES} />
        <FilterSelect label="Escritura solicitada" param="escritura" value={filters.writable_requested} options={[["true", "Sí"], ["false", "No"]]} />
        <StatusFilter value={filters.is_active} />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, proposito: null, dato: null, escritura: null, estado: null, equipo: null, dispositivo: null, pagina: null })}>Limpiar filtros</Button>}
      </FilterBar>
      {scoped && <p className="mb-3 text-sm text-muted">Se muestran solo las señales del {filters.equipment ? "equipo" : "dispositivo"} elegido. Usa «Limpiar filtros» para ver todas.</p>}
      {!plant.id ? plant.ready && <StateView state="empty" description="No tienes plantas en tu alcance." /> : (
        <ListSection
          label="Señales lógicas"
          state={list}
          columns={columns}
          ordering={paging.ordering}
          defaultOrdering="code"
          rowKey={(s) => s.id}
          filtered={filtered}
          emptyText="Aún no hay señales en esta planta."
          actions={(s) => (
            <span className="flex justify-end gap-1">
              <button type="button" className={rowButton} onClick={() => updateParams({ ver: s.id })} aria-label={`Ver ${s.code}`}><Eye size={15} aria-hidden="true" />Ver</button>
              {s.capabilities.change && <button type="button" className={rowButton} onClick={() => setEditing(s)} aria-label={`Editar ${s.code}`}><Pencil size={15} aria-hidden="true" />Editar</button>}
              {s.capabilities.change && <ActiveAction endpoint={ENDPOINT} item={s} onDone={done} message="La señal deja de publicarse. Su historial se conserva." />}
            </span>
          )}
        />
      )}
      {viewId && <SignalDetail key={viewId} id={viewId} version={tick} onClose={() => updateParams({ ver: null })} />}
      {editing && plant.id && <SignalForm plant={plant.id} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={(s) => { setEditing(null); done(`Señal ${s.code} guardada.`); }} />}
    </AssetsLayout>
  );
}

function SignalDetail({ id, version, onClose }: { id: string; version: number; onClose: () => void }) {
  const detail = useApi<Signal>(`${ENDPOINT}${id}/`, version);
  const s = detail.data;
  return (
    <Modal title={s ? `${s.code} · ${s.name}` : "Señal"} description={s ? `Equipo ${s.equipment_detail.code} · ${s.equipment_detail.name}` : undefined} onClose={onClose}>
      <div className="space-y-5 px-5 py-5 sm:px-6">
        {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} compact />}
        {!s && !detail.error && <StateView state="loading" compact />}
        {s && (
          <>
            {s.description && <p className="text-sm">{s.description}</p>}
            <Facts
              rows={[
                ["Propósito", labelOf(PURPOSES, s.purpose)],
                ["Tipo de dato", labelOf(SIGNAL_TYPES, s.data_type)],
                ["Unidad", s.uom_detail ? `${s.uom_detail.name} (${s.uom_detail.symbol})` : s.dimensionless_reason ? `Adimensional: ${s.dimensionless_reason}` : "Sin unidad"],
                ["Dispositivo previsto", s.device_detail && `${s.device_detail.code} · ${s.device_detail.name}`],
                ["Requerida para operar", s.is_required_for_operation ? "Sí" : "No"],
                ["Escritura solicitada", s.writable_requested ? <span key="w">Sí. <WriteNotice /></span> : "No"],
                ["Escritura efectiva", "No"],
                ["Estado", s.is_active ? "Activa" : "Inactiva"],
                ["Modificado", `${formatDateTime(s.updated_at)} · ${s.updated_by || "—"}`],
              ]}
            />
            {s.purpose === "state" && <Mappings signal={s} />}
            {s.capabilities.view_history && <HistoryList path={`${ENDPOINT}${s.id}/history/`} />}
          </>
        )}
      </div>
    </Modal>
  );
}

/** Traducción de cada valor de la señal a un estado del equipo. */
function Mappings({ signal }: { signal: Signal }) {
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<StateMapping | "new" | null>(null);
  const list = useApi<Page<StateMapping>>(`${ENDPOINT}${signal.id}/state-mappings/?page_size=100`, tick);
  const manage = signal.capabilities.change;
  return (
    <section aria-labelledby="state-mappings" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="state-mappings" className="text-base font-semibold text-heading">Mapeo de estados</h3>
        {manage && <Button type="button" variant="secondary" onClick={() => setEditing("new")}><Plus size={16} aria-hidden="true" />Nuevo mapeo</Button>}
      </div>
      {notice}
      {list.error && <ApiErrorView error={list.error} onRetry={list.reload} compact />}
      {!list.data && !list.error && <StateView state="loading" compact />}
      {list.data?.count === 0 && <p className="text-sm text-muted">Sin mapeos: una señal de estado los necesita para publicarse.</p>}
      <ul className="space-y-2">
        {list.data?.results.map((m) => (
          <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line px-4 py-3 text-sm">
            <span><span className="font-technical">{m.raw_value}</span> → {m.state_detail.name}<small className="block text-muted">{m.state_detail.category_label}{m.label && ` · ${m.label}`}</small></span>
            <span className="flex flex-wrap items-center gap-1">
              <ActiveBadge active={m.is_active} />
              {manage && m.is_active && <button type="button" className={rowButton} onClick={() => setEditing(m)} aria-label={`Editar mapeo ${m.raw_value}`}><Pencil size={15} aria-hidden="true" />Editar</button>}
              {manage && <ActiveAction endpoint={MAPPINGS} item={{ id: m.id, code: `mapeo ${m.raw_value}`, is_active: m.is_active }} canActivate={false} onDone={done} message="El valor deja de tener un estado asignado. Puedes crear otro mapeo para el mismo valor." />}
            </span>
          </li>
        ))}
      </ul>
      {editing && <MappingForm signal={signal} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={(m) => { setEditing(null); done(`Mapeo ${m.raw_value} guardado.`); }} />}
    </section>
  );
}

function MappingForm({ signal, item, onClose, onSaved }: { signal: Signal; item: StateMapping | null; onClose: () => void; onSaved: (m: StateMapping) => void }) {
  const states = useApi<{ results: StateDefinition[] }>("/assets/state-definitions/");
  const [form, setForm] = useState({ raw_value: item?.raw_value ?? "", state_definition: item?.state_definition ?? "", label: item?.label ?? "" });
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: event.target.value }));
  const hint = { boolean: "Escribe true o false.", integer: "Escribe un número entero." }[signal.data_type as string] ?? "Escribe el texto exacto.";
  return (
    <RecordForm
      title={item ? `Editar mapeo ${item.raw_value}` : "Nuevo mapeo"}
      onClose={onClose}
      onSubmit={async () => onSaved(item
        ? await api<StateMapping>(`${MAPPINGS}${item.id}/`, { method: "PATCH", body: form })
        : await api<StateMapping>(`${ENDPOINT}${signal.id}/state-mappings/`, { method: "POST", body: form }))}
    >
      {(f) => (
        <FormSection title="Mapeo" description={`Señal ${signal.code}`}>
          <Field label="Valor de la señal" required error={fieldError(f, "raw_value")} hint={hint}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus value={form.raw_value} onChange={set("raw_value")} invalid={invalid} maxLength={64} aria-describedby={describedBy} />}</Field>
          <Field label="Estado del equipo" required error={fieldError(f, "state_definition")}>{({ id, invalid, describedBy }) => (
            <Select id={id} value={form.state_definition} onChange={set("state_definition")} invalid={invalid} aria-describedby={describedBy}>
              <option value="">Selecciona…</option>
              {(states.data?.results ?? []).map((s) => <option key={s.code} value={s.code}>{s.name} ({s.category_label})</option>)}
            </Select>
          )}</Field>
          <Field label="Etiqueta" span={6} error={fieldError(f, "label")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.label} onChange={set("label")} invalid={invalid} maxLength={100} aria-describedby={describedBy} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}

/** Formulario de señal. Solo ofrece los dispositivos asociados al equipo elegido. */
export function SignalForm({ plant, equipment, item, onClose, onSaved }: { plant: string; equipment?: Equipment; item: Signal | null; onClose: () => void; onSaved: (s: Signal) => void }) {
  const [form, setForm] = useState({
    code: item?.code ?? "",
    name: item?.name ?? "",
    description: item?.description ?? "",
    equipment: item?.equipment ?? equipment?.id ?? "",
    purpose: item?.purpose ?? "measurement",
    data_type: item?.data_type ?? ("decimal" as SignalType),
    uom: item?.uom ?? "",
    dimensionless_reason: item?.dimensionless_reason ?? "",
    device_definition: item?.device_definition ?? "",
    writable_requested: item?.writable_requested ?? false,
    is_required_for_operation: item?.is_required_for_operation ?? false,
  });
  const put = (changes: Partial<typeof form>) => setForm((f) => ({ ...f, ...changes }));
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => put({ [key]: event.target.value });
  const units = useApi<Page<Unit>>("/catalog/units/?page_size=100&is_active=true");
  const devices = useApi<Page<Association>>(form.equipment ? `/assets/equipment/${form.equipment}/devices/?is_active=true&page_size=100` : null);
  const associated = form.equipment ? devices.data?.results ?? [] : [];
  const numeric = form.data_type === "decimal" || form.data_type === "integer";
  const command = form.purpose === "command_request";
  return (
    <RecordForm
      title={item ? `Editar ${item.code}` : "Nueva señal lógica"}
      onClose={onClose}
      onSubmit={async () => {
        const { code, equipment: target, ...rest } = form;
        const body = {
          ...rest,
          uom: numeric ? orNull(form.uom) : null,
          dimensionless_reason: numeric && !form.uom ? form.dimensionless_reason : "",
          device_definition: orNull(form.device_definition),
        };
        onSaved(item
          ? await api<Signal>(`${ENDPOINT}${item.id}/`, { method: "PATCH", body })
          : await api<Signal>(ENDPOINT, { method: "POST", body: { ...body, code, equipment: target || null } }));
      }}
    >
      {(f) => (
        <>
          <FormSection title="Señal" description="Describe el significado. No incluyas direcciones, registros ni identificadores del PLC: se rechazan.">
            <Field label="Equipo" required span={6} error={fieldError(f, "equipment")}>{({ id, invalid }) => (
              <Picker<Equipment> id={id} invalid={invalid} disabled={Boolean(item ?? equipment)} path={`/assets/equipment/?plant=${plant}&ordering=code`} value={form.equipment} onChange={(v) => put({ equipment: v, device_definition: "" })} filter={(e) => e.lifecycle_status !== "retired"} current={item ? `${item.equipment_detail.code} · ${item.equipment_detail.name}` : equipment && `${equipment.code} · ${equipment.name}`} empty="Selecciona…" searchLabel="Buscar equipo" />
            )}</Field>
            <Field label="Código" required error={fieldError(f, "code")}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus value={form.code} onChange={set("code")} invalid={invalid} disabled={Boolean(item)} maxLength={50} aria-describedby={describedBy} />}</Field>
            <Field label="Nombre" required error={fieldError(f, "name")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.name} onChange={set("name")} invalid={invalid} maxLength={150} aria-describedby={describedBy} />}</Field>
            <Field label="Propósito" required error={fieldError(f, "purpose")}>{({ id, invalid, describedBy }) => <Select id={id} value={form.purpose} onChange={set("purpose")} invalid={invalid} aria-describedby={describedBy}>{PURPOSES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
            <Field label="Tipo de dato" required error={fieldError(f, "data_type")}>{({ id, invalid, describedBy }) => <Select id={id} value={form.data_type} onChange={set("data_type")} invalid={invalid} aria-describedby={describedBy}>{SIGNAL_TYPES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
            {numeric && (
              <>
                <Field label="Unidad" error={fieldError(f, "uom")} hint={needsUnit(form.purpose, form.data_type) ? "Necesaria, salvo que la magnitud no tenga unidad." : undefined}>{({ id, invalid, describedBy }) => (
                  <Select id={id} value={form.uom} onChange={set("uom")} invalid={invalid} aria-describedby={describedBy}>
                    <option value="">Sin unidad</option>
                    {item?.uom_detail && !units.data?.results.some((u) => u.id === item.uom) && <option value={item.uom_detail.id}>{item.uom_detail.name} ({item.uom_detail.symbol})</option>}
                    {(units.data?.results ?? []).map((u) => <option key={u.id} value={u.id}>{u.name} ({u.symbol})</option>)}
                  </Select>
                )}</Field>
                {!form.uom && <Field label="Por qué no tiene unidad" error={fieldError(f, "dimensionless_reason")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.dimensionless_reason} onChange={set("dimensionless_reason")} invalid={invalid} maxLength={250} aria-describedby={describedBy} />}</Field>}
              </>
            )}
            <Field label="Descripción" span={6} error={fieldError(f, "description")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.description} onChange={set("description")} invalid={invalid} maxLength={2000} aria-describedby={describedBy} />}</Field>
          </FormSection>
          <FormSection title="Dispositivo y uso" description="El dispositivo debe estar asociado antes al equipo.">
            <Field label="Dispositivo previsto" span={6} error={fieldError(f, "device_definition")} hint={form.equipment && devices.data && associated.length === 0 ? "El equipo no tiene dispositivos asociados." : undefined}>{({ id, invalid, describedBy }) => (
              <Select id={id} value={form.device_definition} onChange={set("device_definition")} invalid={invalid} aria-describedby={describedBy}>
                <option value="">Sin dispositivo</option>
                {item?.device_detail && !associated.some((a) => a.device === item.device_definition) && <option value={item.device_detail.id}>{item.device_detail.code} · {item.device_detail.name}</option>}
                {associated.map((a) => <option key={a.id} value={a.device}>{a.device_detail.code} · {a.device_detail.name}</option>)}
              </Select>
            )}</Field>
            <Switch label="Requerida para operar" description="Para publicar, debe tener un dispositivo activo o suspendido." checked={form.is_required_for_operation} onChange={(v) => put({ is_required_for_operation: v })} />
            <Switch label="Escritura solicitada" description={`${WRITE_NOTICE} Solo registra la intención para una fase posterior.`} checked={form.writable_requested} onChange={(v) => put({ writable_requested: v })} />
            {(fieldError(f, "writable_requested") || (command && !form.writable_requested)) && <p className="text-xs font-medium text-danger sm:col-span-6">{fieldError(f, "writable_requested") ?? `Una solicitud de comando exige marcar la escritura solicitada. ${WRITE_NOTICE}`}</p>}
          </FormSection>
        </>
      )}
    </RecordForm>
  );
}
