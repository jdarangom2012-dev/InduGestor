import { useEffect, useRef, useState } from "react";
import { Activity, BarChart3, Boxes, ChevronDown, CircleGauge, ClipboardCheck, ClipboardList, Cog, Factory, FileSpreadsheet, FlaskConical, Gauge, Library, Lock, LogOut, Network, PackageCheck, Plug, Server, Settings, ShieldCheck, UserRound, Users, X } from "lucide-react";
import { useAuth } from "../auth/AuthProvider";
import { ORG_NAV } from "../org/navigation";
import { ASSETS_NAV } from "../pages/assets/common";
import { CATALOG_NAV } from "../pages/catalog/common";
import { RECIPES_NAV } from "../pages/recipes/common";
import { NO_CAPS, SECURITY_NAV } from "../pages/security/common";
import { href, type Route } from "../router";
import { useOrgContext } from "../org/OrgContext";
import { CompanyLogo } from "./CompanyLogo";
import { ContextSelector } from "./ContextSelector";

const nav: { label: string; route: Route; icon: typeof Factory }[] = [
  { label: "Resumen", route: "/", icon: CircleGauge },
  { label: "Producción", route: "/produccion", icon: Factory },
  { label: "Órdenes", route: "/ordenes", icon: ClipboardCheck },
  { label: "Materiales", route: "/materiales", icon: Boxes },
  { label: "Calidad", route: "/calidad", icon: ShieldCheck },
  { label: "Paros y OEE", route: "/paros", icon: Gauge },
  { label: "Personal", route: "/personal", icon: Users },
];

const isActive = (item: Route, route: Route) =>
  item === "/" ? route === "/" : route.startsWith(item) || (item === "/paros" && route.startsWith("/oee"));

