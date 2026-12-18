import { useState, type FormEvent } from "react";
import { Download, Eye, Pencil, Plus, Power } from "lucide-react";
import { ApiError, api } from "../../api/client";
import type { AlternateCode, CatalogItem, CategoryTree, CategoryNode, Page, Unit } from "../../api/catalog";
import { downloadFile, MATERIAL_TYPES, orNull } from "../../api/catalog";
import { formatDateTime, isoToLocal, localToIso } from "../../api/security";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormActions, FormSection, Select, Switch, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { updateParams, type Route } from "../../router";
import { buildQuery, FilterBar, FilterSelect, ListSection, listParams, NoAccess, rowButton, SearchField } from "../security/common";
import { CatalogLayout, CompanySelect, fieldError, HistoryList, StatusFilter, useCaps, useCompany } from "./common";

export type ItemKind = "material" | "product";
const CONFIG: Record<ItemKind, { route: Route; endpoint: string; categories: string; title: string; one: string; manage: "manage_materials" | "manage_products" }> = {
  material: { route: "/catalogos/materiales", endpoint: "/catalog/materials/", categories: "/catalog/material-categories/", title: "Materiales", one: "material", manage: "manage_materials" },
  product: { route: "/catalogos/productos", endpoint: "/catalog/products/", categories: "/catalog/product-categories/", title: "Productos", one: "producto", manage: "manage_products" },
};
const YES_NO: [string, string][] = [["true", "Sí"], ["false", "No"]];

function flatten(nodes: CategoryNode[], depth = 0): [string, string][] {
  return nodes.flatMap((n) => [[n.id, `${"— ".repeat(depth)}${n.code} · ${n.name}`] as [string, string], ...flatten(n.children, depth + 1)]);
}

