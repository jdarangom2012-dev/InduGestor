import type { ReactNode } from "react";
import { BookOpenCheck, CalendarCheck, ChevronRight, FlaskConical, Layers } from "lucide-react";
import { STATUS_LABEL, STATUS_TONE, type VersionStatus } from "../../api/recipes";
import type { Capabilities } from "../../auth/AuthProvider";
import { StatusBadge } from "../../components/StatusBadge";
import { href, type Route } from "../../router";
import { useCaps } from "../catalog/common";

/** Pantallas de recetas y la capacidad que las muestra (el servidor valida cada acción). */
export const RECIPES_NAV: { label: string; route: Route; icon: typeof Layers; visible: (caps: Capabilities) => boolean }[] = [
  { label: "Recetas", route: "/recetas", icon: FlaskConical, visible: (c) => c.view_recipes },
  { label: "Tipos de receta", route: "/recetas/tipos", icon: Layers, visible: (c) => c.view_recipes },
  { label: "Versiones elegibles", route: "/recetas/elegibles", icon: CalendarCheck, visible: (c) => c.view_recipes },
];

type Crumb = { label: string; route?: Route; params?: Record<string, string> };
type LayoutProps = { route: Route; title: string; description: string; crumbs?: Crumb[]; actions?: ReactNode; children: ReactNode };

/** Marco de recetas: migas, título, acciones y pestañas según las capacidades. */
export function RecipesLayout({ route, title, description, crumbs = [], actions, children }: LayoutProps) {
  const caps = useCaps();
  const tabs = RECIPES_NAV.filter((item) => item.visible(caps));
  const trail: Crumb[] = [{ label: "Recetas", route: route === "/recetas" ? undefined : "/recetas" }, ...crumbs];
  return (
    <>
      <nav aria-label="Ruta de navegación" className="text-sm text-muted">
        <ol className="flex flex-wrap items-center gap-1">
          {trail.map((crumb, index) => (
            <li key={`${crumb.label}-${index}`} className="flex items-center gap-1">
              {index > 0 && <ChevronRight size={14} aria-hidden="true" />}
              {crumb.route ? <a className="hover:text-fg hover:underline" href={href(crumb.route, crumb.params)}>{crumb.label}</a> : <span>{crumb.label}</span>}
            </li>
          ))}
          {route !== "/recetas" && (
            <li className="flex items-center gap-1"><ChevronRight size={14} aria-hidden="true" /><span aria-current="page" className="font-medium text-fg">{title}</span></li>
          )}
        </ol>
      </nav>
      <div className="mt-2 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight text-heading sm:text-3xl">{title}</h1>
          <p className="mt-1 text-sm text-muted">{description}</p>
        </div>
        {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
      {tabs.length > 1 && (
        <nav aria-label="Secciones de recetas" className="mt-5 overflow-x-auto border-b border-line">
          <ul className="flex min-w-max gap-1">
            {tabs.map(({ label, route: target, icon: Icon }) => (
              <li key={target}>
                <a
                  href={href(target)}
                  aria-current={target === route ? "page" : undefined}
                  className={`ig-touch -mb-px inline-flex min-h-11 items-center gap-2 border-b-2 px-3 text-sm font-medium ${target === route ? "border-accent text-accent-text" : "border-transparent text-muted hover:text-fg"}`}
                >
                  <Icon size={16} aria-hidden="true" />{label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      )}
      <div className="mt-5">{children}</div>
    </>
  );
}

/** Estado de una versión: texto y color (nunca solo color). */
export function VersionBadge({ status }: { status: VersionStatus }) {
  return <StatusBadge tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</StatusBadge>;
}

/** Hash de contenido en fuente técnica, recortado y con el valor completo accesible. */
export function HashText({ hash }: { hash: string }) {
  if (!hash) return <span className="text-muted">Se calcula al aprobar</span>;
  return <span className="font-technical break-all" title={hash}>{hash}</span>;
}

/** Nota de alcance cuando la cuenta solo consulta. */
export function ReadOnlyNote({ children }: { children: ReactNode }) {
  return (
    <p role="note" className="mb-4 flex items-start gap-2 rounded-xl border border-line bg-subtle/60 px-4 py-3 text-sm text-muted">
      <BookOpenCheck size={17} className="mt-0.5 shrink-0" aria-hidden="true" />{children}
    </p>
  );
}

/** Fecha AAAA-MM-DD en formato local, sin cambiar el día por la zona horaria. */
export const formatDay = (value: string | null) => {
  if (!value) return "Sin fecha final";
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("es-CO", { year: "numeric", month: "short", day: "numeric" });
};

/** Número decimal en texto con separadores locales, sin pasar por float para el valor exacto mostrado. */
export const formatQty = (value: string | null | undefined) => {
  if (value === null || value === undefined || value === "") return "—";
  const negative = value.startsWith("-");
  const [integer, decimals] = value.replace("-", "").split(".");
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return `${negative ? "-" : ""}${grouped}${decimals ? `,${decimals}` : ""}`;
};