export function Sidebar({ open, close, route }: { open: boolean; close: () => void; route: Route }) {
  const closeButton = useRef<HTMLButtonElement>(null);
  const { user, logout } = useAuth();
  const { company } = useOrgContext();
  const inOrganization = route.startsWith("/maestros/organizacion");
  const [orgOpen, setOrgOpen] = useState(inOrganization);
  useEffect(() => {
    if (inOrganization) setOrgOpen(true);
  }, [inOrganization]);
  // Seguridad: solo las pantallas que las capacidades del usuario permiten (Django valida cada acción).
  const security = SECURITY_NAV.filter((item) => item.visible(user?.capabilities ?? NO_CAPS));
  // Catálogos: visibles con `view_catalog` (importaciones, con `import_catalog`).
  const catalog = CATALOG_NAV.filter((item) => item.visible(user?.capabilities ?? NO_CAPS));
  const inCatalog = route.startsWith("/catalogos");
  const [catalogOpen, setCatalogOpen] = useState(inCatalog);
  useEffect(() => {
    if (inCatalog) setCatalogOpen(true);
  }, [inCatalog]);
  // Recursos industriales: visibles con `view_resources`; configuración y diagnóstico, con su capacidad.
  const assets = ASSETS_NAV.filter((item) => item.visible(user?.capabilities ?? NO_CAPS));
  const inAssets = route.startsWith("/recursos");
  const [assetsOpen, setAssetsOpen] = useState(inAssets);
  useEffect(() => {
    if (inAssets) setAssetsOpen(true);
  }, [inAssets]);
  // Recetas: visibles con `view_recipes`.
  const recipes = RECIPES_NAV.filter((item) => item.visible(user?.capabilities ?? NO_CAPS));
  const inRecipes = route.startsWith("/recetas");
  const [recipesOpen, setRecipesOpen] = useState(inRecipes);
  useEffect(() => {
    if (inRecipes) setRecipesOpen(true);
  }, [inRecipes]);
  const inSecurity = route.startsWith("/seguridad");
  const [securityOpen, setSecurityOpen] = useState(inSecurity);
  useEffect(() => {
    if (inSecurity) setSecurityOpen(true);
  }, [inSecurity]);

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
          <CompanyLogo company={company} className="mb-4 h-16 w-full" />
          <ContextSelector />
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
          {((user?.capabilities ?? NO_CAPS).view_dashboards || (user?.capabilities ?? NO_CAPS).view_operations) && (
            <a href={href("/tableros")} onClick={close} aria-current={route === "/tableros" ? "page" : undefined} className={link(route === "/tableros")}>
              <BarChart3 size={19} aria-hidden="true" />
              Tableros
            </a>
          )}
          {((user?.capabilities ?? NO_CAPS).run_reports || (user?.capabilities ?? NO_CAPS).export_reports) && (
            <a href={href("/reportes")} onClick={close} aria-current={route === "/reportes" ? "page" : undefined} className={link(route === "/reportes")}>
              <FileSpreadsheet size={19} aria-hidden="true" />
              Reportes
            </a>
          )}
          {(user?.capabilities ?? NO_CAPS).view_operations && (
            <a href={href("/operacion")} onClick={close} aria-current={route === "/operacion" ? "page" : undefined} className={link(route === "/operacion")}>
              <Activity size={19} aria-hidden="true" />
              Operación
            </a>
          )}
          {((user?.capabilities ?? NO_CAPS).view_release || (user?.capabilities ?? NO_CAPS).view_system_diagnostics) && (
            <a href={href("/version")} onClick={close} aria-current={route === "/version" ? "page" : undefined} className={link(route === "/version")}>
              <PackageCheck size={19} aria-hidden="true" />
              Versión y diagnóstico
            </a>
          )}
          {(user?.capabilities ?? NO_CAPS).view_pilot && (
            <a href={href("/piloto")} onClick={close} aria-current={route.startsWith("/piloto") ? "page" : undefined} className={link(route.startsWith("/piloto"))}>
              <ClipboardList size={19} aria-hidden="true" />
              Piloto
            </a>
          )}
          {(user?.capabilities ?? NO_CAPS).view_integrations && (
            <a href={href("/integraciones")} onClick={close} aria-current={route === "/integraciones" ? "page" : undefined} className={link(route === "/integraciones")}>
              <Plug size={19} aria-hidden="true" />
              Integraciones
            </a>
          )}
          <div className="pt-3">
            <p className="px-4 pb-1 text-xs font-semibold uppercase tracking-wider text-slate-400">Maestros</p>
            <button
              type="button"
              onClick={() => setOrgOpen((value) => !value)}
              aria-expanded={orgOpen}
              aria-controls="nav-organization"
              className={`${link(false)} w-full justify-between`}
            >
              <span className="flex items-center gap-3"><Network size={19} aria-hidden="true" />Organización</span>
              <ChevronDown size={16} className={`transition-transform ${orgOpen ? "rotate-180" : ""}`} aria-hidden="true" />
            </button>
            {orgOpen && (
              <ul id="nav-organization" className="mt-1 space-y-1 border-l border-white/10 pl-3 ml-6">
                {ORG_NAV.map(({ label, route: target }) => {
                  const active = route === target;
                  return (
                    <li key={target}>
                      <a href={href(target)} onClick={close} aria-current={active ? "page" : undefined} className={`${link(active)} min-h-10 py-2`}>{label}</a>
                    </li>
                  );
                })}
              </ul>
            )}
            {catalog.length > 0 && (
              <>
                <button
                  type="button"
                  onClick={() => setCatalogOpen((value) => !value)}
                  aria-expanded={catalogOpen}
                  aria-controls="nav-catalog"
                  className={`${link(false)} mt-1 w-full justify-between`}
                >
                  <span className="flex items-center gap-3"><Library size={19} aria-hidden="true" />Catálogos</span>
                  <ChevronDown size={16} className={`transition-transform ${catalogOpen ? "rotate-180" : ""}`} aria-hidden="true" />
                </button>
                {catalogOpen && (
                  <ul id="nav-catalog" className="mt-1 space-y-1 border-l border-white/10 pl-3 ml-6">
                    {catalog.map(({ label, route: target }) => {
                      const active = route === target;
                      return (
                        <li key={target}>
                          <a href={href(target)} onClick={close} aria-current={active ? "page" : undefined} className={`${link(active)} min-h-10 py-2`}>{label}</a>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </>
            )}
            {assets.length > 0 && (
              <>
                <button
                  type="button"
                  onClick={() => setAssetsOpen((value) => !value)}
                  aria-expanded={assetsOpen}
                  aria-controls="nav-assets"
                  className={`${link(false)} mt-1 w-full justify-between`}
                >
                  <span className="flex items-center gap-3"><Cog size={19} aria-hidden="true" />Recursos industriales</span>
                  <ChevronDown size={16} className={`transition-transform ${assetsOpen ? "rotate-180" : ""}`} aria-hidden="true" />
                </button>
                {assetsOpen && (
                  <ul id="nav-assets" className="mt-1 space-y-1 border-l border-white/10 pl-3 ml-6">
                    {assets.map(({ label, route: target }) => {
                      const active = route === target;
                      return (
                        <li key={target}>
                          <a href={href(target)} onClick={close} aria-current={active ? "page" : undefined} className={`${link(active)} min-h-10 py-2`}>{label}</a>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </>
            )}
            {recipes.length > 0 && (
              <>
                <button
                  type="button"
                  onClick={() => setRecipesOpen((value) => !value)}
                  aria-expanded={recipesOpen}
                  aria-controls="nav-recipes"
                  className={`${link(false)} mt-1 w-full justify-between`}
                >
                  <span className="flex items-center gap-3"><FlaskConical size={19} aria-hidden="true" />Recetas</span>
                  <ChevronDown size={16} className={`transition-transform ${recipesOpen ? "rotate-180" : ""}`} aria-hidden="true" />
                </button>
                {recipesOpen && (
                  <ul id="nav-recipes" className="mt-1 space-y-1 border-l border-white/10 pl-3 ml-6">
                    {recipes.map(({ label, route: target }) => {
                      const active = route === target || (target === "/recetas" && (route === "/recetas/version" || route === "/recetas/comparar"));
                      return (
                        <li key={target}>
                          <a href={href(target)} onClick={close} aria-current={active ? "page" : undefined} className={`${link(active)} min-h-10 py-2`}>{label}</a>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </>
            )}
          </div>
          {security.length > 0 && (
            <div className="pt-3">
              <p className="px-4 pb-1 text-xs font-semibold uppercase tracking-wider text-slate-400">Administración</p>
              <button
                type="button"
                onClick={() => setSecurityOpen((value) => !value)}
                aria-expanded={securityOpen}
                aria-controls="nav-security"
                className={`${link(false)} w-full justify-between`}
              >
                <span className="flex items-center gap-3"><Lock size={19} aria-hidden="true" />Seguridad</span>
                <ChevronDown size={16} className={`transition-transform ${securityOpen ? "rotate-180" : ""}`} aria-hidden="true" />
              </button>
              {securityOpen && (
                <ul id="nav-security" className="mt-1 space-y-1 border-l border-white/10 pl-3 ml-6">
                  {security.map(({ label, route: target }) => {
                    const active = route === target;
                    return (
                      <li key={target}>
                        <a href={href(target)} onClick={close} aria-current={active ? "page" : undefined} className={`${link(active)} min-h-10 py-2`}>{label}</a>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          )}
        </nav>

        <div className="border-t border-white/10 p-4">
          <a href={href("/perfil")} onClick={close} aria-current={route === "/perfil" ? "page" : undefined} className={`${link(route === "/perfil")} mb-1`}>
            <UserRound size={19} aria-hidden="true" />
            Mi perfil
          </a>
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
