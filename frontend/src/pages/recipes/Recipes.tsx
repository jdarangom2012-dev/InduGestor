import { useState } from "react";
import { Eye, FilePlus2, Pencil, Plus } from "lucide-react";
import { api } from "../../api/client";
import type { Unit } from "../../api/catalog";
import { STATUS_LABEL, type Page, type Recipe, type RecipeType, type Ref, type Version, type VersionDetail, type VersionStatus } from "../../api/recipes";
import { formatDateTime } from "../../api/security";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { ActiveAction, Facts, Picker, RecordForm, useNotice } from "../assets/common";
import { CompanySelect, StatusFilter, fieldError, useCaps, useCompany } from "../catalog/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";
import { RecipesLayout, VersionBadge, formatDay, formatQty } from "./common";

const ENDPOINT = "/recipes/";
const ROUTE = "/recetas";
const DEACTIVATE_MESSAGE = "No se podrán crear versiones nuevas. Las versiones existentes, incluidas las aprobadas, se conservan.";

/** Recetas: una por producto y tipo; su contenido vive en versiones. */
export function Recipes({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<Recipe | "new" | null>(null);
  const [newVersion, setNewVersion] = useState<Recipe | null>(null);
  const filters = { search: params.get("buscar") ?? "", is_active: params.get("estado") ?? "", recipe_type: params.get("tipo") ?? "" };
  const paging = listParams(params, "code");
  const viewId = params.get("ver");
  const types = useApi<Page<RecipeType>>(caps.view_recipes && company.id ? `/recipe-types/?company=${company.id}&page_size=100&ordering=code` : null, company.version);
  const list = useApi<Page<Recipe>>(caps.view_recipes && company.id ? buildQuery(ENDPOINT, { company: company.id, ...filters }, paging) : null, company.version + tick);
  const layout = { route: ROUTE, title: "Recetas" } as const;
  if (!caps.view_recipes) return <RecipesLayout {...layout} description="Recetas y fórmulas."><NoAccess /></RecipesLayout>;
  const columns: Column<Recipe>[] = [
    { key: "code", label: "Código", sort: "code", render: (r) => <span className="font-technical">{r.code}</span> },
    { key: "name", label: "Nombre", sort: "name", render: (r) => r.name },
    { key: "product", label: "Producto", sort: "product", render: (r) => `${r.product_detail.code} · ${r.product_detail.name}` },
    { key: "type", label: "Tipo", sort: "recipe_type", render: (r) => r.recipe_type_detail.name },
    {
      key: "latest", label: "Última versión", render: (r) => r.latest_version
        ? <a className="inline-flex items-center gap-2 hover:underline" href={href("/recetas/version", { id: r.latest_version.id })}>v{r.latest_version.version_no} <VersionBadge status={r.latest_version.status} /></a>
        : <span className="text-muted">Sin versiones</span>,
    },
    { key: "approved", label: "Aprobadas", render: (r) => String(r.approved_count) },
    { key: "status", label: "Estado", sort: "is_active", render: (r) => <ActiveBadge active={r.is_active} /> },
  ];
  const filtered = Boolean(filters.search || filters.is_active || filters.recipe_type);
  const typeOptions: [string, string][] = (types.data?.results ?? []).map((t) => [t.id, t.name]);
  return (
    <RecipesLayout
      {...layout}
      description="Fórmulas por producto con versiones, aprobación, escalado y comparación. Una versión aprobada no se modifica: se clona."
      actions={caps.create_recipes && company.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nueva receta</Button>}
    >
      {notice}
      <FilterBar label="Filtrar recetas">
        <CompanySelect value={company.id} companies={company.companies} />
        <SearchField value={filters.search} placeholder="Código, nombre o producto" />
        <FilterSelect label="Tipo" param="tipo" value={filters.recipe_type} options={typeOptions} />
        <StatusFilter value={filters.is_active} />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, estado: null, tipo: null, pagina: null })}>Limpiar filtros</Button>}
      </FilterBar>
      {!company.id && company.ready ? <StateView state="empty" description="No tienes empresas en tu alcance." /> : (
        <ListSection
          label="Recetas"
          state={list}
          columns={columns}
          ordering={paging.ordering}
          defaultOrdering="code"
          rowKey={(r) => r.id}
          filtered={filtered}
          emptyText="Aún no hay recetas en esta empresa."
          actions={(r) => (
            <span className="flex justify-end gap-1">
              <button type="button" className={rowButton} onClick={() => updateParams({ ver: r.id })} aria-label={`Ver ${r.code}`}><Eye size={15} aria-hidden="true" />Ver</button>
              {r.capabilities.create_version && <button type="button" className={rowButton} onClick={() => setNewVersion(r)} aria-label={`Nueva versión de ${r.code}`}><FilePlus2 size={15} aria-hidden="true" />Nueva versión</button>}
              {r.capabilities.change && <button type="button" className={rowButton} onClick={() => setEditing(r)} aria-label={`Modificar ${r.code}`}><Pencil size={15} aria-hidden="true" />Modificar</button>}
              {r.capabilities.change && <ActiveAction endpoint={ENDPOINT} item={r} onDone={done} activateLabel="Reactivar" message={DEACTIVATE_MESSAGE} />}
            </span>
          )}
        />
      )}
      {viewId && <RecipeDetail key={viewId} id={viewId} version={tick} onClose={() => updateParams({ ver: null })} onNewVersion={setNewVersion} />}
      {editing && (
        <RecipeForm
          item={editing === "new" ? null : editing}
          company={company.id}
          onClose={() => setEditing(null)}
          onSaved={(r) => { setEditing(null); done(`Receta ${r.code} guardada.`); }}
        />
      )}
      {newVersion && (
        <NewVersion
          recipe={newVersion}
          onClose={() => setNewVersion(null)}
          onSaved={(v) => { window.location.hash = href("/recetas/version", { id: v.id }); }}
        />
      )}
    </RecipesLayout>
  );
}

