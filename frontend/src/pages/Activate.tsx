import { useState, type FormEvent } from "react";
import { Loader2 } from "lucide-react";
import { ApiError, api } from "../api/client";
import { Alert } from "../components/Alert";
import { Button } from "../components/form/Form";
import { NewPasswordFields, passwordValid } from "../components/NewPasswordFields";
import { href } from "../router";
import { AuthLayout } from "./AuthLayout";

/** Activación de una cuenta invitada: el enlace del correo trae un token firmado de un solo uso. */
export function Activate({ params }: { params: URLSearchParams }) {
  const token = params.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [username, setUsername] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(token ? null : "El enlace está incompleto. Ábrelo de nuevo desde el correo de invitación.");
  const [fieldErrors, setFieldErrors] = useState<string[]>([]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!passwordValid(password, confirm)) return;
    setBusy(true);
    setError(null);
    setFieldErrors([]);
    try {
      const result = await api<{ detail: string; username: string }>("/auth/invitation/accept/", { method: "POST", body: { token, new_password: password } });
      setUsername(result.username);
    } catch (err) {
      if (err instanceof ApiError) {
        setFieldErrors(err.fields.new_password ?? []);
        if (!err.fields.new_password) setError(err.message);
      } else setError("No fue posible activar la cuenta.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout title="Activar tu cuenta" subtitle="Crea la contraseña con la que entrarás a InduGestor.">
      {username ? (
        <div className="space-y-6">
          <Alert tone="success">Tu cuenta está activa. Inicia sesión con el usuario <b>{username}</b>.</Alert>
          <a href={href("/login")} className="inline-flex min-h-11 w-full items-center justify-center rounded-lg bg-accent px-4 text-sm font-semibold text-on-accent hover:bg-accent-hover">Ir a iniciar sesión</a>
        </div>
      ) : (
        <form noValidate onSubmit={submit} className="space-y-5">
          {error && <Alert tone="danger">{error} Si venció, pide al administrador que te reenvíe la invitación.</Alert>}
          <NewPasswordFields value={password} confirm={confirm} onChange={setPassword} onConfirm={setConfirm} serverErrors={fieldErrors} />
          <Button type="submit" className="w-full" disabled={busy || !passwordValid(password, confirm) || !token}>
            {busy && <Loader2 size={18} className="animate-spin" aria-hidden="true" />}Activar cuenta
          </Button>
          <a href={href("/login")} className="inline-block rounded text-sm font-medium text-accent-text hover:underline">Ya tengo cuenta</a>
        </form>
      )}
    </AuthLayout>
  );
}
