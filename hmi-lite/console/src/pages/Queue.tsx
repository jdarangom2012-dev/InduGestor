import { Info } from "lucide-react";
import type { Page } from "../api";
import { Badge, Card, PageHeader, Pager, StateView, Table, useParams, useQuery } from "../ui";

interface Event {
  idempotency_id: string;
  type: string;
  payload: Record<string, unknown>;
  state: "pending" | "sent" | "failed";
  retries: number;
  created_at: string;
}

const TYPES: Record<string, string> = {
  "tag.quality_changed": "Cambio de calidad",
  "device.health_changed": "Salud del dispositivo",
  "config.changed": "Cambio de configuración",
};

export function Queue() {
  const [params, setParams] = useParams();
  const page = Number(params.get("page") ?? "1");
  const query = new URLSearchParams({ page: String(page), page_size: "50" });
  if (params.get("type")) query.set("type", params.get("type")!);
  const { data, error, loading } = useQuery<Page<Event> & { pending: number }>(`/events?${query}`, 3000);
  return (
    <>
      <PageHeader title="Cola local" subtitle={data ? `${data.pending} eventos pendientes de sincronización` : undefined} />
      <p className="mb-4 flex items-center gap-2 rounded-lg bg-info-soft p-3 text-sm text-info">
        <Info size={16} aria-hidden="true" /> Los eventos se guardan en el nodo aunque el MES esté desconectado. El envío al MES llega en el Sprint 14.
      </p>
      <Card actions={
        <select aria-label="Filtrar por tipo" className="ig-control rounded-lg border border-line-strong bg-card px-3"
          value={params.get("type") ?? ""} onChange={(e) => setParams({ type: e.target.value })}>
          <option value="">Todos los tipos</option>
          {Object.entries(TYPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      }>
        <StateView loading={loading} error={error} empty={!data || data.results.length === 0} emptyText="La cola está vacía.">
          {data && (
            <>
              <Table head={["Hora", "Tipo", "Detalle", "Estado", "Identificador"]}>
                {data.results.map((e) => (
                  <tr key={e.idempotency_id}>
                    <td className="px-3 py-2 text-muted">{new Date(e.created_at).toLocaleString("es-CO")}</td>
                    <td className="px-3 py-2">{TYPES[e.type] ?? e.type}</td>
                    <td className="px-3 py-2 font-technical text-xs">{Object.entries(e.payload).map(([k, v]) => `${k}: ${String(v)}`).join(" · ")}</td>
                    <td className="px-3 py-2"><Badge tone={e.state === "pending" ? "warning" : e.state === "sent" ? "success" : "danger"}>{e.state === "pending" ? "Pendiente" : e.state === "sent" ? "Enviado" : "Fallido"}</Badge></td>
                    <td className="px-3 py-2 font-technical text-xs text-muted">{e.idempotency_id.slice(0, 8)}</td>
                  </tr>
                ))}
              </Table>
              <Pager count={data.count} page={page} size={50} onPage={(p) => setParams({ page: String(p) })} />
            </>
          )}
        </StateView>
      </Card>
    </>
  );
}
