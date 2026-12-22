import { useState, type FormEvent } from "react";
import { Pencil, Plus } from "lucide-react";
import { ApiError, api } from "../../api/client";
import { CRITICALITY, ROLES, labelOf, type Association, type CapabilityValue, type CapabilityValues, type Equipment, type Page, type Signal, type Unit } from "../../api/assets";
import { formatDateTime } from "../../api/security";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { HistoryList } from "../catalog/common";
import { rowButton } from "../security/common";
import { AssociationForm } from "./Associations";
import { EquipmentStatusActions } from "./Equipment";
import { SignalForm, SignalSummary } from "./Signals";
import { ActiveAction, ErrorAlert, Facts, LifecycleBadge, toApiError, useNotice } from "./common";

const SECTIONS = [["ficha", "Ficha"], ["capacidades", "Capacidades"], ["dispositivos", "Dispositivos"], ["senales", "Señales"], ["historial", "Historial"]] as const;

type Props = { id: string; params: URLSearchParams; version: number; onEdit: (e: Equipment) => void; onChanged: (message: string) => void; onClose: () => void };

/** Ficha del equipo por secciones (`seccion` en la URL). */
export function EquipmentDetail({ id, params, version, onEdit, onChanged, onClose }: Props) {
  const detail = useApi<Equipment>(`/assets/equipment/${id}/`, version);
  const e = detail.data;
  const sections = SECTIONS.filter(([key]) => key !== "historial" || e?.capabilities.view_history);
  const section = sections.find(([key]) => key === params.get("seccion"))?.[0] ?? "ficha";
  const retired = e?.lifecycle_status === "retired";
  return (
    <Modal title={e ? `${e.code} · ${e.name}` : "Equipo"} description={e ? `${e.plant_detail.name} · ${e.area_detail.name}${e.line_detail ? ` · ${e.line_detail.name}` : ""}` : undefined} onClose={onClose}>
      <div className="space-y-5 px-5 py-5 sm:px-6">
        {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} compact />}
        {!e && !detail.error && <StateView state="loading" compact />}
        {e && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm text-muted">Estado administrativo</span>
              <LifecycleBadge status={e.lifecycle_status} />
              {e.capabilities.change && (
                <span className="flex flex-wrap gap-1">
                  {!retired && <button type="button" className={rowButton} onClick={() => onEdit(e)}><Pencil size={15} aria-hidden="true" />Editar</button>}
                  <EquipmentStatusActions item={e} onDone={onChanged} />
                </span>
              )}
            </div>
            <nav aria-label="Secciones del equipo" className="overflow-x-auto border-b border-line">
              <ul className="flex min-w-max gap-1">
                {sections.map(([key, label]) => (
                  <li key={key}>
                    <button type="button" aria-current={section === key ? "true" : undefined} onClick={() => updateParams({ seccion: key === "ficha" ? null : key }, { replace: true })} className={`ig-touch -mb-px min-h-11 border-b-2 px-3 text-sm font-medium ${section === key ? "border-accent text-accent-text" : "border-transparent text-muted hover:text-fg"}`}>{label}</button>
                  </li>
                ))}
              </ul>
            </nav>
            {section === "ficha" && (
              <>
                {e.description && <p className="text-sm">{e.description}</p>}
                <Facts
                  rows={[
                    ["Tipo", e.equipment_type_detail.name],
                    ["Criticidad", labelOf(CRITICALITY, e.criticality)],
                    ["Área", e.area_detail.name],
                    ["Línea", e.line_detail?.name],
                    ["Pertenece a", e.parent_detail && `${e.parent_detail.code} · ${e.parent_detail.area.name}${e.parent_detail.line ? ` · ${e.parent_detail.line.name}` : ""}`],
                    ...(retired ? [["Reemplazado por", e.replaced_by_detail && `${e.replaced_by_detail.code} · ${e.replaced_by_detail.name}`] as [string, string | null]] : []),
                    ["Fabricante", e.manufacturer],
                    ["Modelo", e.model],
                    ["Número de serie", e.serial_number],
                    ["Código de activo", e.asset_tag],
                    ["Fecha de instalación", e.installation_date],
                    ["Creado", `${formatDateTime(e.created_at)} · ${e.created_by || "—"}`],
                    ["Modificado", `${formatDateTime(e.updated_at)} · ${e.updated_by || "—"}`],
                  ]}
                />
              </>
            )}
            {section === "capacidades" && <Capabilities equipment={e} canEdit={e.capabilities.change && !retired} />}
            {section === "dispositivos" && <Devices equipment={e} canEdit={e.capabilities.manage_devices && !retired} />}
            {section === "senales" && <Signals equipment={e} canEdit={e.capabilities.manage_signals && !retired} />}
            {section === "historial" && <HistoryList key={version} path={`/assets/equipment/${e.id}/history/`} />}
          </>
        )}
      </div>
    </Modal>
  );
}

