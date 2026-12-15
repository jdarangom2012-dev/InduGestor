import { useMemo, useState, type FormEvent } from "react";
import { Ban, Eye, MailPlus, MonitorSmartphone, Pencil, Plus, RotateCcw, Send, Trash2, Unlock } from "lucide-react";
import { ApiError, api } from "../../api/client";
import type { AdminUser, Assignment, Page, Role } from "../../api/security";
import { formatDateTime } from "../../api/security";
import { useAuth } from "../../auth/AuthProvider";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormActions, FormSection, Select, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { href, updateParams } from "../../router";
import { AssignmentFields, draftToInput, emptyDraft, validateDraft, type AssignmentDraft } from "./AssignmentFields";
import { buildQuery, FilterBar, FilterSelect, ListSection, listParams, NO_CAPS, NoAccess, rowButton, SearchField, SecurityLayout, UserStatusBadge } from "./common";

const ORDER_DEFAULT = "username";
export const TIMEZONES: string[] = (() => {
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  try {
    return intl.supportedValuesOf?.("timeZone") ?? ["America/Bogota", "UTC"];
  } catch {
    return ["America/Bogota", "UTC"];
  }
})();

const columns: Column<AdminUser>[] = [
  { key: "username", label: "Usuario", sort: "username", render: (u) => <span className="font-technical font-semibold">{u.username}</span> },
  { key: "name", label: "Nombre", sort: "name", render: (u) => <span>{u.display_name}<small className="block text-muted">{u.email}</small></span> },
  { key: "roles", label: "Roles", render: (u) => u.roles.join(", ") || <span className="text-muted">Sin rol</span> },
  { key: "status", label: "Estado", sort: "status", render: (u) => <UserStatusBadge status={u.status} /> },
  { key: "last_login", label: "Último acceso", sort: "last_login", render: (u) => formatDateTime(u.last_login) },
];

type Action = { kind: "block" | "unblock" | "resend"; user: AdminUser };

