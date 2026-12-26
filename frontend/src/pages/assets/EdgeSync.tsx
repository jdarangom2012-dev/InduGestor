import { useState } from "react";
import { KeyRound, Scale, ShieldOff } from "lucide-react";
import { api } from "../../api/client";
import type { Page } from "../../api/assets";
import { formatDateTime } from "../../api/security";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, TextArea } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { fieldError, useCaps } from "../catalog/common";
import { ListSection, NoAccess, listParams, rowButton } from "../security/common";
import { AssetsLayout, PlantSelect, RecordForm, useNotice, usePlant } from "./common";

type Token = { prefix: string; created_at: string; created_by: { display_name?: string } | null; last_used_at: string | null };
type SyncNode = {
  id: string;
  code: string;
  name: string;
  lifecycle_status: string;
  token: Token | null;
  last_batch_at: string | null;
  seconds_since_last_batch: number | null;
  acked_sequence: number;
  max_sequence: number;
  gap: number;
  events_received: number;
  duplicates_received: number;
  node_version: string;
  open_conflicts: number;
  capabilities: { view: boolean; manage_tokens: boolean; resolve_conflicts: boolean };
};
type EdgeEvent = { id: string; node: { code: string }; sequence: number; type: string; payload: Record<string, unknown>; checksum: string; occurred_at: string; received_at: string };
type Conflict = {
  id: string;
  node: { id: string; code: string };
  kind: string;
  kind_label: string;
  sequence: number;
  idempotency_id: string;
  type: string;
  payload: Record<string, unknown>;
  checksum: string;
  existing: EdgeEvent | null;
  status: "open" | "accepted" | "discarded";
  reason: string;
  resolved_at: string | null;
  created_at: string;
};

const STATUS_LABEL: Record<Conflict["status"], string> = { open: "Abierto", accepted: "Aceptado", discarded: "Descartado" };
/** Un nodo sin lotes en 5 minutos se marca como atrasado: el nodo envía cada pocos segundos. */
const STALE_S = 300;

function lastSeen(node: SyncNode) {
  if (!node.last_batch_at) return <StatusBadge tone="neutral">Sin conexión aún</StatusBadge>;
  const late = (node.seconds_since_last_batch ?? 0) > STALE_S;
  return (
    <span className="flex flex-col">
      <StatusBadge tone={late ? "warning" : "success"}>{late ? "Atrasado" : "Al día"}</StatusBadge>
      <span className="mt-1 text-xs text-muted">{formatDateTime(node.last_batch_at)}</span>
    </span>
  );
}

