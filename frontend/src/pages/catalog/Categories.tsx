import { useState, type FormEvent } from "react";
import { ChevronRight, FolderTree, Pencil, Plus, Power } from "lucide-react";
import { ApiError, api } from "../../api/client";
import type { Category, CategoryNode, CategoryTree } from "../../api/catalog";
import { orNull } from "../../api/catalog";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Field, FormActions, FormSection, Select, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { updateParams, type Route } from "../../router";
import { NoAccess, rowButton } from "../security/common";
import { CatalogLayout, CompanySelect, fieldError, HistoryList, useCaps, useCompany } from "./common";

export type CategoryKind = "material" | "product";
const CONFIG: Record<CategoryKind, { route: Route; endpoint: string; title: string; noun: string }> = {
  material: { route: "/catalogos/categorias-materiales", endpoint: "/catalog/material-categories/", title: "Categorías de materiales", noun: "materiales" },
  product: { route: "/catalogos/categorias-productos", endpoint: "/catalog/product-categories/", title: "Categorías de productos", noun: "productos" },
};

/** Árbol de categorías por empresa (máximo 10 niveles, sin ciclos: lo garantiza el servidor). */
export function Categories({ kind, params }: { kind: CategoryKind; params: URLSearchParams }) {
  const config = CONFIG[kind];
  const caps = useCaps();
  const company = useCompany(params);
  const [tick, setTick] = useState(0);
  const [editing, setEditing] = useState<{ category: Category | null; parent: string | null } | null>(null);
  const [status, setStatus] = useState<Category | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const inactive = params.get("inactivas") === "1";
  const selected = params.get("ver");
  const tree = useApi<CategoryTree>(
    caps.view_catalog && company.id ? `${config.endpoint}tree/?company=${company.id}${inactive ? "&include_inactive=true" : ""}` : null,
    company.version + tick,
  );
  if (!caps.view_catalog) return <CatalogLayout route={config.route} title={config.title} description="Árbol de categorías."><NoAccess /></CatalogLayout>;
  const done = (message: string) => {
    setNotice(message);
    setTick((t) => t + 1);
  };
  const flat = flatten(tree.data?.results ?? []);

  return (
    <CatalogLayout
      route={config.route}
      title={config.title}
      description={`Árbol propio de ${config.noun} por empresa. Una categoría inactiva no admite hijas ni ${config.noun} nuevos.`}
      actions={caps.manage_categories && company.id && <Button type="button" onClick={() => setEditing({ category: null, parent: null })}><Plus size={17} aria-hidden="true" />Nueva categoría</Button>}
    >
      {notice && <div className="mb-4"><Alert tone="success">{notice}</Alert></div>}
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <CompanySelect value={company.id} companies={company.companies} />
        <label className="flex min-h-11 items-center gap-2 text-sm">
          <input type="checkbox" checked={inactive} onChange={(event) => updateParams({ inactivas: event.target.checked ? "1" : null })} className="h-5 w-5" />
          Incluir inactivas
        </label>
      </div>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
        <section aria-label={config.title} aria-busy={tree.loading} className="rounded-2xl border border-line bg-card p-4 shadow-sm">
          {!company.id && company.ready && <StateView state="empty" description="No tienes empresas en tu alcance." />}
          {tree.error && <ApiErrorView error={tree.error} onRetry={tree.reload} />}
          {!tree.error && tree.loading && !tree.data && <StateView state="loading" />}
          {!tree.error && tree.data && tree.data.count === 0 && <StateView state="empty" description="Aún no hay categorías en esta empresa." />}
          {!tree.error && tree.data && tree.data.count > 0 && (
            <ul role="tree" aria-label={config.title} className="space-y-1">
              {tree.data.results.map((node) => <TreeItem key={node.id} node={node} level={1} selected={selected} />)}
            </ul>
          )}
        </section>
        {selected && (
          <CategoryDetail
            key={selected + tick}
            endpoint={config.endpoint}
            id={selected}
            onEdit={(category) => setEditing({ category, parent: null })}
            onChild={(category) => setEditing({ category: null, parent: category.id })}
            onStatus={setStatus}
          />
        )}
      </div>
      {editing && (
        <CategoryForm
          endpoint={config.endpoint}
          company={company.id}
          category={editing.category}
          parent={editing.parent}
          options={flat}
          onClose={() => setEditing(null)}
          onSaved={(c) => { setEditing(null); updateParams({ ver: c.id }); done(`Categoría ${c.code} guardada.`); }}
        />
      )}
      {status && (
        <ConfirmDialog
          title={`${status.is_active ? "Desactivar" : "Activar"} ${status.code}`}
          message={status.is_active ? "No se puede desactivar mientras tenga hijas activas. Los registros asociados conservan la categoría." : "La categoría vuelve a admitir hijas y registros nuevos."}
          confirmLabel={status.is_active ? "Desactivar" : "Activar"}
          requireReason
          minReason={10}
          destructive={status.is_active}
          onClose={() => setStatus(null)}
          onConfirm={async (reason) => {
            await api(`${config.endpoint}${status.id}/${status.is_active ? "deactivate" : "activate"}/`, { method: "POST", body: { reason } });
            setStatus(null);
            done(`Categoría ${status.code} ${status.is_active ? "desactivada" : "activada"}.`);
          }}
        />
      )}
    </CatalogLayout>
  );
}

