import { useState } from "react";
import { CheckCheck, Copy, Eye, Pencil, Plus, Power, ShieldCheck } from "lucide-react";
import { api } from "../../api/client";
import type { Unit } from "../../api/catalog";
import {
  MAPPING_KINDS, PROFILE_STATUS_LABEL, type Mapping, type MappingKind, type Page, type Profile, type ProfileVersion, type ProfileVersionStatus, type Ref,
} from "../../api/orders";
import { formatDateTime } from "../../api/security";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, Switch, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StatusBadge } from "../../components/StatusBadge";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { RecordForm, useNotice } from "../assets/common";
import { CompanySelect, StatusFilter, fieldError, useCaps, useCompany } from "../catalog/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";
import { OrdersLayout } from "./common";

const STATUS_TONE: Record<ProfileVersionStatus, "info" | "success" | "neutral"> = { draft: "info", approved: "success", retired: "neutral" };

/** Una plantilla mínima: el servidor rechaza claves, transformaciones o expresiones que no conoce. */
const TEMPLATE = JSON.stringify({
  schema: 1, format: "csv", layout: "single", mode: "atomic", read: { has_header: true },
  fields: {
    header: { external_no: { source: { header: "orden" } }, product: { source: { header: "producto" } }, quantity: { source: { header: "cantidad" } }, uom: { source: { header: "unidad" } } },
    detail: { material: { source: { header: "material" } }, quantity: { source: { header: "consumo" } }, uom: { source: { header: "unidad" } } },
  },
}, null, 2);

const parseJson = (text: string): unknown => {
  try { return JSON.parse(text); } catch { return undefined; }
};

