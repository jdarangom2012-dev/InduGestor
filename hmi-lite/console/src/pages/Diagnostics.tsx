import { DEVICE_STATE, DRIVER_LABEL, QUALITY, driverReason, type DeviceDiagnostics, type Diagnostics as Diag, type Page, type Quality } from "../api";
import { Badge, Card, PageHeader, Pager, StateView, Table, inputClass, useParams, useQuery } from "../ui";

interface AuditRow {
  at: string;
  actor: string;
  source: string | null;
  action: string;
  entity: string;
  result: "ok" | "denied" | "error";
  reason: string | null;
  correlation_id: string;
}

export function Diagnostics() {
  const [params, setParams] = useParams();
  const page = Number(params.get("page") ?? "1");
  const diag = useQuery<Diag>("/diagnostics", 3000);
  const query = new URLSearchParams({ page: String(page), page_size: "25" });
  if (params.get("result")) query.set("result", params.get("result")!);
  const audit = useQuery<Page<AuditRow>>(`/audit?${query}`);
  return (
    <>
      <PageHeader title="Diagnóstico" subtitle="Conexión, ciclo de lectura y eventos locales. Los secretos nunca se muestran." />
      <div className="grid gap-4">
        <DeviceDetail
          devices={diag.data?.devices ?? []}
          selected={params.get("device") ?? ""}
          onSelect={(id) => setParams({ device: id || null })}
        />
        <Card title="Dispositivos y reconexión">
          <StateView loading={diag.loading} error={diag.error} empty={!diag.data || diag.data.devices.length === 0} emptyText="Sin dispositivos.">
            <Table head={["Dispositivo", "Estado", "Fallas seguidas", "Próximo reintento", "Reconexiones", "Última lectura correcta", "Último error"]}>
              {diag.data?.devices.map((d) => (
                <tr key={d.id}>
                  <td className="px-3 py-2 font-medium">{d.code}</td>
                  <td className="px-3 py-2"><Badge tone={DEVICE_STATE[d.state]?.tone ?? "neutral"}>{DEVICE_STATE[d.state]?.label ?? d.state}</Badge></td>
                  <td className="px-3 py-2">{d.failures}</td>
                  <td className="px-3 py-2">{d.state === "backoff" ? `espera de ${d.backoff_s} s` : "—"}</td>
                  <td className="px-3 py-2">{d.reconnects}</td>
                  <td className="px-3 py-2 text-muted">{d.last_ok ? new Date(d.last_ok).toLocaleTimeString("es-CO") : "—"}</td>
                  <td className="px-3 py-2 text-muted">{driverReason(d.last_error)}</td>
                </tr>
              ))}
            </Table>
          </StateView>
        </Card>
        {diag.data && (
          <Card title="Totales del servicio">
            <dl className="grid gap-3 text-sm sm:grid-cols-3">
              <div><dt className="text-muted">Lecturas</dt><dd className="font-semibold">{diag.data.totals.reads_total}</dd></div>
              <div><dt className="text-muted">Lecturas con error</dt><dd className="font-semibold">{diag.data.totals.read_errors_total}</dd></div>
              <div><dt className="text-muted">Muestras guardadas</dt><dd className="font-semibold">{diag.data.totals.samples_written_total}</dd></div>
              <div><dt className="text-muted">Versión de la configuración</dt><dd className="font-semibold">{diag.data.config_version}</dd></div>
              <div><dt className="text-muted">En marcha desde</dt><dd className="font-semibold">{new Date(diag.data.node.started_at).toLocaleString("es-CO")}</dd></div>
              <div><dt className="text-muted">Instalación</dt><dd className="font-technical text-xs">{diag.data.node.installation_id}</dd></div>
            </dl>
          </Card>
        )}
        <Card title="Auditoría local" actions={
          <select aria-label="Filtrar por resultado" className="ig-control rounded-lg border border-line-strong bg-card px-3"
            value={params.get("result") ?? ""} onChange={(e) => setParams({ result: e.target.value })}>
            <option value="">Todos</option><option value="ok">Correctos</option><option value="denied">Denegados</option>
          </select>
        }>
          <StateView loading={audit.loading} error={audit.error} empty={!audit.data || audit.data.results.length === 0} emptyText="Sin eventos.">
            {audit.data && (
              <>
                <Table head={["Hora", "Usuario", "Acción", "Resultado", "Motivo"]}>
                  {audit.data.results.map((row) => (
                    <tr key={`${row.correlation_id}-${row.at}-${row.action}`}>
                      <td className="px-3 py-2 text-muted">{new Date(row.at).toLocaleString("es-CO")}</td>
                      <td className="px-3 py-2">{row.actor}</td>
                      <td className="px-3 py-2 font-technical text-xs">{row.action}</td>
                      <td className="px-3 py-2"><Badge tone={row.result === "ok" ? "success" : "danger"}>{row.result === "ok" ? "Correcto" : "Denegado"}</Badge></td>
                      <td className="px-3 py-2 text-muted">{row.reason ?? "—"}</td>
                    </tr>
                  ))}
                </Table>
                <Pager count={audit.data.count} page={page} size={25} onPage={(p) => setParams({ page: String(p) })} />
              </>
            )}
          </StateView>
        </Card>
      </div>
    </>
  );
}

