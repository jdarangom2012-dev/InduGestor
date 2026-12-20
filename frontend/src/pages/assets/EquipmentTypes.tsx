import { useState } from "react";
import { Eye, Pencil, Plus } from "lucide-react";
import { api } from "../../api/client";
import { DATA_TYPES, labelOf, type EquipmentType, type Page, type TypeCapability } from "../../api/assets";
import { orNull, type Dimension } from "../../api/catalog";
import { formatDateTime } from "../../api/security";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, Switch, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { CompanySelect, HistoryList, StatusFilter, fieldError, useCaps, useCompany } from "../catalog/common";
import { FilterBar, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";
import { ActiveAction, AssetsLayout, Facts, RecordForm, useNotice } from "./common";

const ENDPOINT = "/assets/equipment-types/";
const ROUTE = "/recursos/tipos";

/** Tipos de equipo de la empresa y sus definiciones de capacidad. */
export function EquipmentTypes({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<EquipmentType | "new" | null>(null);
  const filters = { search: params.get("buscar") ?? "", is_active: params.get("estado") ?? "" };
  const paging = listParams(params, "code");
  const viewId = params.get("ver");
  const list = useApi<Page<EquipmentType>>(caps.view_resources && company.id ? buildQuery(ENDPOINT, { company: company.id, ...filters }, paging) : null, company.version + tick);
  const layout = { route: ROUTE, title: "Tipos de equipo", params } as const;
  if (!caps.view_resources) return <AssetsLayout {...layout} description="Recursos industriales."><NoAccess /></AssetsLayout>;
  const columns: Column<EquipmentType>[] = [
    { key: "code", label: "Código", sort: "code", render: (t) => <span className="font-technical">{t.code}</span> },
    { key: "name", label: "Nombre", sort: "name", render: (t) => t.name },
    { key: "company", label: "Empresa", render: (t) => t.company_detail.name },
    { key: "status", label: "Estado", sort: "is_active", render: (t) => <ActiveBadge active={t.is_active} /> },
  ];
  const filtered = Boolean(filters.search || filters.is_active);
  return (
    <AssetsLayout
      {...layout}
      description="Clases de equipo de la empresa y las capacidades que describen a cada una."
      context={company.companies.find((c) => c.id === company.id)?.name}
      actions={caps.manage_equipment_types && company.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nuevo tipo</Button>}
    >
      {notice}
      <FilterBar label="Filtrar tipos de equipo">
        <CompanySelect value={company.id} companies={company.companies} />
        <SearchField value={filters.search} placeholder="Código o nombre" />
        <StatusFilter value={filters.is_active} />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, estado: null, pagina: null })}>Limpiar filtros</Button>}
      </FilterBar>
      {!company.id && company.ready ? <StateView state="empty" description="No tienes empresas en tu alcance." /> : (
        <ListSection
          label="Tipos de equipo"
          state={list}
          columns={columns}
          ordering={paging.ordering}
          defaultOrdering="code"
          rowKey={(t) => t.id}
          filtered={filtered}
          emptyText="Aún no hay tipos de equipo en esta empresa."
          actions={(t) => (
            <span className="flex justify-end gap-1">
              <button type="button" className={rowButton} onClick={() => updateParams({ ver: t.id })} aria-label={`Ver ${t.code}`}><Eye size={15} aria-hidden="true" />Ver</button>
              {t.capabilities.change && <button type="button" className={rowButton} onClick={() => setEditing(t)} aria-label={`Editar ${t.code}`}><Pencil size={15} aria-hidden="true" />Editar</button>}
              {t.capabilities.change && <ActiveAction endpoint={ENDPOINT} item={t} onDone={done} message="No se podrá asignar a equipos nuevos. Los equipos que ya lo usan lo conservan." />}
            </span>
          )}
        />
      )}
      {viewId && <TypeDetail key={viewId} id={viewId} version={tick} onClose={() => updateParams({ ver: null })} />}
      {editing && <TypeForm company={company.id} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={(t) => { setEditing(null); done(`Tipo ${t.code} guardado.`); }} />}
    </AssetsLayout>
  );
}