/** Lista, detalle, formulario, códigos alternos e historial de materiales o productos. */
export function Items({ kind, params }: { kind: ItemKind; params: URLSearchParams }) {
  const config = CONFIG[kind];
  const caps = useCaps();
  const company = useCompany(params);
  const [tick, setTick] = useState(0);
  const [editing, setEditing] = useState<CatalogItem | "new" | null>(null);
  const [status, setStatus] = useState<CatalogItem | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [exportError, setExportError] = useState<ApiError | null>(null);
  const [exporting, setExporting] = useState(false);
  const filters = {
    company: company.id,
    search: params.get("buscar") ?? "",
    is_active: params.get("estado") ?? "",
    category: params.get("categoria") ?? "",
    base_uom: params.get("unidad") ?? "",
    lot_control: params.get("lote") ?? "",
    expiry_control: params.get("vencimiento") ?? "",
    ...(kind === "material" ? { material_type: params.get("tipo") ?? "" } : {}),
  };
  const paging = listParams(params, "code");
  const viewId = params.get("ver");
  const list = useApi<Page<CatalogItem>>(
    caps.view_catalog && company.id ? buildQuery(config.endpoint, filters, paging) : null,
    company.version + tick,
  );
  const units = useApi<Page<Unit>>(caps.view_catalog ? "/catalog/units/?page_size=100" : null);
  const tree = useApi<CategoryTree>(caps.view_catalog && company.id ? `${config.categories}tree/?company=${company.id}` : null, company.version);
  if (!caps.view_catalog) return <CatalogLayout route={config.route} title={config.title} description="Catálogo."><NoAccess /></CatalogLayout>;

  const unitOptions: [string, string][] = (units.data?.results ?? []).map((u) => [u.id, `${u.name} (${u.symbol})`]);
  const categoryOptions = flatten(tree.data?.results ?? []);
  const columns: Column<CatalogItem>[] = [
    { key: "code", label: "Código", sort: "code", render: (i) => <span className="font-technical">{i.code}</span> },
    { key: "name", label: "Nombre", sort: "name", render: (i) => i.name },
    ...(kind === "material" ? [{ key: "type", label: "Tipo", sort: "material_type", render: (i: CatalogItem) => i.material_type_label }] : []),
    { key: "category", label: "Categoría", sort: "category", render: (i) => i.category_detail?.name ?? <span className="text-muted">—</span> },
    { key: "uom", label: "Unidad base", render: (i) => i.base_uom_detail.symbol },
    { key: "controls", label: "Controles", render: (i) => [i.lot_control && "Lote", i.expiry_control && `Vence (${i.shelf_life_days} d)`].filter(Boolean).join(" · ") || "—" },
    { key: "status", label: "Estado", sort: "is_active", render: (i) => <ActiveBadge active={i.is_active} /> },
  ];
  const { company: _c, ...shown } = filters;
  const filtered = Object.values(shown).some(Boolean);
  const done = (message: string) => {
    setNotice(message);
    setTick((t) => t + 1);
  };
  const runExport = async () => {
    setExporting(true);
    setExportError(null);
    setNotice(null);
    try {
      const query = buildQuery(`${config.endpoint}export/`, filters, { page: 1, pageSize: 25, ordering: paging.ordering }).replace(/&page=1&page_size=25$/, "");
      const name = await downloadFile(query, `${kind}s.csv`);
      setNotice(`Se descargó ${name}. La exportación quedó registrada en la auditoría.`);
    } catch (reason) {
      setExportError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
    } finally {
      setExporting(false);
    }
  };

  return (
    <CatalogLayout
      route={config.route}
      title={config.title}
      description={`Maestro de ${config.title.toLowerCase()} de la empresa. Los códigos son únicos sin distinguir mayúsculas. Sin inventarios ni lotes reales: solo las políticas.`}
      actions={company.id && (caps[config.manage] || caps.export_catalog) && (
        <>
          {caps.export_catalog && <Button type="button" variant="secondary" onClick={() => void runExport()} disabled={exporting}><Download size={17} aria-hidden="true" />{exporting ? "Exportando…" : "Exportar CSV"}</Button>}
          {caps[config.manage] && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nuevo {config.one}</Button>}
        </>
      )}
    >
      {notice && <div className="mb-4"><Alert tone="success">{notice}</Alert></div>}
      {exportError && <div className="mb-4"><Alert tone="danger">{exportError.message}</Alert></div>}
      <FilterBar label={`Filtrar ${config.title.toLowerCase()}`}>
        <CompanySelect value={company.id} companies={company.companies} />
        <SearchField value={filters.search} placeholder="Código o nombre" />
        <StatusFilter value={filters.is_active} />
        {kind === "material" && <FilterSelect label="Tipo" param="tipo" value={filters.material_type ?? ""} options={MATERIAL_TYPES} />}
        <FilterSelect label="Categoría" param="categoria" value={filters.category} options={categoryOptions} all="Todas" />
        <FilterSelect label="Unidad base" param="unidad" value={filters.base_uom} options={unitOptions} all="Todas" />
        <FilterSelect label="Control de lote" param="lote" value={filters.lot_control} options={YES_NO} />
        <FilterSelect label="Control de vencimiento" param="vencimiento" value={filters.expiry_control} options={YES_NO} />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, estado: null, tipo: null, categoria: null, unidad: null, lote: null, vencimiento: null, pagina: null })}>Limpiar filtros</Button>}
      </FilterBar>
      {!company.id && company.ready ? <StateView state="empty" description="No tienes empresas en tu alcance." /> : (
        <ListSection
          label={config.title}
          state={list}
          columns={columns}
          ordering={paging.ordering}
          defaultOrdering="code"
          rowKey={(i) => i.id}
          filtered={filtered}
          emptyText={`Aún no hay ${config.title.toLowerCase()} en esta empresa.`}
          actions={(i) => (
            <span className="flex justify-end gap-1">
              <button type="button" className={rowButton} onClick={() => updateParams({ ver: i.id })} aria-label={`Ver ${i.code}`}><Eye size={15} aria-hidden="true" />Ver</button>
              {i.capabilities.change && <button type="button" className={rowButton} onClick={() => setEditing(i)} aria-label={`Editar ${i.code}`}><Pencil size={15} aria-hidden="true" />Editar</button>}
              {i.capabilities.change_status && <button type="button" className={rowButton} onClick={() => setStatus(i)} aria-label={`${i.is_active ? "Desactivar" : "Activar"} ${i.code}`}><Power size={15} aria-hidden="true" />{i.is_active ? "Desactivar" : "Activar"}</button>}
            </span>
          )}
        />
      )}
      {viewId && <ItemDetail kind={kind} id={viewId} version={tick} onClose={() => updateParams({ ver: null })} />}
      {editing && (
        <ItemForm
          kind={kind}
          company={company.id}
          item={editing === "new" ? null : editing}
          units={(units.data?.results ?? []).filter((u) => u.is_active)}
          categories={categoryOptions}
          onClose={() => setEditing(null)}
          onSaved={(i) => { setEditing(null); done(`${config.one[0].toUpperCase()}${config.one.slice(1)} ${i.code} guardado.`); }}
        />
      )}
      {status && (
        <ConfirmDialog
          title={`${status.is_active ? "Desactivar" : "Activar"} ${status.code}`}
          message={status.is_active ? "Un registro inactivo no se usa en operaciones nuevas. Su historial se conserva." : "El registro vuelve a estar disponible."}
          confirmLabel={status.is_active ? "Desactivar" : "Activar"}
          requireReason
          minReason={10}
          destructive={status.is_active}
          onClose={() => setStatus(null)}
          onConfirm={async (reason) => {
            await api(`${config.endpoint}${status.id}/${status.is_active ? "deactivate" : "activate"}/`, { method: "POST", body: { reason } });
            setStatus(null);
            done(`${status.code} ${status.is_active ? "desactivado" : "activado"}.`);
          }}
        />
      )}
    </CatalogLayout>
  );
}

