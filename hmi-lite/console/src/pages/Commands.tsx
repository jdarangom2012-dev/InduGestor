import { Check, Send, X } from "lucide-react";
import { useState } from "react";
import { useSession } from "../App";
import {
  COMMAND_ROLE,
  COMMAND_STATUS,
  RISK,
  api,
  commandReason,
  formatValue,
  type ApiError,
  type Command,
  type CommandStatus,
  type Page,
  type WritableTag,
} from "../api";
import { CommandDialog, limits } from "../hmi/CommandDialog";
import { Badge, Button, Card, PageHeader, Pager, StateView, Table, inputClass, useParams, useQuery } from "../ui";

const time = (iso: string | null) => (iso ? new Date(iso).toLocaleString("es-CO") : "—");

/** Comandos locales: pedir, aprobar los de riesgo alto y revisar el historial con su resultado. */
export function Commands() {
  const me = useSession();
  const [params, setParams] = useParams();
  const page = Number(params.get("page") ?? "1");
  const tags = useQuery<{ results: WritableTag[] }>("/writable-tags", 5000);
  const pending = useQuery<Page<Command>>("/commands?status=pending_approval&page_size=50", 3000);
  const query = new URLSearchParams({ page: String(page), page_size: "25" });
  if (params.get("status")) query.set("status", params.get("status")!);
  const history = useQuery<Page<Command>>(`/commands?${query}`, 3000);
  const [dialog, setDialog] = useState<WritableTag | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function act(command: Command, action: "approve" | "cancel") {
    setError(null);
    try {
      await api(`/commands/${command.id}/${action}`, { method: "POST", body: action === "cancel" ? {} : undefined });
    } catch (exc) {
      setError((exc as ApiError).message);
    }
    pending.reload();
    history.reload();
    tags.reload();
  }

  return (
    <>
      <PageHeader title="Comandos" subtitle="Escritura desde este nodo hacia el equipo. El MES nunca envía comandos." />
      {error && <p role="alert" className="mb-3 rounded-lg bg-danger-soft p-3 text-sm text-danger">{error}</p>}
      {pending.data && pending.data.count > 0 && (
        <Card title={`Esperan aprobación (${pending.data.count})`}>
          <Table head={["Tag", "Valor", "Pidió", "Vence", "Acciones"]}>
            {pending.data.results.map((c) => (
              <tr key={c.id}>
                <td className="px-3 py-2 font-medium">{c.tag_code}</td>
                <td className="px-3 py-2">{formatValue(c.value, c.unit)}</td>
                <td className="px-3 py-2">{c.requested_by}</td>
                <td className="px-3 py-2 text-muted">{time(c.expires_at)}</td>
                <td className="px-3 py-2">
                  <span className="flex flex-wrap gap-1">
                    {c.can_approve && <Button variant="primary" icon={Check} onClick={() => act(c, "approve")} aria-label={`Aprobar ${c.tag_code}`}>Aprobar</Button>}
                    {c.can_cancel && <Button icon={X} onClick={() => act(c, "cancel")} aria-label={`${c.requested_by === me.username ? "Cancelar" : "Rechazar"} ${c.tag_code}`}>{c.requested_by === me.username ? "Cancelar" : "Rechazar"}</Button>}
                    {!c.can_approve && c.requested_by === me.username && <span className="text-xs text-muted">Otra persona debe aprobarlo.</span>}
                  </span>
                </td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
      <Card title="Tags que admiten escritura">
        <StateView loading={tags.loading} error={tags.error} empty={!tags.data || tags.data.results.length === 0}
          emptyText="Ningún tag tiene una política de escritura publicada. Ingeniería la publica en «Políticas de escritura».">
          {tags.data && (
            <Table head={["Tag", "Riesgo", "Límites", "Roles", "Estado", ""]}>
              {tags.data.results.map((t) => (
                <tr key={t.tag_id}>
                  <td className="px-3 py-2"><span className="font-medium">{t.tag_code}</span><span className="block text-xs text-muted">{t.tag_name}</span></td>
                  <td className="px-3 py-2"><Badge tone={RISK[t.risk].tone}>{RISK[t.risk].label}</Badge></td>
                  <td className="px-3 py-2 text-xs">{limits(t) || "—"}</td>
                  <td className="px-3 py-2 text-xs">{t.allowed_roles.map((r) => COMMAND_ROLE[r]).join(", ")}</td>
                  <td className="px-3 py-2 text-xs">{t.in_flight ? "Comando en curso" : t.cooldown_left_s > 0 ? `Espera ${t.cooldown_left_s} s` : "Disponible"}</td>
                  <td className="px-3 py-2">
                    {me.can_command && (
                      <Button icon={Send} disabled={!t.can_request || !!t.in_flight} onClick={() => setDialog(t)} aria-label={`Escribir ${t.tag_code}`}
                        title={t.can_request ? undefined : "Tu rol no está en la política o el dispositivo está deshabilitado"}>Escribir</Button>
                    )}
                  </td>
                </tr>
              ))}
            </Table>
          )}
        </StateView>
      </Card>
      <Card title="Historial" actions={
        <select aria-label="Filtrar por estado" className={`${inputClass} max-w-56`} value={params.get("status") ?? ""} onChange={(e) => setParams({ status: e.target.value, page: null })}>
          <option value="">Todos los estados</option>
          {(Object.keys(COMMAND_STATUS) as CommandStatus[]).map((s) => <option key={s} value={s}>{COMMAND_STATUS[s].label}</option>)}
        </select>
      }>
        <StateView loading={history.loading} error={history.error} empty={!history.data || history.data.results.length === 0} emptyText="Todavía no hay comandos.">
          {history.data && (
            <>
              <Table head={["Hora", "Tag", "Valor", "Resultado", "Leído", "Pidió / aprobó", "Detalle"]}>
                {history.data.results.map((c) => (
                  <tr key={c.id}>
                    <td className="px-3 py-2 text-muted">{time(c.requested_at)}</td>
                    <td className="px-3 py-2 font-medium">{c.tag_code} <span className="text-xs text-muted">v{c.policy_number}</span></td>
                    <td className="px-3 py-2">{formatValue(c.value, c.unit)}</td>
                    <td className="px-3 py-2"><Badge tone={COMMAND_STATUS[c.status].tone}>{COMMAND_STATUS[c.status].label}</Badge></td>
                    <td className="px-3 py-2">{c.read_back === null ? "—" : formatValue(c.read_back, c.unit)}</td>
                    <td className="px-3 py-2 text-xs">{c.requested_by}{c.approved_by ? ` / ${c.approved_by}` : ""}</td>
                    <td className="px-3 py-2 text-xs text-muted">{commandReason(c.reason)}</td>
                  </tr>
                ))}
              </Table>
              <Pager count={history.data.count} page={page} size={25} onPage={(p) => setParams({ page: String(p) })} />
            </>
          )}
        </StateView>
      </Card>
      {dialog && <CommandDialog tag={dialog} onClose={() => { setDialog(null); tags.reload(); history.reload(); pending.reload(); }} />}
    </>
  );
}
