import { RefreshCw } from "lucide-react";
import type { Diagnostics as Report } from "../../api/assets";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href } from "../../router";
import { useCaps } from "../catalog/common";
import { FilterBar, NoAccess, rowButton } from "../security/common";
import { AssetsLayout, PlantSelect, usePlant } from "./common";
import { IssueList, SummaryCards } from "./Issues";

/** Diagnóstico estático: revisa lo configurado, incluidos los borradores. No lee equipos ni se actualiza solo. */
export function Diagnostics({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const report = useApi<Report>(caps.view_diagnostics && plant.id ? `/assets/plants/${plant.id}/diagnostics/` : null, plant.version);
  const layout = { route: "/recursos/diagnostico", title: "Diagnóstico", params } as const;
  if (!caps.view_diagnostics) return <AssetsLayout {...layout} description="Recursos industriales."><NoAccess /></AssetsLayout>;
  const r = report.data?.plant.id === plant.id ? report.data : null;
  return (
    <AssetsLayout
      {...layout}
      description="Revisión de la configuración guardada, incluidos los borradores. No contiene datos en vivo ni comprueba conexiones."
      context={plant.label}
      actions={plant.id && <Button type="button" variant="secondary" onClick={report.reload} disabled={report.loading}><RefreshCw size={17} aria-hidden="true" />{report.loading ? "Revisando…" : "Revisar de nuevo"}</Button>}
    >
      {plant.plants.length > 1 && <FilterBar label="Planta de trabajo"><PlantSelect value={plant.id} plants={plant.plants} /></FilterBar>}
      {!plant.id && plant.ready && <StateView state="empty" description="No tienes plantas en tu alcance." />}
      {report.error && <ApiErrorView error={report.error} onRetry={report.reload} />}
      {plant.id && !r && !report.error && <StateView state="loading" />}
      {r && (
        <div className="space-y-5">
          <p className="text-sm">
            {r.compared_to_version === null ? "Todavía no hay ninguna versión publicada." : r.has_changes
              ? `El borrador tiene ${r.changes.added} altas, ${r.changes.changed} cambios y ${r.changes.removed} bajas respecto a la versión ${r.compared_to_version}.`
              : `El borrador coincide con la versión ${r.compared_to_version}.`}
            <a className={rowButton} href={href("/recursos/configuracion", { planta: plant.id })}>Abrir configuración</a>
          </p>
          <SummaryCards summary={r.summary} />
          {r.errors.length + r.warnings.length === 0 && <StateView state="empty" title="Sin hallazgos" description="La configuración guardada no tiene errores ni advertencias." />}
          <IssueList title="Errores" tone="danger" issues={r.errors} plant={plant.id} />
          <IssueList title="Advertencias" tone="warning" issues={r.warnings} plant={plant.id} />
        </div>
      )}
    </AssetsLayout>
  );
}
