import { useState, type ReactNode } from "react";
import { Pencil, Power, PowerOff, Trash2 } from "lucide-react";
import { api } from "../../api/client";
import type { Company, HistoryEvent, Master, Page, Plant, ProductionLine, Shift, Site } from "../../api/organization";
import { CompanyLogo } from "../../components/CompanyLogo";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { countryName, formatDate, shiftHours, type EntityConfig } from "./entities";

const stamp = new Intl.DateTimeFormat("es-CO", { dateStyle: "medium", timeStyle: "short" });
const when = (value: string | null) => (value ? stamp.format(new Date(value)) : "—");

function Item({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0 rounded-xl border border-line px-4 py-3">
      <dt className="text-xs font-medium text-muted">{label}</dt>
      <dd className="mt-0.5 break-words text-sm font-medium text-fg">{children || "—"}</dd>
    </div>
  );
}

function specific(config: EntityConfig, record: Master): [string, ReactNode][] {
  switch (config.key) {
    case "companies": {
      const r = record as Company;
      return [["Razón social", r.legal_name], ["Nombre comercial", r.trade_name], ["Identificación tributaria", r.tax_id], ["País", countryName(r.country)], ["Zona horaria predeterminada", r.timezone]];
    }
    case "sites": {
      const r = record as Site;
      return [["Empresa", r.company_name], ["Nombre", r.name], ["Dirección", r.address], ["Ciudad", r.city], ["País", countryName(r.country)], ["Zona horaria", r.timezone]];
    }
    case "plants": {
      const r = record as Plant;
      return [["Empresa", r.company_name], ["Sede", r.site_name], ["Nombre", r.name], ["Zona horaria local", r.timezone], ["Descripción", r.description]];
    }
    case "areas": {
      const r = record as unknown as { plant_name: string; parent_name: string | null; name: string; sort_order: number };
      return [["Planta", r.plant_name], ["Área superior", r.parent_name ?? "Primer nivel"], ["Nombre", r.name], ["Orden", String(r.sort_order)]];
    }
    case "lines": {
      const r = record as ProductionLine;
      return [["Planta", r.plant_name], ["Área", r.area_name], ["Nombre", r.name], ["Capacidad nominal", r.nominal_capacity ? `${r.nominal_capacity} ${r.capacity_unit}` : "Sin definir"], ["Orden", String(r.sort_order)], ["Descripción", r.description]];
    }
    case "shifts": {
      const r = record as Shift;
      return [
        ["Planta", `${r.plant_name} (${r.plant_timezone})`],
        ["Nombre", r.name],
        ["Horario", shiftHours(r)],
        ["Duración", `${Math.floor(r.duration_minutes / 60)} h ${r.duration_minutes % 60 ? `${r.duration_minutes % 60} min` : ""}`],
        ["Vigencia", `${formatDate(r.effective_from)} – ${formatDate(r.effective_to)}`],
        ["Descansos", r.breaks.length ? r.breaks.map((b) => `${b.name ? `${b.name}: ` : ""}${b.start_time}–${b.end_time}`).join(" · ") : "Sin descansos"],
      ];
    }
  }
}

type Props = {
  config: EntityConfig;
  id: string;
  version: number;
  onEdit: (record: Master) => void;
  onChanged: () => void;
  onClose: () => void;
};

type Pending = "activate" | "deactivate" | "delete" | null;