function TypeForm({ company, item, onClose, onSaved }: { company: string; item: EquipmentType | null; onClose: () => void; onSaved: (t: EquipmentType) => void }) {
  const [form, setForm] = useState({ code: item?.code ?? "", name: item?.name ?? "", description: item?.description ?? "" });
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: event.target.value }));
  return (
    <RecordForm
      title={item ? `Editar ${item.code}` : "Nuevo tipo de equipo"}
      onClose={onClose}
      onSubmit={async () => {
        const { code, ...body } = form;
        onSaved(item
          ? await api<EquipmentType>(`${ENDPOINT}${item.id}/`, { method: "PATCH", body })
          : await api<EquipmentType>(ENDPOINT, { method: "POST", body: { ...body, code, company } }));
      }}
    >
      {(f) => (
        <FormSection title="Tipo" description="El código no cambia después de crearlo.">
          <Field label="Código" required error={fieldError(f, "code")}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus value={form.code} onChange={set("code")} invalid={invalid} disabled={Boolean(item)} maxLength={50} aria-describedby={describedBy} />}</Field>
          <Field label="Nombre" required error={fieldError(f, "name")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.name} onChange={set("name")} invalid={invalid} maxLength={150} aria-describedby={describedBy} />}</Field>
          <Field label="Descripción" span={6} error={fieldError(f, "description")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.description} onChange={set("description")} invalid={invalid} maxLength={1000} aria-describedby={describedBy} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}

function TypeDetail({ id, version, onClose }: { id: string; version: number; onClose: () => void }) {
  const detail = useApi<EquipmentType>(`${ENDPOINT}${id}/`, version);
  const t = detail.data;
  return (
    <Modal title={t ? `${t.code} · ${t.name}` : "Tipo de equipo"} description={t ? (t.is_active ? "Activo" : "Inactivo") : undefined} onClose={onClose}>
      <div className="space-y-6 px-5 py-5 sm:px-6">
        {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} compact />}
        {!t && !detail.error && <StateView state="loading" compact />}
        {t && (
          <>
            {t.description && <p className="text-sm">{t.description}</p>}
            <Facts rows={[["Empresa", t.company_detail.name], ["Modificado", `${formatDateTime(t.updated_at)} · ${t.updated_by || "—"}`]]} />
            <Definitions type={t} />
            {t.capabilities.view_history && <HistoryList path={`${ENDPOINT}${t.id}/history/`} />}
          </>
        )}
      </div>
    </Modal>
  );
}

const CAPABILITY = "/assets/type-capabilities/";

/** Definiciones de capacidad del tipo: dato esperado, dimensión de la unidad y rango. */
function Definitions({ type }: { type: EquipmentType }) {
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<TypeCapability | "new" | null>(null);
  const list = useApi<Page<TypeCapability>>(`${ENDPOINT}${type.id}/capabilities/?page_size=100`, tick);
  const manage = type.capabilities.change;
  return (
    <section aria-labelledby="type-capabilities">
      <div className="flex items-center justify-between gap-3">
        <h3 id="type-capabilities" className="text-base font-semibold text-heading">Definiciones de capacidad</h3>
        {manage && type.is_active && <Button type="button" variant="secondary" onClick={() => setEditing("new")}><Plus size={16} aria-hidden="true" />Nueva capacidad</Button>}
      </div>
      <div className="mt-2">{notice}</div>
      {list.error && <ApiErrorView error={list.error} onRetry={list.reload} compact />}
      {!list.data && !list.error && <StateView state="loading" compact />}
      {list.data?.count === 0 && <p className="mt-2 text-sm text-muted">Este tipo no define capacidades.</p>}
      <ul className="mt-2 space-y-2">
        {list.data?.results.map((c) => (
          <li key={c.id} className="rounded-xl border border-line px-4 py-3 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="min-w-0 font-medium text-fg"><span className="font-technical">{c.code}</span> · {c.name}</p>
              <ActiveBadge active={c.is_active} />
            </div>
            <p className="mt-1 text-xs text-muted">
              {[
                labelOf(DATA_TYPES, c.data_type),
                c.unit_dimension ? `dimensión ${c.unit_dimension}` : "sin unidad",
                c.required ? "obligatoria" : "opcional",
                c.minimum_value !== null && `mínimo ${c.minimum_value}`,
                c.maximum_value !== null && `máximo ${c.maximum_value}`,
                c.unit_dimension && (c.minimum_value !== null || c.maximum_value !== null) && "límites en la unidad base",
              ].filter(Boolean).join(" · ")}
            </p>
            {c.description && <p className="mt-1">{c.description}</p>}
            {manage && (
              <div className="mt-1 flex flex-wrap gap-1">
                <button type="button" className={rowButton} onClick={() => setEditing(c)} aria-label={`Editar ${c.code}`}><Pencil size={15} aria-hidden="true" />Editar</button>
                <ActiveAction endpoint={CAPABILITY} item={c} onDone={done} message="Deja de exigirse y de publicarse. Los valores ya guardados se conservan." />
              </div>
            )}
          </li>
        ))}
      </ul>
      {editing && <DefinitionForm type={type.id} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={(c) => { setEditing(null); done(`Capacidad ${c.code} guardada.`); }} />}
    </section>
  );
}