type Draft = { value: string; uom: string };
const asText = (value: CapabilityValue["value"]) => (value === null ? "" : typeof value === "boolean" ? String(value) : value);
const showValue = (c: CapabilityValue) => (c.value === null ? "Sin valor" : typeof c.value === "boolean" ? (c.value ? "Sí" : "No") : `${c.value}${c.uom_detail ? ` ${c.uom_detail.symbol}` : ""}`);

function Capabilities({ equipment, canEdit }: { equipment: Equipment; canEdit: boolean }) {
  const path = `/assets/equipment/${equipment.id}/capabilities/`;
  const list = useApi<CapabilityValues>(path);
  const [saved, setSaved] = useState<CapabilityValues | null>(null);
  const { done, view: notice } = useNotice();
  const [editing, setEditing] = useState(false);
  const data = saved ?? list.data;
  return (
    <section aria-label="Capacidades del equipo" className="space-y-3">
      {notice}
      {list.error && <ApiErrorView error={list.error} onRetry={list.reload} compact />}
      {!data && !list.error && <StateView state="loading" compact />}
      {data?.results.length === 0 && <p className="text-sm text-muted">El tipo de este equipo no define capacidades.</p>}
      {data && data.results.length > 0 && !editing && (
        <>
          <Facts rows={data.results.map((c) => [`${c.name}${c.required ? " (obligatoria)" : ""}${c.is_active ? "" : " (definición inactiva)"}`, showValue(c)])} />
          {canEdit && <Button type="button" variant="secondary" onClick={() => setEditing(true)}><Pencil size={16} aria-hidden="true" />Editar capacidades</Button>}
        </>
      )}
      {data && editing && (
        <CapabilityEditor
          path={path}
          rows={data.results.filter((c) => c.is_active)}
          onCancel={() => setEditing(false)}
          onSaved={(value) => { setSaved(value); setEditing(false); done("Capacidades guardadas."); }}
        />
      )}
    </section>
  );
}

/** Edita todas las capacidades a la vez: se guardan todas o ninguna. */
function CapabilityEditor({ path, rows, onCancel, onSaved }: { path: string; rows: CapabilityValue[]; onCancel: () => void; onSaved: (value: CapabilityValues) => void }) {
  const units = useApi<Page<Unit>>("/catalog/units/?page_size=100&is_active=true");
  const [form, setForm] = useState<Record<string, Draft>>(() => Object.fromEntries(rows.map((c) => [c.definition, { value: asText(c.value), uom: c.uom ?? "" }])));
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const put = (id: string, changes: Partial<Draft>) => setForm((f) => ({ ...f, [id]: { ...f[id], ...changes } }));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const values = rows.filter((c) => form[c.definition].value.trim() !== "").map((c) => {
      const draft = form[c.definition];
      return { definition: c.definition, value: c.data_type === "boolean" ? draft.value === "true" : draft.value.trim(), uom: c.unit_dimension ? draft.uom || null : null };
    });
    try {
      onSaved(await api<CapabilityValues>(path, { method: "PUT", body: { values } }));
    } catch (reason) {
      setError(toApiError(reason));
      setBusy(false);
    }
  };
  return (
    <form onSubmit={(event) => void submit(event)} noValidate className="space-y-4" aria-label="Editar capacidades">
      {error && <ErrorAlert error={error} />}
      {error && Object.keys(error.fields).length > 0 && (
        <ul className="list-disc pl-5 text-sm text-danger">{Object.values(error.fields).flat().map((text) => <li key={text}>{text}</li>)}</ul>
      )}
      {rows.map((c) => {
        const id = `cap-${c.definition}`;
        const range = [c.minimum_value !== null && `mínimo ${c.minimum_value}`, c.maximum_value !== null && `máximo ${c.maximum_value}`].filter(Boolean).join(", ");
        // Los límites están en la unidad base de la dimensión.
        const base = c.unit_dimension ? units.data?.results.find((u) => u.is_base && u.dimension === c.unit_dimension)?.symbol : undefined;
        return (
          <div key={c.definition} className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_12rem]">
            <div>
              <label htmlFor={id} className="mb-1.5 block text-sm font-medium text-fg">{c.name}{c.required ? <span className="text-danger" aria-hidden="true"> *</span> : <span className="font-normal text-muted"> (opcional)</span>}</label>
              {c.data_type === "boolean" ? (
                <Select id={id} value={form[c.definition].value} onChange={(event) => put(c.definition, { value: event.target.value })}><option value="">Sin valor</option><option value="true">Sí</option><option value="false">No</option></Select>
              ) : (
                <TextInput id={id} inputMode={c.data_type === "text" ? undefined : "decimal"} value={form[c.definition].value} onChange={(event) => put(c.definition, { value: event.target.value })} maxLength={500} />
              )}
              {range && <p className="mt-1 text-xs text-muted">Rango: {range}{base ? ` (en ${base})` : ""}.</p>}
            </div>
            {c.unit_dimension && (
              <div>
                <label htmlFor={`${id}-u`} className="mb-1.5 block text-sm font-medium text-fg">Unidad<span className="sr-only"> de {c.name}</span></label>
                <Select id={`${id}-u`} value={form[c.definition].uom} onChange={(event) => put(c.definition, { uom: event.target.value })}>
                  <option value="">Selecciona…</option>
                  {/* Se ofrecen todas: la API rechaza una unidad de otra dimensión. Las compatibles van primero. */}
                  {[...(units.data?.results ?? [])].sort((a, b) => Number(b.dimension === c.unit_dimension) - Number(a.dimension === c.unit_dimension)).map((u) => <option key={u.id} value={u.id}>{u.name} ({u.symbol})</option>)}
                </Select>
              </div>
            )}
          </div>
        );
      })}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="secondary" onClick={onCancel}>Cancelar</Button>
        <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar capacidades"}</Button>
      </div>
    </form>
  );
}

