import type { ReactNode } from "react";
import { CalendarDays, ChevronRight, Gauge, History, ListTree, Timer, TrendingUp } from "lucide-react";
import { CATEGORY_LABEL, type ReasonRef } from "../../api/downtime";
import type { Capabilities } from "../../auth/AuthProvider";
import { StatusBadge } from "../../components/StatusBadge";
import { href, type Route } from "../../router";
import { useCaps } from "../catalog/common";

/** Pantallas de paros y OEE y la capacidad que las muestra (el servidor valida cada acción). */
export const DOWNTIME_NAV: { label: string; route: Route; icon: typeof Timer; visible: (caps: Capabilities) => boolean }[] = [
  { label: "Paros", route: "/paros", icon: Timer, visible: (c) => c.view_downtime },
  { label: "Causas", route: "/paros/causas", icon: ListTree, visible: (c) => c.view_downtime },
  { label: "Calendario", route: "/paros/calendario", icon: CalendarDays, visible: (c) => c.view_downtime || c.manage_calendar },
  { label: "OEE", route: "/oee", icon: Gauge, visible: (c) => c.view_oee },
  { label: "Snapshots", route: "/oee/snapshots", icon: History, visible: (c) => c.view_oee },
  { label: "Velocidades ideales", route: "/oee/velocidades", icon: TrendingUp, visible: (c) => c.view_oee || c.manage_ideal_rates },
];

export const canSeeDowntime = (caps: Capabilities) => DOWNTIME_NAV.some((item) => item.visible(caps));

export function DowntimeLayout({ route, title, description, actions, children }: {
  route: Route; title: string; description: string; actions?: ReactNode; children: ReactNode;
}) {
  const caps = useCaps();
  const tabs = DOWNTIME_NAV.filter((item) => item.visible(caps));
  const current = DOWNTIME_NAV.find((item) => item.route === route);
  return (
    <>
      <nav aria-label="Ruta de navegación" className="text-sm text-muted">
        <ol className="flex flex-wrap items-center gap-1">
          <li><a className="hover:text-fg hover:underline" href={href("/paros")}>Paros y OEE</a></li>
          {current && route !== "/paros" && (
            <li className="flex items-center gap-1"><ChevronRight size={14} aria-hidden="true" /><span aria-current="page" className="font-medium text-fg">{current.label}</span></li>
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
        <nav aria-label="Secciones de paros y OEE" className="mt-5 overflow-x-auto border-b border-line">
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

export function ReasonBadge({ reason }: { reason: ReasonRef | null }) {
  if (!reason) return <StatusBadge tone="warning">Sin clasificar</StatusBadge>;
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <span className="font-technical font-semibold">{reason.code}</span>
      <span>{reason.name}</span>
      <StatusBadge tone={reason.planned ? "info" : "neutral"}>{reason.planned ? "Planificado" : CATEGORY_LABEL[reason.category]}</StatusBadge>
    </span>
  );
}

/** Día local (AAAA-MM-DD) → inicio y fin de ese día en la zona del navegador, en ISO. */
export function dayRange(day: string, days = 1) {
  const start = new Date(`${day}T00:00:00`);
  const end = new Date(start);
  end.setDate(end.getDate() + days);
  return { from: start.toISOString(), to: end.toISOString() };
}

export const today = () => {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
};
