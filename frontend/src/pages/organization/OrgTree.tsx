import { useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Building2, ChevronDown, ChevronRight, Factory, LayoutGrid, MapPin, Workflow } from "lucide-react";
import type { TreeNode } from "../../api/organization";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Switch } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { href, updateParams, type Route } from "../../router";
import { OrganizationLayout } from "./OrganizationLayout";

type Kind = "company" | "site" | "plant" | "area" | "line";
type Item = { key: string; node: TreeNode; kind: Kind; level: number; children: Item[]; parent: string | null };

const KINDS: Record<Kind, { label: string; icon: typeof Factory; route: Route }> = {
  company: { label: "Empresa", icon: Building2, route: "/maestros/organizacion/empresas" },
  site: { label: "Sede", icon: MapPin, route: "/maestros/organizacion/sedes" },
  plant: { label: "Planta", icon: Factory, route: "/maestros/organizacion/plantas" },
  area: { label: "Área", icon: LayoutGrid, route: "/maestros/organizacion/areas" },
  line: { label: "Línea", icon: Workflow, route: "/maestros/organizacion/lineas" },
};

/** Convierte la respuesta del árbol en nodos uniformes Empresa > Sede > Planta > Área (anidadas) > Línea. */
export function buildTree(companies: TreeNode[]): Item[] {
  const make = (node: TreeNode, kind: Kind, level: number, parent: string | null): Item => {
    const key = `${kind}:${node.id}`;
    const children: Item[] = [];
    const item: Item = { key, node, kind, level, children, parent };
    if (kind === "company") node.sites?.forEach((n) => children.push(make(n, "site", level + 1, key)));
    if (kind === "site") node.plants?.forEach((n) => children.push(make(n, "plant", level + 1, key)));
    if (kind === "plant") node.areas?.forEach((n) => children.push(make(n, "area", level + 1, key)));
    if (kind === "area") {
      node.children?.forEach((n) => children.push(make(n, "area", level + 1, key)));
      node.lines?.forEach((n) => children.push(make(n, "line", level + 1, key)));
    }
    return item;
  };
  return companies.map((company) => make(company, "company", 1, null));
}

