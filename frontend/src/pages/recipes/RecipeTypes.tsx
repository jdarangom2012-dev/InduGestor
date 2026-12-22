import { useState } from "react";
import { Eye, Pencil, Plus, ShieldCheck } from "lucide-react";
import { api } from "../../api/client";
import { SUM_RULES, type Page, type RecipePolicy, type RecipeType, type SumRule } from "../../api/recipes";
import { formatDateTime } from "../../api/security";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, Switch, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { ActiveAction, Facts, RecordForm, useNotice } from "../assets/common";
import { CompanySelect, StatusFilter, fieldError, useCaps, useCompany } from "../catalog/common";
import { FilterBar, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";
import { ReadOnlyNote, RecipesLayout } from "./common";

const ENDPOINT = "/recipe-types/";
const ROUTE = "/recetas/tipos";
const DEACTIVATE_MESSAGE = "No se podrá asignar a recetas nuevas. Las recetas y versiones que ya lo usan lo conservan.";

const sumRuleLabel = (rule: SumRule) => SUM_RULES.find(([value]) => value === rule)?.[1] ?? rule;

/** Tipos de receta y su política (regla de suma, materiales repetidos) y la política de la empresa (control dual). */
export function RecipeTypes({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<RecipeType | "new" | null>(null);
  const filters = { search: params.get("buscar") ?? "", is_active: params.get("estado") ?? "" };
  const paging = listParams(params, "code");
  const viewId = params.get("ver");
  const list = useApi<Page<RecipeType>>(caps.view_recipes && company.id ? buildQuery(ENDPOINT, { company: company.id, ...filters }, paging) : null, company.version + tick);
  const layout = { route: ROUTE, title: "Tipos de receta" } as const;
  if (!caps.view_recipes) return <RecipesLayout {...layout} description="Recetas y fórmulas."><NoAccess /></RecipesLayout>;
  const columns: Column<RecipeType>[] = [
    { key: "code", label: "Código", sort: "code", render: (t) => <span className="font-technical">{t.code}</span> },
    { key: "name", label: "Nombre", sort: "name", render: (t) => t.name },
    { key: "sum", label: "Regla de suma", render: (t) => `${sumRuleLabel(t.sum_rule)}${t.sum_rule === "equal_base" ? ` (± ${t.sum_tolerance_percent} %)` : ""}` },
    { key: "status", label: "Estado", sort: "is_active", render: (t) => <ActiveBadge active={t.is_active} /> },
  ];
  const filtered = Boolean(filters.search || filters.is_active);
  return (
    <RecipesLayout
      {...layout}
      description="La política del tipo se copia en cada versión al aprobarla. Cambiarla después no altera las versiones aprobadas."
      actions={caps.manage_recipe_types && company.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nuevo tipo</Button>}
    >
      {notice}
      {!caps.manage_recipe_types && <ReadOnlyNote>La administración de tipos de receta es corporativa. Aquí solo se consultan.</ReadOnlyNote>}
      {company.id && <CompanyPolicy key={company.id} company={company.id} version={company.version + tick} onSaved={done} />}
      <FilterBar label="Filtrar tipos de receta">
        <CompanySelect value={company.id} companies={company.companies} />
        <SearchField value={filters.search} placeholder="Código o nombre" />
        <StatusFilter value={filters.is_active} />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, estado: null, pagina: null })}>Limpiar filtros</Button>}
      </FilterBar>
      {!company.id && company.ready ? <StateView state="empty" description="No tienes empresas en tu alcance." /> : (
        <ListSection
          label="Tipos de receta"
          state={list}
          columns={columns}
          ordering={paging.ordering}
          defaultOrdering="code"
          rowKey={(t) => t.id}
          filtered={filtered}
          emptyText="Aún no hay tipos de receta en esta empresa."
          actions={(t) => (
            <span className="flex justify-end gap-1">
              <button type="button" className={rowButton} onClick={() => updateParams({ ver: t.id })} aria-label={`Ver ${t.code}`}><Eye size={15} aria-hidden="true" />Ver</button>
              {t.capabilities.change && <button type="button" className={rowButton} onClick={() => setEditing(t)} aria-label={`Modificar ${t.code}`}><Pencil size={15} aria-hidden="true" />Modificar</button>}
              {t.capabilities.change && <ActiveAction endpoint={ENDPOINT} item={t} onDone={done} activateLabel="Reactivar" message={DEACTIVATE_MESSAGE} />}
            </span>
          )}
        />
      )}
      {viewId && <TypeDetail key={viewId} id={viewId} version={tick} onClose={() => updateParams({ ver: null })} />}
      {editing && (
        <TypeForm
          item={editing === "new" ? null : editing}
          company={company.id}
          onClose={() => setEditing(null)}
          onSaved={(t) => { setEditing(null); done(`Tipo ${t.code} guardado.`); }}
        />
      )}
    </RecipesLayout>
  );
}