function DefinitionForm({ type, item, onClose, onSaved }: { type: string; item: TypeCapability | null; onClose: () => void; onSaved: (c: TypeCapability) => void }) {
  const dimensions = useApi<Dimension[]>("/catalog/dimensions/");
  const [form, setForm] = useState({
    code: item?.code ?? "",
    name: item?.name ?? "",
    description: item?.description ?? "",
    data_type: item?.data_type ?? "decimal",
    unit_dimension: item?.unit_dimension ?? "",
    required: item?.required ?? false,
    minimum_value: item?.minimum_value ?? "",
    maximum_value: item?.maximum_value ?? "",
    sort_order: String(item?.sort_order ?? 0),
  });
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: event.target.value }));
  const limitHint = form.unit_dimension ? "En la unidad base de la dimensión." : undefined;
  const numeric = form.data_type === "decimal" || form.data_type === "integer";
  return (
    <RecordForm
      title={item ? `Editar capacidad ${item.code}` : "Nueva capacidad"}
      onClose={onClose}
      onSubmit={async () => {
        const { code, ...rest } = form;
        const body = {
          ...rest,
          unit_dimension: numeric ? orNull(form.unit_dimension) : null,
          minimum_value: numeric ? orNull(form.minimum_value) : null,
          maximum_value: numeric ? orNull(form.maximum_value) : null,
          sort_order: Number(form.sort_order) || 0,
        };
        onSaved(item
          ? await api<TypeCapability>(`${CAPABILITY}${item.id}/`, { method: "PATCH", body })
          : await api<TypeCapability>(`${ENDPOINT}${type}/capabilities/`, { method: "POST", body: { ...body, code } }));
      }}
    >
      {(f) => (
        <FormSection title="Capacidad" description="Describe el equipo; no es una lectura en vivo.">
          <Field label="Código" required error={fieldError(f, "code")}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus value={form.code} onChange={set("code")} invalid={invalid} disabled={Boolean(item)} maxLength={50} aria-describedby={describedBy} />}</Field>
          <Field label="Nombre" required error={fieldError(f, "name")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.name} onChange={set("name")} invalid={invalid} maxLength={150} aria-describedby={describedBy} />}</Field>
          <Field label="Tipo de dato" required error={fieldError(f, "data_type")}>{({ id, invalid, describedBy }) => <Select id={id} value={form.data_type} onChange={set("data_type")} invalid={invalid} aria-describedby={describedBy}>{DATA_TYPES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
          <Field label="Orden" error={fieldError(f, "sort_order")}>{({ id, invalid, describedBy }) => <TextInput id={id} type="number" min={0} value={form.sort_order} onChange={set("sort_order")} invalid={invalid} aria-describedby={describedBy} />}</Field>
          {numeric && (
            <>
              <Field label="Dimensión de la unidad" span={6} error={fieldError(f, "unit_dimension")} hint="Sin dimensión, la capacidad no admite unidad: inclúyela en el nombre si hace falta.">{({ id, invalid, describedBy }) => (
                <Select id={id} value={form.unit_dimension} onChange={set("unit_dimension")} invalid={invalid} aria-describedby={describedBy}>
                  <option value="">Sin unidad</option>
                  {(dimensions.data ?? []).map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
                </Select>
              )}</Field>
              <Field label="Mínimo" hint={limitHint} error={fieldError(f, "minimum_value")}>{({ id, invalid, describedBy }) => <TextInput id={id} inputMode="decimal" value={form.minimum_value} onChange={set("minimum_value")} invalid={invalid} aria-describedby={describedBy} />}</Field>
              <Field label="Máximo" hint={limitHint} error={fieldError(f, "maximum_value")}>{({ id, invalid, describedBy }) => <TextInput id={id} inputMode="decimal" value={form.maximum_value} onChange={set("maximum_value")} invalid={invalid} aria-describedby={describedBy} />}</Field>
            </>
          )}
          <Switch label="Obligatoria" description="Sin este valor, el equipo no puede publicarse." checked={form.required} onChange={(v) => setForm((s) => ({ ...s, required: v }))} />
          <Field label="Descripción" span={6} error={fieldError(f, "description")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.description} onChange={set("description")} invalid={invalid} maxLength={1000} aria-describedby={describedBy} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}