/** Perfiles de importación: definiciones declarativas versionadas. Sin código ni expresiones libres. */
export function Profiles({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const { tick, done, view: notice } = useNotice();
  const [creating, setCreating] = useState(false);
  const filters = { search: params.get("buscar") ?? "", is_active: params.get("estado") ?? "" };
  const paging = listParams(params, "");
  const list = useApi<Page<Profile>>(caps.view_import_profiles && company.id ? buildQuery("/import-profiles/", { company: company.id, ...filters }, paging) : null, company.version + tick);
  const viewId = params.get("ver");
  const layout = { route: "/ordenes/perfiles", title: "Perfiles de importación" } as const;
  if (!caps.view_import_profiles) return <OrdersLayout {...layout} description="Perfiles."><NoAccess /></OrdersLayout>;
  const columns: Column<Profile>[] = [
    { key: "code", label: "Código", render: (p) => <span className="font-technical">{p.code}</span> },
    { key: "name", label: "Nombre", render: (p) => p.name },
    { key: "system", label: "Sistema origen", render: (p) => p.source_system },
    { key: "approved", label: "Versión aprobada", render: (p) => (p.approved_version ? `v${p.approved_version.version_no}` : <span className="text-muted">Ninguna</span>) },
    { key: "active", label: "Estado", render: (p) => <ActiveBadge active={p.is_active} /> },
  ];
  return (
    <OrdersLayout
      {...layout}
      description="Cada perfil describe cómo leer los archivos de un sistema origen. Solo una versión aprobada se usa para cargar; una aprobada no se modifica: se clona."
      actions={caps.manage_import_profiles && company.id && <Button type="button" onClick={() => setCreating(true)}><Plus size={17} aria-hidden="true" />Nuevo perfil</Button>}
    >
      {notice}
      <FilterBar label="Filtrar perfiles">
        <CompanySelect value={company.id} companies={company.companies} />
        <SearchField value={filters.search} placeholder="Código, nombre o sistema" />
        <StatusFilter value={filters.is_active} />
      </FilterBar>
      <ListSection
        label="Perfiles"
        state={list}
        columns={columns}
        rowKey={(p) => p.id}
        filtered={Boolean(filters.search || filters.is_active)}
        emptyText="Aún no hay perfiles en esta empresa."
        actions={(p) => <button type="button" className={rowButton} onClick={() => updateParams({ ver: p.id })} aria-label={`Ver ${p.code}`}><Eye size={15} aria-hidden="true" />Ver</button>}
      />
      {caps.manage_import_policy && company.id && <PolicyPanel company={company.id} />}
      {creating && <ProfileForm company={company.id} onClose={() => setCreating(false)} onSaved={() => { setCreating(false); done("Perfil creado con la versión 1 en borrador."); }} />}
      {viewId && <ProfileDetail key={viewId + tick} id={viewId} onClose={() => updateParams({ ver: null })} onChanged={done} />}
    </OrdersLayout>
  );
}

function ProfileForm({ company, onClose, onSaved }: { company: string; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({ code: "", name: "", source_system: "", description: "", definition: TEMPLATE });
  const set = (c: Partial<typeof form>) => setForm((v) => ({ ...v, ...c }));
  return (
    <RecordForm
      title="Nuevo perfil"
      description="Se crea con la versión 1 en borrador. Un aprobador debe aprobarla antes de usarla."
      onClose={onClose}
      onSubmit={async () => {
        const definition = parseJson(form.definition);
        await api("/import-profiles/", { method: "POST", body: { company, code: form.code, name: form.name, source_system: form.source_system, description: form.description, definition: definition ?? form.definition } });
        onSaved();
      }}
    >
      {(errors) => (
        <FormSection title="Perfil">
          <Field label="Código" required error={fieldError(errors, "code")}>{({ id, invalid }) => <TextInput id={id} data-autofocus value={form.code} onChange={(e) => set({ code: e.target.value.toUpperCase() })} invalid={invalid} maxLength={50} />}</Field>
          <Field label="Nombre" required error={fieldError(errors, "name")}>{({ id, invalid }) => <TextInput id={id} value={form.name} onChange={(e) => set({ name: e.target.value })} invalid={invalid} maxLength={200} />}</Field>
          <Field label="Sistema origen" required hint="Por ejemplo ERP-A. Las equivalencias se buscan por este sistema." error={fieldError(errors, "source_system")}>{({ id, invalid }) => <TextInput id={id} value={form.source_system} onChange={(e) => set({ source_system: e.target.value.toUpperCase() })} invalid={invalid} maxLength={30} />}</Field>
          <Field label="Descripción" error={fieldError(errors, "description")}>{({ id, invalid }) => <TextInput id={id} value={form.description} onChange={(e) => set({ description: e.target.value })} invalid={invalid} maxLength={2000} />}</Field>
          <DefinitionInput value={form.definition} onChange={(v) => set({ definition: v })} errors={errors} />
        </FormSection>
      )}
    </RecordForm>
  );
}

/** Editor de la definición (JSON) con errores por ruta, como los devuelve el servidor. */
function DefinitionInput({ value, onChange, errors }: { value: string; onChange: (v: string) => void; errors: Record<string, string[]> }) {
  const [check, setCheck] = useState<{ valid: boolean; errors: Record<string, string[]> } | null>(null);
  const paths = Object.entries(errors).filter(([key]) => key.startsWith("definition"));
  const local = parseJson(value) === undefined ? "No es un JSON válido." : undefined;
  return (
    <div className="sm:col-span-6 space-y-2">
      <Field label="Definición (JSON, esquema 1)" span={6} required error={local ?? (paths.length ? "Revisa los errores de la definición." : undefined)}>{({ id, invalid }) => (
        <TextArea id={id} value={value} onChange={(e) => { onChange(e.target.value); setCheck(null); }} invalid={invalid} rows={16} className="font-technical text-xs" spellCheck={false} />
      )}</Field>
      <Button type="button" variant="secondary" disabled={Boolean(local)} onClick={() => void api<{ valid: boolean; errors: Record<string, string[]> }>("/import-profiles/validate-definition/", { method: "POST", body: { definition: parseJson(value) } }).then(setCheck)}>
        <ShieldCheck size={16} aria-hidden="true" />Validar definición
      </Button>
      {check?.valid && <Alert tone="success">La definición es válida.</Alert>}
      <PathErrors errors={check && !check.valid ? check.errors : Object.fromEntries(paths)} />
    </div>
  );
}

function PathErrors({ errors }: { errors: Record<string, string[]> }) {
  const entries = Object.entries(errors);
  if (!entries.length) return null;
  return (
    <ul role="alert" className="space-y-1 rounded-xl border border-danger/40 bg-danger-soft px-4 py-3 text-sm text-danger">
      {entries.map(([path, messages]) => <li key={path}><span className="font-technical">{path}</span>: {messages.join(" ")}</li>)}
    </ul>
  );
}

function ProfileDetail({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: (m: string) => void }) {
  const caps = useCaps();
  const [tick, setTick] = useState(0);
  const profile = useApi<Profile>(`/import-profiles/${id}/`, tick);
  const [open, setOpen] = useState<ProfileVersion | null>(null);
  const [acting, setActing] = useState<{ v: ProfileVersion; op: "approve" | "retire" | "clone" } | null>(null);
  const p = profile.data;
  const refresh = (message: string) => { setTick((t) => t + 1); onChanged(message); };
  return (
    <Modal title={p ? `${p.code} · ${p.name}` : "Perfil"} description={p ? `Sistema ${p.source_system}` : undefined} onClose={onClose}>
      <div className="space-y-4 px-5 py-5 sm:px-6">
        {profile.error && <ApiErrorView error={profile.error} onRetry={profile.reload} compact />}
        {!p && !profile.error && <StateView state="loading" compact />}
        {p?.description && <p className="text-sm">{p.description}</p>}
        <ul className="space-y-2">
          {p?.versions?.map((v) => (
            <li key={v.id} className="rounded-xl border border-line px-4 py-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-2 font-semibold">v{v.version_no} <StatusBadge tone={STATUS_TONE[v.status]}>{PROFILE_STATUS_LABEL[v.status]}</StatusBadge></span>
                <span className="text-muted">{v.format} · {v.layout === "header_detail" ? "cabecera y detalle" : "un archivo"} · {v.mode === "partial" ? "parcial" : "atómico"}</span>
              </div>
              {v.change_summary && <p className="mt-1">{v.change_summary}</p>}
              {v.approved_at && <p className="text-muted">Aprobada por {v.approved_by} el {formatDateTime(v.approved_at)}</p>}
              <div className="mt-2 flex flex-wrap gap-1">
                <button type="button" className={rowButton} onClick={() => setOpen(v)}>{v.capabilities.edit ? <><Pencil size={15} aria-hidden="true" />Modificar</> : <><Eye size={15} aria-hidden="true" />Ver definición</>}</button>
                {v.capabilities.approve && <button type="button" className={rowButton} onClick={() => setActing({ v, op: "approve" })}><CheckCheck size={15} aria-hidden="true" />Aprobar</button>}
                {v.capabilities.retire && <button type="button" className={rowButton} onClick={() => setActing({ v, op: "retire" })}><Power size={15} aria-hidden="true" />Retirar</button>}
                {v.capabilities.clone && caps.manage_import_profiles && <button type="button" className={rowButton} onClick={() => setActing({ v, op: "clone" })}><Copy size={15} aria-hidden="true" />Clonar</button>}
              </div>
            </li>
          ))}
        </ul>
      </div>
      {open && <VersionEditor version={open} onClose={() => setOpen(null)} onSaved={() => { setOpen(null); refresh(`Versión ${open.version_no} guardada.`); }} />}
      {acting && (
        <ConfirmDialog
          title={`${acting.op === "approve" ? "Aprobar" : acting.op === "retire" ? "Retirar" : "Clonar"} v${acting.v.version_no}`}
          message={acting.op === "approve" ? "La versión queda inmutable y pasa a ser la que se usa para cargar; la aprobada anterior se retira." : acting.op === "retire" ? "Ya no se podrá cargar con esta versión. Los lotes existentes conservan su versión." : "Crea un borrador nuevo con la misma definición."}
          confirmLabel={acting.op === "approve" ? "Aprobar" : acting.op === "retire" ? "Retirar" : "Clonar"}
          requireReason={acting.op !== "clone"}
          minReason={10}
          destructive={acting.op === "retire"}
          onClose={() => setActing(null)}
          onConfirm={async (reason) => {
            await api(`/import-profile-versions/${acting.v.id}/${acting.op}/`, { method: "POST", body: acting.op === "clone" ? { change_summary: reason } : { reason } });
            setActing(null);
            refresh(`Versión ${acting.v.version_no}: ${acting.op === "approve" ? "aprobada" : acting.op === "retire" ? "retirada" : "clonada"}.`);
          }}
        />
      )}
    </Modal>
  );
}

function VersionEditor({ version, onClose, onSaved }: { version: ProfileVersion; onClose: () => void; onSaved: () => void }) {
  const full = useApi<ProfileVersion>(`/import-profile-versions/${version.id}/`);
  const [text, setText] = useState<string | null>(null);
  const [summary, setSummary] = useState(version.change_summary);
  const value = text ?? (full.data?.definition ? JSON.stringify(full.data.definition, null, 2) : "");
  if (!version.capabilities.edit) {
    return (
      <Modal title={`Definición v${version.version_no}`} onClose={onClose}>
        <pre className="m-5 max-h-[70vh] overflow-auto rounded-xl bg-subtle p-3 text-xs">{value || "Cargando…"}</pre>
      </Modal>
    );
  }
  return (
    <RecordForm
      title={`Modificar v${version.version_no}`}
      description="Solo un borrador se modifica."
      onClose={onClose}
      onSubmit={async () => {
        await api(`/import-profile-versions/${version.id}/`, { method: "PATCH", body: { definition: parseJson(value) ?? value, change_summary: summary } });
        onSaved();
      }}
    >
      {(errors) => (
        <FormSection title="Versión">
          <Field label="Resumen del cambio" span={6} error={fieldError(errors, "change_summary")}>{({ id, invalid }) => <TextInput id={id} value={summary} onChange={(e) => setSummary(e.target.value)} invalid={invalid} maxLength={500} />}</Field>
          <DefinitionInput value={value} onChange={setText} errors={errors} />
        </FormSection>
      )}
    </RecordForm>
  );
}

type Policy = { company: string; require_dual_control: boolean; retention_days: number; is_default: boolean };

function PolicyPanel({ company }: { company: string }) {
  const [tick, setTick] = useState(0);
  const policy = useApi<Policy>(`/import-policies/${company}/`, tick);
  const [saved, setSaved] = useState<string | null>(null);
  const save = async (changes: Partial<Policy>) => {
    await api(`/import-policies/${company}/`, { method: "PATCH", body: changes });
    setSaved("Política guardada.");
    setTick((t) => t + 1);
  };
  if (!policy.data) return null;
  return (
    <section aria-labelledby="policy" className="mt-6 rounded-2xl border border-line bg-card p-5">
      <h2 id="policy" className="text-base font-semibold text-heading">Política de importación de la empresa</h2>
      {saved && <div className="mt-2"><Alert tone="success">{saved}</Alert></div>}
      <div className="mt-3 space-y-3">
        <Switch label="Control dual" description="Quien carga un lote no puede confirmarlo." checked={policy.data.require_dual_control} onChange={(value) => void save({ require_dual_control: value })} />
        <label className="block text-sm"><span className="mb-1 block font-medium">Días de retención de los archivos originales</span>
          <input type="number" min={1} max={3650} defaultValue={policy.data.retention_days} onBlur={(e) => Number(e.target.value) !== policy.data!.retention_days && void save({ retention_days: Number(e.target.value) })} className="ig-control min-h-11 w-32 rounded-lg border border-line-strong bg-card px-3" />
        </label>
      </div>
    </section>
  );
}

/** Equivalencias de códigos externos: unidades, plantas, líneas y tipos de orden. Productos y materiales usan los códigos alternos del catálogo. */
export function Mappings({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<Mapping | "new" | null>(null);
  const filters = { search: params.get("buscar") ?? "", kind: params.get("tipo") ?? "", system: params.get("sistema") ?? "" };
  const paging = listParams(params, "");
  const list = useApi<Page<Mapping>>(caps.view_import_profiles && company.id ? buildQuery("/code-mappings/", { company: company.id, ...filters }, paging) : null, company.version + tick);
  const layout = { route: "/ordenes/equivalencias", title: "Equivalencias de códigos" } as const;
  if (!caps.view_import_profiles) return <OrdersLayout {...layout} description="Equivalencias."><NoAccess /></OrdersLayout>;
  const kindLabel = Object.fromEntries(MAPPING_KINDS);
  const columns: Column<Mapping>[] = [
    { key: "system", label: "Sistema", render: (m) => m.system },
    { key: "kind", label: "Tipo", render: (m) => kindLabel[m.kind] },
    { key: "external", label: "Código externo", render: (m) => <span className="font-technical">{m.external_code}</span> },
    { key: "internal", label: "Valor interno", render: (m) => m.internal_value || <span className="font-technical text-xs">{m.internal_id}</span> },
    { key: "active", label: "Estado", render: (m) => <ActiveBadge active={m.is_active} /> },
  ];
  return (
    <OrdersLayout
      {...layout}
      description="Traducen códigos del sistema origen a registros de InduGestor. Para productos y materiales se usan los códigos alternos del catálogo."
      actions={caps.manage_code_mappings && company.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nueva equivalencia</Button>}
    >
      {notice}
      <FilterBar label="Filtrar equivalencias">
        <CompanySelect value={company.id} companies={company.companies} />
        <SearchField value={filters.search} placeholder="Código externo" />
        <FilterSelect label="Tipo" param="tipo" value={filters.kind} options={MAPPING_KINDS} />
      </FilterBar>
      <ListSection
        label="Equivalencias"
        state={list}
        columns={columns}
        rowKey={(m) => m.id}
        filtered={Boolean(filters.search || filters.kind)}
        emptyText="Aún no hay equivalencias."
        actions={(m) => caps.manage_code_mappings ? <button type="button" className={rowButton} onClick={() => setEditing(m)} aria-label={`Modificar ${m.external_code}`}><Pencil size={15} aria-hidden="true" />Modificar</button> : null}
      />
      {editing && <MappingForm item={editing === "new" ? null : editing} company={company.id} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); done("Equivalencia guardada."); }} />}
    </OrdersLayout>
  );
}