function ItemDetail({ kind, id, version, onClose }: { kind: ItemKind; id: string; version: number; onClose: () => void }) {
  const config = CONFIG[kind];
  const [tick, setTick] = useState(0);
  const item = useApi<CatalogItem>(`${config.endpoint}${id}/`, version + tick);
  const i = item.data;
  const rows: [string, string][] = i ? [
    ["Empresa", i.company_detail.name],
    ...(kind === "material" ? [["Tipo", i.material_type_label ?? ""] as [string, string]] : []),
    ["Categoría", i.category_detail ? `${i.category_detail.code} · ${i.category_detail.name}` : "—"],
    ["Unidad base", `${i.base_uom_detail.name} (${i.base_uom_detail.symbol})`],
    ["Control de lote", i.lot_control ? "Sí" : "No"],
    ["Control de vencimiento", i.expiry_control ? `Sí · ${i.shelf_life_days} días de vida útil` : "No"],
    ...(kind === "product" ? [["Presentación", i.presentation_quantity ? `${i.presentation_description || "Presentación"}: ${i.presentation_quantity.replace(/\.?0+$/, "")} ${i.presentation_uom_detail?.symbol ?? ""}` : "—"] as [string, string]] : []),
    ["Creado", `${formatDateTime(i.created_at)} · ${i.created_by || "—"}`],
    ["Modificado", `${formatDateTime(i.updated_at)} · ${i.updated_by || "—"}`],
  ] : [];
  return (
    <Modal title={i ? `${i.code} · ${i.name}` : "Detalle"} description={i ? (i.is_active ? "Activo" : "Inactivo") : undefined} onClose={onClose}>
      <div className="space-y-6 px-5 py-5 sm:px-6">
        {item.error && <ApiErrorView error={item.error} onRetry={item.reload} compact />}
        {!i && !item.error && <StateView state="loading" compact />}
        {i && (
          <>
            {i.description && <p className="text-sm">{i.description}</p>}
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              {rows.map(([label, value]) => (
                <div key={label} className="min-w-0 rounded-xl border border-line px-4 py-3"><dt className="text-xs font-medium text-muted">{label}</dt><dd className="mt-0.5 break-words font-medium text-fg">{value}</dd></div>
              ))}
            </dl>
            <AlternateCodes endpoint={`${config.endpoint}${i.id}/alternate-codes/`} canManage={i.capabilities.manage_alternate_codes && i.is_active} onChange={() => setTick((t) => t + 1)} />
            {i.capabilities.view_history && <HistoryList key={tick} path={`${config.endpoint}${i.id}/history/`} />}
          </>
        )}
      </div>
    </Modal>
  );
}