/** Usuarios del alcance del administrador: invitar, editar, bloquear y desbloquear. */
export function Users({ params }: { params: URLSearchParams }) {
  const caps = useAuth().user?.capabilities ?? NO_CAPS;
  const ctx = useOrgContext();
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [action, setAction] = useState<Action | null>(null);

  const search = params.get("buscar") ?? "";
  const status = params.get("estado") ?? "";
  const role = params.get("rol") ?? "";
  const scope = params.get("alcance") ?? "";
  const paging = listParams(params, ORDER_DEFAULT);
  const [scopeKind, scopeId] = scope.split(":");
  const allowed = caps.manage_users || caps.revoke_sessions;

  const query = buildQuery("/security/users/", { search, status, role, company: scopeKind === "company" ? scopeId : "", plant: scopeKind === "plant" ? scopeId : "" }, paging);
  const list = useApi<Page<AdminUser>>(allowed ? query : null, version);
  const roles = useApi<Page<Role>>(allowed ? "/security/roles/?page_size=100&ordering=name" : null);
  const viewId = params.get("ver");
  const editId = params.get("editar");
  const editing = editId && editId !== "nuevo" ? list.data?.results.find((u) => u.id === editId) : undefined;

  if (!allowed) return <SecurityLayout route="/seguridad/usuarios" title="Usuarios" description="Cuentas de acceso a InduGestor."><NoAccess /></SecurityLayout>;

  const done = (message: string) => {
    setNotice(message);
    setVersion((v) => v + 1);
  };
  const runAction = async (reason: string) => {
    if (!action) return;
    const path = { block: "block", unblock: "unblock", resend: "resend-invitation" }[action.kind];
    await api(`/security/users/${action.user.id}/${path}/`, { method: "POST", body: action.kind === "resend" ? {} : { reason } });
    const messages = { block: "quedó bloqueado y se cerraron sus sesiones.", unblock: "quedó desbloqueado.", resend: "recibirá un enlace nuevo de activación." };
    setAction(null);
    done(`${action.user.username} ${messages[action.kind]}`);
  };

  const scopeOptions: [string, string][] = [
    ...ctx.companies.map((c): [string, string] => [`company:${c.id}`, `${c.name} (empresa)`]),
    ...ctx.plants.map((p): [string, string] => [`plant:${p.id}`, `Planta ${p.name}`]),
  ];
  const filtered = Boolean(search || status || role || scope);

  return (
    <SecurityLayout
      route="/seguridad/usuarios"
      title="Usuarios"
      description="Usuarios con asignaciones en tu alcance. El bloqueo administrativo es distinto del bloqueo temporal por intentos fallidos."
      actions={caps.manage_users && <Button type="button" onClick={() => updateParams({ editar: "nuevo", ver: null })}><Plus size={17} aria-hidden="true" />Invitar usuario</Button>}
    >
      {notice && <div className="mb-4"><Alert tone="success">{notice}</Alert></div>}
      <FilterBar label="Filtrar usuarios">
        <SearchField value={search} placeholder="Usuario, correo o nombre" />
        <FilterSelect label="Estado" param="estado" value={status} options={[["invited", "Invitados"], ["active", "Activos"], ["blocked", "Bloqueados"]]} />
        <FilterSelect label="Rol" param="rol" value={role} options={(roles.data?.results ?? []).map((r) => [r.id, r.name])} />
        <FilterSelect label="Alcance" param="alcance" value={scope} options={scopeOptions} all="Todo mi alcance" />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, estado: null, rol: null, alcance: null, pagina: null })}>Limpiar filtros</Button>}
      </FilterBar>
      <ListSection
        label="Listado de usuarios"
        state={list}
        columns={columns}
        ordering={paging.ordering}
        defaultOrdering={ORDER_DEFAULT}
        rowKey={(u) => u.id}
        filtered={filtered}
        emptyText="Aún no hay usuarios en tu alcance."
        actions={(u) => (
          <span className="inline-flex flex-wrap justify-end gap-1">
            <button type="button" className={rowButton} onClick={() => updateParams({ ver: u.id, editar: null })} aria-label={`Ver ${u.username}`}><Eye size={16} aria-hidden="true" />Ver</button>
            {u.capabilities.change && <button type="button" className={rowButton} onClick={() => updateParams({ editar: u.id, ver: null })} aria-label={`Editar ${u.username}`}><Pencil size={16} aria-hidden="true" />Editar</button>}
            {u.capabilities.block && <button type="button" className={rowButton} onClick={() => setAction({ kind: "block", user: u })} aria-label={`Bloquear ${u.username}`}><Ban size={16} aria-hidden="true" />Bloquear</button>}
            {u.capabilities.unblock && <button type="button" className={rowButton} onClick={() => setAction({ kind: "unblock", user: u })} aria-label={`Desbloquear ${u.username}`}><Unlock size={16} aria-hidden="true" />Desbloquear</button>}
            {u.capabilities.resend_invitation && <button type="button" className={rowButton} onClick={() => setAction({ kind: "resend", user: u })} aria-label={`Reenviar invitación a ${u.username}`}><Send size={16} aria-hidden="true" />Reenviar</button>}
          </span>
        )}
      />

      {viewId && <UserDetail id={viewId} onClose={() => updateParams({ ver: null })} />}
      {editId === "nuevo" && (
        <InviteForm roles={roles.data?.results ?? []} onClose={() => updateParams({ editar: null })} onSaved={(u) => { updateParams({ editar: null }); done(`Se invitó a ${u.username}. Recibirá un enlace de activación por correo.`); }} />
      )}
      {editing && <EditUserForm user={editing} onClose={() => updateParams({ editar: null })} onSaved={(u) => { updateParams({ editar: null }); done(`${u.username} se actualizó.`); }} />}
      {action && (
        <ConfirmDialog
          title={{ block: `Bloquear a ${action.user.username}`, unblock: `Desbloquear a ${action.user.username}`, resend: "Reenviar invitación" }[action.kind]}
          message={{
            block: "No podrá iniciar sesión y sus sesiones abiertas se cerrarán de inmediato.",
            unblock: "Podrá volver a iniciar sesión con sus asignaciones vigentes.",
            resend: `Se enviará un enlace nuevo a ${action.user.email}. El anterior deja de servir.`,
          }[action.kind]}
          confirmLabel={{ block: "Bloquear", unblock: "Desbloquear", resend: "Reenviar" }[action.kind]}
          requireReason={action.kind === "resend" ? undefined : true}
          destructive={action.kind === "block"}
          onConfirm={runAction}
          onClose={() => setAction(null)}
        />
      )}
    </SecurityLayout>
  );
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0 rounded-xl border border-line px-4 py-3">
      <dt className="text-xs font-medium text-muted">{label}</dt>
      <dd className="mt-0.5 break-words font-medium text-fg">{children}</dd>
    </div>
  );
}

