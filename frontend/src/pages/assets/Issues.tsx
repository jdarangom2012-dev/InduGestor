import { useState } from "react";
import type { Issue, Summary } from "../../api/assets";
import { Button } from "../../components/form/Form";
import { StatusBadge } from "../../components/StatusBadge";
import { href, type Route } from "../../router";

const TARGET: Record<string, Route> = {
  equipment: "/recursos/equipos", device: "/recursos/dispositivos", edge_node: "/recursos/nodos", logical_signal: "/recursos/senales",
};
const PAGE = 50;

/** Errores o advertencias de la validación, con enlace al registro que los origina. */
export function IssueList({ title, tone, issues, plant }: { title: string; tone: "danger" | "warning"; issues: Issue[]; plant?: string }) {
  const [shown, setShown] = useState(PAGE);
  if (issues.length === 0) return null;
  return (
    <section aria-label={title} className="rounded-2xl border border-line bg-card p-4">
      <h3 className="flex items-center gap-2 text-sm font-semibold text-heading">{title} <StatusBadge tone={tone}>{String(issues.length)}</StatusBadge></h3>
      <ul className="mt-2 divide-y divide-line text-sm">
        {issues.slice(0, shown).map((issue, index) => {
          const route = TARGET[issue.entity_type];
          return (
            <li key={`${issue.code}-${issue.entity_id}-${issue.field}-${index}`} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="min-w-0 break-words">{issue.message}<small className="block font-technical text-muted">{issue.code}</small></span>
              {route && plant && <a className="ig-touch inline-flex min-h-10 items-center font-semibold text-accent-text hover:underline" href={href(route, { planta: plant, ver: issue.entity_id })}>Abrir {issue.entity_code}</a>}
            </li>
          );
        })}
      </ul>
      {issues.length > shown && <Button type="button" variant="ghost" onClick={() => setShown((n) => n + PAGE)}>Mostrar más ({issues.length - shown} restantes)</Button>}
    </section>
  );
}

/** Recuento de lo que entra en la configuración. */
export function SummaryCards({ summary }: { summary: Summary }) {
  const cards: [string, number][] = [
    ["Equipos", summary.equipment], ["Equipos en borrador", summary.draft_equipment], ["Nodos edge", summary.edge_nodes],
    ["Dispositivos", summary.devices], ["Asociaciones", summary.associations], ["Señales", summary.signals],
  ];
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
      {cards.map(([label, value]) => (
        <div key={label} className="rounded-2xl border border-line bg-card px-4 py-3"><dt className="text-xs font-medium text-muted">{label}</dt><dd className="mt-1 text-xl font-bold tabular-nums text-heading">{value}</dd></div>
      ))}
    </dl>
  );
}
