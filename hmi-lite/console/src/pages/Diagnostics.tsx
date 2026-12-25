import { DEVICE_STATE, type Diagnostics as Diag, type Page } from "../api";
import { Badge, Card, PageHeader, Pager, StateView, Table, useParams, useQuery } from "../ui";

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
                  <td className="px-3 py-2 text-muted">{d.last_error ?? "—"}</td>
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
