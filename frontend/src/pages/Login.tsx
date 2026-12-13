import { useState, type FormEvent } from "react";
import { Eye, EyeOff, Loader2, LogIn } from "lucide-react";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthProvider";
import { Button, TextInput } from "../components/form/Form";
import { href } from "../router";
import { AuthLayout } from "./AuthLayout";
import { Alert } from "../components/Alert";

export function Login() {
  const { login, status } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(status === "offline" ? "No se pudo conectar con el servidor. Revisa que el backend esté en marcha." : null);
  const [touched, setTouched] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setTouched(true);
    if (!username.trim() || !password) return;
    setBusy(true);
    setError(null);
    try {
      await login(username.trim(), password);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No fue posible iniciar sesión.");
      setPassword("");
      setTouched(false);
    } finally {
      setBusy(false);
    }
  };

  const userError = touched && !username.trim() ? "Escribe tu usuario o correo." : undefined;
  const passError = touched && !password ? "Escribe tu contraseña." : undefined;

  return (
    <AuthLayout title="Iniciar sesión" subtitle="Ingresa con tu usuario o correo de InduGestor.">
      <form noValidate onSubmit={submit} className="space-y-5">
        {error && <Alert tone="danger">{error}</Alert>}
        <div>
          <label htmlFor="username" className="mb-1.5 block text-sm font-medium text-fg">Usuario o correo</label>
          <TextInput id="username" name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} autoFocus value={username} onChange={(e) => setUsername(e.target.value)} invalid={Boolean(userError)} aria-describedby={userError ? "username-error" : undefined} />
          {userError && <p id="username-error" className="mt-1.5 text-xs font-medium text-danger">{userError}</p>}
        </div>
        <div>
          <div className="mb-1.5 flex items-center justify-between gap-3">
            <label htmlFor="password" className="text-sm font-medium text-fg">Contraseña</label>
            <a href={href("/recuperar")} className="rounded text-sm font-medium text-accent-text hover:underline">¿Olvidaste tu contraseña?</a>
          </div>
          <div className="relative">
            <TextInput id="password" name="password" type={show ? "text" : "password"} autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} invalid={Boolean(passError)} aria-describedby={passError ? "password-error" : undefined} className="pr-12" />
            <button type="button" onClick={() => setShow((v) => !v)} className="absolute inset-y-0 right-0 grid w-12 place-items-center rounded-r-lg text-muted hover:text-fg" aria-label={show ? "Ocultar contraseña" : "Mostrar contraseña"} aria-pressed={show}>
              {show ? <EyeOff size={18} /> : <Eye size={18} />}
            </button>
          </div>
          {passError && <p id="password-error" className="mt-1.5 text-xs font-medium text-danger">{passError}</p>}
        </div>
        <Button type="submit" className="w-full" disabled={busy}>
          {busy ? <Loader2 size={18} className="animate-spin" aria-hidden="true" /> : <LogIn size={18} aria-hidden="true" />}
          {busy ? "Ingresando…" : "Ingresar"}
        </Button>
        <p className="text-center text-xs text-muted">¿No tienes cuenta? Pídela al administrador de tu planta.</p>
      </form>
    </AuthLayout>
  );
}
