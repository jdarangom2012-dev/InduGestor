import { useState } from "react";
import { Download, Eye } from "lucide-react";
import type { ApiError } from "../../api/client";
import type { AuditEvent, Page } from "../../api/security";
import { AUDIT_ACTIONS, downloadAuditCsv, formatDateTime, OUTCOME_LABEL } from "../../api/security";
import { useAuth } from "../../auth/AuthProvider";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { updateParams } from "../../router";
import { buildQuery, control, FilterBar, FilterSelect, ListSection, listParams, NO_CAPS, NoAccess, rowButton, SearchField, SecurityLayout } from "./common";

const TONE = { success: "success", denied: "warning", failure: "danger" } as const;
export const MAX_EXPORT_DAYS = 31;

const columns: Column<AuditEvent>[] = [
  { key: "date", label: "Fecha", render: (e) => <span className="whitespace-nowrap">{formatDateTime(e.created_at)}</span> },
  { key: "action", label: "Acción", render: (e) => <span>{e.action_label}<small className="block font-technical text-muted">{e.action}</small></span> },
  { key: "outcome", label: "Resultado", render: (e) => <StatusBadge tone={TONE[e.outcome]}>{OUTCOME_LABEL[e.outcome]}</StatusBadge> },
  { key: "user", label: "Usuario", render: (e) => e.actor?.username ?? (e.username || <span className="text-muted">Anónimo</span>) },
  { key: "entity", label: "Entidad", render: (e) => (e.entity_type ? <span>{e.entity_type}<small className="block truncate font-technical text-muted">{e.entity_id}</small></span> : "—") },
];

const isoDay = (date: Date) => date.toISOString().slice(0, 10);

/** Valida el rango de exportación como el servidor: obligatorio y de máximo 31 días. */
export function exportRangeError(from: string, to: string): string | null {
  if (!from || !to) return "Para exportar, indica la fecha inicial y la final.";
  const days = (new Date(to).getTime() - new Date(from).getTime()) / 86_400_000;
  if (days < 0) return "La fecha final es anterior a la inicial.";
  if (days > MAX_EXPORT_DAYS - 1) return `El rango máximo para exportar es de ${MAX_EXPORT_DAYS} días.`;
  return null;
}

/** Valor de un cambio: `{before, after}` (seguridad) o `[antes, después]` (maestros). */
export function changePair(value: unknown): [unknown, unknown] {
  if (Array.isArray(value)) return [value[0], value[1]];
  if (value && typeof value === "object") {
    const pair = value as { before?: unknown; after?: unknown };
    return [pair.before, pair.after];
  }
  return [undefined, value];
}

const show = (value: unknown) => (value === null || value === undefined || value === "" ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value));

/** Consulta de auditoría (solo lectura) con filtros en la URL y exportación CSV acotada. */
export function Audit({ params }: { params: URLSearchParams }) {
  const caps = useAuth().user?.capabilities ?? NO_CAPS;
  const ctx = useOrgContext();
  const [exportError, setExportError] = useState<ApiError | string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exported, setExported] = useState<string | null>(null);

  const from = params.get("desde") ?? "";
  const to = params.get("hasta") ?? "";
  const action = params.get("accion") ?? "";
  const outcome = params.get("resultado") ?? "";
  const scope = params.get("alcance") ?? "";
  const search = params.get("buscar") ?? "";
  const correlation = params.get("correlacion") ?? "";
  const viewId = params.get("ver");
  const [kind, id] = scope.split(":");
  const filters = {
    date_from: from, date_to: to, action, outcome, search, correlation_id: correlation,
    company: kind === "company" ? id : "", plant: kind === "plant" ? id : "",
  };
  const paging = listParams(params, "");
  const list = useApi<Page<AuditEvent>>(caps.view_audit ? buildQuery("/audit/events/", filters, { page: paging.page, pageSize: paging.pageSize }) : null);

  if (!caps.view_audit) return <SecurityLayout route="/seguridad/auditoria" title="Auditoría" description="Registro de eventos."><NoAccess /></SecurityLayout>;

  const filtered = Object.values(filters).some(Boolean);
  const rangeError = exportRangeError(from, to);
  const runExport = async () => {
    setExported(null);
    if (rangeError) {
      setExportError(rangeError);
      return;
    }
    setExportError(null);
    setExporting(true);
    try {
      const query = new URLSearchParams(Object.entries(filters).filter(([, v]) => v) as [string, string][]).toString();
      const { blob, filename } = await downloadAuditCsv(query);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      URL.revokeObjectURL(url);
      setExported(`Se descargó ${filename}. La exportación quedó registrada en la auditoría.`);
    } catch (error) {
      setExportError(error as ApiError);
    } finally {
      setExporting(false);
    }
  };

  const scopeOptions: [string, string][] = [
    ...ctx.companies.map((c): [string, string] => [`company:${c.id}`, `${c.name} (empresa)`]),
    ...ctx.plants.map((p): [string, string] => [`plant:${p.id}`, `Planta ${p.name}`]),
  ];

  return (
    <SecurityLayout
      route="/seguridad/auditoria"
      title="Auditoría"
      description="Eventos de tu alcance. Es de solo lectura: nadie puede editar ni borrar eventos. Cada consulta y exportación también queda registrada."
      actions={caps.export_audit && <Button type="button" variant="secondary" onClick={() => void runExport()} disabled={exporting}><Download size={17} aria-hidden="true" />{exporting ? "Exportando…" : "Exportar CSV"}</Button>}
    >
      <div className="mb-4 space-y-3">
        {exported && <Alert tone="success">{exported}</Alert>}
        {exportError && <Alert tone="danger">{typeof exportError === "string" ? exportError : exportError.message}</Alert>}
      </div>
      <FilterBar label="Filtrar auditoría">
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium text-fg">Desde</span>
          <input type="date" value={from} max={to || undefined} onChange={(e) => updateParams({ desde: e.target.value, pagina: null })} className={control} />
        </label>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium text-fg">Hasta</span>
          <input type="date" value={to} min={from || undefined} onChange={(e) => updateParams({ hasta: e.target.value, pagina: null })} className={control} />
        </label>
        <FilterSelect label="Acción" param="accion" value={action} options={AUDIT_ACTIONS} all="Todas" />
        <FilterSelect label="Resultado" param="resultado" value={outcome} options={Object.entries(OUTCOME_LABEL)} />
        <FilterSelect label="Alcance" param="alcance" value={scope} options={scopeOptions} all="Todo mi alcance" />
        <SearchField value={search} placeholder="Usuario, entidad o correlación" />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ desde: null, hasta: null, accion: null, resultado: null, alcance: null, buscar: null, correlacion: null, pagina: null })}>Limpiar filtros</Button>}
        {!from && !to && caps.export_audit && (
          <Button type="button" variant="ghost" onClick={() => { const now = new Date(); updateParams({ desde: isoDay(new Date(now.getTime() - 6 * 86_400_000)), hasta: isoDay(now), pagina: null }); }}>Últimos 7 días</Button>
        )}
      </FilterBar>
      {correlation && <p className="mb-3 text-sm text-muted">Correlación: <code className="font-technical text-fg">{correlation}</code></p>}
      <ListSection
        label="Eventos de auditoría"
        state={list}
        columns={columns}
        rowKey={(e) => e.id}
        filtered={filtered}
        emptyText="No hay eventos en tu alcance."
        actions={(e) => <button type="button" className={rowButton} onClick={() => updateParams({ ver: e.id })} aria-label={`Ver detalle de ${e.action_label} del ${formatDateTime(e.created_at)}`}><Eye size={16} aria-hidden="true" />Ver</button>}
      />
      {viewId && <EventDetail id={viewId} onClose={() => updateParams({ ver: null })} />}
    </SecurityLayout>
  );
}

function EventDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const event = useApi<AuditEvent>(`/audit/events/${id}/`);
  const e = event.data;
  const changes = e ? Object.entries(e.changes ?? {}) : [];
  const details = e ? Object.entries(e.details ?? {}).filter(([key]) => key !== "changes") : [];
  return (
    <Modal title={e ? e.action_label : "Evento"} description={e ? formatDateTime(e.created_at) : undefined} onClose={onClose}>
      <div className="space-y-6 px-5 py-5 sm:px-6">
        {event.error && <ApiErrorView error={event.error} onRetry={event.reload} compact />}
        {!e && !event.error && <StateView state="loading" compact />}
        {e && (
          <>
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              {[
                ["Resultado", OUTCOME_LABEL[e.outcome]],
                ["Usuario", e.actor ? `${e.actor.username} · ${e.actor.display_name}` : e.username || "Anónimo"],
                ["Entidad", e.entity_type ? `${e.entity_type} ${e.entity_id}` : "—"],
                ["Correlación", e.correlation_id || "—"],
                ["IP", e.ip_address ?? "—"],
                ["Navegador", e.user_agent || "—"],
              ].map(([label, value]) => (
                <div key={label} className="min-w-0 rounded-xl border border-line px-4 py-3">
                  <dt className="text-xs font-medium text-muted">{label}</dt>
                  <dd className="mt-0.5 break-words font-medium text-fg">{value}</dd>
                </div>
              ))}
            </dl>
            {changes.length > 0 && (
              <section aria-labelledby="event-changes">
                <h3 id="event-changes" className="text-base font-semibold text-heading">Cambios</h3>
                <table className="mt-2 w-full text-left text-sm">
                  <thead className="text-xs text-muted"><tr><th scope="col" className="py-2 pr-3">Campo</th><th scope="col" className="py-2 pr-3">Antes</th><th scope="col" className="py-2">Después</th></tr></thead>
                  <tbody>
                    {changes.map(([field, value]) => {
                      const [before, after] = changePair(value);
                      return <tr key={field} className="border-t border-line"><th scope="row" className="py-2 pr-3 font-technical font-normal">{field}</th><td className="break-all py-2 pr-3">{show(before)}</td><td className="break-all py-2">{show(after)}</td></tr>;
                    })}
                  </tbody>
                </table>
              </section>
            )}
            {details.length > 0 && (
              <section aria-labelledby="event-details">
                <h3 id="event-details" className="text-base font-semibold text-heading">Detalles</h3>
                <dl className="mt-2 divide-y divide-line rounded-xl border border-line text-sm">
                  {details.map(([key, value]) => (
                    <div key={key} className="grid gap-1 px-4 py-2 sm:grid-cols-[12rem_1fr]"><dt className="font-technical text-muted">{key}</dt><dd className="break-all text-fg">{show(value)}</dd></div>
                  ))}
                </dl>
              </section>
            )}
            <p className="text-xs text-muted">Los datos sensibles (contraseñas, tokens, cookies y claves de sesión) se guardan como [REDACTADO].</p>
          </>
        )}
      </div>
    </Modal>
  );
}