/** Ficha del usuario con sus asignaciones (vigentes e históricas). */
function UserDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const user = useApi<AdminUser>(`/security/users/${id}/`);
  const assignments = useApi<Page<Assignment>>(`/security/assignments/?user=${id}&page_size=100&ordering=-created_at`);
  const u = user.data;
  return (
    <Modal title={u ? u.display_name : "Usuario"} description={u ? `${u.username} · ${u.email}` : undefined} onClose={onClose}>
      <div className="space-y-6 px-5 py-5 sm:px-6">
        {user.error && <ApiErrorView error={user.error} onRetry={user.reload} compact />}
        {!u && !user.error && <StateView state="loading" compact />}
        {u && (
          <>
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              <Detail label="Estado"><UserStatusBadge status={u.status} /></Detail>
              <Detail label="Idioma y zona horaria">{u.preferred_language === "es" ? "Español" : "Inglés"} · {u.timezone}</Detail>
              <Detail label="Invitado">{formatDateTime(u.invited_at)}{u.invited_by ? ` por ${u.invited_by.username}` : ""}</Detail>
              <Detail label="Activado">{formatDateTime(u.activated_at)}</Detail>
              <Detail label="Último acceso">{formatDateTime(u.last_login)}</Detail>
              {u.status === "blocked" && <Detail label="Bloqueo">{formatDateTime(u.blocked_at)}{u.blocked_by ? ` por ${u.blocked_by.username}` : ""}: {u.block_reason}</Detail>}
            </dl>
            <section aria-labelledby="user-assignments">
              <div className="flex items-center justify-between gap-2">
                <h3 id="user-assignments" className="text-base font-semibold text-heading">Asignaciones</h3>
                <a className={rowButton} href={href("/seguridad/asignaciones", { usuario: u.id })}>Administrar</a>
              </div>
              {assignments.error && <ApiErrorView error={assignments.error} compact />}
              <ul className="mt-2 divide-y divide-line rounded-xl border border-line">
                {assignments.data?.results.map((a) => (
                  <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm">
                    <span><b className="text-fg">{a.role.name}</b><small className="block text-muted">{a.scope_label}</small></span>
                    <span className="text-xs text-muted">{a.effective ? "Vigente" : a.status === "revoked" ? "Retirada" : "No vigente"} · hasta {a.valid_until ? formatDateTime(a.valid_until) : "sin vencimiento"}</span>
                  </li>
                ))}
                {assignments.data?.count === 0 && <li className="px-4 py-3 text-sm text-muted">Sin asignaciones.</li>}
              </ul>
            </section>
            {u.capabilities.revoke_sessions && (
              <a className={rowButton} href={href("/seguridad/sesiones", { usuario: u.id })}><MonitorSmartphone size={16} aria-hidden="true" />Ver sesiones del usuario</a>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}

/** Primer mensaje de un error de campo (los errores anidados, como los de asignaciones, se aplanan). */
export function firstMessage(value: unknown): string {
  if (Array.isArray(value)) return value.length ? firstMessage(value.find((item) => item && (typeof item !== "object" || Object.keys(item).length)) ?? value[0]) : "";
  if (value && typeof value === "object") return firstMessage(Object.values(value)[0]);
  return String(value ?? "");
}

export function fieldErrors(error: unknown): { fields: Record<string, string>; message: string | null } {
  if (!(error instanceof ApiError)) return { fields: {}, message: "No se pudo guardar." };
  const fields = Object.fromEntries(Object.entries(error.fields).map(([k, v]) => [k, firstMessage(v)]));
  return { fields, message: Object.keys(fields).length ? null : error.message };
}

type Profile = { email: string; first_name: string; last_name: string; preferred_language: "es" | "en"; timezone: string };

function ProfileFields({ value, onChange, errors }: { value: Profile; onChange: (value: Profile) => void; errors: Record<string, string> }) {
  const set = (key: keyof Profile) => (text: string) => onChange({ ...value, [key]: text } as Profile);
  return (
    <>
      <Field label="Correo" span={6} required error={errors.email}>
        {({ id, describedBy, invalid }) => <TextInput id={id} type="email" autoComplete="off" value={value.email} onChange={(e) => set("email")(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
      </Field>
      <Field label="Nombres" span={3} error={errors.first_name}>
        {({ id, describedBy, invalid }) => <TextInput id={id} value={value.first_name} onChange={(e) => set("first_name")(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
      </Field>
      <Field label="Apellidos" span={3} error={errors.last_name}>
        {({ id, describedBy, invalid }) => <TextInput id={id} value={value.last_name} onChange={(e) => set("last_name")(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
      </Field>
      <Field label="Idioma" span={3} required error={errors.preferred_language}>
        {({ id }) => <Select id={id} value={value.preferred_language} onChange={(e) => set("preferred_language")(e.target.value)}><option value="es">Español</option><option value="en">Inglés</option></Select>}
      </Field>
      <Field label="Zona horaria" span={3} required error={errors.timezone}>
        {({ id }) => <Select id={id} value={value.timezone} onChange={(e) => set("timezone")(e.target.value)}>{(TIMEZONES.includes(value.timezone) ? TIMEZONES : [value.timezone, ...TIMEZONES]).map((tz) => <option key={tz} value={tz}>{tz}</option>)}</Select>}
      </Field>
    </>
  );
}

/** Invitación: datos básicos y al menos una asignación. El servidor valida que no haya escalamiento. */
export function InviteForm({ roles, onClose, onSaved }: { roles: Role[]; onClose: () => void; onSaved: (user: AdminUser) => void }) {
  const ctx = useOrgContext();
  const defaultScope = ctx.plant ? `plant:${ctx.plant.id}` : ctx.company ? `company:${ctx.company.id}` : "";
  const [username, setUsername] = useState("");
  const [profile, setProfile] = useState<Profile>({ email: "", first_name: "", last_name: "", preferred_language: "es", timezone: ctx.plant?.timezone ?? "America/Bogota" });
  const [drafts, setDrafts] = useState<AssignmentDraft[]>([emptyDraft(defaultScope)]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [draftErrors, setDraftErrors] = useState<Record<string, string>[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    if (!username.trim()) local.username = "Indica el usuario.";
    if (!profile.email.trim()) local.email = "Indica el correo.";
    const perDraft = drafts.map(validateDraft);
    setErrors(local);
    setDraftErrors(perDraft);
    if (Object.keys(local).length || perDraft.some((e) => Object.keys(e).length)) return;
    setBusy(true);
    setMessage(null);
    try {
      const user = await api<AdminUser>("/security/users/", { method: "POST", body: { username: username.trim(), ...profile, assignments: drafts.map(draftToInput) } });
      onSaved(user);
    } catch (error) {
      const { fields, message: text } = fieldErrors(error);
      setErrors(fields);
      setMessage(text ?? fields.assignments ?? fields.non_field_errors ?? null);
      setBusy(false);
    }
  };

  return (
    <Modal title="Invitar usuario" description="La persona recibe un enlace para crear su contraseña. Vence en 72 horas." onClose={onClose}>
      <form noValidate onSubmit={(e) => void submit(e)}>
        {message && <div className="px-5 pt-5 sm:px-6"><Alert tone="danger">{message}</Alert></div>}
        <FormSection title="Datos de acceso">
          <Field label="Usuario" span={6} required error={errors.username} hint="Se guarda en minúsculas y no se puede cambiar después.">
            {({ id, describedBy, invalid }) => <TextInput id={id} data-autofocus autoComplete="off" value={username} onChange={(e) => setUsername(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
          </Field>
          <ProfileFields value={profile} onChange={setProfile} errors={errors} />
        </FormSection>
        {drafts.map((draft, index) => (
          <FormSection key={index} title={`Asignación ${index + 1}`} description={index === 0 ? "Rol y alcance iniciales. Solo puedes asignar roles cuyos permisos ya tienes en ese alcance." : undefined}>
            <AssignmentFields draft={draft} onChange={(next) => setDrafts(drafts.map((d, i) => (i === index ? next : d)))} roles={roles} companies={ctx.companies} plants={ctx.plants} errors={draftErrors[index]} />
            {drafts.length > 1 && (
              <div className="sm:col-span-6"><Button type="button" variant="ghost" onClick={() => setDrafts(drafts.filter((_, i) => i !== index))}><Trash2 size={16} aria-hidden="true" />Quitar asignación</Button></div>
            )}
          </FormSection>
        ))}
        <div className="px-5 pb-4 sm:px-6"><Button type="button" variant="ghost" onClick={() => setDrafts([...drafts, emptyDraft(defaultScope)])}><Plus size={16} aria-hidden="true" />Agregar otra asignación</Button></div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}><MailPlus size={17} aria-hidden="true" />{busy ? "Enviando…" : "Enviar invitación"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

function EditUserForm({ user, onClose, onSaved }: { user: AdminUser; onClose: () => void; onSaved: (user: AdminUser) => void }) {
  const initial = useMemo<Profile>(() => ({ email: user.email, first_name: user.first_name, last_name: user.last_name, preferred_language: user.preferred_language, timezone: user.timezone }), [user]);
  const [profile, setProfile] = useState(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const changed = Object.fromEntries(Object.entries(profile).filter(([k, v]) => initial[k as keyof Profile] !== v));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      onSaved(await api<AdminUser>(`/security/users/${user.id}/`, { method: "PATCH", body: changed }));
    } catch (error) {
      const { fields, message: text } = fieldErrors(error);
      setErrors(fields);
      setMessage(text);
      setBusy(false);
    }
  };

  return (
    <Modal title={`Editar ${user.username}`} description="El usuario de acceso no cambia. Los roles se administran en Asignaciones." onClose={onClose}>
      <form noValidate onSubmit={(e) => void submit(e)}>
        {message && <div className="px-5 pt-5 sm:px-6"><Alert tone="danger">{message}</Alert></div>}
        <FormSection title="Datos personales"><ProfileFields value={profile} onChange={setProfile} errors={errors} /></FormSection>
        <FormActions>
          <Button type="button" variant="secondary" onClick={() => setProfile(initial)} disabled={!Object.keys(changed).length}><RotateCcw size={16} aria-hidden="true" />Deshacer</Button>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy || !Object.keys(changed).length}>{busy ? "Guardando…" : "Guardar cambios"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
