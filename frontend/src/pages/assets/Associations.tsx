import { useState } from "react";
import { Pencil, Plus } from "lucide-react";
import { ApiError, api } from "../../api/client";
import { DRIVERS, ROLES, labelOf, type Association, type Device, type Equipment, type Page } from "../../api/assets";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { StatusFilter, fieldError, useCaps } from "../catalog/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";
import { ActiveAction, AssetsLayout, LifecycleBadge, Picker, PlantSelect, RecordForm, useNotice, usePlant } from "./common";

const ENDPOINT = "/assets/equipment-device-associations/";
const link = "font-medium text-accent-text underline-offset-2 hover:underline";

/** Mapa equipo → dispositivo → nodo edge de la planta. */
export function Associations({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<Association | "new" | null>(null);
  const filters = { search: params.get("buscar") ?? "", is_active: params.get("estado") ?? "", role: params.get("rol") ?? "" };
  const paging = listParams(params, "equipment");
  const list = useApi<Page<Association>>(caps.view_resources && plant.id ? buildQuery(ENDPOINT, { plant: plant.id, ...filters }, paging) : null, plant.version + tick);
  const layout = { route: "/recursos/asociaciones", title: "Asociaciones", params } as const;
  if (!caps.view_resources) return <AssetsLayout {...layout} description="Recursos industriales."><NoAccess /></AssetsLayout>;
  const columns: Column<Association>[] = [
    { key: "equipment", label: "Equipo", sort: "equipment", render: (a) => <a className={link} href={href("/recursos/equipos", { planta: plant.id, ver: a.equipment })}><span className="font-technical">{a.equipment_detail.code}</span> · {a.equipment_detail.name}</a> },
    { key: "role", label: "Rol", sort: "role", render: (a) => labelOf(ROLES, a.role) },
    { key: "device", label: "Dispositivo", sort: "device", render: (a) => <a className={link} href={href("/recursos/dispositivos", { planta: plant.id, ver: a.device })}><span className="font-technical">{a.device_detail.code}</span> · {a.device_detail.name}</a> },
    { key: "device-status", label: "Estado administrativo", render: (a) => <LifecycleBadge status={a.device_detail.lifecycle_status} /> },
    { key: "driver", label: "Driver previsto", render: (a) => labelOf(DRIVERS, a.device_detail.planned_driver) },
    { key: "node", label: "Nodo edge", render: (a) => a.device_detail.edge_node?.code ?? "Sin asignar" },
    { key: "active", label: "Asociación", render: (a) => <ActiveBadge active={a.is_active} /> },
  ];
  const filtered = Object.values(filters).some(Boolean);
  return (
    <AssetsLayout
      {...layout}
      description="Qué dispositivo corresponde a cada equipo y por qué nodo se conectaría."
      context={plant.label}
      actions={caps.manage_devices && plant.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nueva asociación</Button>}
    >
      {notice}
      <FilterBar label="Filtrar asociaciones">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <SearchField value={filters.search} placeholder="Equipo o dispositivo" />
        <FilterSelect label="Rol" param="rol" value={filters.role} options={ROLES} />
        <StatusFilter value={filters.is_active} />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, estado: null, rol: null, pagina: null })}>Limpiar filtros</Button>}
      </FilterBar>
      {!plant.id ? plant.ready && <StateView state="empty" description="No tienes plantas en tu alcance." /> : (
        <ListSection
          label="Asociaciones"
          state={list}
          columns={columns}
          ordering={paging.ordering}
          defaultOrdering="equipment"
          rowKey={(a) => a.id}
          filtered={filtered}
          emptyText="Aún no hay asociaciones en esta planta."
          actions={(a) => a.capabilities.change && a.is_active && (
            <span className="flex justify-end gap-1">
              <button type="button" className={rowButton} onClick={() => setEditing(a)} aria-label={`Editar ${a.equipment_detail.code} con ${a.device_detail.code}`}><Pencil size={15} aria-hidden="true" />Editar</button>
              <ActiveAction endpoint={ENDPOINT} item={{ id: a.id, code: `${a.equipment_detail.code} con ${a.device_detail.code}`, is_active: true }} canActivate={false} onDone={done} message="El dispositivo deja de estar asociado a este equipo. Para volver a asociarlo, crea una asociación nueva." />
            </span>
          )}
        />
      )}
      {editing && (
        <AssociationForm
          plant={plant.id}
          item={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(a) => { setEditing(null); done(`Asociación de ${a.equipment_detail.code} con ${a.device_detail.code} guardada.`); }}
        />
      )}
    </AssetsLayout>
  );
}

/** Asocia un dispositivo a un equipo, o cambia el rol de una asociación existente. */
export function AssociationForm({ plant, equipment, item = null, onClose, onSaved }: {
  plant: string; equipment?: Equipment; item?: Association | null; onClose: () => void; onSaved: (a: Association) => void;
}) {
  const [target, setTarget] = useState(item?.equipment ?? equipment?.id ?? "");
  const [device, setDevice] = useState(item?.device ?? "");
  const [role, setRole] = useState(item?.role ?? "primary");
  const [missing, setMissing] = useState(false);
  return (
    <RecordForm
      title={item ? "Editar asociación" : "Asociar dispositivo"}
      onClose={onClose}
      onSubmit={async () => {
        setMissing(!target);
        if (!target) throw new ApiError(0, "Selecciona un equipo.");
        onSaved(item
          ? await api<Association>(`${ENDPOINT}${item.id}/`, { method: "PATCH", body: { role } })
          : await api<Association>(`/assets/equipment/${target}/devices/`, { method: "POST", body: { device, role } }));
      }}
    >
      {(f) => (
        <FormSection title="Asociación" description="Un equipo tiene como máximo un dispositivo principal activo.">
          <Field label="Equipo" required span={6} error={missing ? "Selecciona un equipo." : undefined}>{({ id, invalid }) => (
            <Picker<Equipment> id={id} invalid={invalid} disabled={Boolean(item ?? equipment)} path={`/assets/equipment/?plant=${plant}&ordering=code`} value={target} onChange={setTarget} filter={(e) => e.lifecycle_status !== "retired"} current={item ? `${item.equipment_detail.code} · ${item.equipment_detail.name}` : equipment && `${equipment.code} · ${equipment.name}`} empty="Selecciona…" searchLabel="Buscar equipo" />
          )}</Field>
          <Field label="Dispositivo" required span={6} error={fieldError(f, "device")}>{({ id, invalid }) => (
            <Picker<Device> id={id} invalid={invalid} disabled={Boolean(item)} path={`/assets/device-definitions/?plant=${plant}&ordering=code`} value={device} onChange={setDevice} filter={(d) => d.lifecycle_status !== "retired"} current={item ? `${item.device_detail.code} · ${item.device_detail.name}` : undefined} empty="Selecciona…" searchLabel="Buscar dispositivo" />
          )}</Field>
          <Field label="Rol" required error={fieldError(f, "role")}>{({ id, invalid }) => <Select id={id} value={role} onChange={(event) => setRole(event.target.value)} invalid={invalid}>{ROLES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}
