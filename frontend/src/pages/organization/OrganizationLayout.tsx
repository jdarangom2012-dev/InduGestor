import type { ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { href, type Route } from "../../router";
import { ORG_NAV } from "../../org/navigation";
import { useOrgContext } from "../../org/OrgContext";

/** Marco común de Maestros › Organización: migas, contexto activo y navegación entre maestros. */
export function OrganizationLayout({ route, title, description, actions, children }: { route: Route; title: string; description: string; actions?: ReactNode; children: ReactNode }) {
  const { company, plant } = useOrgContext();
  return (
    <>
      <nav aria-label="Ruta de navegación" className="text-sm text-muted">
        <ol className="flex flex-wrap items-center gap-1">
          <li>Maestros</li>
          <li aria-hidden="true"><ChevronRight size={14} /></li>
          <li><a href={href("/maestros/organizacion")} className="hover:text-fg hover:underline">Organización</a></li>
          <li aria-hidden="true"><ChevronRight size={14} /></li>
          <li aria-current="page" className="font-medium text-fg">{title}</li>
        </ol>
      </nav>
      <div className="mt-2 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight text-heading sm:text-3xl">{title}</h1>
          <p className="mt-1 text-sm text-muted">{description}</p>
          <p className="mt-1 text-xs text-muted">
            Contexto activo: <b className="text-fg">{company ? `${company.code} · ${company.name}` : "sin empresa"}</b>
            {" · "}<b className="text-fg">{plant ? `${plant.code} · ${plant.name} (${plant.timezone})` : "sin planta"}</b>
          </p>
        </div>
        {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
      <nav aria-label="Maestros de organización" className="mt-5 overflow-x-auto border-b border-line">
        <ul className="flex min-w-max gap-1">
          {ORG_NAV.map(({ label, route: target, icon: Icon }) => {
            const active = target === route;
            return (
              <li key={target}>
                <a
                  href={href(target)}
                  aria-current={active ? "page" : undefined}
                  className={`ig-touch -mb-px inline-flex min-h-11 items-center gap-2 border-b-2 px-3 text-sm font-medium ${active ? "border-accent text-accent-text" : "border-transparent text-muted hover:text-fg"}`}
                >
                  <Icon size={16} aria-hidden="true" />{label}
                </a>
              </li>
            );
          })}
        </ul>
      </nav>
      <div className="mt-5">{children}</div>
    </>
  );
}
