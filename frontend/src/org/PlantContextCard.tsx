import { Clock3, Factory, LayoutGrid, Workflow } from "lucide-react";
import type { Page, Shift, TreeNode } from "../api/organization";
import { ApiErrorView } from "../components/data/ApiErrorView";
import { useApi } from "../hooks/useApi";
import { href } from "../router";
import { CompanyLogo } from "../components/CompanyLogo";
import { useOrgContext } from "./OrgContext";

/** Fecha (AAAA-MM-DD) y minutos del día en la zona horaria de la planta. */
export function plantClock(now: Date, timeZone: string) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
      .formatToParts(now)
      .map((part) => [part.type, part.value]),
  );
  return { date: `${parts.year}-${parts.month}-${parts.day}`, minutes: Number(parts.hour) * 60 + Number(parts.minute) };
}

const toMinutes = (value: string) => Number(value.slice(0, 2)) * 60 + Number(value.slice(3, 5));

/** Turno en curso: considera los turnos que empezaron el día anterior y cruzan medianoche. */
export function currentShift(shifts: Shift[], minutes: number): Shift | null {
  return (
    shifts.find((shift) => {
      const start = toMinutes(shift.start_time);
      const end = toMinutes(shift.end_time);
      return shift.crosses_midnight ? minutes >= start || minutes < end : minutes >= start && minutes < end;
    }) ?? null
  );
}

function count(nodes: TreeNode[] = []): { areas: number; lines: number } {
  return nodes.reduce(
    (total, node) => {
      const inner = count(node.children);
      return { areas: total.areas + 1 + inner.areas, lines: total.lines + (node.lines?.length ?? 0) + inner.lines };
    },
    { areas: 0, lines: 0 },
  );
}

/** Resumen real de la planta activa (API): se actualiza al cambiar el contexto. */
export function PlantContextCard({ now = new Date() }: { now?: Date }) {
  const { plant, company, version, status } = useOrgContext();
  const clock = plant ? plantClock(now, plant.timezone) : null;
  const tree = useApi<{ companies: TreeNode[] }>(plant ? `/organization/tree/?plant=${plant.id}&include_inactive=false` : null, version);
  const shifts = useApi<Page<Shift>>(plant && clock ? `/shifts/?plant=${plant.id}&is_active=true&date=${clock.date}&page_size=100` : null, version);

  if (status !== "ready") return null;
  if (!plant || !company)
    return (
      <section className="mt-6 rounded-2xl border border-dashed border-line-strong bg-card p-5 text-sm text-muted">
        Tu cuenta ingresó correctamente, pero todavía no tiene una empresa o planta asignada. Solicita al administrador una asignación de rol.
      </section>
    );

  const plantNode = tree.data?.companies[0]?.sites?.[0]?.plants?.[0];
  const totals = count(plantNode?.areas);
  const active = shifts.data && clock ? currentShift(shifts.data.results, clock.minutes) : null;
  const tiles = [
    { label: "Áreas activas", value: tree.data ? String(totals.areas) : "…", icon: LayoutGrid, link: href("/maestros/organizacion/areas") },
    { label: "Líneas activas", value: tree.data ? String(totals.lines) : "…", icon: Workflow, link: href("/maestros/organizacion/lineas") },
    { label: "Turnos vigentes hoy", value: shifts.data ? String(shifts.data.count) : "…", icon: Clock3, link: href("/maestros/organizacion/turnos") },
  ];

  return (
    <section aria-labelledby="plant-context-title" className="mt-6 rounded-2xl border border-line bg-card p-5 shadow-sm sm:p-6">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex items-start gap-3">
          {company.logo_url
            ? <CompanyLogo company={company} className="h-12 w-20 shrink-0 border border-line" />
            : <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-accent-soft text-accent-text" aria-hidden="true"><Factory size={20} /></span>}
          <div>
            <h2 id="plant-context-title" className="font-semibold text-heading">{plant.name} <span className="font-normal text-muted">· {plant.site_name} · {company.name}</span></h2>
            <p className="mt-0.5 text-sm text-muted">
              Zona horaria {plant.timezone}. Turno en curso:{" "}
              <b className="text-fg">{active ? `${active.code} · ${active.name} (${active.start_time}–${active.end_time})` : shifts.data ? "ninguno" : "…"}</b>
            </p>
          </div>
        </div>
        <ul className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-3 lg:min-w-[30rem]">
          {tiles.map(({ label, value, icon: Icon, link }) => (
            <li key={label}>
              <a href={link} className="block rounded-xl border border-line p-3 hover:bg-subtle">
                <p className="flex items-center gap-1.5 text-xs font-medium text-muted"><Icon size={14} aria-hidden="true" />{label}</p>
                <p className="mt-1 text-2xl font-bold text-heading tabular-nums">{value}</p>
              </a>
            </li>
          ))}
        </ul>
      </div>
      {(tree.error || shifts.error) && <div className="mt-4"><ApiErrorView error={(tree.error ?? shifts.error)!} compact /></div>}
    </section>
  );
}
