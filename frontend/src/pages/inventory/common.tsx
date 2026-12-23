import type { ReactNode } from "react";
import { ArrowLeftRight, Boxes, ChevronRight, GitBranch, MapPin, Tags } from "lucide-react";
import { LOT_STATUS_LABEL, LOT_STATUS_TONE, type LotStatus } from "../../api/inventory";
import type { Capabilities } from "../../auth/AuthProvider";
import { StatusBadge } from "../../components/StatusBadge";
import { href, type Route } from "../../router";
import { useCaps } from "../catalog/common";

/** Pantallas de inventario y la capacidad que las muestra (el servidor valida cada acción). */
export const INVENTORY_NAV: { label: string; route: Route; icon: typeof Boxes; visible: (caps: Capabilities) => boolean }[] = [
  { label: "Saldos", route: "/materiales", icon: Boxes, visible: (c) => c.view_inventory },
  { label: "Movimientos", route: "/materiales/movimientos", icon: ArrowLeftRight, visible: (c) => c.view_inventory },
  { label: "Ubicaciones", route: "/materiales/ubicaciones", icon: MapPin, visible: (c) => c.view_inventory },
  { label: "Lotes", route: "/materiales/lotes", icon: Tags, visible: (c) => c.view_inventory },
  { label: "Trazabilidad", route: "/materiales/trazabilidad", icon: GitBranch, visible: (c) => c.view_traceability },
];

export function InventoryLayout({ route, title, description, actions, children }: {
  route: Route; title: string; description: string; actions?: ReactNode; children: ReactNode;
}) {
  const caps = useCaps();
  const tabs = INVENTORY_NAV.filter((item) => item.visible(caps));
  const current = INVENTORY_NAV.find((item) => item.route === route);
  return (
    <>
      <nav aria-label="Ruta de navegación" className="text-sm text-muted">
        <ol className="flex flex-wrap items-center gap-1">
          <li><a className="hover:text-fg hover:underline" href={href("/materiales")}>Materiales</a></li>
          {current && route !== "/materiales" && (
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
        <nav aria-label="Secciones de inventario" className="mt-5 overflow-x-auto border-b border-line">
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

export function LotStatusBadge({ status }: { status: LotStatus }) {
  return <StatusBadge tone={LOT_STATUS_TONE[status]}>{LOT_STATUS_LABEL[status]}</StatusBadge>;
}

export function Table({ caption, head, children, min = "44rem" }: { caption: string; head: string[]; children: ReactNode; min?: string }) {
  return (
    <div className="overflow-x-auto rounded-2xl border border-line">
      <table className="w-full text-left text-sm" style={{ minWidth: min }}>
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-subtle text-xs font-semibold text-muted">
          <tr>{head.map((h, index) => <th key={`${h}-${index}`} scope="col" className="px-4 py-3">{h ? h : <span className="sr-only">Acciones</span>}</th>)}</tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export const cell = "px-4 py-3";
export const num = "px-4 py-3 text-right tabular-nums";
