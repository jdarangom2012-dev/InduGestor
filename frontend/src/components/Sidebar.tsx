import { useEffect, useRef } from "react";
import { Boxes, ChevronDown, CircleGauge, ClipboardCheck, Factory, LogOut, Server, Settings, ShieldCheck, Users, X } from "lucide-react";
import { useAuth } from "../auth/AuthProvider";
import { href, type Route } from "../router";
import { plants } from "../data/mock";

const nav: { label: string; route: Route; icon: typeof Factory }[] = [
  { label: "Resumen", route: "/", icon: CircleGauge },
  { label: "Producción", route: "/produccion", icon: Factory },
  { label: "Órdenes", route: "/ordenes", icon: ClipboardCheck },
  { label: "Materiales", route: "/materiales", icon: Boxes },
  { label: "Calidad", route: "/calidad", icon: ShieldCheck },
  { label: "Personal", route: "/personal", icon: Users },
];

const isActive = (item: Route, route: Route) => (item === "/" ? route === "/" : route.startsWith(item));

export function Sidebar({ open, close, route }: { open: boolean; close: () => void; route: Route }) {
  const closeButton = useRef<HTMLButtonElement>(null);
  const { user, logout } = useAuth();

  // En móvil: Escape cierra y el foco entra al menú al abrirlo.
  useEffect(() => {
    if (!open) return;
    closeButton.current?.focus();
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && close();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, close]);

  const link = (active: boolean) =>
    `ig-touch flex min-h-11 items-center gap-3 rounded-xl px-4 text-sm font-medium transition-colors ${
      active ? "bg-brand-600 text-white" : "text-slate-300 hover:bg-white/10 hover:text-white"
    }`;

  return (
    <>
      {open && <div className="fixed inset-0 z-30 bg-backdrop lg:hidden" onClick={close} aria-hidden="true" />}
      <aside
        id="sidebar"
        aria-label="Menú principal"
        className={`sidebar-shell fixed inset-y-0 left-0 z-40 flex w-[min(18rem,85vw)] flex-col bg-nav text-white lg:w-72 ${open ? "is-open" : ""}`}
      >
        <div className="flex h-16 shrink-0 items-center justify-between border-b border-white/10 px-5 sm:h-20 sm:px-6">
          <a href={href("/")} className="flex items-center gap-3 rounded-lg" onClick={close}>
            <img src="/brand/indugestor-mark-inverse.svg" className="h-10 w-10" alt="" />
            <span className="leading-tight">
              <span className="block text-lg font-bold">InduGestor</span>
              <span className="block text-xs font-semibold tracking-wide text-teal-300">MES</span>
            </span>
          </a>
          <button ref={closeButton} onClick={close} className="ig-touch rounded-lg p-2 text-slate-300 hover:bg-white/10 lg:hidden" aria-label="Cerrar menú">
            <X size={21} />
          </button>
        </div>

        <div className="px-5 py-5 sm:px-6">
          <label htmlFor="plant" className="text-xs font-semibold uppercase tracking-wider text-slate-400">Planta activa</label>
          <div className="relative mt-2">
            <select id="plant" className="ig-touch w-full appearance-none rounded-xl border border-white/15 bg-white/5 py-3 pl-4 pr-10 text-sm font-semibold text-white">
              {plants.map((plant) => (
                <option key={plant.id} value={plant.id} className="text-ink-900">{plant.name} · {plant.city}</option>
              ))}
            </select>
            <ChevronDown size={17} className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-slate-300" aria-hidden="true" />
          </div>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto px-4" aria-label="Navegación principal">
          {nav.map(({ label, route: target, icon: Icon }) => {
            const active = isActive(target, route);
            return (
              <a key={target} href={href(target)} onClick={close} aria-current={active ? "page" : undefined} className={link(active)}>
                <Icon size={19} aria-hidden="true" />
                {label}
              </a>
            );
          })}
        </nav>

        <div className="border-t border-white/10 p-4">
          <a href={href("/configuracion")} onClick={close} aria-current={route === "/configuracion" ? "page" : undefined} className={link(route === "/configuracion")}>
            <Settings size={19} aria-hidden="true" />
            Configuración
          </a>
          <a href={href("/sistema")} onClick={close} aria-current={route === "/sistema" ? "page" : undefined} className={`${link(route === "/sistema")} mt-1`}>
            <Server size={19} aria-hidden="true" />
            Estado del sistema
          </a>
          <div className="mt-3 flex items-center gap-3 rounded-xl bg-white/5 p-3">
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-energy-500 text-sm font-bold text-brand-950" aria-hidden="true">{user?.initials}</span>
            <span className="min-w-0 flex-1">
              <b className="block truncate text-sm">{user?.display_name}</b>
              <small className="block truncate text-slate-400">{user?.roles.join(" · ") || "Sin rol asignado"}</small>
            </span>
            <button onClick={() => void logout()} className="ig-touch grid h-10 w-10 shrink-0 place-items-center rounded-lg text-slate-300 hover:bg-white/10 hover:text-white" aria-label="Cerrar sesión" title="Cerrar sesión">
              <LogOut size={18} />
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