type RecipeFields = { code: string; name: string; description: string; product: string; recipe_type: string };

function RecipeForm({ item, company, onClose, onSaved }: { item: Recipe | null; company: string; onClose: () => void; onSaved: (r: Recipe) => void }) {
  const [form, setForm] = useState<RecipeFields>({
    code: item?.code ?? "", name: item?.name ?? "", description: item?.description ?? "", product: item?.product ?? "", recipe_type: item?.recipe_type ?? "",
  });
  const set = (changes: Partial<RecipeFields>) => setForm((current) => ({ ...current, ...changes }));
  const submit = async () => {
    const saved = item
      ? await api<Recipe>(`${ENDPOINT}${item.id}/`, { method: "PATCH", body: { name: form.name, description: form.description } })
      : await api<Recipe>(ENDPOINT, { method: "POST", body: { ...form, company } });
    onSaved(saved);
  };
  return (
    <RecordForm
      title={item ? `Modificar ${item.code}` : "Nueva receta"}
      description="El código, el producto y el tipo no cambian después de crearla."
      onClose={onClose}
      onSubmit={submit}
    >
      {(errors) => (
        <FormSection title="Receta">
          <Field label="Código" required error={fieldError(errors, "code")}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus={item ? undefined : true} value={form.code} onChange={(e) => set({ code: e.target.value })} invalid={invalid} disabled={Boolean(item)} maxLength={50} aria-describedby={describedBy} />}</Field>
          <Field label="Nombre" required error={fieldError(errors, "name")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.name} onChange={(e) => set({ name: e.target.value })} invalid={invalid} maxLength={200} aria-describedby={describedBy} />}</Field>
          <Field label="Producto" required error={fieldError(errors, "product")}>{({ id, invalid }) => (
            <Picker<Ref> id={id} path={item ? null : `/catalog/products/?company=${company}&is_active=true&ordering=code`} value={form.product} onChange={(value) => set({ product: value })} current={item ? `${item.product_detail.code} · ${item.product_detail.name}` : undefined} empty="Elige un producto" searchLabel="Buscar producto" invalid={invalid} disabled={Boolean(item)} />
          )}</Field>
          <Field label="Tipo de receta" required error={fieldError(errors, "recipe_type")}>{({ id, invalid }) => (
            <Picker<Ref> id={id} path={item ? null : `/recipe-types/?company=${company}&is_active=true&ordering=code`} value={form.recipe_type} onChange={(value) => set({ recipe_type: value })} current={item ? item.recipe_type_detail.name : undefined} empty="Elige un tipo" searchLabel="Buscar tipo" invalid={invalid} disabled={Boolean(item)} />
          )}</Field>
          <Field label="Descripción" span={6} error={fieldError(errors, "description")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.description} onChange={(e) => set({ description: e.target.value })} invalid={invalid} maxLength={1000} aria-describedby={describedBy} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}

export type HeaderFields = {
  base_quantity: string; base_uom: string; expected_yield_percent: string; min_scale_quantity: string; max_scale_quantity: string;
  effective_from: string; effective_to: string; change_summary: string;
};

/** Datos de cabecera de una versión: cantidad base, unidad, rendimiento, rango de escalado y vigencia. */
export function HeaderInputs({ form, set, errors, current }: { form: HeaderFields; set: (changes: Partial<HeaderFields>) => void; errors: Record<string, string[]>; current?: string }) {
  const units = useApi<Page<Unit>>("/catalog/units/?page_size=100&is_active=true&ordering=code");
  return (
    <>
      <FormSection title="Cantidad base" description="Las cantidades de los componentes son proporcionales a esta cantidad (lote nominal).">
        <Field label="Cantidad base" required error={fieldError(errors, "base_quantity")}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus inputMode="decimal" value={form.base_quantity} onChange={(e) => set({ base_quantity: e.target.value })} invalid={invalid} aria-describedby={describedBy} />}</Field>
        <Field label="Unidad base" required error={fieldError(errors, "base_uom")}>{({ id, invalid, describedBy }) => (
          <Select id={id} value={form.base_uom} onChange={(e) => set({ base_uom: e.target.value })} invalid={invalid} aria-describedby={describedBy}>
            <option value="">Elige una unidad</option>
            {form.base_uom && current && !units.data?.results.some((u) => u.id === form.base_uom) && <option value={form.base_uom}>{current}</option>}
            {units.data?.results.map((u) => <option key={u.id} value={u.id}>{u.symbol} · {u.name}</option>)}
          </Select>
        )}</Field>
        <Field label="Rendimiento esperado (%)" hint="Informativo: no cambia la suma ni el escalado." error={fieldError(errors, "expected_yield_percent")}>{({ id, invalid, describedBy }) => <TextInput id={id} inputMode="decimal" value={form.expected_yield_percent} onChange={(e) => set({ expected_yield_percent: e.target.value })} invalid={invalid} aria-describedby={describedBy} />}</Field>
        <Field label="Cantidad mínima a escalar" error={fieldError(errors, "min_scale_quantity")}>{({ id, invalid, describedBy }) => <TextInput id={id} inputMode="decimal" value={form.min_scale_quantity} onChange={(e) => set({ min_scale_quantity: e.target.value })} invalid={invalid} aria-describedby={describedBy} />}</Field>
        <Field label="Cantidad máxima a escalar" error={fieldError(errors, "max_scale_quantity")}>{({ id, invalid, describedBy }) => <TextInput id={id} inputMode="decimal" value={form.max_scale_quantity} onChange={(e) => set({ max_scale_quantity: e.target.value })} invalid={invalid} aria-describedby={describedBy} />}</Field>
      </FormSection>
      <FormSection title="Vigencia" description="No forma parte del hash, pero no cambia después de aprobar. Dos versiones aprobadas no pueden tener vigencias solapadas.">
        <Field label="Vigente desde" required error={fieldError(errors, "effective_from")}>{({ id, invalid, describedBy }) => <TextInput id={id} type="date" value={form.effective_from} onChange={(e) => set({ effective_from: e.target.value })} invalid={invalid} aria-describedby={describedBy} />}</Field>
        <Field label="Vigente hasta" hint="Vacío: sin fecha final." error={fieldError(errors, "effective_to")}>{({ id, invalid, describedBy }) => <TextInput id={id} type="date" value={form.effective_to} onChange={(e) => set({ effective_to: e.target.value })} invalid={invalid} aria-describedby={describedBy} />}</Field>
        <Field label="Resumen del cambio" span={6} error={fieldError(errors, "change_summary")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.change_summary} onChange={(e) => set({ change_summary: e.target.value })} invalid={invalid} maxLength={1000} aria-describedby={describedBy} />}</Field>
      </FormSection>
    </>
  );
}

