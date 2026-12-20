import { useState } from "react";
import { Eye, ListTree, Pencil, Plus, Table2 } from "lucide-react";
import { api } from "../../api/client";
import { CRITICALITY, EQUIPMENT_STATUS, labelOf, type Equipment, type EquipmentType, type Page } from "../../api/assets";
import { orNull } from "../../api/catalog";
import type { Area, ProductionLine } from "../../api/organization";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, TextArea, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { fieldError, useCaps } from "../catalog/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";
import { EquipmentDetail } from "./EquipmentDetail";
import { EquipmentTree } from "./EquipmentTree";
import { AssetsLayout, LifecycleActions, LifecycleBadge, Picker, PlantSelect, RecordForm, useNotice, usePlant } from "./common";

const ENDPOINT = "/assets/equipment/";
const ROUTE = "/recursos/equipos";

/** Equipos de la planta en lista o árbol, con ficha, formulario y cambios de estado. */
export function EquipmentPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<Equipment | "new" | null>(null);
  const asTree = params.get("vista") === "arbol";
  const includeRetired = params.get("retirados") === "si";
  const filters = {
    search: params.get("buscar") ?? "",
    lifecycle_status: params.get("estado") ?? "",
    type: params.get("tipo") ?? "",
    area: params.get("area") ?? "",
    line: params.get("linea") ?? "",
    criticality: params.get("criticidad") ?? "",
  };
  const paging = listParams(params, "code");
  const viewId = params.get("ver");
  const ready = caps.view_resources && plant.id !== "";
  const version = plant.version + tick;
  const list = useApi<Page<Equipment>>(ready && !asTree ? buildQuery(ENDPOINT, { plant: plant.id, ...filters }, paging) : null, version);
  const types = useApi<Page<EquipmentType>>(ready && !asTree && plant.company ? `/assets/equipment-types/?company=${plant.company}&page_size=100&ordering=code` : null, plant.version);
  const areas = useApi<Page<Area>>(ready && !asTree ? `/areas/?plant=${plant.id}&page_size=100&ordering=sort_order` : null, plant.version);
  const lines = useApi<Page<ProductionLine>>(ready && !asTree ? `/lines/?plant=${plant.id}&page_size=100` : null, plant.version);
  const layout = { route: ROUTE, title: "Equipos", params } as const;
  if (!caps.view_resources) return <AssetsLayout {...layout} description="Recursos industriales."><NoAccess /></AssetsLayout>;

  const columns: Column<Equipment>[] = [
    { key: "code", label: "Código", sort: "code", render: (e) => <span className="font-technical">{e.code}</span> },
    { key: "name", label: "Nombre", sort: "name", render: (e) => e.name },
    { key: "type", label: "Tipo", sort: "type", render: (e) => e.equipment_type_detail.name },
    { key: "place", label: "Ubicación", render: (e) => <span>{e.area_detail.name}<small className="block text-muted">{e.line_detail?.name ?? "Sin línea"}</small></span> },
    { key: "parent", label: "Pertenece a", render: (e) => e.parent_detail?.code ?? "—" },
    { key: "criticality", label: "Criticidad", sort: "criticality", render: (e) => labelOf(CRITICALITY, e.criticality) },
    { key: "status", label: "Estado", sort: "lifecycle_status", render: (e) => <LifecycleBadge status={e.lifecycle_status} /> },
  ];
  const filtered = Object.values(filters).some(Boolean);
  const named = (rows: { id: string; code: string; name: string }[] | undefined): [string, string][] => (rows ?? []).map((r) => [r.id, r.name]);
  const areaLines = (lines.data?.results ?? []).filter((l) => !filters.area || l.area === filters.area);

  return (
    <AssetsLayout
      {...layout}
      description="Equipos de la planta, su ubicación y lo que contienen."
      context={plant.label}
      actions={(
        <>
          <div role="group" aria-label="Forma de ver los equipos" className="flex gap-1">
            <Button type="button" variant={asTree ? "ghost" : "secondary"} aria-pressed={!asTree} onClick={() => updateParams({ vista: null })}><Table2 size={17} aria-hidden="true" />Lista</Button>
            <Button type="button" variant={asTree ? "secondary" : "ghost"} aria-pressed={asTree} onClick={() => updateParams({ vista: "arbol" })}><ListTree size={17} aria-hidden="true" />Árbol</Button>
          </div>
          {caps.manage_equipment && plant.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nuevo equipo</Button>}
        </>
      )}
    >
      {notice}
      <FilterBar label="Filtrar equipos">
        <PlantSelect value={plant.id} plants={plant.plants} />
        {asTree ? (
          <FilterSelect label="Equipos retirados" param="retirados" value={includeRetired ? "si" : ""} options={[["si", "Mostrar"]]} all="Ocultar" />
        ) : (
          <>
            <SearchField value={filters.search} placeholder="Código, nombre, serie o activo" />
            <FilterSelect label="Estado" param="estado" value={filters.lifecycle_status} options={EQUIPMENT_STATUS} />
            <FilterSelect label="Tipo" param="tipo" value={filters.type} options={named(types.data?.results)} />
            <FilterSelect label="Área" param="area" value={filters.area} options={named(areas.data?.results)} all="Todas" />
            <FilterSelect label="Línea" param="linea" value={filters.line} options={named(areaLines)} all="Todas" />
            <FilterSelect label="Criticidad" param="criticidad" value={filters.criticality} options={CRITICALITY} all="Todas" />
            {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, estado: null, tipo: null, area: null, linea: null, criticidad: null, pagina: null })}>Limpiar filtros</Button>}
          </>
        )}
      </FilterBar>
      {!plant.id && plant.ready && <StateView state="empty" description="No tienes plantas en tu alcance." />}
      {plant.id && asTree && <EquipmentTree key={`${plant.id}-${includeRetired}`} plant={plant.id} includeRetired={includeRetired} version={version} selected={viewId} />}
      {plant.id && !asTree && (
        <ListSection
          label="Equipos"
          state={list}
          columns={columns}
          ordering={paging.ordering}
          defaultOrdering="code"
          rowKey={(e) => e.id}
          filtered={filtered}
          emptyText="Aún no hay equipos en esta planta."
          actions={(e) => (
            <span className="flex justify-end gap-1">
              <button type="button" className={rowButton} onClick={() => updateParams({ ver: e.id })} aria-label={`Ver ${e.code}`}><Eye size={15} aria-hidden="true" />Ver</button>
              {e.capabilities.change && e.lifecycle_status !== "retired" && <button type="button" className={rowButton} onClick={() => setEditing(e)} aria-label={`Editar ${e.code}`}><Pencil size={15} aria-hidden="true" />Editar</button>}
            </span>
          )}
        />
      )}
      {viewId && (
        <EquipmentDetail
          key={viewId}
          id={viewId}
          params={params}
          version={tick}
          onEdit={setEditing}
          onChanged={done}
          onClose={() => updateParams({ ver: null, seccion: null })}
        />
      )}
      {editing && plant.id && (
        <EquipmentForm
          plant={editing === "new" ? plant.id : editing.plant}
          company={plant.company}
          item={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(e) => { setEditing(null); done(`Equipo ${e.code} guardado.`); }}
        />
      )}
    </AssetsLayout>
  );
}