type TypeFields = {
  code: string; name: string; description: string; sum_rule: SumRule; sum_tolerance_percent: string; allow_repeated_materials: boolean;
};

function TypeForm({ item, company, onClose, onSaved }: { item: RecipeType | null; company: string; onClose: () => void; onSaved: (t: RecipeType) => void }) {
  const [form, setForm] = useState<TypeFields>({
    code: item?.code ?? "",
    name: item?.name ?? "",
    description: item?.description ?? "",
    sum_rule: item?.sum_rule ?? "equal_base",
    sum_tolerance_percent: item?.sum_tolerance_percent ?? "0",
    allow_repeated_materials: item?.allow_repeated_materials ?? false,
  });
  const set = (changes: Partial<TypeFields>) => setForm((current) => ({ ...current, ...changes }));
  const submit = async () => {
    const { code, ...rest } = form;
    const saved = item
      ? await api<RecipeType>(`${ENDPOINT}${item.id}/`, { method: "PATCH", body: rest })
      : await api<RecipeType>(ENDPOINT, { method: "POST", body: { ...form, company } });
    onSaved(saved);
  };
  return (
    <RecordForm title={item ? `Modificar ${item.code}` : "Nuevo tipo de receta"} description="El código no cambia después de crearlo." onClose={onClose} onSubmit={submit}>
      {(errors) => (
        <>
          <FormSection title="Tipo">
            <Field label="Código" required error={fieldError(errors, "code")}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus={item ? undefined : true} value={form.code} onChange={(e) => set({ code: e.target.value })} invalid={invalid} disabled={Boolean(item)} maxLength={50} aria-describedby={describedBy} />}</Field>
            <Field label="Nombre" required error={fieldError(errors, "name")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.name} onChange={(e) => set({ name: e.target.value })} invalid={invalid} maxLength={200} aria-describedby={describedBy} />}</Field>
            <Field label="Descripción" span={6} error={fieldError(errors, "description")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.description} onChange={(e) => set({ description: e.target.value })} invalid={invalid} maxLength={1000} aria-describedby={describedBy} />}</Field>
          </FormSection>
          <FormSection title="Política" description="Se valida al enviar a revisión y se copia en la versión al aprobarla.">
            <Field label="Regla de suma" error={fieldError(errors, "sum_rule")}>{({ id, invalid, describedBy }) => (
              <Select id={id} value={form.sum_rule} onChange={(e) => set({ sum_rule: e.target.value as SumRule })} invalid={invalid} aria-describedby={describedBy}>
                {SUM_RULES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </Select>
            )}</Field>
            <Field label="Tolerancia de la suma (%)" hint="0 exige que la suma sea exacta." error={fieldError(errors, "sum_tolerance_percent")}>{({ id, invalid, describedBy }) => <TextInput id={id} inputMode="decimal" value={form.sum_tolerance_percent} onChange={(e) => set({ sum_tolerance_percent: e.target.value })} invalid={invalid} disabled={form.sum_rule === "none"} aria-describedby={describedBy} />}</Field>
            <div className="sm:col-span-6 space-y-3">
              <Switch label="Permitir materiales repetidos" description="Un material puede aparecer en varias líneas si se distinguen por fase o secuencia." checked={form.allow_repeated_materials} onChange={(value) => set({ allow_repeated_materials: value })} />
            </div>
          </FormSection>
        </>
      )}
    </RecordForm>
  );
}