export const headerBody = (form: HeaderFields) => ({
  base_quantity: form.base_quantity.trim(),
  base_uom: form.base_uom,
  expected_yield_percent: form.expected_yield_percent.trim() || null,
  min_scale_quantity: form.min_scale_quantity.trim() || null,
  max_scale_quantity: form.max_scale_quantity.trim() || null,
  effective_from: form.effective_from,
  effective_to: form.effective_to || null,
  change_summary: form.change_summary,
});

const today = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
};

function NewVersion({ recipe, onClose, onSaved }: { recipe: Recipe; onClose: () => void; onSaved: (v: VersionDetail) => void }) {
  const [form, setForm] = useState<HeaderFields>({
    base_quantity: "", base_uom: "", expected_yield_percent: "", min_scale_quantity: "", max_scale_quantity: "", effective_from: today(), effective_to: "", change_summary: "",
  });
  const set = (changes: Partial<HeaderFields>) => setForm((current) => ({ ...current, ...changes }));
  return (
    <RecordForm
      title={`Nueva versión de ${recipe.code}`}
      description="Se crea como borrador vacío. Para partir de una versión existente, usa «Clonar» en esa versión."
      submitLabel="Crear borrador"
      onClose={onClose}
      onSubmit={async () => onSaved(await api<VersionDetail>(`${ENDPOINT}${recipe.id}/versions/`, { method: "POST", body: headerBody(form) }))}
    >
      {(errors) => <HeaderInputs form={form} set={set} errors={errors} />}
    </RecordForm>
  );
}