/** Acciones de estado de un equipo; incluye indicar el reemplazo cuando está retirado. */
export function EquipmentStatusActions({ item, onDone }: { item: Equipment; onDone: (message: string) => void }) {
  const [replacing, setReplacing] = useState(false);
  const [replacement, setReplacement] = useState(item.replaced_by ?? "");
  return (
    <>
      <LifecycleActions kind="equipment" endpoint={ENDPOINT} item={item} onDone={onDone} />
      {item.lifecycle_status === "retired" && <button type="button" className={rowButton} onClick={() => setReplacing(true)}>Indicar reemplazo</button>}
      {replacing && (
        <RecordForm
          title={`Reemplazo de ${item.code}`}
          description="Relaciona el equipo retirado con el que ocupa su lugar."
          onClose={() => setReplacing(false)}
          onSubmit={async () => {
            await api(`${ENDPOINT}${item.id}/`, { method: "PATCH", body: { replaced_by: orNull(replacement) } });
            setReplacing(false);
            onDone(`Reemplazo de ${item.code} guardado.`);
          }}
        >
          {(f) => (
            <FormSection title="Reemplazo">
              <Field label="Equipo que lo reemplaza" span={6} error={fieldError(f, "replaced_by")}>{({ id, invalid }) => (
                <Picker<Equipment> id={id} invalid={invalid} path={`${ENDPOINT}?plant=${item.plant}&ordering=code`} value={replacement} onChange={setReplacement} filter={(e) => e.id !== item.id && e.lifecycle_status !== "retired"} current={item.replaced_by_detail?.code} empty="Ninguno" searchLabel="Buscar equipo de reemplazo" />
              )}</Field>
            </FormSection>
          )}
        </RecordForm>
      )}
    </>
  );
}

