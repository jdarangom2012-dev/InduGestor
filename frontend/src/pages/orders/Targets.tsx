import { useState } from "react";
import { Pencil } from "lucide-react";
import { api } from "../../api/client";
import { EXECUTION_TARGET_LABEL, type ExecutionRoute, type ExecutionTarget, type Page } from "../../api/orders";
import type { Column } from "../../components/data/DataTable";
import { FormSection, Select } from "../../components/form/Form";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { F } from "../execution/common";
import { PlantSelect, RecordForm, useNotice, usePlant } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { FilterBar, ListSection, NoAccess, buildQuery, listParams, rowButton } from "../security/common";
import { OrdersLayout } from "./common";

type Line = { id: string; code: string; name: string };
/** Fila editable: la planta completa (`line` null) o una de sus líneas. */
type Row = { line: Line | null; own: ExecutionRoute | null };

const MANUAL = "Terminal manual (sin PLC)";
const text = (route: ExecutionRoute | null) => (route ? EXECUTION_TARGET_LABEL[route.target] : MANUAL);

/** Quién ejecuta cada línea. Sin destino propio manda el de la planta; sin ninguno, la terminal manual. */
export function Targets({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<Row | null>(null);
  const version = plant.version + tick;
  const enabled = caps.view_orders && plant.id;
  const paging = listParams(params, "");
  const lines = useApi<Page<Line>>(enabled ? buildQuery("/lines/", { plant: plant.id, is_active: "true", ordering: "code" }, paging) : null, version);
  const routes = useApi<Page<ExecutionRoute>>(enabled ? `/execution-routes/?plant=${plant.id}&page_size=100` : null, version);
  const layout = { route: "/ordenes/destinos", title: "Destinos de ejecución" } as const;
  if (!caps.view_orders) return <OrdersLayout {...layout} description="Quién ejecuta cada línea."><NoAccess /></OrdersLayout>;

  const own = (line: Line | null) => routes.data?.results.find((r) => (r.line?.id ?? null) === (line?.id ?? null)) ?? null;
  const plantRoute = own(null);
  // La fila de la planta va primero, en la primera página.
  const all: (Line | null)[] = [...(paging.page === 1 ? [null] : []), ...(lines.data?.results ?? [])];
  const data = lines.data && routes.data ? { ...lines.data, count: Math.max(lines.data.count, 1), results: all.map((line) => ({ line, own: own(line) })) } : null;
  const state = {
    data, error: lines.error ?? routes.error, loading: lines.loading || routes.loading,
    reload: () => { lines.reload(); routes.reload(); },
  };
  const columns: Column<Row>[] = [
    { key: "line", label: "Línea", render: (r) => (r.line ? `${r.line.code} · ${r.line.name}` : <strong>Toda la planta</strong>) },
    {
      key: "target", label: "Quién ejecuta", render: (r) => {
        const effective = r.own ?? plantRoute;
        return <StatusBadge tone={effective ? "info" : "neutral"}>{text(effective)}</StatusBadge>;
      },
    },
    { key: "origin", label: "Origen", render: (r) => (r.own ? "Propio" : r.line && plantRoute ? "Heredado de la planta" : "Sin destino") },
  ];
  return (
    <OrdersLayout {...layout} description="Indica si una línea se opera desde la terminal manual o la controla un PLC con HMI Lite o el SCADA. No cambia con una ejecución abierta en la línea.">
      {notice}
      <FilterBar label="Planta de los destinos"><PlantSelect value={plant.id} plants={plant.plants} /></FilterBar>
      <ListSection
        label="Destinos de ejecución"
        state={state}
        columns={columns}
        rowKey={(r) => r.line?.id ?? "planta"}
        filtered={false}
        emptyText="La planta no tiene líneas."
        actions={caps.manage_planning ? (r) => <button type="button" className={rowButton} onClick={() => setEditing(r)} aria-label={`Cambiar destino de ${r.line?.code ?? "toda la planta"}`}><Pencil size={15} aria-hidden="true" />Cambiar destino</button> : undefined}
      />
      {editing && (
        <TargetForm row={editing} plant={plant.id} inherited={text(plantRoute)} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); done("Destino guardado."); }} />
      )}
    </OrdersLayout>
  );
}

function TargetForm({ row, plant, inherited, onClose, onSaved }: { row: Row; plant: string; inherited: string; onClose: () => void; onSaved: () => void }) {
  const [target, setTarget] = useState<ExecutionTarget | "">(row.own?.target ?? "");
  return (
    <RecordForm
      title={row.line ? `Destino de ${row.line.code}` : "Destino de toda la planta"}
      description="Con HMI Lite o SCADA, la terminal solo consulta: el lote lo maneja el equipo. Guardar no envía nada al PLC."
      onClose={onClose}
      onSubmit={async () => {
        const line = row.line?.id ?? null;
        if (row.own && !target) await api(`/execution-routes/${row.own.id}/`, { method: "DELETE" });
        else if (row.own && target !== row.own.target) await api(`/execution-routes/${row.own.id}/`, { method: "PATCH", body: { line, target } });
        else if (!row.own && target) await api("/execution-routes/", { method: "POST", body: { plant, line, target } });
        onSaved();
      }}
    >
      {(errors) => (
        <FormSection title="Destino">
          <F label="Quién ejecuta" required error={fieldError(errors, "target") ?? fieldError(errors, "line")} span={6}>
            <Select value={target} onChange={(e) => setTarget(e.target.value as ExecutionTarget | "")}>
              <option value="">{row.line ? `Igual que la planta: ${inherited}` : MANUAL}</option>
              {Object.entries(EXECUTION_TARGET_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Select>
          </F>
        </FormSection>
      )}
    </RecordForm>
  );
}
