import { useState, type FormEvent } from "react";
import { ShieldAlert, Wrench } from "lucide-react";
import { ApiError } from "../../api/client";
import {
  executeMaintenance, previewMaintenance,
  type HealthSummary, type MaintenanceDef, type MaintenancePreview, type MaintenanceRun,
} from "../../api/reporting";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import type { Backups } from "../../api/release";
import { useOrgContext } from "../../org/OrgContext";
import { href } from "../../router";
import { VerifiedBackup } from "../release/Version";
import { useCaps } from "../catalog/common";
import { NoAccess } from "../security/common";
import { HealthBadge, Panel, bytes, formatDateTime } from "./common";

const STATE_LABEL = { ok: "Al día", late: "Atrasado", error: "Con error", never: "Sin ejecutar" } as const;
const PREVIEW_LABELS: Record<string, string> = {
  report_files: "Reportes vencidos", messages: "Mensajes de integración", retention_days: "Retención (días)", events: "Eventos edge",
  conflicts: "Conflictos resueltos", stored_files: "Archivos de importación", expired_sessions: "Sesiones expiradas",
  idle_user_sessions: "Sesiones inactivas", plant: "Planta", days: "Días", lines: "Líneas", note: "Nota", snapshots: "Snapshots",
};

function Health({ data }: { data: HealthSummary }) {
  const q = data.queues;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="Base de datos y versión" actions={<HealthBadge status={data.database.status} />}>
        <dl className="grid grid-cols-2 gap-3 text-sm">
          <div><dt className="text-muted">Latencia</dt><dd className="font-semibold text-heading">{data.database.latency_ms ?? "—"} ms</dd></div>
          <div><dt className="text-muted">Tamaño</dt><dd className="font-semibold text-heading">{bytes(data.database.size_bytes)}</dd></div>
          <div><dt className="text-muted">Migraciones pendientes</dt><dd className="font-semibold text-heading">{data.migrations?.pending ?? "—"}</dd></div>
          <div><dt className="text-muted">Versión</dt><dd className="font-semibold text-heading">{data.version?.app} · {data.version?.build} · {data.version?.environment}</dd></div>
        </dl>
      </Panel>
      {data.storage && (
        <Panel title="Almacenamiento cifrado" actions={<HealthBadge status={data.storage.status} />}>
          <p className="text-sm text-muted">{data.storage.files} archivos · {bytes(data.storage.bytes)} · {data.storage.due_for_purge} por purgar</p>
          <ul className="mt-2 space-y-1 text-sm">{data.storage.by_use.map((u) => <li key={u.use} className="flex justify-between"><span>{u.label}</span><span className="tabular-nums text-muted">{u.files} · {bytes(u.bytes)}</span></li>)}</ul>
        </Panel>
      )}
      {q && (
        <Panel title="Colas" actions={<HealthBadge status={q.status} />}>
          <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
            <div><dt className="text-muted">Integraciones pendientes</dt><dd className="font-semibold text-heading">{q.integrations.pending + q.integrations.retrying}</dd></div>
            <div><dt className="text-muted">Dead-letter abiertos</dt><dd className={`font-semibold ${q.integrations.dead_letter ? "text-warning" : "text-heading"}`}>{q.integrations.dead_letter}</dd></div>
            <div><dt className="text-muted">Reportes en cola</dt><dd className="font-semibold text-heading">{q.reports.queued + q.reports.running}</dd></div>
            <div><dt className="text-muted">Reportes fallidos (24 h)</dt><dd className="font-semibold text-heading">{q.reports.failed_24h}</dd></div>
            <div><dt className="text-muted">Importaciones abiertas</dt><dd className="font-semibold text-heading">{q.imports.open_previews}</dd></div>
            <div><dt className="text-muted">Correos por enviar</dt><dd className="font-semibold text-heading">{q.emails.pending}</dd></div>
          </dl>
        </Panel>
      )}
      {data.jobs && (
        <Panel title="Comandos periódicos" actions={<HealthBadge status={data.jobs.status} />}>
          <ul className="space-y-2 text-sm">
            {data.jobs.commands.map((c) => (
              <li key={c.name} className="flex flex-wrap items-center justify-between gap-2">
                <span><b className="text-heading">{c.label}</b> <span className="font-technical text-xs text-muted">{c.name}</span></span>
                <span className="flex items-center gap-2 text-xs text-muted">
                  {formatDateTime(c.last_finished_at)}
                  <StatusBadge tone={c.state === "ok" ? "success" : c.state === "never" ? "neutral" : "warning"}>{STATE_LABEL[c.state]}</StatusBadge>
                </span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      {data.edge && (
        <Panel title="Nodos edge" actions={<HealthBadge status={data.edge.status} />}>
          {data.edge.nodes.length === 0 ? <p className="text-sm text-muted">Sin nodos instalados con token.</p> : (
            <ul className="space-y-2 text-sm">
              {data.edge.nodes.map((n) => (
                <li key={n.id} className="flex flex-wrap items-center justify-between gap-2">
                  <span><b className="text-heading">{n.code}</b> · {n.plant}</span>
                  <span className="flex items-center gap-2 text-xs text-muted">
                    {formatDateTime(n.last_seen)}
                    <StatusBadge tone={n.status === "online" ? "success" : "warning"}>{n.status === "online" ? "En línea" : "Desconectado"}</StatusBadge>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      )}
    </div>
  );
}

function MaintenanceDialog({ action, onClose, onDone }: { action: MaintenanceDef; onClose: () => void; onDone: (run: MaintenanceRun) => void }) {
  const { plants } = useOrgContext();
  const [params, setParams] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<MaintenancePreview | null>(null);
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (reason) {
      const e = reason instanceof ApiError ? reason : new ApiError(0, String(reason));
      setError([e.message, ...Object.values(e.fields).flat()].join(" "));
    } finally {
      setBusy(false);
    }
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!preview) return void run(async () => setPreview(await previewMaintenance(action.code, params)));
    void run(async () => onDone(await executeMaintenance(action.code, params, reason, confirm)));
  };
  return (
    <Modal title={action.label} description={action.description} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4 px-5 py-5 sm:px-6">
        {action.params.includes("plant") && (
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Planta</span>
              <select className="ig-control h-11 w-full rounded-lg border border-line bg-card px-3" value={params.plant ?? ""} onChange={(e) => { setParams({ ...params, plant: e.target.value }); setPreview(null); }}>
                <option value="">Elige</option>{plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select></label>
            <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Desde</span>
              <TextInput type="date" value={params.date_from ?? ""} onChange={(e) => { setParams({ ...params, date_from: e.target.value }); setPreview(null); }} /></label>
            <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Hasta</span>
              <TextInput type="date" value={params.date_to ?? ""} onChange={(e) => { setParams({ ...params, date_to: e.target.value }); setPreview(null); }} /></label>
          </div>
        )}
        {preview && (
          <div className="rounded-xl border border-warning/40 bg-warning-soft p-3 text-sm text-warning" role="status">
            <p className="font-semibold">Vista previa: esto es lo que se va a hacer.</p>
            <ul className="mt-1">{Object.entries(preview.preview).map(([k, v]) => <li key={k}>{PREVIEW_LABELS[k] ?? k}: <b>{String(v)}</b></li>)}</ul>
            {preview.system_wide && <p className="mt-1">Aplica a todo el sistema (todas las empresas), según la retención vigente.</p>}
          </div>
        )}
        {preview && (
          <>
            <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Motivo</span>
              <TextArea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} required minLength={5} /></label>
            <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Escribe <code className="font-technical">{preview.confirm_with}</code> para confirmar</span>
              <TextInput value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" /></label>
          </>
        )}
        {error && <Alert tone="danger">{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cerrar</Button>
          <Button type="submit" disabled={busy || (preview !== null && (confirm !== preview.confirm_with || reason.trim().length < 5))}>
            {preview ? "Ejecutar" : "Ver vista previa"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export function OperationsPage() {
  const caps = useCaps();
  const health = useApi<HealthSummary>(caps.view_operations ? "/operations/health/" : null);
  const [tick, setTick] = useState(0);
  const maintenance = useApi<{ can_manage: boolean; actions: MaintenanceDef[]; recent: MaintenanceRun[] }>(caps.view_operations ? "/operations/maintenance/" : null, tick);
  const backups = useApi<Backups>(caps.view_release ? "/operations/backups/?page_size=1" : null);
  const [open, setOpen] = useState<MaintenanceDef | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  if (!caps.view_operations) return <NoAccess />;
  return (
    <>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-sm font-semibold text-accent-text">Administración</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-heading sm:text-3xl">Operación del sistema</h1>
          <p className="mt-2 text-sm text-muted">Salud, colas, nodos y comandos periódicos, sin secretos ni rutas internas. El mantenimiento solo ofrece acciones seguras de una lista cerrada.</p>
        </div>
        {health.data && <HealthBadge status={health.data.status} />}
      </div>
      {notice && <div className="mb-4"><Alert tone="success">{notice}</Alert></div>}
      {health.error ? <ApiErrorView error={health.error} onRetry={health.reload} /> : !health.data ? <StateView state="loading" /> : (
        <>
          <p className="mb-3 text-xs text-muted">Al corte de {formatDateTime(health.data.as_of)}</p>
          <Health data={health.data} />
        </>
      )}
      {caps.view_release && (
        <div className="mt-4">
          <Panel title="Último respaldo verificado" actions={<a className="text-sm font-semibold text-accent-text hover:underline" href={href("/version")}>Ver respaldos</a>}>
            {backups.error ? <ApiErrorView error={backups.error} onRetry={backups.reload} /> : !backups.data ? <StateView state="loading" compact /> : (
              <VerifiedBackup item={backups.data.last_verified} stale={backups.data.stale} />
            )}
          </Panel>
        </div>
      )}
      <section className="mt-8" aria-labelledby="maint-title">
        <h2 id="maint-title" className="flex items-center gap-2 text-lg font-semibold text-heading"><Wrench size={18} aria-hidden="true" />Mantenimiento seguro</h2>
        {maintenance.data && !maintenance.data.can_manage && (
          <p className="mt-2 flex items-center gap-2 text-sm text-muted"><ShieldAlert size={15} aria-hidden="true" />Solo un administrador corporativo ejecuta mantenimiento.</p>
        )}
        {maintenance.data && (
          <>
            <ul className="mt-3 grid gap-3 md:grid-cols-2">
              {maintenance.data.actions.map((a) => (
                <li key={a.code} className="flex items-start justify-between gap-3 rounded-2xl border border-line bg-card p-4">
                  <div><p className="font-semibold text-heading">{a.label}</p><p className="mt-1 text-sm text-muted">{a.description}</p></div>
                  {maintenance.data!.can_manage && <Button type="button" variant="secondary" onClick={() => setOpen(a)}>Preparar</Button>}
                </li>
              ))}
            </ul>
            {maintenance.data.recent.length > 0 && (
              <div className="mt-5">
                <h3 className="text-sm font-semibold text-heading">Ejecuciones recientes</h3>
                <ul className="mt-2 divide-y divide-line rounded-2xl border border-line bg-card text-sm">
                  {maintenance.data.recent.map((r) => (
                    <li key={r.id} className="flex flex-wrap justify-between gap-2 px-4 py-2">
                      <span><b className="text-heading">{r.label}</b> · {r.reason}</span>
                      <span className="text-xs text-muted">{formatDateTime(r.created_at)} · {r.actor?.display_name ?? ""} · {r.status === "succeeded" ? "Ejecutada" : "Fallida"}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}
      </section>
      {open && (
        <MaintenanceDialog
          action={open}
          onClose={() => setOpen(null)}
          onDone={(run) => {
            setOpen(null);
            setNotice(`${run.label}: ${Object.entries(run.result).map(([k, v]) => `${PREVIEW_LABELS[k] ?? k} ${String(v)}`).join(", ")}.`);
            setTick((t) => t + 1);
            health.reload();
          }}
        />
      )}
    </>
  );
}
