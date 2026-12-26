import { Activity, BadgeCheck, BellRing, Cpu, FileUp, Gauge, LayoutDashboard, LineChart, ListChecks, LogOut, MonitorPlay, Network, Send, ShieldCheck, Stethoscope, Tags, Waves } from "lucide-react";
import { createContext, useContext, useEffect, useState, type FormEvent } from "react";
import { ApiError, api, setCsrf, type Me } from "./api";
import { Alarms } from "./pages/Alarms";
import { Commands } from "./pages/Commands";
import { Compatibility } from "./pages/Compatibility";
import { Devices } from "./pages/Devices";
import { Diagnostics } from "./pages/Diagnostics";
import { Health } from "./pages/Health";
import { ImportPage } from "./pages/Import";
import { Operate } from "./pages/Operate";
import { Policies } from "./pages/Policies";
import { Queue } from "./pages/Queue";
import { Screens } from "./pages/Screens";
import { Simulator } from "./pages/Simulator";
import { TagsPage } from "./pages/Tags";
import { Trends } from "./pages/Trends";
import { Values } from "./pages/Values";
import { Button, Field, inputClass, navigate, useLocation } from "./ui";

const SessionContext = createContext<Me | null>(null);
export const useSession = () => useContext(SessionContext)!;

const NAV = [
  { path: "/", label: "Salud", icon: Gauge, page: Health },
  { path: "/operacion", label: "Operación", icon: MonitorPlay, page: Operate },
  { path: "/comandos", label: "Comandos", icon: Send, page: Commands },
  { path: "/alarmas", label: "Alarmas", icon: BellRing, page: Alarms },
  { path: "/tendencias", label: "Tendencias", icon: LineChart, page: Trends },
  { path: "/pantallas", label: "Pantallas", icon: LayoutDashboard, page: Screens },
  { path: "/dispositivos", label: "Dispositivos", icon: Cpu, page: Devices },
  { path: "/tags", label: "Tags", icon: Tags, page: TagsPage },
  { path: "/politicas", label: "Políticas de escritura", icon: ShieldCheck, page: Policies },
  { path: "/importar", label: "Importar tags", icon: FileUp, page: ImportPage },
  { path: "/valores", label: "Valores", icon: Activity, page: Values },
  { path: "/simulador", label: "Simulador", icon: Waves, page: Simulator },
  { path: "/diagnostico", label: "Diagnóstico", icon: Stethoscope, page: Diagnostics },
  { path: "/cola", label: "Cola y envío al MES", icon: ListChecks, page: Queue },
  { path: "/compatibilidad", label: "Compatibilidad", icon: BadgeCheck, page: Compatibility },
];

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    api<Me>("/auth/me")
      .then((data) => {
        setCsrf(data.csrf_token);
        setMe(data);
      })
      .catch((exc: ApiError) => {
        setOffline(exc.code === "offline");
        setMe(null);
      });
  }, []);
  if (me === undefined) return <p className="p-6 text-muted" role="status">Cargando…</p>;
  if (me === null) return <Login offline={offline} onLogin={setMe} />;
  return (
    <SessionContext.Provider value={me}>
      <Shell onLogout={() => setMe(null)} />
    </SessionContext.Provider>
  );
}

function Login({ onLogin, offline }: { onLogin: (me: Me) => void; offline: boolean }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(offline ? "Sin conexión con el nodo HMI Lite." : null);
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await api<Me>("/auth/login", { method: "POST", body: { username, password } });
      setCsrf(me.csrf_token);
      onLogin(me);
    } catch (exc) {
      setError((exc as ApiError).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="flex min-h-screen items-center justify-center bg-nav p-4">
      <form onSubmit={submit} className="w-full max-w-sm rounded-2xl bg-card p-6 shadow-xl" aria-label="Iniciar sesión">
        <img src="/brand/indugestor-logo-inverse.svg" alt="InduGestor" className="mx-auto mb-2 h-10 rounded bg-nav p-1" />
        <p className="mb-5 text-center text-sm text-muted">Consola local de HMI Lite</p>
        <div className="flex flex-col gap-4">
          <Field label="Usuario">
            {(id) => <input id={id} className={inputClass} autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />}
          </Field>
          <Field label="Contraseña">
            {(id) => <input id={id} type="password" className={inputClass} autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />}
          </Field>
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
          <Button type="submit" variant="primary" disabled={busy}>Entrar</Button>
        </div>
      </form>
    </main>
  );
}

function Shell({ onLogout }: { onLogout: () => void }) {
  const me = useSession();
  const { path } = useLocation();
  const current = NAV.find((item) => item.path === path) ?? NAV[0];
  const Page = current.page;
  async function logout() {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    onLogout();
  }
  return (
    <div className="min-h-screen lg:flex">
      <aside className="bg-nav text-white lg:min-h-screen lg:w-60">
        <div className="flex items-center gap-2 p-4">
          <img src="/brand/indugestor-logo-inverse.svg" alt="InduGestor" className="h-8" />
        </div>
        <p className="flex items-center gap-2 px-4 pb-3 text-xs text-white/70">
          <Network size={14} aria-hidden="true" /> HMI Lite · nodo local
        </p>
        <nav aria-label="Secciones" className="flex gap-1 overflow-x-auto px-2 pb-2 lg:flex-col">
          {NAV.map((item) => {
            const active = item.path === current.path;
            return (
              <a key={item.path} href={item.path} aria-current={active ? "page" : undefined}
                onClick={(event) => { event.preventDefault(); navigate(item.path); }}
                className={`ig-touch flex min-h-11 shrink-0 items-center gap-2 rounded-lg px-3 text-sm ${active ? "bg-white/15 font-semibold" : "text-white/80 hover:bg-white/10"}`}>
                <item.icon size={17} aria-hidden="true" /> {item.label}
              </a>
            );
          })}
        </nav>
      </aside>
      <div className="flex-1">
        <header className="flex items-center justify-end gap-3 border-b border-line bg-card px-4 py-2 text-sm">
          <span className="text-muted">{me.username} · {me.role_label}</span>
          <Button variant="ghost" icon={LogOut} onClick={logout}>Salir</Button>
        </header>
        <main className="mx-auto max-w-7xl p-4 sm:p-6"><Page /></main>
      </div>
    </div>
  );
}
