import { useMemo, useRef, useState, type KeyboardEvent } from "react";
import { ChevronRight } from "lucide-react";
import { CRITICALITY, labelOf, type EquipmentNode, type EquipmentTree as Tree } from "../../api/assets";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { LifecycleBadge } from "./common";

type Row = { node: EquipmentNode; level: number; parent: string | null; position: number; size: number };

/** Con árboles grandes solo se muestran las raíces; el resto se despliega a demanda. */
const EXPAND_ALL_UP_TO = 200;

function visibleRows(nodes: EquipmentNode[], isOpen: (id: string) => boolean, level = 1, parent: string | null = null): Row[] {
  return nodes.flatMap((node, index) => [
    { node, level, parent, position: index + 1, size: nodes.length },
    ...(node.children.length > 0 && isOpen(node.id) ? visibleRows(node.children, isOpen, level + 1, node.id) : []),
  ]);
}

/**
 * Árbol de equipos de la planta. Un solo elemento entra en el orden de tabulación; las flechas
 * recorren, expanden y contraen; Inicio y Fin van a los extremos; Intro abre la ficha.
 */
export function EquipmentTree({ plant, includeRetired, version, selected }: { plant: string; includeRetired: boolean; version: number; selected: string | null }) {
  const tree = useApi<Tree>(`/assets/equipment/tree/?plant=${plant}${includeRetired ? "&include_inactive=true" : ""}`, version);
  const [toggled, setToggled] = useState<Set<string>>(new Set());
  const [focused, setFocused] = useState<string | null>(null);
  const items = useRef(new Map<string, HTMLLIElement>());
  const openByDefault = (tree.data?.count ?? 0) <= EXPAND_ALL_UP_TO;
  const isOpen = (id: string) => toggled.has(id) !== openByDefault;
  const rows = useMemo(() => visibleRows(tree.data?.results ?? [], (id) => toggled.has(id) !== openByDefault), [tree.data, toggled, openByDefault]);
  const current = rows.some((r) => r.node.id === focused) ? focused : rows[0]?.node.id ?? null;

  const toggle = (id: string) => setToggled((set) => {
    const next = new Set(set);
    if (!next.delete(id)) next.add(id);
    return next;
  });
  const focus = (id: string | null | undefined) => {
    if (!id) return;
    setFocused(id);
    items.current.get(id)?.focus();
  };
  const onKeyDown = (event: KeyboardEvent, row: Row, index: number) => {
    const { id, children } = row.node;
    const open = children.length > 0 && isOpen(id);
    const actions: Record<string, () => void> = {
      ArrowDown: () => focus(rows[index + 1]?.node.id),
      ArrowUp: () => focus(rows[index - 1]?.node.id),
      ArrowRight: () => (children.length > 0 && !open ? toggle(id) : open && focus(children[0].id)),
      ArrowLeft: () => (open ? toggle(id) : focus(row.parent)),
      Home: () => focus(rows[0]?.node.id),
      End: () => focus(rows[rows.length - 1]?.node.id),
      Enter: () => updateParams({ ver: id }),
      " ": () => updateParams({ ver: id }),
    };
    const run = actions[event.key];
    if (!run) return;
    event.preventDefault();
    run();
  };

  return (
    <section aria-label="Árbol de equipos" aria-busy={tree.loading} className="overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
      {tree.error && <ApiErrorView error={tree.error} onRetry={tree.reload} />}
      {!tree.error && !tree.data && <StateView state="loading" />}
      {!tree.error && tree.data && tree.data.count === 0 && <StateView state="empty" description="Aún no hay equipos en esta planta." />}
      {!tree.error && tree.data && tree.data.count > 0 && (
        <>
          <p className="border-b border-line px-4 py-3 text-xs text-muted">{tree.data.count} equipos. Usa las flechas para recorrer el árbol e Intro para abrir la ficha.</p>
          <ul role="tree" aria-label="Equipos de la planta" className="p-2">
            {rows.map((row, index) => {
              const { node, level, position, size } = row;
              const branch = node.children.length > 0;
              const open = branch && isOpen(node.id);
              return (
                <li
                  key={node.id}
                  ref={(element) => {
                    if (element) items.current.set(node.id, element);
                    else items.current.delete(node.id);
                  }}
                  role="treeitem"
                  aria-level={level}
                  aria-posinset={position}
                  aria-setsize={size}
                  aria-expanded={branch ? open : undefined}
                  aria-selected={selected === node.id}
                  aria-label={`${node.code} ${node.name}`}
                  tabIndex={current === node.id ? 0 : -1}
                  onFocus={() => setFocused(node.id)}
                  onKeyDown={(event) => onKeyDown(event, row, index)}
                  onClick={() => updateParams({ ver: node.id })}
                  style={{ paddingInlineStart: `${(level - 1) * 1.5}rem` }}
                  className={`ig-touch flex min-h-11 cursor-pointer flex-wrap items-center gap-2 rounded-lg pr-3 text-sm hover:bg-subtle focus:outline-none focus-visible:ring-3 focus-visible:ring-accent/50 ${selected === node.id ? "bg-accent-soft" : ""}`}
                >
                  {branch ? (
                    <span
                      className="grid h-10 w-10 place-items-center text-muted"
                      aria-hidden="true"
                      onClick={(event) => {
                        event.stopPropagation();
                        toggle(node.id);
                      }}
                    >
                      <ChevronRight size={16} className={`transition-transform ${open ? "rotate-90" : ""}`} />
                    </span>
                  ) : <span className="w-10" aria-hidden="true" />}
                  <span className="min-w-0"><span className="font-technical">{node.code}</span> · {node.name}</span>
                  <span className="ml-12 flex basis-full flex-wrap items-center gap-2 pb-2 text-xs sm:ml-auto sm:basis-auto sm:pb-0 text-muted">
                    <span>{node.equipment_type} · {node.line?.name ?? node.area.name} · Criticidad {labelOf(CRITICALITY, node.criticality).toLowerCase()}</span>
                    <LifecycleBadge status={node.lifecycle_status} />
                  </span>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </section>
  );
}
