import { useState, type FormEvent } from "react";
import { CalendarClock, Plus, UserCog, XCircle } from "lucide-react";
import { api } from "../../api/client";
import type { AdminUser, Assignment, Page, Role } from "../../api/security";
import { formatDateTime, isoToLocal, localToIso } from "../../api/security";
import { useAuth } from "../../auth/AuthProvider";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormActions, FormSection, Select, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { updateParams } from "../../router";
import { AssignmentFields, draftToInput, emptyDraft, validateDraft } from "./AssignmentFields";
import { buildQuery, dangerRowButton, FilterBar, FilterSelect, ListSection, listParams, NO_CAPS, NoAccess, rowButton, SearchField, SecurityLayout } from "./common";
import { fieldErrors } from "./Users";

const ORDER_DEFAULT = "-created_at";

function AssignmentState({ row }: { row: Assignment }) {
  if (row.status === "revoked") return <StatusBadge tone="neutral">Retirada</StatusBadge>;
  if (row.effective) return <StatusBadge tone="success">Vigente</StatusBadge>;
  return <StatusBadge tone="warning">No vigente</StatusBadge>;
}

const columns: Column<Assignment>[] = [
  { key: "user", label: "Usuario", sort: "user", render: (a) => <span><b className="font-technical">{a.user.username}</b><small className="block text-muted">{a.user.display_name}</small></span> },
  { key: "role", label: "Rol", sort: "role", render: (a) => a.role.name },
  { key: "scope", label: "Alcance", render: (a) => a.scope_label },
  { key: "from", label: "Desde", sort: "valid_from", render: (a) => formatDateTime(a.valid_from) },
  { key: "until", label: "Hasta", sort: "valid_until", render: (a) => (a.valid_until ? formatDateTime(a.valid_until) : "Sin vencimiento") },
  { key: "state", label: "Estado", sort: "status", render: (a) => <AssignmentState row={a} /> },
];

