import type { ReactNode } from "react";
import { ChevronRight, ClipboardCheck, ClipboardList, FileWarning, Inbox, Repeat, Sparkles } from "lucide-react";
import {
  CONFORMITY_LABEL, CONFORMITY_TONE, NC_STATUS_LABEL, NC_STATUS_TONE, PLAN_STATUS_LABEL, PLAN_STATUS_TONE,
  QUALITY_STATUS_LABEL, QUALITY_STATUS_TONE, SEVERITY_LABEL, SEVERITY_TONE,
  type Conformity, type NcStatus, type PlanStatus, type QualityStatus, type Severity,
} from "../../api/quality";
import type { Capabilities } from "../../auth/AuthProvider";
import { StatusBadge } from "../../components/StatusBadge";
import { href, type Route } from "../../router";
import { useCaps } from "../catalog/common";

/** Pantallas de calidad y la capacidad que las muestra (el servidor valida cada acción). */
export const QUALITY_NAV: { label: string; route: Route; icon: typeof Inbox; visible: (caps: Capabilities) => boolean }[] = [
  { label: "Pendientes", route: "/calidad", icon: Inbox, visible: (c) => c.view_quality },
  { label: "Inspecciones", route: "/calidad/inspecciones", icon: ClipboardCheck, visible: (c) => c.view_quality },
  { label: "Planes", route: "/calidad/planes", icon: ClipboardList, visible: (c) => c.view_quality },
  { label: "No conformidades", route: "/calidad/no-conformidades", icon: FileWarning, visible: (c) => c.view_quality },
  { label: "Secuencias", route: "/calidad/secuencias", icon: Repeat, visible: (c) => c.view_quality },
  { label: "Limpiezas", route: "/calidad/limpiezas", icon: Sparkles, visible: (c) => c.view_quality },
];

type Crumb = { label: string; route?: Route; params?: Record<string, string> };

export function QualityLayout({ route, title, description, crumbs = [], actions, children }: {
  route: Route; title: string; description: string; crumbs?: Crumb[]; actions?: ReactNode; children: ReactNode;
}) {
  const caps = useCaps();
  const tabs = QUALITY_NAV.filter((item) => item.visible(caps));
  const current = QUALITY_NAV.find((item) => item.route === route);
  const trail: Crumb[] = crumbs.length > 0 ? crumbs : current && route !== "/calidad" ? [{ label: current.label }] : [];
  return (
    <>
      <nav aria-label="Ruta de navegación" className="text-sm text-muted">
        <ol className="flex flex-wrap items-center gap-1">
          <li><a className="hover:text-fg hover:underline" href={href("/calidad")}>Calidad</a></li>
          {trail.map((crumb) => (
            <li key={crumb.label} className="flex items-center gap-1">
              <ChevronRight size={14} aria-hidden="true" />
              {crumb.route ? <a className="hover:text-fg hover:underline" href={href(crumb.route, crumb.params)}>{crumb.label}</a> : <span aria-current="page" className="font-medium text-fg">{crumb.label}</span>}
            </li>
          ))}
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
        <nav aria-label="Secciones de calidad" className="mt-5 overflow-x-auto border-b border-line">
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

export const QualityBadge = ({ status }: { status: QualityStatus }) => <StatusBadge tone={QUALITY_STATUS_TONE[status]}>{QUALITY_STATUS_LABEL[status]}</StatusBadge>;
export const ConformityBadge = ({ value }: { value: Conformity }) => <StatusBadge tone={CONFORMITY_TONE[value]}>{CONFORMITY_LABEL[value]}</StatusBadge>;
export const PlanStatusBadge = ({ status }: { status: PlanStatus }) => <StatusBadge tone={PLAN_STATUS_TONE[status]}>{PLAN_STATUS_LABEL[status]}</StatusBadge>;
export const SeverityBadge = ({ value }: { value: Severity }) => <StatusBadge tone={SEVERITY_TONE[value]}>{SEVERITY_LABEL[value]}</StatusBadge>;
export const NcStatusBadge = ({ status }: { status: NcStatus }) => <StatusBadge tone={NC_STATUS_TONE[status]}>{NC_STATUS_LABEL[status]}</StatusBadge>;

/** Fecha y hora local del navegador para un campo datetime-local. */
export const localInput = (date: Date) => {
  const shifted = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return shifted.toISOString().slice(0, 16);
};
export const toIso = (value: string) => (value ? new Date(value).toISOString() : "");

/** Aviso informativo o de advertencia (el Alert común solo tiene éxito y error). */
export function Note({ tone, children }: { tone: "info" | "warning"; children: ReactNode }) {
  const styles = tone === "warning" ? "border-warning/40 bg-warning-soft text-warning" : "border-info/40 bg-info-soft text-info";
  return <div role="status" className={`rounded-xl border px-4 py-3 text-sm font-medium ${styles}`}>{children}</div>;
}
