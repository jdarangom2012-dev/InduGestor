import { useState, type FormEvent } from "react";
import { Loader2 } from "lucide-react";
import { ApiError, api } from "../api/client";
import { useAuth, type User } from "../auth/AuthProvider";
import { Alert } from "../components/Alert";
import { Button, FormActions, FormSection, TextInput } from "../components/form/Form";
import { NewPasswordFields, passwordValid } from "../components/NewPasswordFields";

export function ChangePassword() {
  const { user, setUser } = useAuth();
  const forced = Boolean(user?.must_change_password);
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string[]>>({});

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!current || !passwordValid(password, confirm)) return;
    setBusy(true);
    setError(null);
    setFields({});
    try {
      const updated = await api<User>("/auth/password/change/", { method: "POST", body: { current_password: current, new_password: password } });
      setSaved(true);
      setCurrent(""); setPassword(""); setConfirm("");
      setUser(updated);
      if (forced) window.location.hash = "#/";
    } catch (err) {
      if (err instanceof ApiError) {
        setFields(err.fields);
        if (!Object.keys(err.fields).length) setError(err.message);
      } else setError("No fue posible cambiar la contraseña.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <h1 className="text-2xl font-bold tracking-tight text-heading sm:text-3xl">Cambiar contraseña</h1>
      <p className="mt-2 text-sm text-muted">{forced ? "Por seguridad, define una contraseña nueva antes de continuar." : "Se cerrarán las sesiones abiertas en otros equipos."}</p>
      <div className="mt-5 space-y-3">
        {error && <Alert tone="danger">{error}</Alert>}
        {saved && <Alert tone="success">Contraseña actualizada.</Alert>}
      </div>
      <form noValidate onSubmit={submit} className="mt-5 overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
        <FormSection title="Contraseña" description="Mínimo 12 caracteres. Evita datos personales o palabras comunes.">
          <div className="col-span-1 sm:col-span-6 lg:col-span-4">
            <label htmlFor="current-password" className="mb-1.5 block text-sm font-medium text-fg">Contraseña actual</label>
            <TextInput id="current-password" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} invalid={Boolean(fields.current_password)} aria-describedby={fields.current_password ? "current-error" : undefined} />
            {fields.current_password && <p id="current-error" className="mt-1.5 text-xs font-medium text-danger">{fields.current_password[0]}</p>}
          </div>
          <div className="col-span-1 sm:col-span-6 lg:col-span-4">
            <NewPasswordFields value={password} confirm={confirm} onChange={setPassword} onConfirm={setConfirm} serverErrors={fields.new_password} />
          </div>
        </FormSection>
        <FormActions>
          <Button type="submit" disabled={busy || !current || !passwordValid(password, confirm)}>
            {busy && <Loader2 size={18} className="animate-spin" aria-hidden="true" />}Guardar contraseña
          </Button>
        </FormActions>
      </form>
    </>
  );
}