/** Asignaciones usuario–rol–alcance con vigencia. El servidor impide la autoasignación y el escalamiento. */
export function Assignments({ params }: { params: URLSearchParams }) {
  const caps = useAuth().user?.capabilities ?? NO_CAPS;
  const ctx = useOrgContext();
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<Assignment | null>(null);
  const [extending, setExtending] = useState<Assignment | null>(null);
  const [changing, setChanging] = useState<Assignment | null>(null);
  const [creating, setCreating] = useState(false);

  const search = params.get("buscar") ?? "";
  const user = params.get("usuario") ?? "";
  const role = params.get("rol") ?? "";
  const state = params.get("estado") ?? "";
  const scope = params.get("alcance") ?? "";
  const [kind, id] = scope.split(":");
  const paging = listParams(params, ORDER_DEFAULT);
  const filters = {
    search, user, role, company: kind === "company" ? id : "", plant: kind === "plant" ? id : "",
    status: state === "revoked" ? "revoked" : state ? "active" : "", effective: state === "effective" ? "true" : state === "not_effective" ? "false" : "",
  };
  const list = useApi<Page<Assignment>>(caps.manage_users ? buildQuery("/security/assignments/", filters, paging) : null, version);
  const roles = useApi<Page<Role>>(caps.manage_users ? "/security/roles/?page_size=100&ordering=name" : null);
  const filterUser = useApi<AdminUser>(caps.manage_users && user ? `/security/users/${user}/` : null);

  if (!caps.manage_users) return <SecurityLayout route="/seguridad/asignaciones" title="Asignaciones" description="Roles con alcance y vigencia."><NoAccess /></SecurityLayout>;
  const done = (message: string) => {
    setNotice(message);
    setVersion((v) => v + 1);
  };
  const filtered = Boolean(search || user || role || state || scope);
  const scopeOptions: [string, string][] = [
    ...ctx.companies.map((c): [string, string] => [`company:${c.id}`, `${c.name} (empresa)`]),
    ...ctx.plants.map((p): [string, string] => [`plant:${p.id}`, `Planta ${p.name}`]),
  ];

  return (
    <SecurityLayout
      route="/seguridad/asignaciones"
      title="Asignaciones"
      description="Qué rol tiene cada usuario, dónde (empresa o planta) y hasta cuándo. Solo las asignaciones vigentes otorgan permisos."
      actions={<Button type="button" onClick={() => setCreating(true)}><Plus size={17} aria-hidden="true" />Asignar rol</Button>}
    >
      {notice && <div className="mb-4"><Alert tone="success">{notice}</Alert></div>}
      {user && (
        <p className="mb-3 text-sm text-muted">
          Usuario: <b className="text-fg">{filterUser.data ? `${filterUser.data.username} · ${filterUser.data.display_name}` : user}</b>{" "}
          <button type="button" className={rowButton} onClick={() => updateParams({ usuario: null, pagina: null })}>Ver todos</button>
        </p>
      )}
      <FilterBar label="Filtrar asignaciones">
        <SearchField value={search} placeholder="Usuario o rol" />
        <FilterSelect label="Rol" param="rol" value={role} options={(roles.data?.results ?? []).map((r) => [r.id, r.name])} />
        <FilterSelect label="Alcance" param="alcance" value={scope} options={scopeOptions} all="Todo mi alcance" />
        <FilterSelect label="Estado" param="estado" value={state} options={[["effective", "Vigentes"], ["not_effective", "Activas no vigentes"], ["revoked", "Retiradas"]]} />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, usuario: null, rol: null, alcance: null, estado: null, pagina: null })}>Limpiar filtros</Button>}
      </FilterBar>
      <ListSection
        label="Listado de asignaciones"
        state={list}
        columns={columns}
        ordering={paging.ordering}
        defaultOrdering={ORDER_DEFAULT}
        rowKey={(a) => a.id}
        filtered={filtered}
        emptyText="Aún no hay asignaciones en tu alcance."
        actions={(a) =>
          a.status === "active" && (
            <span className="inline-flex gap-1">
              {a.capabilities.change_role && <button type="button" className={rowButton} onClick={() => setChanging(a)} aria-label={`Cambiar rol ${a.role.name} de ${a.user.username}`}><UserCog size={16} aria-hidden="true" />Cambiar rol</button>}
              <button type="button" className={rowButton} onClick={() => setExtending(a)} aria-label={`Cambiar vigencia de ${a.role.name} de ${a.user.username}`}><CalendarClock size={16} aria-hidden="true" />Vigencia</button>
              <button type="button" className={dangerRowButton} onClick={() => setRevoking(a)} aria-label={`Retirar ${a.role.name} de ${a.user.username}`}><XCircle size={16} aria-hidden="true" />Retirar</button>
            </span>
          )
        }
      />
      {creating && (
        <CreateAssignment
          roles={roles.data?.results ?? []}
          presetUser={filterUser.data ?? null}
          onClose={() => setCreating(false)}
          onSaved={(a) => { setCreating(false); done(`Se asignó ${a.role.name} a ${a.user.username} (${a.scope_label}).`); }}
        />
      )}
      {changing && (
        <ChangeRole
          row={changing}
          roles={roles.data?.results ?? []}
          onClose={() => setChanging(null)}
          onSaved={(a) => { setChanging(null); done(`${a.user.username} ahora tiene el rol ${a.role.name} (${a.scope_label}).`); }}
        />
      )}
      {extending && <ExtendAssignment row={extending} onClose={() => setExtending(null)} onSaved={() => { setExtending(null); done("Se actualizó la vigencia."); }} />}
      {revoking && (
        <ConfirmDialog
          title="Retirar asignación"
          message={`${revoking.user.username} perderá ${revoking.role.name} en ${revoking.scope_label} desde su siguiente solicitud.`}
          confirmLabel="Retirar"
          requireReason
          destructive
          onConfirm={async (reason) => {
            await api(`/security/assignments/${revoking.id}/revoke/`, { method: "POST", body: { reason } });
            setRevoking(null);
            done("Se retiró la asignación.");
          }}
          onClose={() => setRevoking(null)}
        />
      )}
    </SecurityLayout>
  );
}