function flatten(nodes: CategoryNode[], depth = 0): { id: string; label: string; depth: number; active: boolean }[] {
  return nodes.flatMap((node) => [
    { id: node.id, label: `${"— ".repeat(depth)}${node.code} · ${node.name}`, depth, active: node.is_active },
    ...flatten(node.children, depth + 1),
  ]);
}

function TreeItem({ node, level, selected }: { node: CategoryNode; level: number; selected: string | null }) {
  const [open, setOpen] = useState(true);
  const hasChildren = node.children.length > 0;
  return (
    <li role="treeitem" aria-level={level} aria-expanded={hasChildren ? open : undefined} aria-selected={selected === node.id}>
      <div className={`flex items-center gap-1 rounded-lg ${selected === node.id ? "bg-accent-soft" : ""}`}>
        {hasChildren ? (
          <button type="button" onClick={() => setOpen((v) => !v)} className="ig-touch grid h-10 w-10 place-items-center rounded-lg text-muted hover:bg-subtle" aria-label={open ? `Contraer ${node.name}` : `Expandir ${node.name}`}>
            <ChevronRight size={16} className={`transition-transform ${open ? "rotate-90" : ""}`} aria-hidden="true" />
          </button>
        ) : <span className="w-10" aria-hidden="true" />}
        <button type="button" onClick={() => updateParams({ ver: node.id })} className="ig-touch flex min-h-10 min-w-0 flex-1 items-center gap-2 rounded-lg px-2 text-left text-sm hover:bg-subtle">
          <FolderTree size={16} className="shrink-0 text-muted" aria-hidden="true" />
          <span className="truncate"><span className="font-technical">{node.code}</span> · {node.name}</span>
          {!node.is_active && <span className="ml-auto"><ActiveBadge active={false} /></span>}
        </button>
      </div>
      {hasChildren && open && (
        <ul role="group" className="ml-5 border-l border-line pl-2">
          {node.children.map((child) => <TreeItem key={child.id} node={child} level={level + 1} selected={selected} />)}
        </ul>
      )}
    </li>
  );
}

