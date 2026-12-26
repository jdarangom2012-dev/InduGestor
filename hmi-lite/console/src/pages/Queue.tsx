import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { useSession } from "../App";
import { api, type ApiError, type Page, type SyncState } from "../api";
import { Badge, Button, Card, PageHeader, Pager, StateView, Table, useParams, useQuery } from "../ui";

interface Event {
  sequence: number;
  idempotency_id: string;
  type: string;
  payload: Record<string, unknown>;
  state: "pending" | "sent" | "failed";
  retries: number;
  created_at: string;
  delivered_at: string | null;
  last_error: string | null;
}

const TYPES: Record<string, string> = {
  "alarm.event": "Alarma",
  "command.result": "Resultado de comando",
  "tag.quality_changed": "Cambio de calidad",
  "device.health_changed": "Salud del dispositivo",
  "config.changed": "Cambio de configuración",
};

const PROBLEM: Record<string, string> = {
  not_configured: "Falta configurar HMI_MES_URL y HMI_MES_TOKEN en el equipo del nodo.",
  token_missing: "Falta la variable de entorno HMI_MES_TOKEN.",
  invalid_url: "HMI_MES_URL no es válida: usa https://servidor sin usuario, consulta ni fragmento.",
  http_only_loopback: "HMI_MES_URL usa http: solo se permite en 127.0.0.1. Usa https.",
};

const time = (iso: string | null) => (iso ? new Date(iso).toLocaleString("es-CO") : "—");

/** Cola local y envío al MES: el nodo guarda todo aunque el MES no responda y lo envía después. */
export function Queue() {
  const me = useSession();
  const [params, setParams] = useParams();
  const page = Number(params.get("page") ?? "1");
  const query = new URLSearchParams({ page: String(page), page_size: "50" });
  for (const key of ["type", "state"]) if (params.get(key)) query.set(key, params.get(key)!);
  const { data, error, loading, reload } = useQuery<Page<Event> & { sync: SyncState }>(`/sync/outbox?${query}`, 3000);
  const [notice, setNotice] = useState<string | null>(null);
  const sync = data?.sync;

  async function retry() {
    try {
      const result = await api<{ requeued: number }>("/sync/retry", { method: "POST", body: { include_failed: true } });
      setNotice(`Reintento pedido. ${result.requeued} eventos fallidos vuelven a la cola.`);
    } catch (exc) {
      setNotice((exc as ApiError).message);
    }
    reload();
  }

  return (
    <>
      <PageHeader title="Cola local y envío al MES" subtitle={sync ? `${sync.pending} eventos pendientes de sincronización` : undefined}
        actions={me.can_configure && <Button icon={RefreshCw} onClick={retry}>Reintentar ahora</Button>} />
      {notice && <p role="status" className="mb-3 rounded-lg bg-info-soft p-3 text-sm text-info">{notice}</p>}
      {sync && (
        <Card title="Envío al MES">
          {!sync.configured && <p className="mb-3 rounded-lg bg-warning-soft p-3 text-sm text-warning">{PROBLEM[sync.problem ?? ""] ?? sync.problem} Los eventos siguen guardándose en el nodo.</p>}
          <dl className="grid gap-3 text-sm sm:grid-cols-4">
            <div><dt className="text-muted">Acuse del MES</dt><dd className="font-technical text-lg">{sync.acked_sequence} / {sync.last_sequence}</dd></div>
            <div><dt className="text-muted">Pendientes</dt><dd className="text-lg">{sync.pending}</dd></div>
            <div><dt className="text-muted">Entregados</dt><dd className="text-lg">{sync.delivered}</dd></div>
            <div><dt className="text-muted">Fallidos</dt><dd className="text-lg">{sync.failed}</dd></div>
            <div><dt className="text-muted">Último envío correcto</dt><dd>{time(sync.last_success_at)}</dd></div>
            <div><dt className="text-muted">Pendiente más antiguo</dt><dd>{time(sync.oldest_pending_at)}</dd></div>
            <div><dt className="text-muted">Próximo intento</dt><dd>{time(sync.next_attempt_at)}</dd></div>
            <div><dt className="text-muted">Fallos seguidos</dt><dd>{sync.consecutive_failures}</dd></div>
          </dl>
          {sync.last_error && <p className="mt-3 text-sm text-danger">Último error: {sync.last_error}</p>}
        </Card>
      )}
      <Card actions={
        <span className="flex flex-wrap gap-2">
          <select aria-label="Filtrar por tipo" className="ig-control rounded-lg border border-line-strong bg-card px-3"
            value={params.get("type") ?? ""} onChange={(e) => setParams({ type: e.target.value, page: null })}>
            <option value="">Todos los tipos</option>
            {Object.entries(TYPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
          <select aria-label="Filtrar por estado" className="ig-control rounded-lg border border-line-strong bg-card px-3"
            value={params.get("state") ?? ""} onChange={(e) => setParams({ state: e.target.value, page: null })}>
            <option value="">Todos los estados</option>
            <option value="pending">Pendiente</option>
            <option value="sent">Entregado</option>
            <option value="failed">Fallido</option>
          </select>
        </span>
      }>
        <StateView loading={loading} error={error} empty={!data || data.results.length === 0} emptyText="La cola está vacía.">
          {data && (
            <>
              <Table head={["#", "Hora", "Tipo", "Detalle", "Estado", "Entregado"]}>
                {data.results.map((e) => (
                  <tr key={e.idempotency_id}>
                    <td className="px-3 py-2 font-technical text-xs text-muted">{e.sequence}</td>
                    <td className="px-3 py-2 text-muted">{time(e.created_at)}</td>
                    <td className="px-3 py-2">{TYPES[e.type] ?? e.type}</td>
                    <td className="px-3 py-2 font-technical text-xs">{Object.entries(e.payload).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join(" · ")}</td>
                    <td className="px-3 py-2">
                      <Badge tone={e.state === "pending" ? "warning" : e.state === "sent" ? "success" : "danger"}>{e.state === "pending" ? "Pendiente" : e.state === "sent" ? "Entregado" : "Fallido"}</Badge>
                      {e.last_error && <span className="block text-xs text-danger">{e.last_error}</span>}
                    </td>
                    <td className="px-3 py-2 text-xs text-muted">{time(e.delivered_at)}</td>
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