function CreateAssignment({ roles, presetUser, onClose, onSaved }: { roles: Role[]; presetUser: AdminUser | null; onClose: () => void; onSaved: (a: Assignment) => void }) {
  const ctx = useOrgContext();
  const self = useAuth().user;
  const [userId, setUserId] = useState(presetUser?.id ?? "");
  const [query, setQuery] = useState("");
  const candidates = useApi<Page<AdminUser>>(`/security/users/?page_size=20&ordering=username${query ? `&search=${encodeURIComponent(query)}` : ""}`);
  const [draft, setDraft] = useState(emptyDraft(ctx.plant ? `plant:${ctx.plant.id}` : ""));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const options = (candidates.data?.results ?? []).filter((u) => u.id !== self?.id && u.capabilities.change);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const local = validateDraft(draft);
    if (!userId) local.user = "Elige el usuario.";
    setErrors(local);
    if (Object.keys(local).length) return;
    setBusy(true);
    try {
      onSaved(await api<Assignment>("/security/assignments/", { method: "POST", body: { user: userId, ...draftToInput(draft) } }));
    } catch (error) {
      const result = fieldErrors(error);
      setErrors(result.fields);
      setMessage(result.message ?? result.fields.non_field_errors ?? null);
      setBusy(false);
    }
  };

  return (
    <Modal title="Asignar rol" description="No puedes asignarte roles a ti mismo ni otorgar permisos que no tienes en ese alcance." onClose={onClose}>
      <form noValidate onSubmit={(e) => void submit(e)}>
        {message && <div className="px-5 pt-5 sm:px-6"><Alert tone="danger">{message}</Alert></div>}
        <FormSection title="Usuario">
          {!presetUser && (
            <Field label="Buscar usuario" span={3}>
              {({ id }) => <TextInput id={id} data-autofocus type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Usuario, correo o nombre" />}
            </Field>
          )}
          <Field label="Usuario" span={presetUser ? 6 : 3} required error={errors.user}>
            {({ id, describedBy, invalid }) => (
              <Select id={id} value={userId} onChange={(e) => setUserId(e.target.value)} invalid={invalid} aria-describedby={describedBy} disabled={Boolean(presetUser)}>
                <option value="">Selecciona…</option>
                {presetUser && <option value={presetUser.id}>{presetUser.username} · {presetUser.display_name}</option>}
                {!presetUser && options.map((u) => <option key={u.id} value={u.id}>{u.username} · {u.display_name}</option>)}
              </Select>
            )}
          </Field>
        </FormSection>
        <FormSection title="Rol, alcance y vigencia">
          <AssignmentFields draft={draft} onChange={setDraft} roles={roles} companies={ctx.companies} plants={ctx.plants} errors={errors} />
        </FormSection>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Asignar"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

/** Sustituye el rol conservando alcance y vencimiento. El servidor solo lo permite con alcance de empresa. */
function ChangeRole({ row, roles, onClose, onSaved }: { row: Assignment; roles: Role[]; onClose: () => void; onSaved: (a: Assignment) => void }) {
  const [role, setRole] = useState("");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    if (!role) local.role = "Elige el rol nuevo.";
    if (reason.trim().length < 5) local.reason = "Indica el motivo (mínimo 5 caracteres).";
    setErrors(local);
    setMessage(null);
    if (Object.keys(local).length) return;
    setBusy(true);
    try {
      onSaved(await api<Assignment>(`/security/assignments/${row.id}/change-role/`, { method: "POST", body: { role, reason: reason.trim() } }));
    } catch (error) {
      const result = fieldErrors(error);
      setErrors(result.fields);
      setMessage(result.message ?? result.fields.non_field_errors ?? null);
      setBusy(false);
    }
  };
  return (
    <Modal variant="dialog" title={`Cambiar el rol de ${row.user.username}`} description={`Hoy es ${row.role.name} en ${row.scope_label}. Se conservan el alcance y el vencimiento, y el rol anterior queda en el historial.`} onClose={onClose}>
      <form noValidate onSubmit={(e) => void submit(e)}>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          {message && <Alert tone="danger">{message}</Alert>}
          <Field label="Rol nuevo" required error={errors.role}>
            {({ id, describedBy, invalid }) => (
              <Select id={id} data-autofocus value={role} onChange={(e) => setRole(e.target.value)} invalid={invalid} aria-describedby={describedBy} aria-required>
                <option value="">Selecciona…</option>
                {roles.filter((r) => r.is_active && r.id !== row.role.id).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Motivo" required error={errors.reason} hint="Queda registrado en la auditoría.">
            {({ id, describedBy, invalid }) => <TextArea id={id} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} invalid={invalid} aria-describedby={describedBy} aria-required />}
          </Field>
        </div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Cambiar rol"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

function ExtendAssignment({ row, onClose, onSaved }: { row: Assignment; onClose: () => void; onSaved: () => void }) {
  const [until, setUntil] = useState(isoToLocal(row.valid_until));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      await api(`/security/assignments/${row.id}/`, { method: "PATCH", body: { valid_until: localToIso(until) } });
      onSaved();
    } catch (reason) {
      const result = fieldErrors(reason);
      setError(result.fields.valid_until ?? result.message);
      setBusy(false);
    }
  };
  return (
    <Modal variant="dialog" title="Cambiar vigencia" description={`${row.role.name} de ${row.user.username} en ${row.scope_label}.`} onClose={onClose}>
      <form noValidate onSubmit={(e) => void submit(e)}>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          {error && <Alert tone="danger">{error}</Alert>}
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-fg">Vigente hasta</span>
            <TextInput data-autofocus type="datetime-local" value={until} onChange={(e) => setUntil(e.target.value)} />
            <span className="mt-1.5 block text-xs text-muted">Vacío: sin vencimiento. Desde {formatDateTime(row.valid_from)}.</span>
          </label>
        </div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>Guardar</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
