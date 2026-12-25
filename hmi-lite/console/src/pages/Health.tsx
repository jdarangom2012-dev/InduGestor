import { DEVICE_STATE, QUALITY, type Diagnostics, type Quality } from "../api";
import { Badge, Card, PageHeader, StateView, Table, useQuery } from "../ui";

export function Health() {
  const { data, error, loading } = useQuery<Diagnostics>("/diagnostics", 2000);
  return (
    <>
      <PageHeader title="Salud del nodo" subtitle={data ? `${data.node.name} · versión ${data.node.version}` : undefined} />
      <StateView loading={loading} error={error} empty={!data}>
        {data && (
          <div className="grid gap-4">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Kpi label="Servicio" value={data.ready ? "Listo" : "No listo"} tone={data.ready ? "success" : "danger"} />
              <Kpi label="Tags activos" value={`${data.tags_active} de ${data.tags_total}`} />
              <Kpi label="Cola pendiente" value={String(data.outbox_pending)} />
              <Kpi label="Arranques del servicio" value={String(data.node.start_count)} />
            </div>
            <Card title="Calidad de los tags">
              <div className="flex flex-wrap gap-2">
                {(Object.keys(QUALITY) as Quality[]).map((q) => (
                  <Badge key={q} tone={QUALITY[q].tone}>{`${QUALITY[q].label}: ${data.tags_by_quality[q] ?? 0}`}</Badge>
                ))}
              </div>
            </Card>
            <Card title="Dispositivos">
              <StateView empty={data.devices.length === 0} emptyText="Aún no hay dispositivos.">
                <Table head={["Dispositivo", "Estado", "Reconexiones", "Último error"]}>
                  {data.devices.map((d) => (
                    <tr key={d.id}>
                      <td className="px-3 py-2 font-medium">{d.code}</td>
                      <td className="px-3 py-2"><Badge tone={DEVICE_STATE[d.state]?.tone ?? "neutral"}>{DEVICE_STATE[d.state]?.label ?? d.state}</Badge></td>
                      <td className="px-3 py-2">{d.reconnects}</td>
                      <td className="px-3 py-2 text-muted">{d.last_error ?? "—"}</td>
                    </tr>
                  ))}
                </Table>
              </StateView>
            </Card>
            <Card title="Latencia del ciclo de lectura">
              <StateView empty={data.groups.length === 0} emptyText="No hay grupos de lectura activos.">
                <Table head={["Dispositivo", "Intervalo", "Tags", "Ciclos", "Retrasos", "p50", "p95"]}>
                  {data.groups.map((g) => (
                    <tr key={`${g.device_code}-${g.interval_ms}`}>
                      <td className="px-3 py-2 font-medium">{g.device_code}</td>
                      <td className="px-3 py-2">{g.interval_ms} ms</td>
                      <td className="px-3 py-2">{g.tags}</td>
                      <td className="px-3 py-2">{g.cycles}</td>
                      <td className="px-3 py-2">{g.overruns}</td>
                      <td className="px-3 py-2">{g.p50_ms ?? "—"} ms</td>
                      <td className="px-3 py-2">{g.p95_ms ?? "—"} ms</td>
                    </tr>
                  ))}
                </Table>
              </StateView>
            </Card>
          </div>
        )}
      </StateView>
    </>
  );
}

function Kpi({ label, value, tone }: { label: string; value: string; tone?: "success" | "danger" }) {
  return (
    <div className="rounded-xl border border-line bg-card p-4">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">{label}</p>
      <p className={`mt-1 text-2xl font-bold ${tone === "success" ? "text-success" : tone === "danger" ? "text-danger" : "text-heading"}`}>{value}</p>
    </div>
  );
}