/** Detalle, histórico de auditoría y acciones de estado de un maestro. */
export function DetailPanel({ config, id, version, onEdit, onChanged, onClose }: Props) {
  const [tick, setTick] = useState(0);
  const detail = useApi<Master>(`${config.endpoint}${id}/`, version + tick);
  const history = useApi<Page<HistoryEvent>>(`${config.endpoint}${id}/history/?page_size=20`, version + tick);
  const [pending, setPending] = useState<Pending>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const record = detail.data;

  const run = async (kind: Exclude<Pending, null>, reason: string) => {
    if (kind === "delete") {
      await api(`${config.endpoint}${id}/`, { method: "DELETE" });
      setPending(null);
      onChanged();
      onClose();
      return;
    }
    await api(`${config.endpoint}${id}/${kind}/`, { method: "POST", body: { reason } });
    setPending(null);
    setNotice(kind === "activate" ? "Registro activado." : "Registro desactivado. Su histórico se conserva.");
    setTick((value) => value + 1);
    onChanged();
  };

  return (
    <Modal title={record ? config.label(record) : `Detalle de ${config.singular}`} description={`Detalle de ${config.singular}`} onClose={onClose}>
      <div className="space-y-6 px-5 py-5 sm:px-6">
        {detail.loading && !record && <StateView state="loading" compact />}
        {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} compact />}
        {record && (
          <>
            {config.key === "companies" && <CompanyLogo company={{ name: (record as Company).trade_name, logo_url: (record as Company).logo_url }} className="h-20 w-48 border border-line" />}
            <div className="flex flex-wrap items-center gap-3">
              <ActiveBadge active={record.is_active} />
              {notice && <p role="status" className="text-sm font-medium text-success">{notice}</p>}
            </div>
            {!record.is_active && (
              <p className="rounded-xl border border-line bg-subtle px-4 py-3 text-sm text-fg">
                Desactivado el {when(record.deactivated_at)} por <b>{record.deactivated_by ?? "—"}</b>. Motivo: {record.deactivation_reason || "—"}
              </p>
            )}
            <dl className="grid gap-3 sm:grid-cols-2">
              <Item label="Código"><span className="font-technical">{record.code}</span></Item>
              {specific(config, record).map(([label, value]) => <Item key={label} label={label}>{value}</Item>)}
              <Item label="Creado">{when(record.created_at)} · {record.created_by ?? "carga inicial"}</Item>
              <Item label="Última modificación">{when(record.updated_at)} · {record.updated_by ?? "—"}</Item>
            </dl>
            <div className="flex flex-wrap gap-2">
              {record.capabilities.change && (
                <Button type="button" variant="secondary" onClick={() => onEdit(record)}><Pencil size={16} aria-hidden="true" />Editar</Button>
              )}
              {record.capabilities.change_status && record.is_active && (
                <Button type="button" variant="secondary" onClick={() => setPending("deactivate")}><PowerOff size={16} aria-hidden="true" />Desactivar</Button>
              )}
              {record.capabilities.change_status && !record.is_active && (
                <Button type="button" variant="secondary" onClick={() => setPending("activate")}><Power size={16} aria-hidden="true" />Activar</Button>
              )}
              {record.capabilities.delete && (
                <Button type="button" variant="ghost" className="!text-danger" onClick={() => setPending("delete")}><Trash2 size={16} aria-hidden="true" />Eliminar</Button>
              )}
            </div>
            <section aria-labelledby="history-title">
              <h3 id="history-title" className="text-base font-semibold text-heading">Histórico de cambios</h3>
              {history.error && <ApiErrorView error={history.error} compact />}
              {history.data && history.data.results.length === 0 && <p className="mt-2 text-sm text-muted">Sin eventos registrados (carga inicial).</p>}
              <ol className="mt-3 space-y-2">
                {history.data?.results.map((event) => (
                  <li key={event.id} className="rounded-xl border border-line px-4 py-3 text-sm">
                    <p className="font-semibold text-fg">{event.action_label}</p>
                    <p className="text-xs text-muted">{when(event.created_at)} · {event.username || "sistema"}</p>
                    {event.reason && <p className="mt-1 text-fg">Motivo: {event.reason}</p>}
                    {Object.keys(event.changes).length > 0 && (
                      <ul className="mt-1 space-y-0.5 text-xs text-muted">
                        {Object.entries(event.changes).map(([field, [before, after]]) => (
                          <li key={field}><code className="font-technical">{field}</code>: {JSON.stringify(before)} → {JSON.stringify(after)}</li>
                        ))}
                      </ul>
                    )}
                  </li>
                ))}
              </ol>
            </section>
          </>
        )}
      </div>
      {pending && record && (
        <ConfirmDialog
          title={pending === "delete" ? `Eliminar ${config.singular}` : pending === "deactivate" ? `Desactivar ${config.singular}` : `Activar ${config.singular}`}
          message={
            pending === "delete"
              ? `${config.label(record)} se eliminará definitivamente. Solo es posible si no tiene registros relacionados; si los tiene, desactívalo.`
              : pending === "deactivate"
                ? `${config.label(record)} dejará de aceptar configuraciones nuevas. Sus registros relacionados y su histórico se conservan.`
                : `${config.label(record)} volverá a estar disponible.`
          }
          confirmLabel={pending === "delete" ? "Eliminar" : pending === "deactivate" ? "Desactivar" : "Activar"}
          requireReason={pending === "deactivate" ? true : pending === "activate" ? false : undefined}
          destructive={pending !== "activate"}
          onConfirm={(reason) => run(pending, reason)}
          onClose={() => setPending(null)}
        />
      )}
    </Modal>
  );
}