function CategoryDetail({ endpoint, id, onEdit, onChild, onStatus }: { endpoint: string; id: string; onEdit: (c: Category) => void; onChild: (c: Category) => void; onStatus: (c: Category) => void }) {
  const detail = useApi<Category>(`${endpoint}${id}/`);
  const c = detail.data;
  return (
    <aside aria-label="Detalle de la categoría" className="space-y-4 rounded-2xl border border-line bg-card p-5 shadow-sm">
      {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} compact />}
      {!c && !detail.error && <StateView state="loading" compact />}
      {c && (
        <>
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h2 className="text-lg font-bold text-heading">{c.name}</h2>
              <p className="font-technical text-sm text-muted">{c.code}</p>
            </div>
            <ActiveBadge active={c.is_active} />
          </div>
          {c.description && <p className="text-sm">{c.description}</p>}
          <dl className="grid grid-cols-2 gap-2 text-sm">
            <div><dt className="text-xs text-muted">Padre</dt><dd>{c.parent_detail ? `${c.parent_detail.code} · ${c.parent_detail.name}` : "Raíz"}</dd></div>
            <div><dt className="text-xs text-muted">Orden</dt><dd>{c.sort_order}</dd></div>
          </dl>
          <div className="flex flex-wrap gap-1">
            {c.capabilities.change && c.is_active && <button type="button" className={rowButton} onClick={() => onChild(c)}><Plus size={15} aria-hidden="true" />Subcategoría</button>}
            {c.capabilities.change && <button type="button" className={rowButton} onClick={() => onEdit(c)}><Pencil size={15} aria-hidden="true" />Editar</button>}
            {c.capabilities.change_status && <button type="button" className={rowButton} onClick={() => onStatus(c)}><Power size={15} aria-hidden="true" />{c.is_active ? "Desactivar" : "Activar"}</button>}
          </div>
          {c.capabilities.view_history && <HistoryList path={`${endpoint}${c.id}/history/`} />}
        </>
      )}
    </aside>
  );
}

function CategoryForm({ endpoint, company, category, parent, options, onClose, onSaved }: {
  endpoint: string; company: string; category: Category | null; parent: string | null;
  options: { id: string; label: string; active: boolean }[]; onClose: () => void; onSaved: (c: Category) => void;
}) {
  const [form, setForm] = useState({
    code: category?.code ?? "",
    name: category?.name ?? "",
    description: category?.description ?? "",
    parent: category?.parent ?? parent ?? "",
    sort_order: String(category?.sort_order ?? 0),
  });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: event.target.value }));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = { name: form.name, description: form.description, parent: orNull(form.parent), sort_order: Number(form.sort_order) || 0 };
    try {
      const saved = category
        ? await api<Category>(`${endpoint}${category.id}/`, { method: "PATCH", body })
        : await api<Category>(endpoint, { method: "POST", body: { ...body, company, code: form.code } });
      onSaved(saved);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
      setBusy(false);
    }
  };
  const f = error?.fields ?? {};
  return (
    <Modal title={category ? `Editar ${category.code}` : "Nueva categoría"} onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        {error && <div className="px-5 pt-5 sm:px-6"><Alert tone="danger">{error.message}</Alert></div>}
        <FormSection title="Categoría" description="El código no cambia después de crearla.">
          <Field label="Código" required error={fieldError(f, "code")} hint="Letras, números, punto, guion, guion bajo o barra; sin espacios.">{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus value={form.code} onChange={set("code")} invalid={invalid} disabled={Boolean(category)} maxLength={50} aria-describedby={describedBy} />}</Field>
          <Field label="Nombre" required error={fieldError(f, "name")}>{({ id, invalid }) => <TextInput id={id} value={form.name} onChange={set("name")} invalid={invalid} maxLength={150} />}</Field>
          <Field label="Categoría padre" error={fieldError(f, "parent")}>{({ id, invalid }) => (
            <Select id={id} value={form.parent} onChange={set("parent")} invalid={invalid}>
              <option value="">Ninguna (raíz)</option>
              {options.filter((o) => o.id !== category?.id && o.active).map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </Select>
          )}</Field>
          <Field label="Orden" span={2} error={fieldError(f, "sort_order")}>{({ id, invalid }) => <TextInput id={id} type="number" min={0} value={form.sort_order} onChange={set("sort_order")} invalid={invalid} />}</Field>
          <Field label="Descripción" span={6} error={fieldError(f, "description")}>{({ id, invalid }) => <TextArea id={id} value={form.description} onChange={set("description")} invalid={invalid} maxLength={1000} />}</Field>
        </FormSection>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
