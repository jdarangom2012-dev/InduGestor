import { useState, type FormEvent } from "react";
import { ArrowLeft, Loader2 } from "lucide-react";
import { ApiError, api } from "../api/client";
import { Alert } from "../components/Alert";
import { Button } from "../components/form/Form";
import { NewPasswordFields, passwordValid } from "../components/NewPasswordFields";
import { href } from "../router";
import { AuthLayout } from "./AuthLayout";

export function ResetPassword({ params }: { params: URLSearchParams }) {
  const uid = params.get("uid") ?? "";
  const token = params.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(uid && token ? null : "El enlace está incompleto. Ábrelo de nuevo desde el correo o solicita uno nuevo.");
  const [fieldErrors, setFieldErrors] = useState<string[]>([]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!passwordValid(password, confirm)) return;
    setBusy(true);
    setError(null);
    setFieldErrors([]);
    try {
      await api("/auth/password/reset/confirm/", { method: "POST", body: { uid, token, new_password: password } });
      setDone(true);
    } catch (err) {
      if (err instanceof ApiError) {
        setFieldErrors(err.fields.new_password ?? []);
        if (!err.fields.new_password) setError(err.message);
      } else setError("No fue posible cambiar la contraseña.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout title="Crear contraseña nueva" subtitle="Elige una contraseña que no uses en otros sistemas.">
      {done ? (
        <div className="space-y-6">
          <Alert tone="success">Tu contraseña se actualizó. Ya puedes iniciar sesión.</Alert>
          <a href={href("/login")} className="inline-flex min-h-11 w-full items-center justify-center rounded-lg bg-accent px-4 text-sm font-semibold text-on-accent hover:bg-accent-hover">Ir a iniciar sesión</a>
        </div>
      ) : (
        <form noValidate onSubmit={submit} className="space-y-5">
          {error && <Alert tone="danger">{error} <a href={href("/recuperar")} className="underline">Solicitar enlace nuevo</a></Alert>}
          <NewPasswordFields value={password} confirm={confirm} onChange={setPassword} onConfirm={setConfirm} serverErrors={fieldErrors} />
          <Button type="submit" className="w-full" disabled={busy || !passwordValid(password, confirm) || !uid}>
            {busy && <Loader2 size={18} className="animate-spin" aria-hidden="true" />}Guardar contraseña
          </Button>
          <a href={href("/login")} className="inline-flex items-center gap-1.5 rounded text-sm font-medium text-accent-text hover:underline"><ArrowLeft size={16} aria-hidden="true" />Volver a iniciar sesión</a>
        </form>
      )}
    </AuthLayout>
  );
}