function Devices({ equipment, canEdit }: { equipment: Equipment; canEdit: boolean }) {
  const { tick, done, view: notice } = useNotice();
  const [adding, setAdding] = useState(false);
  const list = useApi<Page<Association>>(`/assets/equipment/${equipment.id}/devices/?page_size=100`, tick);
  return (
    <section aria-label="Dispositivos del equipo" className="space-y-3">
      {notice}
      {canEdit && <Button type="button" variant="secondary" onClick={() => setAdding(true)}><Plus size={16} aria-hidden="true" />Asociar dispositivo</Button>}
      {list.error && <ApiErrorView error={list.error} onRetry={list.reload} compact />}
      {!list.data && !list.error && <StateView state="loading" compact />}
      {list.data?.count === 0 && <p className="text-sm text-muted">Sin dispositivos asociados.</p>}
      <ul className="space-y-2">
        {list.data?.results.map((a) => (
          <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line px-4 py-3 text-sm">
            <span><span className="font-technical">{a.device_detail.code}</span> · {a.device_detail.name}<small className="block text-muted">Rol {labelOf(ROLES, a.role).toLowerCase()} · Nodo {a.device_detail.edge_node?.code ?? "sin asignar"}</small></span>
            <span className="flex items-center gap-2">
              <ActiveBadge active={a.is_active} />
              {canEdit && <ActiveAction endpoint="/assets/equipment-device-associations/" item={{ id: a.id, code: a.device_detail.code, is_active: a.is_active }} canActivate={false} onDone={done} message="El dispositivo deja de estar asociado a este equipo. Para volver a asociarlo, crea una asociación nueva." />}
            </span>
          </li>
        ))}
      </ul>
      {adding && <AssociationForm plant={equipment.plant} equipment={equipment} onClose={() => setAdding(false)} onSaved={(a) => { setAdding(false); done(`Dispositivo ${a.device_detail.code} asociado.`); }} />}
    </section>
  );
}

function Signals({ equipment, canEdit }: { equipment: Equipment; canEdit: boolean }) {
  const { tick, done, view: notice } = useNotice();
  const [adding, setAdding] = useState(false);
  const list = useApi<Page<Signal>>(`/assets/equipment/${equipment.id}/signals/?page_size=100`, tick);
  return (
    <section aria-label="Señales del equipo" className="space-y-3">
      {notice}
      <div className="flex flex-wrap gap-2">
        {canEdit && <Button type="button" variant="secondary" onClick={() => setAdding(true)}><Plus size={16} aria-hidden="true" />Nueva señal</Button>}
        <a className={`${rowButton} min-h-11`} href={href("/recursos/senales", { planta: equipment.plant, equipo: equipment.id })}>Ver en Señales</a>
      </div>
      {list.error && <ApiErrorView error={list.error} onRetry={list.reload} compact />}
      {!list.data && !list.error && <StateView state="loading" compact />}
      {list.data?.count === 0 && <p className="text-sm text-muted">Sin señales.</p>}
      <ul className="space-y-2">
        {list.data?.results.map((s) => (
          <li key={s.id} className="rounded-xl border border-line px-4 py-3 text-sm"><SignalSummary signal={s} /></li>
        ))}
      </ul>
      {adding && <SignalForm plant={equipment.plant} equipment={equipment} item={null} onClose={() => setAdding(false)} onSaved={(s) => { setAdding(false); done(`Señal ${s.code} guardada.`); }} />}
    </section>
  );
}