function TypeDetail({ id, version, onClose }: { id: string; version: number; onClose: () => void }) {
  const detail = useApi<RecipeType>(`${ENDPOINT}${id}/`, version);
  const t = detail.data;
  return (
    <Modal title={t ? `${t.code} · ${t.name}` : "Tipo de receta"} description={t ? (t.is_active ? "Activo" : "Inactivo") : undefined} onClose={onClose}>
      <div className="space-y-6 px-5 py-5 sm:px-6">
        {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} compact />}
        {!t && !detail.error && <StateView state="loading" compact />}
        {t && (
          <>
            {t.description && <p className="text-sm">{t.description}</p>}
            <Facts
              rows={[
                ["Empresa", t.company_detail.name],
                ["Regla de suma", sumRuleLabel(t.sum_rule)],
                ["Tolerancia de la suma", `${t.sum_tolerance_percent} %`],
                ["Materiales repetidos", t.allow_repeated_materials ? "Permitidos" : "No permitidos"],
                ["Modificado", `${formatDateTime(t.updated_at)} · ${t.updated_by || "—"}`],
              ]}
            />
          </>
        )}
      </div>
    </Modal>
  );
}

/** Política única de la empresa: el control dual vale para todos sus tipos de receta. */
function CompanyPolicy({ company, version, onSaved }: { company: string; version: number; onSaved: (message: string) => void }) {
  const policy = useApi<RecipePolicy>(`/recipe-policies/${company}/`, version);
  const [editing, setEditing] = useState(false);
  const p = policy.data;
  if (policy.error) return <ApiErrorView error={policy.error} onRetry={policy.reload} compact />;
  if (!p) return null;
  return (
    <section aria-label="Política de la empresa" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-card px-4 py-3">
      <div className="flex items-start gap-3">
        <ShieldCheck size={18} className="mt-0.5 text-muted" aria-hidden="true" />
        <div>
          <p className="text-sm font-medium">Control dual de la empresa: {p.require_dual_control ? "exigido" : "no exigido"}{p.is_default ? " (valor por defecto)" : ""}</p>
          <p className="text-xs text-muted">Quien crea, modifica o envía una versión no puede aprobarla, devolverla ni rechazarla. Vale para todos los tipos de receta.{p.updated_at ? ` Modificado ${formatDateTime(p.updated_at)} · ${p.updated_by || "—"}.` : ""}</p>
        </div>
      </div>
      {p.capabilities.edit && <Button type="button" variant="secondary" onClick={() => setEditing(true)}><Pencil size={15} aria-hidden="true" />Cambiar política</Button>}
      {editing && <PolicyForm policy={p} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); onSaved("Política de la empresa guardada."); }} />}
    </section>
  );
}

function PolicyForm({ policy, onClose, onSaved }: { policy: RecipePolicy; onClose: () => void; onSaved: () => void }) {
  const [dual, setDual] = useState(policy.require_dual_control);
  const [reason, setReason] = useState("");
  const submit = async () => {
    await api<RecipePolicy>(`/recipe-policies/${policy.company}/`, { method: "PATCH", body: { require_dual_control: dual, reason } });
    onSaved();
  };
  return (
    <RecordForm title="Política de recetas de la empresa" description="Se aplica al aprobar, devolver o rechazar y se copia en cada versión al aprobarla." submitLabel="Guardar política" onClose={onClose} onSubmit={submit}>
      {(errors) => (
        <FormSection title="Control dual">
          <div className="sm:col-span-6">
            <Switch label="Exigir control dual" description="Quien crea, modifica o envía una versión no puede aprobarla, devolverla ni rechazarla." checked={dual} onChange={setDual} />
          </div>
          <Field label="Motivo del cambio" required span={6} error={fieldError(errors, "reason")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={reason} onChange={(e) => setReason(e.target.value)} invalid={invalid} maxLength={500} aria-describedby={describedBy} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}
