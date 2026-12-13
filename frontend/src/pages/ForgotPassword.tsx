import { useState, type FormEvent } from "react";
import { ArrowLeft, Loader2, MailCheck } from "lucide-react";
import { ApiError, api } from "../api/client";
import { Alert } from "../components/Alert";
import { Button, TextInput } from "../components/form/Form";
import { href } from "../router";
import { AuthLayout } from "./AuthLayout";

export function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!/^\S+@\S+\.\S+$/.test(email)) return setError("Escribe un correo válido.");
    setBusy(true);
    setError(null);
    try {
      await api("/auth/password/reset/", { method: "POST", body: { email } });
      setSent(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No fue posible enviar el correo.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout title="Recuperar contraseña" subtitle="Te enviaremos un enlace para crear una contraseña nueva.">
      {sent ? (
        <div className="space-y-6">
          <Alert tone="success" icon={MailCheck}>Si <b>{email}</b> está registrado, en unos minutos recibirás un correo con el enlace. Vence en 2 horas.</Alert>
          <a href={href("/login")} className="inline-flex items-center gap-1.5 rounded text-sm font-medium text-accent-text hover:underline"><ArrowLeft size={16} aria-hidden="true" />Volver a iniciar sesión</a>
        </div>
      ) : (
        <form noValidate onSubmit={submit} className="space-y-5">
          {error && <Alert tone="danger">{error}</Alert>}
          <div>
            <label htmlFor="email" className="mb-1.5 block text-sm font-medium text-fg">Correo</label>
            <TextInput id="email" type="email" inputMode="email" autoComplete="email" autoFocus value={email} onChange={(e) => setEmail(e.target.value)} placeholder="nombre@empresa.com" />
          </div>
          <Button type="submit" className="w-full" disabled={busy}>
            {busy && <Loader2 size={18} className="animate-spin" aria-hidden="true" />}Enviar enlace
          </Button>
          <a href={href("/login")} className="inline-flex items-center gap-1.5 rounded text-sm font-medium text-accent-text hover:underline"><ArrowLeft size={16} aria-hidden="true" />Volver a iniciar sesión</a>
        </form>
      )}
    </AuthLayout>
  );
}