const EVENT_LABEL: Record<string, string> = { connected: "Conectó", reconnected: "Reconectó", failed: "Falló" };

function DeviceDetail({ devices, selected, onSelect }: {
  devices: { id: string; code: string }[]; selected: string; onSelect: (id: string) => void;
}) {
  const detail = useQuery<DeviceDiagnostics>(selected ? `/devices/${selected}/diagnostics` : null, 3000);
  const data = selected ? detail.data : null;
  return (
    <Card title="Diagnóstico por dispositivo" actions={
      <select aria-label="Elegir dispositivo" className={`${inputClass} max-w-56`} value={selected} onChange={(e) => onSelect(e.target.value)}>
        <option value="">Elige un dispositivo</option>
        {devices.map((d) => <option key={d.id} value={d.id}>{d.code}</option>)}
      </select>
    }>
      {!selected && <p className="text-sm text-muted">Elige un dispositivo para ver su latencia, peticiones, errores, reconexiones y última lectura.</p>}
      {selected && (
        <StateView loading={detail.loading} error={detail.error} empty={!data}>
          {data && (
            <div className="grid gap-4">
              <dl className="grid gap-3 text-sm sm:grid-cols-4">
                <div><dt className="text-muted">Protocolo</dt><dd className="font-semibold">{DRIVER_LABEL[data.device.driver] ?? data.device.driver}</dd></div>
                <div><dt className="text-muted">Estado</dt><dd><Badge tone={DEVICE_STATE[data.state]?.tone ?? "neutral"}>{DEVICE_STATE[data.state]?.label ?? data.state}</Badge></dd></div>
                <div><dt className="text-muted">Última lectura</dt><dd className="font-semibold">{data.last_read ? new Date(data.last_read).toLocaleTimeString("es-CO") : "—"}</dd></div>
                <div><dt className="text-muted">Último error</dt><dd className="font-semibold">{driverReason(data.last_error)}</dd></div>
                <div><dt className="text-muted">Latencia p50 / p95</dt><dd className="font-semibold">{data.latency_ms.p50 ?? "—"} / {data.latency_ms.p95 ?? "—"} ms</dd></div>
                <div><dt className="text-muted">Peticiones al equipo</dt><dd className="font-semibold">{data.driver.requests_total ?? "—"}{data.driver.request_errors_total ? ` (${data.driver.request_errors_total} con error)` : ""}</dd></div>
                <div><dt className="text-muted">Plan de lectura</dt><dd className="font-semibold">{planText(data.driver.plan)}</dd></div>
                <div><dt className="text-muted">Reconexiones</dt><dd className="font-semibold">{data.reconnects}{data.state === "backoff" ? ` · próximo intento en ~${data.backoff_s} s` : ""}</dd></div>
              </dl>
              <div className="flex flex-wrap gap-2">
                {(Object.keys(data.qualities) as Quality[]).map((q) => (
                  <Badge key={q} tone={QUALITY[q].tone}>{QUALITY[q].label}: {data.qualities[q]}</Badge>
                ))}
              </div>
              <Table head={["Hora", "Evento", "Motivo", "Reintento"]}>
                {data.events.length === 0 && <tr><td className="px-3 py-2 text-muted" colSpan={4}>Sin eventos recientes.</td></tr>}
                {data.events.map((event) => (
                  <tr key={`${event.at}-${event.kind}`}>
                    <td className="px-3 py-2 text-muted">{new Date(event.at).toLocaleTimeString("es-CO")}</td>
                    <td className="px-3 py-2">{EVENT_LABEL[event.kind] ?? event.kind}</td>
                    <td className="px-3 py-2">{driverReason(event.reason)}</td>
                    <td className="px-3 py-2 text-muted">{event.retry_in_s ? `${event.retry_in_s.toFixed(1)} s` : "—"}</td>
                  </tr>
                ))}
              </Table>
            </div>
          )}
        </StateView>
      )}
    </Card>
  );
}

function planText(plan?: Record<string, number | string>): string {
  if (!plan || Object.keys(plan).length === 0) return "—";
  if (plan.requests !== undefined) return `${plan.tags} tags en ${plan.requests} peticiones`;
  if (plan.mode) return plan.mode === "subscription" ? `Suscripción · ${plan.monitored_items} nodos` : "Lectura periódica";
  return "—";
}
