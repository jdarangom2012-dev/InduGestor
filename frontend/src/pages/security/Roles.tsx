import { Fragment, useMemo, useState, type FormEvent } from "react";
import { Check, Minus, Pencil, Plus, Trash2 } from "lucide-react";
import { api } from "../../api/client";
import type { Page, PermissionInfo, Role } from "../../api/security";
import { useAuth } from "../../auth/AuthProvider";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormActions, FormSection, Switch, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { buildQuery, FilterBar, FilterSelect, ListSection, listParams, NO_CAPS, NoAccess, rowButton, SearchField, SecurityLayout } from "./common";
import { fieldErrors } from "./Users";

const ORDER_DEFAULT = "name";
const SCOPE_LABEL: Record<PermissionInfo["scope_level"], string> = { plant: "Planta", company: "Empresa", superuser: "Solo superusuario" };

/** Agrupa los permisos por módulo y entidad para la matriz (p. ej. «organization · Planta»). */
export function groupPermissions(perms: PermissionInfo[]) {
  const groups = new Map<string, PermissionInfo[]>();
  for (const perm of perms) {
    const key = perm.app === "security" ? "Seguridad" : perm.app === "organization" ? "Organización" : perm.app;
    groups.set(key, [...(groups.get(key) ?? []), perm]);
  }
  return [...groups.entries()];
}

/** Roles con sus permisos (grupos de Django) y matriz rol–permiso. */
export function Roles({ params }: { params: URLSearchParams }) {
  const caps = useAuth().user?.capabilities ?? NO_CAPS;
  const allowed = caps.manage_roles || caps.manage_users;
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Role | null>(null);

  const search = params.get("buscar") ?? "";
  const active = params.get("estado") ?? "";
  const view = params.get("vista") === "matriz" ? "matrix" : "list";
  const paging = listParams(params, ORDER_DEFAULT);
  const query = view === "matrix" ? "/security/roles/?page_size=100&ordering=name" : buildQuery("/security/roles/", { search, is_active: active }, paging);
  const list = useApi<Page<Role>>(allowed ? query : null, version);
  const catalog = useApi<{ results: PermissionInfo[] }>(allowed ? "/security/permissions/" : null);
  const editId = params.get("editar");
  const editing = editId && editId !== "nuevo" ? list.data?.results.find((r) => r.id === editId) : undefined;

  if (!allowed) return <SecurityLayout route="/seguridad/roles" title="Roles y permisos" description="Roles de acceso."><NoAccess /></SecurityLayout>;

  const done = (message: string) => {
    setNotice(message);
    setVersion((v) => v + 1);
  };
  const columns: Column<Role>[] = [
    { key: "name", label: "Rol", sort: "name", render: (r) => <span><b>{r.name}</b><small className="block font-technical text-muted">{r.code}</small></span> },
    { key: "description", label: "Descripción", render: (r) => <span className="text-muted">{r.description || "—"}</span> },
    { key: "perms", label: "Permisos", render: (r) => r.permissions.length },
    { key: "assignments", label: "Asignaciones", render: (r) => r.assignments_count },
    { key: "type", label: "Tipo", render: (r) => (r.system_role ? "Del sistema" : "Propio") },
    { key: "active", label: "Estado", sort: "is_active", render: (r) => <ActiveBadge active={r.is_active} /> },
  ];

  return (
    <SecurityLayout
      route="/seguridad/roles"
      title="Roles y permisos"
      description="Cada rol es un grupo de Django con sus permisos. Los permisos solo se otorgan mediante asignaciones con alcance."
      actions={caps.manage_roles && <Button type="button" onClick={() => updateParams({ editar: "nuevo" })}><Plus size={17} aria-hidden="true" />Nuevo rol</Button>}
    >
      {notice && <div className="mb-4"><Alert tone="success">{notice}</Alert></div>}
      <div role="tablist" aria-label="Vista" className="mb-4 inline-flex rounded-lg border border-line-strong p-1">
        {(["list", "matrix"] as const).map((key) => (
          <button
            key={key}
            role="tab"
            type="button"
            aria-selected={view === key}
            onClick={() => updateParams({ vista: key === "matrix" ? "matriz" : null, pagina: null })}
            className={`ig-touch min-h-9 rounded-md px-3 text-sm font-semibold ${view === key ? "bg-accent text-on-accent" : "text-muted hover:text-fg"}`}
          >
            {key === "list" ? "Listado" : "Matriz rol–permiso"}
          </button>
        ))}
      </div>
      {view === "list" ? (
        <>
          <FilterBar label="Filtrar roles">
            <SearchField value={search} placeholder="Código, nombre o descripción" />
            <FilterSelect label="Estado" param="estado" value={active} options={[["true", "Activos"], ["false", "Inactivos"]]} />
          </FilterBar>
          <ListSection
            label="Listado de roles"
            state={list}
            columns={columns}
            ordering={paging.ordering}
            defaultOrdering={ORDER_DEFAULT}
            rowKey={(r) => r.id}
            filtered={Boolean(search || active)}
            emptyText="Aún no hay roles."
            actions={(r) => (
              <span className="inline-flex gap-1">
                {r.capabilities.change && <button type="button" className={rowButton} onClick={() => updateParams({ editar: r.id })} aria-label={`Editar ${r.name}`}><Pencil size={16} aria-hidden="true" />Editar</button>}
                {r.capabilities.delete && <button type="button" className={rowButton} onClick={() => setDeleting(r)} aria-label={`Eliminar ${r.name}`}><Trash2 size={16} aria-hidden="true" />Eliminar</button>}
              </span>
            )}
          />
        </>
      ) : (
        <Matrix roles={list.data?.results} perms={catalog.data?.results} error={list.error ?? catalog.error} reload={() => { list.reload(); catalog.reload(); }} />
      )}

      {editId && (editId === "nuevo" || editing) && catalog.data && (
        <RoleForm
          role={editing ?? null}
          perms={catalog.data.results}
          onClose={() => updateParams({ editar: null })}
          onSaved={(r) => { updateParams({ editar: null }); done(editId === "nuevo" ? `Se creó el rol ${r.name}.` : `Se actualizó el rol ${r.name}.`); }}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title={`Eliminar el rol ${deleting.name}`}
          message="Solo se eliminan roles propios sin asignaciones. Esta acción no se puede deshacer."
          confirmLabel="Eliminar"
          requireReason
          destructive
          onConfirm={async (reason) => {
            await api(`/security/roles/${deleting.id}/`, { method: "DELETE", body: { reason } });
            setDeleting(null);
            done(`Se eliminó el rol ${deleting.name}.`);
          }}
          onClose={() => setDeleting(null)}
        />
      )}
    </SecurityLayout>
  );
}