function AlternateCodes({ endpoint, canManage, onChange }: { endpoint: string; canManage: boolean; onChange: () => void }) {
  const [tick, setTick] = useState(0);
  const codes = useApi<Page<AlternateCode>>(`${endpoint}?page_size=100`, tick);
  const [form, setForm] = useState({ system: "", code: "", valid_from: "", valid_until: "" });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [deactivate, setDeactivate] = useState<AlternateCode | null>(null);
  const [editing, setEditing] = useState<AlternateCode | null>(null);
  const empty = { system: "", code: "", valid_from: "", valid_until: "" };
  const startEdit = (c: AlternateCode) => {
    setEditing(c);
    setError(null);
    setForm({ system: c.system, code: c.code, valid_from: isoToLocal(c.valid_from), valid_until: isoToLocal(c.valid_until) });
  };
  const cancelEdit = () => {
    setEditing(null);
    setError(null);
    setForm(empty);
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = { system: form.system, code: form.code, valid_from: localToIso(form.valid_from), valid_until: localToIso(form.valid_until) };
      if (editing) await api(`/catalog/alternate-codes/${editing.id}/`, { method: "PATCH", body });
      else await api(endpoint, { method: "POST", body });
      setEditing(null);
      setForm(empty);
      setTick((t) => t + 1);
      onChange();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
    } finally {
      setBusy(false);
    }
  };
  const f = error?.fields ?? {};
  return (
    <section aria-labelledby="alt-codes">
      <h3 id="alt-codes" className="text-base font-semibold text-heading">Códigos alternos</h3>
      {codes.error && <ApiErrorView error={codes.error} onRetry={codes.reload} compact />}
      {codes.data && codes.data.count === 0 && <p className="mt-2 text-sm text-muted">Sin códigos alternos.</p>}
      {codes.data && codes.data.count > 0 && (
        <table className="mt-2 w-full text-left text-sm">
          <thead className="text-xs text-muted"><tr><th scope="col" className="py-2 pr-2">Sistema</th><th scope="col" className="py-2 pr-2">Código</th><th scope="col" className="py-2 pr-2">Vigencia</th><th scope="col" className="py-2"><span className="sr-only">Acciones</span></th></tr></thead>
          <tbody>
            {codes.data.results.map((c) => (
              <tr key={c.id} className="border-t border-line">
                <td className="py-2 pr-2">{c.system}</td>
                <td className="break-all py-2 pr-2 font-technical">{c.code}</td>
                <td className="py-2 pr-2 text-xs">{c.is_active ? (c.is_current ? "Vigente" : "Programado o vencido") : "Inactivo"}<small className="block text-muted">{formatDateTime(c.valid_from ?? c.created_at)} → {c.valid_until ? formatDateTime(c.valid_until) : "sin fin"}</small></td>
                <td className="py-2 text-right">
                  <div className="flex justify-end gap-1">
                    {canManage && c.is_active && c.capabilities.change && <button type="button" className={rowButton} onClick={() => startEdit(c)} aria-label={`Editar código ${c.system} ${c.code}`}><Pencil size={15} aria-hidden="true" />Editar</button>}
                    {c.capabilities.change_status && <button type="button" className={rowButton} onClick={() => setDeactivate(c)} aria-label={`Desactivar código ${c.system} ${c.code}`}>Desactivar</button>}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {canManage && (
        <form onSubmit={(event) => void submit(event)} noValidate aria-label={editing ? `Editar código ${editing.system} ${editing.code}` : "Agregar código alterno"} className="mt-3 grid grid-cols-1 gap-3 rounded-xl border border-line p-3 sm:grid-cols-2">
          {editing && <p className="text-sm font-medium text-fg sm:col-span-2">Editando {editing.system} {editing.code}. La vigencia no puede solaparse con otro código igual.</p>}
          {error && <div className="sm:col-span-2"><Alert tone="danger">{error.message}</Alert></div>}
          <label className="block text-sm"><span className="mb-1 block font-medium">Sistema</span><TextInput value={form.system} onChange={(e) => setForm((v) => ({ ...v, system: e.target.value }))} maxLength={50} invalid={Boolean(f.system)} placeholder="EAN, ERP, cliente…" /></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">Código</span><TextInput value={form.code} onChange={(e) => setForm((v) => ({ ...v, code: e.target.value }))} maxLength={100} invalid={Boolean(f.code)} /></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">Vigente desde (opcional)</span><TextInput type="datetime-local" value={form.valid_from} onChange={(e) => setForm((v) => ({ ...v, valid_from: e.target.value }))} /></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">Vigente hasta (opcional)</span><TextInput type="datetime-local" value={form.valid_until} onChange={(e) => setForm((v) => ({ ...v, valid_until: e.target.value }))} invalid={Boolean(f.valid_until)} /></label>
          <div className="flex flex-wrap gap-2 sm:col-span-2">
            {editing
              ? <><Button type="submit" variant="secondary" disabled={busy || !form.system.trim() || !form.code.trim()}>Guardar cambios</Button><Button type="button" variant="ghost" onClick={cancelEdit}>Cancelar edición</Button></>
              : <Button type="submit" variant="secondary" disabled={busy || !form.system.trim() || !form.code.trim()}><Plus size={16} aria-hidden="true" />Agregar código</Button>}
          </div>
        </form>
      )}
      {deactivate && (
        <ConfirmDialog
          title={`Desactivar ${deactivate.system} ${deactivate.code}`}
          message="El código deja de encontrarse en la búsqueda. El historial se conserva."
          confirmLabel="Desactivar"
          requireReason
          minReason={10}
          destructive
          onClose={() => setDeactivate(null)}
          onConfirm={async (reason) => {
            await api(`/catalog/alternate-codes/${deactivate.id}/deactivate/`, { method: "POST", body: { reason } });
            setDeactivate(null);
            setTick((t) => t + 1);
            onChange();
          }}
        />
      )}
    </section>
  );
}

function ItemForm({ kind, company, item, units, categories, onClose, onSaved }: {
  kind: ItemKind; company: string; item: CatalogItem | null; units: Unit[]; categories: [string, string][]; onClose: () => void; onSaved: (i: CatalogItem) => void;
}) {
  const config = CONFIG[kind];
  const [form, setForm] = useState({
    code: item?.code ?? "",
    name: item?.name ?? "",
    description: item?.description ?? "",
    category: item?.category ?? "",
    base_uom: item?.base_uom ?? units[0]?.id ?? "",
    material_type: item?.material_type ?? "raw_material",
    lot_control: item?.lot_control ?? false,
    expiry_control: item?.expiry_control ?? false,
    shelf_life_days: item?.shelf_life_days ? String(item.shelf_life_days) : "",
    presentation_description: item?.presentation_description ?? "",
    presentation_quantity: item?.presentation_quantity?.replace(/\.?0+$/, "") ?? "",
    presentation_uom: item?.presentation_uom ?? "",
  });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: event.target.value }));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = {
      name: form.name,
      description: form.description,
      category: orNull(form.category),
      base_uom: form.base_uom,
      lot_control: form.lot_control,
      expiry_control: form.expiry_control,
      shelf_life_days: form.expiry_control && form.shelf_life_days ? Number(form.shelf_life_days) : null,
    };
    if (kind === "material") body.material_type = form.material_type;
    if (kind === "product") {
      body.presentation_description = form.presentation_description;
      body.presentation_quantity = orNull(form.presentation_quantity);
      body.presentation_uom = orNull(form.presentation_uom);
    }
    try {
      const saved = item
        ? await api<CatalogItem>(`${config.endpoint}${item.id}/`, { method: "PATCH", body })
        : await api<CatalogItem>(config.endpoint, { method: "POST", body: { ...body, company, code: form.code } });
      onSaved(saved);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
      setBusy(false);
    }
  };
  const f = error?.fields ?? {};
  return (
    <Modal title={item ? `Editar ${item.code}` : `Nuevo ${config.one}`} onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        {error && <div className="px-5 pt-5 sm:px-6"><Alert tone="danger">{error.message}</Alert></div>}
        <FormSection title="Identificación" description="Empresa y código no cambian después de crear el registro.">
          <Field label="Código" required error={fieldError(f, "code")} hint="Letras, números, punto, guion, guion bajo o barra; sin espacios.">{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus value={form.code} onChange={set("code")} invalid={invalid} disabled={Boolean(item)} maxLength={50} aria-describedby={describedBy} />}</Field>
          <Field label="Nombre" required error={fieldError(f, "name")}>{({ id, invalid }) => <TextInput id={id} value={form.name} onChange={set("name")} invalid={invalid} maxLength={200} />}</Field>
          {kind === "material" && <Field label="Tipo" required error={fieldError(f, "material_type")}>{({ id, invalid }) => <Select id={id} value={form.material_type} onChange={set("material_type")} invalid={invalid}>{MATERIAL_TYPES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>}
          <Field label="Categoría" error={fieldError(f, "category")}>{({ id, invalid }) => <Select id={id} value={form.category} onChange={set("category")} invalid={invalid}><option value="">Sin categoría</option>{categories.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
          <Field label="Unidad base" required error={fieldError(f, "base_uom")}>{({ id, invalid }) => <Select id={id} value={form.base_uom} onChange={set("base_uom")} invalid={invalid}>{units.map((u) => <option key={u.id} value={u.id}>{u.name} ({u.symbol})</option>)}</Select>}</Field>
          <Field label="Descripción" span={6} error={fieldError(f, "description")}>{({ id, invalid }) => <TextArea id={id} value={form.description} onChange={set("description")} invalid={invalid} maxLength={2000} />}</Field>
        </FormSection>
        <FormSection title="Políticas" description="Solo definen la política; no crean lotes ni existencias.">
          <Switch label="Control de lote" checked={form.lot_control} onChange={(v) => setForm((s) => ({ ...s, lot_control: v }))} />
          <Switch label="Control de vencimiento" description="Exige vida útil en días." checked={form.expiry_control} onChange={(v) => setForm((s) => ({ ...s, expiry_control: v }))} />
          {form.expiry_control && <Field label="Vida útil (días)" required span={2} error={fieldError(f, "shelf_life_days")}>{({ id, invalid }) => <TextInput id={id} type="number" min={1} max={36500} value={form.shelf_life_days} onChange={set("shelf_life_days")} invalid={invalid} />}</Field>}
        </FormSection>
        {kind === "product" && (
          <FormSection title="Presentación" description="Cantidad y unidad van juntas.">
            <Field label="Descripción de la presentación" span={6} error={fieldError(f, "presentation_description")}>{({ id, invalid }) => <TextInput id={id} value={form.presentation_description} onChange={set("presentation_description")} invalid={invalid} maxLength={200} placeholder="Caja, bolsa, pallet…" />}</Field>
            <Field label="Cantidad" error={fieldError(f, "presentation_quantity")}>{({ id, invalid }) => <TextInput id={id} inputMode="decimal" value={form.presentation_quantity} onChange={set("presentation_quantity")} invalid={invalid} />}</Field>
            <Field label="Unidad" error={fieldError(f, "presentation_uom")}>{({ id, invalid }) => <Select id={id} value={form.presentation_uom} onChange={set("presentation_uom")} invalid={invalid}><option value="">—</option>{units.map((u) => <option key={u.id} value={u.id}>{u.name} ({u.symbol})</option>)}</Select>}</Field>
          </FormSection>
        )}
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

