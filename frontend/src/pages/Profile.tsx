import { useState, type FormEvent } from "react";
import { KeyRound, LogOut } from "lucide-react";
import { api } from "../api/client";
import type { Page, Session } from "../api/security";
import { describeAgent } from "../api/security";
import { useAuth, type User } from "../auth/AuthProvider";
import { Alert } from "../components/Alert";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Button, Field, FormActions, FormSection, Select, TextInput } from "../components/form/Form";
import { useApi } from "../hooks/useApi";
import { href, updateParams } from "../router";
import { dangerRowButton, ListSection, listParams } from "./security/common";
import { sessionColumns } from "./security/Sessions";
import { fieldErrors, TIMEZONES } from "./security/Users";

type Editable = Pick<User, "first_name" | "last_name" | "preferred_language" | "timezone">;

/** Mi perfil: datos no privilegiados, contraseña y sesiones propias. */
export function Profile({ params }: { params: URLSearchParams }) {
  const { user, setUser, logout } = useAuth();
  const initial: Editable = { first_name: user?.first_name ?? "", last_name: user?.last_name ?? "", preferred_language: user?.preferred_language ?? "es", timezone: user?.timezone ?? "America/Bogota" };
  const [form, setForm] = useState(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ tone: "success" | "danger"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);
  const [closing, setClosing] = useState<Session | "others" | null>(null);
  const active = params.get("sesiones") !== "todas";
  const paging = listParams(params, "");
  const sessions = useApi<Page<Session>>(`/me/sessions/?page=${paging.page}&page_size=${paging.pageSize}${active ? "&active=true" : ""}`, version);
  const changed = Object.fromEntries(Object.entries(form).filter(([k, v]) => initial[k as keyof Editable] !== v));

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      setUser(await api<User>("/me/", { method: "PATCH", body: changed }));
      setErrors({});
      setMessage({ tone: "success", text: "Tus datos se actualizaron." });
    } catch (error) {
      const result = fieldErrors(error);
      setErrors(result.fields);
      if (result.message) setMessage({ tone: "danger", text: result.message });
    } finally {
      setBusy(false);
    }
  };
  const set = (key: keyof Editable) => (value: string) => setForm({ ...form, [key]: value } as Editable);
  const others = sessions.data?.results.filter((s) => s.active && !s.current).length ?? 0;

  return (
    <>
      <h1 className="text-2xl font-bold tracking-tight text-heading sm:text-3xl">Mi perfil</h1>
      <p className="mt-2 text-sm text-muted">Tus datos personales, tu contraseña y los equipos donde tienes la sesión abierta.</p>
      {message && <div className="mt-5"><Alert tone={message.tone}>{message.text}</Alert></div>}

      <form noValidate onSubmit={(e) => void save(e)} className="mt-5 overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
        <FormSection title="Datos personales" description="El usuario, el correo y los roles los administra el responsable de usuarios.">
          <dl className="col-span-1 grid gap-3 text-sm sm:col-span-6 sm:grid-cols-2">
            {[["Usuario", user?.username], ["Correo", user?.email], ["Roles vigentes", user?.roles.join(", ") || "Sin rol asignado"]].map(([label, value]) => (
              <div key={label} className="min-w-0 rounded-xl border border-line px-4 py-3"><dt className="text-xs font-medium text-muted">{label}</dt><dd className="mt-0.5 truncate font-medium text-fg">{value}</dd></div>
            ))}
          </dl>
          <Field label="Nombres" span={3} error={errors.first_name}>
            {({ id, describedBy, invalid }) => <TextInput id={id} autoComplete="given-name" value={form.first_name} onChange={(e) => set("first_name")(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
          </Field>
          <Field label="Apellidos" span={3} error={errors.last_name}>
            {({ id, describedBy, invalid }) => <TextInput id={id} autoComplete="family-name" value={form.last_name} onChange={(e) => set("last_name")(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
          </Field>
          <Field label="Idioma" span={3} required error={errors.preferred_language}>
            {({ id }) => <Select id={id} value={form.preferred_language} onChange={(e) => set("preferred_language")(e.target.value)}><option value="es">Español</option><option value="en">Inglés</option></Select>}
          </Field>
          <Field label="Zona horaria" span={3} required error={errors.timezone}>
            {({ id }) => <Select id={id} value={form.timezone} onChange={(e) => set("timezone")(e.target.value)}>{(TIMEZONES.includes(form.timezone) ? TIMEZONES : [form.timezone, ...TIMEZONES]).map((tz) => <option key={tz} value={tz}>{tz}</option>)}</Select>}
          </Field>
        </FormSection>
        <FormActions>
          <a href={href("/cambiar-clave")} className="ig-touch inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-line-strong px-4 text-sm font-semibold text-fg hover:bg-subtle sm:mr-auto"><KeyRound size={17} aria-hidden="true" />Cambiar contraseña</a>
          <Button type="submit" disabled={busy || !Object.keys(changed).length}>{busy ? "Guardando…" : "Guardar cambios"}</Button>
        </FormActions>
      </form>

      <section aria-labelledby="my-sessions" className="mt-8">
        <div className="mb-3 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h2 id="my-sessions" className="text-lg font-bold text-heading">Mis sesiones</h2>
            <p className="text-sm text-muted">Si no reconoces un equipo, ciérralo y cambia tu contraseña.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="ghost" onClick={() => updateParams({ sesiones: active ? "todas" : null, pagina: null })}>{active ? "Ver también cerradas" : "Ver solo activas"}</Button>
            {others > 0 && <Button type="button" variant="secondary" onClick={() => setClosing("others")}><LogOut size={17} aria-hidden="true" />Cerrar las demás sesiones</Button>}
          </div>
        </div>
        <ListSection
          label="Mis sesiones"
          state={sessions}
          columns={sessionColumns(false)}
          rowKey={(s) => s.id}
          filtered={!active}
          emptyText="No tienes sesiones activas."
          actions={(s) => s.active && <button type="button" className={dangerRowButton} onClick={() => setClosing(s)} aria-label={s.current ? "Cerrar esta sesión" : `Cerrar sesión en ${describeAgent(s.user_agent)}`}><LogOut size={16} aria-hidden="true" />Cerrar</button>}
        />
      </section>
      {closing && (
        <ConfirmDialog
          title={closing === "others" ? "Cerrar las demás sesiones" : closing.current ? "Cerrar esta sesión" : "Cerrar sesión"}
          message={closing === "others" ? "Se cerrarán todas tus sesiones excepto la de este equipo." : closing.current ? "Saldrás de InduGestor en este equipo." : `Se cerrará la sesión en ${describeAgent(closing.user_agent)}.`}
          confirmLabel="Cerrar"
          onConfirm={async () => {
            if (closing === "others") {
              const result = await api<{ revoked: number }>("/me/sessions/revoke-others/", { method: "POST" });
              setMessage({ tone: "success", text: result.revoked === 1 ? "Se cerró 1 sesión." : `Se cerraron ${result.revoked} sesiones.` });
            } else if (closing.current) {
              setClosing(null);
              await logout();
              return;
            } else {
              await api(`/me/sessions/${closing.id}/`, { method: "DELETE" });
              setMessage({ tone: "success", text: "Se cerró la sesión." });
            }
            setClosing(null);
            setVersion((v) => v + 1);
          }}
          onClose={() => setClosing(null)}
        />
      )}
    </>
  );
}