function EquipmentForm({ plant, company, item, onClose, onSaved }: { plant: string; company: string; item: Equipment | null; onClose: () => void; onSaved: (e: Equipment) => void }) {
  const [form, setForm] = useState({
    code: item?.code ?? "",
    name: item?.name ?? "",
    description: item?.description ?? "",
    equipment_type: item?.equipment_type ?? "",
    area: item?.area ?? "",
    line: item?.line ?? "",
    parent: item?.parent ?? "",
    criticality: item?.criticality ?? "medium",
    manufacturer: item?.manufacturer ?? "",
    model: item?.model ?? "",
    serial_number: item?.serial_number ?? "",
    asset_tag: item?.asset_tag ?? "",
    installation_date: item?.installation_date ?? "",
  });
  const put = (changes: Partial<typeof form>) => setForm((f) => ({ ...f, ...changes }));
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => put({ [key]: event.target.value });
  const lockedType = item !== null && item.lifecycle_status !== "draft";
  return (
    <RecordForm
      title={item ? `Editar ${item.code}` : "Nuevo equipo"}
      description={item ? undefined : "Se crea en borrador: no se publica hasta que lo actives."}
      onClose={onClose}
      onSubmit={async () => {
        const { code, equipment_type, ...rest } = form;
        const body = { ...rest, line: orNull(form.line), parent: orNull(form.parent), installation_date: orNull(form.installation_date) };
        onSaved(item
          ? await api<Equipment>(`${ENDPOINT}${item.id}/`, { method: "PATCH", body: lockedType ? body : { ...body, equipment_type } })
          : await api<Equipment>(ENDPOINT, { method: "POST", body: { ...body, equipment_type, code, plant } }));
      }}
    >
      {(f) => (
        <>
          <FormSection title="Equipo" description="El código es único en la planta y no cambia.">
            <Field label="Código" required error={fieldError(f, "code")}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus value={form.code} onChange={set("code")} invalid={invalid} disabled={Boolean(item)} maxLength={50} aria-describedby={describedBy} />}</Field>
            <Field label="Nombre" required error={fieldError(f, "name")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.name} onChange={set("name")} invalid={invalid} maxLength={150} aria-describedby={describedBy} />}</Field>
            <Field label="Tipo de equipo" required error={fieldError(f, "equipment_type")} hint={lockedType ? "Solo cambia mientras el equipo está en borrador." : undefined}>{({ id, invalid }) => (
              <Picker<EquipmentType> id={id} invalid={invalid} disabled={lockedType} path={company ? `/assets/equipment-types/?company=${company}&is_active=true&ordering=code` : null} value={form.equipment_type} onChange={(v) => put({ equipment_type: v })} current={item?.equipment_type_detail.name} empty="Selecciona…" searchLabel="Buscar tipo de equipo" />
            )}</Field>
            <Field label="Criticidad" required error={fieldError(f, "criticality")}>{({ id, invalid }) => <Select id={id} value={form.criticality} onChange={set("criticality")} invalid={invalid}>{CRITICALITY.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
            <Field label="Descripción" span={6} error={fieldError(f, "description")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.description} onChange={set("description")} invalid={invalid} maxLength={2000} aria-describedby={describedBy} />}</Field>
          </FormSection>
          <FormSection title="Ubicación" description="La línea debe pertenecer al área elegida.">
            <Field label="Área" required error={fieldError(f, "area")}>{({ id, invalid }) => (
              <Picker<Area> id={id} invalid={invalid} path={`/areas/?plant=${plant}&is_active=true`} value={form.area} onChange={(v) => put({ area: v, line: "" })} current={item?.area_detail.name} empty="Selecciona…" searchLabel="Buscar área" />
            )}</Field>
            <Field label="Línea" error={fieldError(f, "line")}>{({ id, invalid }) => (
              <Picker<ProductionLine> id={id} invalid={invalid} path={form.area ? `/lines/?area=${form.area}&is_active=true` : null} value={form.line} onChange={(v) => put({ line: v })} current={item?.line_detail?.name} empty="Sin línea" searchLabel="Buscar línea" />
            )}</Field>
            <Field label="Pertenece al equipo" span={6} error={fieldError(f, "parent")} hint="Déjalo vacío si el equipo no forma parte de otro.">{({ id, invalid }) => (
              <Picker<Equipment> id={id} invalid={invalid} path={`${ENDPOINT}?plant=${plant}&ordering=code`} value={form.parent} onChange={(v) => put({ parent: v })} filter={(e) => e.id !== item?.id && e.lifecycle_status !== "retired"} current={item?.parent_detail ? `${item.parent_detail.code} · ${item.parent_detail.name}` : undefined} empty="Ninguno (raíz)" searchLabel="Buscar equipo superior" />
            )}</Field>
          </FormSection>
          <FormSection title="Identificación" description="Datos de placa. No incluyas direcciones de red ni credenciales.">
            <Field label="Fabricante" error={fieldError(f, "manufacturer")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.manufacturer} onChange={set("manufacturer")} invalid={invalid} maxLength={120} aria-describedby={describedBy} />}</Field>
            <Field label="Modelo" error={fieldError(f, "model")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.model} onChange={set("model")} invalid={invalid} maxLength={120} aria-describedby={describedBy} />}</Field>
            <Field label="Número de serie" error={fieldError(f, "serial_number")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.serial_number} onChange={set("serial_number")} invalid={invalid} maxLength={120} aria-describedby={describedBy} />}</Field>
            <Field label="Código de activo" error={fieldError(f, "asset_tag")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.asset_tag} onChange={set("asset_tag")} invalid={invalid} maxLength={80} aria-describedby={describedBy} />}</Field>
            <Field label="Fecha de instalación" error={fieldError(f, "installation_date")}>{({ id, invalid }) => <TextInput id={id} type="date" value={form.installation_date} onChange={set("installation_date")} invalid={invalid} />}</Field>
          </FormSection>
        </>
      )}
    </RecordForm>
  );
}
