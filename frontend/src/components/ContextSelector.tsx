import { useState } from "react";
import { ChevronDown, Loader2 } from "lucide-react";
import { ApiError } from "../api/client";
import { useOrgContext } from "../org/OrgContext";

const select =
  "ig-touch w-full appearance-none rounded-xl border border-white/15 bg-white/5 py-3 pl-4 pr-10 text-sm font-semibold text-white disabled:opacity-60";

/** Selector global de empresa y planta activas. Solo ofrece las organizaciones del alcance del usuario. */
export function ContextSelector() {
  const { status, company, plant, companies, plants, select: choose, saving } = useOrgContext();
  const [error, setError] = useState<string | null>(null);
  const companyPlants = plants.filter((item) => item.company === company?.id);

  const change = async (companyId: string, plantId: string | null) => {
    setError(null);
    try {
      await choose(companyId, plantId);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "No se pudo cambiar el contexto.");
    }
  };

  if (status === "loading") return <p className="text-xs text-slate-400" role="status">Cargando contexto…</p>;
  if (status === "error") return <p className="text-xs text-amber-300" role="alert">No se pudo cargar el contexto organizacional.</p>;
  if (companies.length === 0) return <p className="text-xs text-slate-400">Sin empresas asignadas. Solicita acceso a un administrador.</p>;

  return (
    <div className="space-y-3" aria-busy={saving}>
      <div>
        <label htmlFor="context-company" className="text-xs font-semibold uppercase tracking-wider text-slate-400">Empresa activa</label>
        <div className="relative mt-2">
          <select
            id="context-company"
            className={select}
            value={company?.id ?? ""}
            disabled={saving}
            onChange={(event) => {
              const first = plants.find((item) => item.company === event.target.value);
              void change(event.target.value, first?.id ?? null);
            }}
          >
            {companies.map((item) => <option key={item.id} value={item.id} className="text-ink-900">{item.code} · {item.name}</option>)}
          </select>
          <ChevronDown size={17} className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-slate-300" aria-hidden="true" />
        </div>
      </div>
      <div>
        <label htmlFor="context-plant" className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
          Planta activa{saving && <Loader2 size={12} className="animate-spin" aria-label="Guardando" />}
        </label>
        <div className="relative mt-2">
          <select
            id="context-plant"
            className={select}
            value={plant?.id ?? ""}
            disabled={saving || companyPlants.length === 0}
            onChange={(event) => company && void change(company.id, event.target.value)}
          >
            {companyPlants.length === 0 && <option value="">Sin plantas activas</option>}
            {companyPlants.map((item) => <option key={item.id} value={item.id} className="text-ink-900">{item.name} · {item.site_name}</option>)}
          </select>
          <ChevronDown size={17} className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-slate-300" aria-hidden="true" />
        </div>
      </div>
      {error && <p className="text-xs text-amber-300" role="alert">{error}</p>}
    </div>
  );
}