function Matrix({ roles, perms, error, reload }: { roles?: Role[]; perms?: PermissionInfo[]; error: import("../../api/client").ApiError | null; reload: () => void }) {
  if (error) return <ApiErrorView error={error} onRetry={reload} />;
  if (!roles || !perms) return <StateView state="loading" />;
  return (
    <section aria-label="Matriz rol–permiso" className="overflow-x-auto rounded-2xl border border-line bg-card shadow-sm">
      <table className="w-full min-w-[48rem] border-collapse text-left text-sm">
        <caption className="sr-only">Permisos de cada rol</caption>
        <thead className="sticky top-0 bg-subtle text-xs font-semibold text-muted">
          <tr>
            <th scope="col" className="px-4 py-3">Permiso</th>
            <th scope="col" className="px-3 py-3">Alcance</th>
            {roles.map((role) => <th key={role.id} scope="col" className="px-3 py-3 text-center">{role.name}</th>)}
          </tr>
        </thead>
        <tbody>
          {groupPermissions(perms).map(([group, items]) => (
            <Fragment key={group}>
              <tr className="border-t border-line bg-subtle/40"><th colSpan={roles.length + 2} scope="colgroup" className="px-4 py-2 text-xs font-bold uppercase tracking-wide text-muted">{group}</th></tr>
              {items.map((perm) => (
                <tr key={perm.code} className="border-t border-line">
                  <th scope="row" className="px-4 py-2 font-normal text-fg">{perm.name}<small className="block font-technical text-muted">{perm.code}</small></th>
                  <td className="px-3 py-2 text-xs text-muted">{SCOPE_LABEL[perm.scope_level]}</td>
                  {roles.map((role) => {
                    const has = role.permissions.includes(perm.code);
                    return (
                      <td key={role.id} className="px-3 py-2 text-center">
                        {has ? <Check size={17} className="inline text-success" aria-label="Sí" /> : <Minus size={15} className="inline text-line-strong" aria-label="No" />}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </Fragment>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function RoleForm({ role, perms, onClose, onSaved }: { role: Role | null; perms: PermissionInfo[]; onClose: () => void; onSaved: (role: Role) => void }) {
  const [code, setCode] = useState(role?.code ?? "");
  const [name, setName] = useState(role?.name ?? "");
  const [description, setDescription] = useState(role?.description ?? "");
  const [isActive, setIsActive] = useState(role?.is_active ?? true);
  const [selected, setSelected] = useState<Set<string>>(() => new Set(role?.permissions ?? []));
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const canPerms = role ? role.capabilities.change_permissions : true;
  const system = Boolean(role?.system_role);
  const permsChanged = useMemo(() => {
    const before = new Set(role?.permissions ?? []);
    return before.size !== selected.size || [...selected].some((p) => !before.has(p));
  }, [role, selected]);

  const toggle = (code: string) => {
    const next = new Set(selected);
    if (next.has(code)) next.delete(code);
    else next.add(code);
    setSelected(next);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    if (!role && !code.trim()) local.code = "Indica el código.";
    if (!name.trim()) local.name = "Indica el nombre.";
    if (role && permsChanged && reason.trim().length < 5) local.reason = "Indica el motivo del cambio de permisos (mínimo 5 caracteres).";
    setErrors(local);
    if (Object.keys(local).length) return;
    const body: Record<string, unknown> = { description, is_active: isActive };
    if (!system) body.name = name.trim();
    if (!role) body.code = code.trim();
    if (!role || permsChanged) body.permissions = [...selected];
    if (role && permsChanged) body.reason = reason.trim();
    setBusy(true);
    try {
      onSaved(await api<Role>(role ? `/security/roles/${role.id}/` : "/security/roles/", { method: role ? "PATCH" : "POST", body }));
    } catch (error) {
      const result = fieldErrors(error);
      setErrors(result.fields);
      setMessage(result.message ?? result.fields.permissions ?? null);
      setBusy(false);
    }
  };

  return (
    <Modal title={role ? `Editar ${role.name}` : "Nuevo rol"} description="Solo puedes otorgar permisos que ya tienes. Los cambios de permisos quedan auditados con su motivo." onClose={onClose}>
      <form noValidate onSubmit={(e) => void submit(e)}>
        {message && <div className="px-5 pt-5 sm:px-6"><Alert tone="danger">{message}</Alert></div>}
        <FormSection title="Datos del rol">
          <Field label="Código" span={3} required error={errors.code} hint={role ? "El código no cambia." : "Letras, números, punto, guion."}>
            {({ id, describedBy, invalid }) => <TextInput id={id} data-autofocus value={code} disabled={Boolean(role)} onChange={(e) => setCode(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
          </Field>
          <Field label="Nombre" span={3} required error={errors.name} hint={system ? "El nombre de un rol del sistema no cambia." : undefined}>
            {({ id, describedBy, invalid }) => <TextInput id={id} value={name} disabled={system} onChange={(e) => setName(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
          </Field>
          <Field label="Descripción" span={6} error={errors.description}>
            {({ id }) => <TextArea id={id} value={description} maxLength={1000} onChange={(e) => setDescription(e.target.value)} />}
          </Field>
          <Switch label="Rol activo" description="Un rol inactivo no otorga permisos aunque tenga asignaciones." checked={isActive} onChange={setIsActive} />
        </FormSection>
        <FormSection title="Permisos" description={canPerms ? "Marca los permisos del rol." : "Solo el superusuario cambia los permisos de un rol del sistema."}>
          {groupPermissions(perms).map(([group, items]) => (
            <fieldset key={group} className="col-span-1 sm:col-span-6">
              <legend className="mb-2 text-sm font-semibold text-heading">{group}</legend>
              <div className="grid gap-2 sm:grid-cols-2">
                {items.map((perm) => (
                  <label key={perm.code} className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border border-line px-3 py-2 has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-70">
                    <input type="checkbox" checked={selected.has(perm.code)} disabled={!canPerms || perm.scope_level === "superuser"} onChange={() => toggle(perm.code)} className="mt-1 h-4 w-4 accent-[var(--ig-accent)]" />
                    <span className="text-sm"><span className="text-fg">{perm.name}</span><small className="block text-muted">{perm.code} · {SCOPE_LABEL[perm.scope_level]}</small></span>
                  </label>
                ))}
              </div>
            </fieldset>
          ))}
          {role && permsChanged && (
            <Field label="Motivo del cambio de permisos" span={6} required error={errors.reason}>
              {({ id, describedBy, invalid }) => <TextArea id={id} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
            </Field>
          )}
        </FormSection>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar rol"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