function MappingForm({ item, company, onClose, onSaved }: { item: Mapping | null; company: string; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({ system: item?.system ?? "", kind: (item?.kind ?? "unit") as MappingKind, external_code: item?.external_code ?? "", internal_id: item?.internal_id ?? "", internal_value: item?.internal_value ?? "", is_active: item?.is_active ?? true });
  const set = (c: Partial<typeof form>) => setForm((v) => ({ ...v, ...c }));
  const units = useApi<Page<Unit>>(form.kind === "unit" ? "/catalog/units/?page_size=100&is_active=true&ordering=code" : null);
  const plants = useApi<Page<Ref>>(form.kind === "plant" || form.kind === "line" ? `/plants/?company=${company}&page_size=100&ordering=code` : null);
  const lines = useApi<Page<Ref>>(form.kind === "line" ? `/lines/?company=${company}&page_size=100&ordering=code` : null);
  const recipes = useApi<Page<Ref>>(form.kind === "recipe" ? `/recipes/?company=${company}&page_size=100` : null);
  const locations = useApi<Page<Ref>>(form.kind === "storage_location" ? "/storage-locations/?active=true&page_size=100" : null);
  const options: [string, string][] = form.kind === "unit" ? (units.data?.results ?? []).map((u) => [u.id, `${u.symbol} · ${u.name}`])
    : form.kind === "plant" ? (plants.data?.results ?? []).map((p) => [p.id, p.name])
      : form.kind === "line" ? (lines.data?.results ?? []).map((l) => [l.id, `${l.code} · ${l.name}`])
        : form.kind === "recipe" ? (recipes.data?.results ?? []).map((r) => [r.id, `${r.code} · ${r.name}`])
          : form.kind === "storage_location" ? (locations.data?.results ?? []).map((l) => [l.id, `${l.code} · ${l.name}`]) : [];
  return (
    <RecordForm
      title={item ? `Modificar ${item.external_code}` : "Nueva equivalencia"}
      onClose={onClose}
      onSubmit={async () => {
        const body = form.kind === "order_type"
          ? { internal_value: form.internal_value, is_active: form.is_active }
          : { internal_id: form.internal_id, is_active: form.is_active };
        if (item) await api(`/code-mappings/${item.id}/`, { method: "PATCH", body });
        else await api("/code-mappings/", { method: "POST", body: { company, system: form.system, kind: form.kind, external_code: form.external_code, ...body } });
        onSaved();
      }}
    >
      {(errors) => (
        <FormSection title="Equivalencia">
          <Field label="Sistema origen" required error={fieldError(errors, "system")}>{({ id, invalid }) => <TextInput id={id} value={form.system} onChange={(e) => set({ system: e.target.value.toUpperCase() })} invalid={invalid} disabled={Boolean(item)} maxLength={30} />}</Field>
          <Field label="Tipo" required error={fieldError(errors, "kind")}>{({ id, invalid }) => (
            <Select id={id} value={form.kind} onChange={(e) => set({ kind: e.target.value as MappingKind, internal_id: "", internal_value: "" })} invalid={invalid} disabled={Boolean(item)}>{MAPPING_KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
          )}</Field>
          <Field label="Código externo" required error={fieldError(errors, "external_code")}>{({ id, invalid }) => <TextInput id={id} value={form.external_code} onChange={(e) => set({ external_code: e.target.value })} invalid={invalid} disabled={Boolean(item)} maxLength={100} />}</Field>
          {form.kind === "order_type"
            ? <Field label="Valor interno" required error={fieldError(errors, "internal_value")}>{({ id, invalid }) => <TextInput id={id} value={form.internal_value} onChange={(e) => set({ internal_value: e.target.value })} invalid={invalid} maxLength={100} />}</Field>
            : <Field label="Registro interno" required error={fieldError(errors, "internal_id")}>{({ id, invalid }) => (
              <Select id={id} value={form.internal_id} onChange={(e) => set({ internal_id: e.target.value })} invalid={invalid}><option value="">Elige</option>{options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
            )}</Field>}
          <div className="sm:col-span-6"><Switch label="Activa" checked={form.is_active} onChange={(v) => set({ is_active: v })} /></div>
        </FormSection>
      )}
    </RecordForm>
  );
}
