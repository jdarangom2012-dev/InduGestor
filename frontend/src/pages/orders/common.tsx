import type { ReactNode } from "react";
import { AlertTriangle, ArrowLeftRight, ChevronRight, ClipboardList, Cpu, FileCog, Hash, ListOrdered, Upload } from "lucide-react";
import {
  BATCH_STATUS_LABEL, BATCH_STATUS_TONE, INTEGRATION_PENDING, ORDER_STATUS_LABEL, ORDER_STATUS_TONE,
  type BatchStatus, type Integration, type OrderStatus,
} from "../../api/orders";
import type { Capabilities } from "../../auth/AuthProvider";
import { StatusBadge } from "../../components/StatusBadge";
import { href, type Route } from "../../router";
import { useCaps } from "../catalog/common";

/** Pantallas de órdenes e importación y la capacidad que las muestra (el servidor valida cada acción). */
export const ORDERS_NAV: { label: string; route: Route; icon: typeof ClipboardList; visible: (caps: Capabilities) => boolean }[] = [
  { label: "Órdenes", route: "/ordenes", icon: ClipboardList, visible: (c) => c.view_orders },
  { label: "Cola por línea", route: "/ordenes/cola", icon: ListOrdered, visible: (c) => c.view_orders },
  { label: "Conflictos", route: "/ordenes/conflictos", icon: AlertTriangle, visible: (c) => c.view_orders },
  { label: "Importaciones", route: "/ordenes/importaciones", icon: Upload, visible: (c) => c.view_imports },
  { label: "Perfiles de importación", route: "/ordenes/perfiles", icon: FileCog, visible: (c) => c.view_import_profiles },
  { label: "Equivalencias", route: "/ordenes/equivalencias", icon: ArrowLeftRight, visible: (c) => c.view_import_profiles },
  { label: "Secuencias", route: "/ordenes/secuencias", icon: Hash, visible: (c) => c.view_orders },
  { label: "Destinos", route: "/ordenes/destinos", icon: Cpu, visible: (c) => c.view_orders },
];

type Crumb = { label: string; route?: Route; params?: Record<string, string> };
type LayoutProps = { route: Route; title: string; description: string; crumbs?: Crumb[]; actions?: ReactNode; children: ReactNode };

/** Marco de órdenes: migas, título, acciones y pestañas según las capacidades. */
export function OrdersLayout({ route, title, description, crumbs = [], actions, children }: LayoutProps) {
  const caps = useCaps();
  const tabs = ORDERS_NAV.filter((item) => item.visible(caps));
  const trail: Crumb[] = [{ label: "Órdenes", route: route === "/ordenes" ? undefined : "/ordenes" }, ...crumbs];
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
          {route !== "/ordenes" && (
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
        <nav aria-label="Secciones de órdenes" className="mt-5 overflow-x-auto border-b border-line">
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

export function OrderStatusBadge({ status }: { status: OrderStatus }) {
  return <StatusBadge tone={ORDER_STATUS_TONE[status]}>{ORDER_STATUS_LABEL[status]}</StatusBadge>;
}

export function BatchStatusBadge({ status }: { status: BatchStatus }) {
  return <StatusBadge tone={BATCH_STATUS_TONE[status]}>{BATCH_STATUS_LABEL[status]}</StatusBadge>;
}

/** Estado de integración solo informativo: no hay transmisión ni escritura al PLC en este sprint. */
export function IntegrationBadge({ integration }: { integration: Integration }) {
  if (!integration) return <span className="text-muted">Sin mensaje</span>;
  return integration.status === "pending"
    ? <StatusBadge tone="info">{INTEGRATION_PENDING}</StatusBadge>
    : <StatusBadge tone="neutral">Cancelada</StatusBadge>;
}

const dateTime = new Intl.DateTimeFormat("es-CO", { dateStyle: "medium", timeStyle: "short" });
/** Rango planeado en hora local. */
export const formatRange = (start: string | null, end: string | null) =>
  start && end ? `${dateTime.format(new Date(start))} → ${dateTime.format(new Date(end))}` : "Sin programar";

/** Número de orden siempre junto a su planta: el mismo número puede existir en otra planta. */
export function OrderNo({ orderNo, plant }: { orderNo: string; plant: { code: string } }) {
  return <span><span className="font-technical font-semibold">{orderNo}</span> <span className="text-xs text-muted">· {plant.code}</span></span>;
}