/** Estado de envío de cada nodo HMI Lite al MES: acuse, atraso, eventos, conflictos y token. */
export function EdgeSync({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const [issued, setIssued] = useState<{ node: SyncNode; token: string } | null>(null);
  const [revoking, setRevoking] = useState<SyncNode | null>(null);
  const [resolving, setResolving] = useState<Conflict | null>(null);
  const paging = listParams(params, "code");
  const enabled = caps.view_edge_sync && plant.id;
  const nodes = useApi<Page<SyncNode>>(enabled ? `/edge/sync/?plant=${plant.id}&page=${paging.page}` : null, plant.version + tick);
  const conflicts = useApi<Page<Conflict>>(enabled ? `/edge/conflicts/?plant=${plant.id}&status=open&page_size=50` : null, plant.version + tick);
  const events = useApi<Page<EdgeEvent>>(enabled ? `/edge/events/?plant=${plant.id}&page_size=20` : null, plant.version + tick);
  const layout = { route: "/recursos/sincronizacion", title: "Sincronización edge", params } as const;
  if (!caps.view_edge_sync) return <AssetsLayout {...layout} description="Recursos industriales."><NoAccess /></AssetsLayout>;

  const issue = async (node: SyncNode) => {
    const body = await api<{ token: string }>(`/edge/nodes/${node.id}/token/`, { method: "POST" });
    setIssued({ node, token: body.token });
    done(`Token del nodo ${node.code} generado.`);
  };
  const columns: Column<SyncNode>[] = [
    { key: "code", label: "Nodo", render: (n) => <span><span className="font-technical">{n.code}</span><span className="block text-xs text-muted">{n.name}</span></span> },
    { key: "seen", label: "Último envío", render: lastSeen },
    { key: "ack", label: "Acuse", render: (n) => <span className="font-technical">{n.acked_sequence}{n.gap > 0 && <span className="block text-xs text-warning-text">{n.gap} por encima del acuse</span>}</span> },
    { key: "events", label: "Eventos", render: (n) => <span>{n.events_received.toLocaleString("es-CO")}<span className="block text-xs text-muted">{n.duplicates_received} duplicados ignorados</span></span> },
    { key: "conflicts", label: "Conflictos", render: (n) => (n.open_conflicts ? <StatusBadge tone="danger">{n.open_conflicts === 1 ? "1 abierto" : `${n.open_conflicts} abiertos`}</StatusBadge> : <span className="text-muted">—</span>) },
    { key: "token", label: "Token", render: (n) => (n.token ? <span><span className="font-technical">{n.token.prefix}…</span><span className="block text-xs text-muted">{n.token.last_used_at ? `Usado ${formatDateTime(n.token.last_used_at)}` : "Sin usar"}</span></span> : <span className="text-muted">Sin token</span>) },
  ];
  return (
    <AssetsLayout
      {...layout}
      description="Lo que cada nodo HMI Lite entregó al MES. El MES no envía órdenes a los equipos ni guarda direcciones de red."
      context={plant.label}
    >
      {notice}
      <div className="mb-4 flex flex-wrap items-end gap-3"><PlantSelect value={plant.id} plants={plant.plants} /></div>
      {!plant.id ? plant.ready && <StateView state="empty" description="No tienes plantas en tu alcance." /> : (
        <div className="space-y-6">
          <ListSection
            label="Nodos edge"
            state={nodes}
            columns={columns}
            rowKey={(n) => n.id}
            filtered={false}
            emptyText="Aún no hay nodos edge en esta planta. Regístralos en «Nodos edge»."
            actions={(n) => n.capabilities.manage_tokens ? (
              <span className="flex justify-end gap-1">
                <button type="button" className={rowButton} onClick={() => void issue(n)} aria-label={`${n.token ? "Rotar" : "Generar"} token de ${n.code}`}><KeyRound size={15} aria-hidden="true" />{n.token ? "Rotar token" : "Generar token"}</button>
                {n.token && <button type="button" className={rowButton} onClick={() => setRevoking(n)} aria-label={`Revocar token de ${n.code}`}><ShieldOff size={15} aria-hidden="true" />Revocar</button>}
              </span>
            ) : null}
          />
          <section aria-label="Conflictos abiertos" className="rounded-2xl border border-line bg-card p-5 shadow-sm">
            <h2 className="text-lg font-semibold text-heading">Conflictos abiertos</h2>
            <p className="mt-1 text-sm text-muted">Un evento que llega con el mismo identificador y otro contenido, o con una secuencia ya usada, nunca se resuelve solo.</p>
            {conflicts.error && <ApiErrorView error={conflicts.error} onRetry={conflicts.reload} compact />}
            {conflicts.data && conflicts.data.count === 0 && <p className="mt-3 text-sm text-muted">No hay conflictos abiertos.</p>}
            <ul className="mt-3 divide-y divide-line">
              {conflicts.data?.results.map((c) => (
                <li key={c.id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
                  <span>
                    <span className="font-technical">{c.node.code} · #{c.sequence}</span> <span className="text-sm">{c.kind_label}</span>
                    <span className="block text-xs text-muted">{c.type} · detectado {formatDateTime(c.created_at)}</span>
                  </span>
                  <button type="button" className={rowButton} onClick={() => setResolving(c)}><Scale size={15} aria-hidden="true" />{caps.resolve_edge_conflicts ? "Revisar y resolver" : "Ver"}</button>
                </li>
              ))}
            </ul>
          </section>
          <section aria-label="Últimos eventos recibidos" className="rounded-2xl border border-line bg-card p-5 shadow-sm">
            <h2 className="text-lg font-semibold text-heading">Últimos eventos recibidos</h2>
            {events.error && <ApiErrorView error={events.error} onRetry={events.reload} compact />}
            {events.data && events.data.count === 0 && <p className="mt-3 text-sm text-muted">Todavía no llegan eventos.</p>}
            <ul className="mt-3 divide-y divide-line text-sm">
              {events.data?.results.map((e) => (
                <li key={e.id} className="flex flex-wrap justify-between gap-2 py-2">
                  <span><span className="font-technical">{e.node.code} · #{e.sequence}</span> {e.type}</span>
                  <span className="text-xs text-muted">{formatDateTime(e.received_at)}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
      {issued && <TokenModal node={issued.node} token={issued.token} onClose={() => setIssued(null)} />}
      {revoking && (
        <ConfirmDialog
          title={`Revocar el token de ${revoking.code}`}
          message="El nodo deja de enviar eventos hasta que configures un token nuevo. Su cola local se conserva y se envía después."
          confirmLabel="Revocar token"
          destructive
          onConfirm={async () => { await api(`/edge/nodes/${revoking.id}/token/revoke/`, { method: "POST" }); setRevoking(null); done(`Token de ${revoking.code} revocado.`); }}
          onClose={() => setRevoking(null)}
        />
      )}
      {resolving && <ResolveForm conflict={resolving} canResolve={caps.resolve_edge_conflicts} onClose={() => setResolving(null)} onSaved={() => { setResolving(null); done("Conflicto resuelto."); }} />}
    </AssetsLayout>
  );
}

function TokenModal({ node, token, onClose }: { node: SyncNode; token: string; onClose: () => void }) {
  return (
    <Modal title={`Token de ${node.code}`} description="Se muestra una sola vez." onClose={onClose}>
      <div className="space-y-4 px-5 py-5 sm:px-6">
        <p className="rounded-xl border border-line bg-surface px-4 py-3 text-sm font-semibold">Cópialo ahora. El MES solo guarda su huella: si lo pierdes, genera otro.</p>
        <p className="text-sm">En el equipo del nodo, guárdalo en la variable de entorno <span className="font-technical">HMI_MES_TOKEN</span> junto con la dirección del MES en <span className="font-technical">HMI_MES_URL</span>. No lo escribas en archivos del proyecto ni lo envíes por chat.</p>
        <p className="select-all break-all rounded-xl border border-line bg-surface px-4 py-3 font-technical text-sm" data-testid="edge-token">{token}</p>
        <div className="flex justify-end"><Button type="button" onClick={onClose}>Listo</Button></div>
      </div>
    </Modal>
  );
}

function Json({ value }: { value: unknown }) {
  return <pre className="max-h-64 overflow-auto rounded-xl border border-line bg-surface p-3 text-xs">{JSON.stringify(value, null, 2)}</pre>;
}

function ResolveForm({ conflict, canResolve, onClose, onSaved }: { conflict: Conflict; canResolve: boolean; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({ decision: "discard", reason: "" });
  const compare = (
    <div className="grid gap-4 sm:grid-cols-2">
      <div><h3 className="mb-1 text-sm font-semibold">Guardado en el MES</h3>{conflict.existing ? <Json value={conflict.existing.payload} /> : <p className="text-sm text-muted">El evento guardado ya salió por retención.</p>}</div>
      <div><h3 className="mb-1 text-sm font-semibold">Recibido ahora</h3><Json value={conflict.payload} /></div>
    </div>
  );
  if (!canResolve) {
    return (
      <Modal title={`Conflicto ${conflict.node.code} · #${conflict.sequence}`} description={conflict.kind_label} onClose={onClose}>
        <div className="space-y-4 px-5 py-5 sm:px-6">{compare}<p className="text-sm text-muted">Pide a quien administra la planta que lo resuelva.</p></div>
      </Modal>
    );
  }
  return (
    <RecordForm
      title={`Conflicto ${conflict.node.code} · #${conflict.sequence}`}
      description={conflict.kind_label}
      submitLabel="Resolver"
      onClose={onClose}
      onSubmit={async () => {
        await api(`/edge/conflicts/${conflict.id}/resolve/`, { method: "POST", body: form });
        onSaved();
      }}
    >
      {(f) => (
        <FormSection title="Comparar y decidir" description="Aceptar registra la versión recibida como válida junto a la guardada; descartar la ignora. Queda auditado.">
          <div className="sm:col-span-6">{compare}</div>
          <Field label="Decisión" required error={fieldError(f, "decision")}>{({ id }) => (
            <Select id={id} value={form.decision} onChange={(event) => setForm((s) => ({ ...s, decision: event.target.value }))}>
              <option value="discard">Descartar la versión recibida</option>
              <option value="accept">Aceptar la versión recibida</option>
            </Select>
          )}</Field>
          <Field label="Motivo" required span={6} error={fieldError(f, "reason")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.reason} onChange={(event) => setForm((s) => ({ ...s, reason: event.target.value }))} invalid={invalid} maxLength={500} aria-describedby={describedBy} />}</Field>
          <p className="text-xs text-muted sm:col-span-6">Estado actual: {STATUS_LABEL[conflict.status]}</p>
        </FormSection>
      )}
    </RecordForm>
  );
}