const STATUS_OPTIONS = Object.entries(STATUS_LABEL) as [VersionStatus, string][];

function RecipeDetail({ id, version, onClose, onNewVersion }: { id: string; version: number; onClose: () => void; onNewVersion: (r: Recipe) => void }) {
  const detail = useApi<Recipe>(`${ENDPOINT}${id}/`, version);
  const [status, setStatus] = useState("");
  const versions = useApi<Page<Version>>(`${ENDPOINT}${id}/versions/?page_size=100${status ? `&status=${status}` : ""}`, version);
  const r = detail.data;
  return (
    <Modal title={r ? `${r.code} · ${r.name}` : "Receta"} description={r ? `${r.product_detail.code} · ${r.product_detail.name}` : undefined} onClose={onClose}>
      <div className="space-y-6 px-5 py-5 sm:px-6">
        {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} compact />}
        {!r && !detail.error && <StateView state="loading" compact />}
        {r && (
          <>
            {r.description && <p className="text-sm">{r.description}</p>}
            <Facts
              rows={[
                ["Empresa", r.company_detail.name],
                ["Tipo", r.recipe_type_detail.name],
                ["Estado", r.is_active ? "Activa" : "Inactiva"],
                ["Modificada", `${formatDateTime(r.updated_at)} · ${r.updated_by || "—"}`],
              ]}
            />
            <section aria-labelledby="recipe-versions">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <h3 id="recipe-versions" className="text-base font-semibold text-heading">Versiones</h3>
                <div className="flex items-end gap-2">
                  <label className="block text-sm">
                    <span className="mb-1 block font-medium">Estado</span>
                    <Select value={status} onChange={(e) => setStatus(e.target.value)}>
                      <option value="">Todos</option>
                      {STATUS_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </Select>
                  </label>
                  {r.capabilities.create_version && <Button type="button" variant="secondary" onClick={() => onNewVersion(r)}><FilePlus2 size={16} aria-hidden="true" />Nueva versión</Button>}
                </div>
              </div>
              {versions.error && <ApiErrorView error={versions.error} onRetry={versions.reload} compact />}
              {!versions.data && !versions.error && <StateView state="loading" compact />}
              {versions.data && versions.data.count === 0 && <p className="mt-2 text-sm text-muted">{status ? "No hay versiones en ese estado." : "Aún no hay versiones."}</p>}
              <ul className="mt-3 space-y-2">
                {versions.data?.results.map((v) => (
                  <li key={v.id}>
                    <a href={href("/recetas/version", { id: v.id })} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line px-4 py-3 text-sm hover:border-accent">
                      <span className="flex items-center gap-2 font-semibold">v{v.version_no} <VersionBadge status={v.status} /></span>
                      <span className="text-muted">{formatQty(v.base_quantity)} {v.base_uom.symbol} · {formatDay(v.effective_from)} → {formatDay(v.effective_to)}</span>
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          </>
        )}
      </div>
    </Modal>
  );
}