/** Vista jerárquica navegable con teclado (patrón WAI-ARIA tree: flechas, Inicio, Fin, Intro). */
export function OrgTree({ params }: { params: URLSearchParams }) {
  const ctx = useOrgContext();
  const includeInactive = params.get("inactivos") === "1";
  const path = ctx.company ? `/organization/tree/?company=${ctx.company.id}&include_inactive=${includeInactive}` : null;
  const tree = useApi<{ companies: TreeNode[] }>(ctx.status === "ready" ? path : null, ctx.version);
  const items = useMemo(() => buildTree(tree.data?.companies ?? []), [tree.data]);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [focused, setFocused] = useState<string | null>(null);
  const refs = useRef(new Map<string, HTMLElement>());

  const visible = useMemo(() => {
    const result: Item[] = [];
    const walk = (list: Item[]) =>
      list.forEach((item) => {
        result.push(item);
        if (!collapsed.has(item.key)) walk(item.children);
      });
    walk(items);
    return result;
  }, [items, collapsed]);

  const current = focused && visible.some((item) => item.key === focused) ? focused : visible[0]?.key;
  const move = (key: string | undefined) => {
    if (!key) return;
    setFocused(key);
    refs.current.get(key)?.focus();
  };
  const toggle = (key: string, open?: boolean) =>
    setCollapsed((set) => {
      const next = new Set(set);
      const shouldOpen = open ?? next.has(key);
      if (shouldOpen) next.delete(key);
      else next.add(key);
      return next;
    });

  const onKey = (event: KeyboardEvent, item: Item) => {
    const index = visible.findIndex((entry) => entry.key === item.key);
    const expanded = !collapsed.has(item.key);
    const handled = true;
    switch (event.key) {
      case "ArrowDown": move(visible[index + 1]?.key); break;
      case "ArrowUp": move(visible[index - 1]?.key); break;
      case "Home": move(visible[0]?.key); break;
      case "End": move(visible[visible.length - 1]?.key); break;
      case "ArrowRight":
        if (item.children.length && !expanded) toggle(item.key, true);
        else if (item.children.length) move(item.children[0].key);
        break;
      case "ArrowLeft":
        if (item.children.length && expanded) toggle(item.key, false);
        else move(item.parent ?? undefined);
        break;
      case "Enter":
        window.location.hash = href(KINDS[item.kind].route, { ver: item.node.id }).slice(1);
        break;
      default:
        return;
    }
    if (handled) event.preventDefault();
  };

  const render = (list: Item[]) =>
    list.map((item) => {
      const { icon: Icon, label, route } = KINDS[item.kind];
      const expanded = !collapsed.has(item.key);
      const hasChildren = item.children.length > 0;
      return (
        <li
          key={item.key}
          role="treeitem"
          aria-level={item.level}
          aria-expanded={hasChildren ? expanded : undefined}
          aria-selected={current === item.key}
          tabIndex={current === item.key ? 0 : -1}
          ref={(element) => {
            if (element) refs.current.set(item.key, element);
            else refs.current.delete(item.key);
          }}
          onKeyDown={(event) => {
            event.stopPropagation();
            onKey(event, item);
          }}
          onFocus={(event) => {
            if (event.target === event.currentTarget) setFocused(item.key);
          }}
          className="rounded-lg focus:outline-none focus-visible:[&>div]:ring-3 focus-visible:[&>div]:ring-accent/40"
        >
          <div className="flex min-h-11 items-center gap-2 rounded-lg pr-2 hover:bg-subtle" style={{ paddingLeft: `${(item.level - 1) * 1.25 + 0.25}rem` }}>
            {hasChildren ? (
              <button type="button" tabIndex={-1} onClick={() => toggle(item.key)} className="grid h-8 w-8 place-items-center rounded text-muted hover:text-fg" aria-hidden="true">
                {expanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
              </button>
            ) : (
              <span className="w-8" aria-hidden="true" />
            )}
            <Icon size={17} className="shrink-0 text-accent-text" aria-hidden="true" />
            <span className="sr-only">{label}: </span>
            <a href={href(route, { ver: item.node.id })} tabIndex={-1} className="min-w-0 flex-1 truncate text-sm hover:underline">
              <span className="font-technical text-[13px] font-semibold text-heading">{item.node.code}</span>
              <span className="text-fg"> · {item.node.name}</span>
              {item.node.timezone && <span className="text-xs text-muted"> · {item.node.timezone}</span>}
              {item.node.nominal_capacity && <span className="text-xs text-muted"> · {item.node.nominal_capacity} {item.node.capacity_unit}</span>}
            </a>
            {!item.node.is_active && <ActiveBadge active={false} />}
          </div>
          {hasChildren && expanded && <ul role="group">{render(item.children)}</ul>}
        </li>
      );
    });

  return (
    <OrganizationLayout route="/maestros/organizacion" title="Vista jerárquica" description="Empresa → Sede → Planta → Área → Línea de producción de la empresa activa. Usa las flechas para recorrer el árbol e Intro para abrir un elemento.">
      <div className="mb-4 max-w-md">
        <Switch label="Mostrar inactivos" description="Incluye la estructura desactivada (su histórico se conserva)." checked={includeInactive} onChange={(value) => updateParams({ inactivos: value ? "1" : null }, { replace: true })} />
      </div>
      <section aria-label="Árbol organizacional" aria-busy={tree.loading} className="rounded-2xl border border-line bg-card p-3 shadow-sm sm:p-4">
        {!ctx.company && ctx.status === "ready" && <StateView state="empty" title="Sin empresa activa" description="No tienes acceso a ninguna empresa activa. Solicítalo a un administrador." />}
        {ctx.status === "error" && ctx.error && <ApiErrorView error={ctx.error} onRetry={() => void ctx.refresh()} />}
        {tree.error && <ApiErrorView error={tree.error} onRetry={tree.reload} />}
        {tree.loading && !tree.data && <StateView state="loading" />}
        {tree.data && items.length === 0 && <StateView state="empty" />}
        {items.length > 0 && <ul role="tree" aria-label="Estructura organizacional">{render(items)}</ul>}
      </section>
    </OrganizationLayout>
  );
}
