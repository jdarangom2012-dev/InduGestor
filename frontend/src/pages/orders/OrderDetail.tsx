import { useState } from "react";
import { Ban, CalendarClock, CheckCheck, CirclePause, CirclePlay, ClipboardCheck, Pencil, Rocket, Split } from "lucide-react";
import { api } from "../../api/client";
import {
  DEVIATION_LABEL, INTEGRATION_PENDING, ORDER_STATUS_LABEL, ORIGIN_LABEL, type Difference, type HistoryItem, type OrderDetail as Detail, type OutboxMessage, type OrderStatus, type Page, type Requirement,
} from "../../api/orders";
import { formatDateTime, isoToLocal, localToIso } from "../../api/security";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Field, FormSection, Select, TextArea, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { Facts, Picker, RecordForm, toApiError, useNotice } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { formatQty } from "../recipes/common";
import { NoAccess } from "../security/common";
import { IntegrationBadge, OrderStatusBadge, OrdersLayout, formatRange } from "./common";
import { EditOrder } from "./OrderForm";

type Simple = { name: string; label: string; message: string; reason: boolean; destructive?: boolean };
const SIMPLE: Record<string, Simple> = {
  validate: { name: "validate", label: "Planificar", message: "Valida la orden y la pasa a planeada. No la libera.", reason: false },
  release: { name: "release", label: "Liberar", message: `Congela el contenido de la orden. Si la línea tiene destino de ejecución se registra un mensaje en la bandeja de salida con el estado «${INTEGRATION_PENDING}». Nada se transmite ni se escribe al PLC.`, reason: false },
  "accept-deviation": { name: "accept-deviation", label: "Aceptar desviación", message: "Acepta que los materiales importados difieren de la receta escalada. Queda auditado con tu usuario y el motivo.", reason: true },
  hold: { name: "hold", label: "Retener", message: "La orden queda retenida. Si tenía un mensaje pendiente de integración, se cancela.", reason: true },
  resume: { name: "resume", label: "Reanudar", message: "La orden vuelve a planeada; para ejecutarla hay que liberarla de nuevo.", reason: true },
  cancel: { name: "cancel", label: "Cancelar orden", message: "La cancelación es definitiva. Un mensaje pendiente de integración también se cancela.", reason: true, destructive: true },
};

/** Detalle de la orden: datos, desviación, materiales, mensaje de ejecución, historial y acciones. */
export function OrderDetailPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const id = params.get("id") ?? "";
  const { tick, done, view: notice } = useNotice();
  const detail = useApi<Detail>(caps.view_orders && id ? `/production-orders/${id}/` : null, tick);
  const [action, setAction] = useState<Simple | null>(null);
  const [dialog, setDialog] = useState<"edit" | "reschedule" | "split" | null>(null);
  const layout = { route: "/ordenes/detalle", title: detail.data ? `Orden ${detail.data.order_no}` : "Orden" } as const;
  if (!caps.view_orders) return <OrdersLayout {...layout} description="Detalle de la orden."><NoAccess /></OrdersLayout>;
  const o = detail.data;
  const can = o?.capabilities;
  return (
    <OrdersLayout
      {...layout}
      description={o ? `${o.plant.name} · ${o.product.code} · ${o.product.name}` : "Detalle de la orden."}
      actions={o && can && (
        <>
          {can.edit && <Button type="button" variant="secondary" onClick={() => setDialog("edit")}><Pencil size={16} aria-hidden="true" />Modificar</Button>}
          {can.validate && <Button type="button" variant="secondary" onClick={() => setAction(SIMPLE.validate)}><ClipboardCheck size={16} aria-hidden="true" />Planificar</Button>}
          {can.accept_deviation && <Button type="button" variant="secondary" onClick={() => setAction(SIMPLE["accept-deviation"])}><CheckCheck size={16} aria-hidden="true" />Aceptar desviación</Button>}
          {can.release && <Button type="button" onClick={() => setAction(SIMPLE.release)}><Rocket size={16} aria-hidden="true" />Liberar</Button>}
          {can.reschedule && <Button type="button" variant="secondary" onClick={() => setDialog("reschedule")}><CalendarClock size={16} aria-hidden="true" />Reprogramar</Button>}
          {can.split && <Button type="button" variant="secondary" onClick={() => setDialog("split")}><Split size={16} aria-hidden="true" />Dividir</Button>}
          {can.hold && <Button type="button" variant="secondary" onClick={() => setAction(SIMPLE.hold)}><CirclePause size={16} aria-hidden="true" />Retener</Button>}
          {can.resume && <Button type="button" variant="secondary" onClick={() => setAction(SIMPLE.resume)}><CirclePlay size={16} aria-hidden="true" />Reanudar</Button>}
          {can.cancel && <Button type="button" variant="ghost" onClick={() => setAction(SIMPLE.cancel)}><Ban size={16} aria-hidden="true" />Cancelar</Button>}
        </>
      )}
    >
      {params.get("nueva") && o && <div className="mb-4"><Alert tone="success">Orden {o.order_no} creada como borrador.</Alert></div>}
      {notice}
      {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} />}
      {!o && !detail.error && <StateView state="loading" />}
      {o && (
        <div className="space-y-6">
          <Facts
            rows={[
              ["Estado", <span className="flex flex-wrap items-center gap-2"><OrderStatusBadge status={o.status} />{o.status_reason && <span className="text-xs text-muted">{o.status_reason}</span>}</span>],
              ["Número", `${o.order_no} (planta ${o.plant.code})`],
              ["Origen", o.origin === "file_import" ? `${ORIGIN_LABEL[o.origin]} · ${o.source_system} ${o.external_no}${o.external_type ? ` (${o.external_type})` : ""}` : ORIGIN_LABEL[o.origin]],
              ["Cantidad", `${formatQty(o.planned_quantity)} ${o.uom.symbol} · producida ${formatQty(o.produced_quantity)}`],
              ["Receta", o.recipe_version ? `${o.recipe_version.recipe_code} v${o.recipe_version.version_no}` : "Sin receta"],
              ["Línea y prioridad", `${o.line?.name ?? "Sin línea"} · prioridad ${o.priority}`],
              ["Programación", formatRange(o.planned_start, o.planned_end)],
              ["Integración", <IntegrationBadge integration={o.integration} />],
              ["Liberada", o.released_at ? `${formatDateTime(o.released_at)} · ${o.released_by}` : "—"],
              ["Creada", `${formatDateTime(o.created_at)} · ${o.created_by || "—"}`],
            ]}
          />
          {o.notes && <p className="text-sm">{o.notes}</p>}
          {o.erp && (o.erp.batch_code || o.erp.planned_cycles || o.erp.recipe_code || o.erp.destination_location) && (
            <Facts rows={[
              ["Lote del ERP", o.erp.batch_code ?? "—"],
              ["Baches del ERP", o.erp.planned_cycles ? String(o.erp.planned_cycles) : "—"],
              ["Receta del ERP", o.erp.recipe_code ?? "—"],
              ["Ubicación de destino", o.erp.destination_location?.code ?? "—"],
            ]} />
          )}
          {(o.inventory_warnings?.length ?? 0) > 0 && (
            <Alert tone="danger">Componentes sin ubicación de proceso en la línea: {o.inventory_warnings?.map((w) => w.material_code).join(", ")}.</Alert>
          )}
          {o.deviation.status !== "none" && <Deviation status={o.deviation.status} differences={o.deviation.differences} reason={o.deviation.reason} by={o.deviation.accepted_by} at={o.deviation.accepted_at} />}
          {o.children.length > 0 && (
            <section aria-labelledby="children"><h2 id="children" className="text-base font-semibold text-heading">Órdenes hijas</h2>
              <ul className="mt-2 flex flex-wrap gap-2">{o.children.map((c) => <li key={c.id}><a className="inline-flex items-center gap-2 rounded-lg border border-line px-3 py-2 text-sm hover:border-accent" href={`#/ordenes/detalle?id=${c.id}`}>{c.order_no} <OrderStatusBadge status={c.status} /></a></li>)}</ul>
            </section>
          )}
          <Requirements id={o.id} version={tick} />
          {o.integration && <ExecutionMessage id={o.id} version={tick} />}
          <History id={o.id} version={tick} />
        </div>
      )}
      {o && action && (
        <ConfirmDialog
          title={`${action.label}: ${o.order_no}`}
          message={action.message}
          confirmLabel={action.label}
          requireReason={action.reason}
          minReason={10}
          destructive={action.destructive}
          onClose={() => setAction(null)}
          onConfirm={async (reason) => {
            await api(`/production-orders/${o.id}/${action.name}/`, { method: "POST", body: action.reason ? { reason } : undefined }).catch(withDetails);
            setAction(null);
            done(`${o.order_no}: ${action.label.toLowerCase()} realizado.`);
          }}
        />
      )}
      {o && dialog === "edit" && <EditOrder order={o} onClose={() => setDialog(null)} onSaved={() => { setDialog(null); done(`${o.order_no} guardada.`); }} />}
      {o && dialog === "reschedule" && <Reschedule order={o} onClose={() => setDialog(null)} onSaved={() => { setDialog(null); done(`${o.order_no} reprogramada.`); }} />}
      {o && dialog === "split" && <SplitOrder order={o} onClose={() => setDialog(null)} onSaved={(n) => { setDialog(null); done(`${o.order_no} dividida en ${n} órdenes nuevas.`); }} />}
    </OrdersLayout>
  );
}

/** Añade al mensaje los motivos por campo (p. ej. qué falta para liberar). */
function withDetails(reason: unknown): never {
  const error = toApiError(reason);
  if (error.fields.reason) throw error;
  const details = [...new Set(Object.values(error.fields).flat())];
  throw Object.assign(error, { message: [error.message, ...details].join(" ") });
}

function Deviation({ status, differences, reason, by, at }: { status: Detail["deviation_status"]; differences: Difference[]; reason: string; by: string; at: string | null }) {
  return (
    <section aria-labelledby="deviation" className="rounded-2xl border border-line p-4">
      <h2 id="deviation" className="text-base font-semibold text-heading">{DEVIATION_LABEL[status]}</h2>
      <p className="mt-1 text-sm text-muted">{status === "pending" ? "Los materiales importados no coinciden con la receta escalada. Liberar exige aceptar la desviación con motivo." : `Aceptada por ${by} el ${formatDateTime(at)}: ${reason}`}</p>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[32rem] text-left text-sm">
          <caption className="sr-only">Diferencias por material</caption>
          <thead className="text-xs text-muted"><tr><th scope="col" className="py-2">Material</th><th scope="col">Receta</th><th scope="col">Importado</th><th scope="col">Diferencia</th></tr></thead>
          <tbody>{differences.map((d) => <tr key={d.material} className="border-t border-line"><td className="py-2 font-technical">{d.material_code}</td><td>{formatQty(d.expected)} {d.uom}</td><td>{formatQty(d.received)} {d.uom}</td><td>{formatQty(d.difference)} {d.uom}</td></tr>)}</tbody>
        </table>
      </div>
    </section>
  );
}

function Requirements({ id, version }: { id: string; version: number }) {
  const state = useApi<{ source: "imported" | "recipe"; results: Requirement[] }>(`/production-orders/${id}/requirements/`, version);
  return (
    <section aria-labelledby="requirements">
      <h2 id="requirements" className="text-base font-semibold text-heading">Materiales requeridos</h2>
      {state.error && <ApiErrorView error={state.error} onRetry={state.reload} compact />}
      {state.data && <p className="text-sm text-muted">{state.data.source === "imported" ? "Recibidos del ERP; la receta no los reemplaza." : "Calculados con la receta escalada a la cantidad planeada."}</p>}
      {state.data && state.data.results.length === 0 && <p className="mt-2 text-sm text-muted">Sin materiales: enlaza una receta aprobada.</p>}
      {state.data && state.data.results.length > 0 && (
        <div className="mt-2 overflow-x-auto rounded-2xl border border-line">
          <table className="w-full min-w-[36rem] text-left text-sm">
            <caption className="sr-only">Materiales requeridos</caption>
            <thead className="bg-subtle text-xs text-muted"><tr><th scope="col" className="px-4 py-2">#</th><th scope="col">Material</th><th scope="col">Cantidad</th><th scope="col">Lote previsto · fase</th><th scope="col">Referencia externa</th></tr></thead>
            <tbody>{state.data.results.map((r) => (
              <tr key={r.line_no} className="border-t border-line"><td className="px-4 py-2">{r.position || r.line_no}</td><td>{r.material.code} · {r.material.name}</td><td>{formatQty(r.quantity)} {r.uom.symbol}</td><td className="font-technical text-xs">{[r.planned_lot, r.phase ? `fase ${r.phase}` : null, r.location?.code].filter(Boolean).join(" · ") || "—"}</td><td className="font-technical text-xs">{r.external_code || "—"}{r.source_row ? ` (fila ${r.source_row})` : ""}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function ExecutionMessage({ id, version }: { id: string; version: number }) {
  const [open, setOpen] = useState(false);
  const state = useApi<OutboxMessage>(open ? `/production-orders/${id}/execution-message/` : null, version);
  return (
    <section aria-labelledby="execution" className="rounded-2xl border border-line p-4">
      <h2 id="execution" className="text-base font-semibold text-heading">Mensaje de ejecución</h2>
      <p className="mt-1 text-sm text-muted">Contrato canónico registrado al liberar. Solo informativo: no existe botón ni proceso que lo transmita o escriba al PLC en este sprint.</p>
      <Button type="button" variant="ghost" aria-expanded={open} onClick={() => setOpen((v) => !v)}>{open ? "Ocultar contenido" : "Ver contenido"}</Button>
      {open && state.error && <ApiErrorView error={state.error} compact />}
      {open && state.data && (
        <div className="mt-2 space-y-2 text-sm">
          <p><strong>{state.data.status_label}</strong> · contrato {state.data.contract_version} · destino {state.data.target} · SHA-256 <span className="font-technical break-all">{state.data.payload_sha256}</span></p>
          <pre className="max-h-80 overflow-auto rounded-xl bg-subtle p-3 text-xs">{JSON.stringify(state.data.payload, null, 2)}</pre>
        </div>
      )}
    </section>
  );
}

/** Acciones que registra el servidor en el historial de la orden. */
const ACTION_LABEL: Record<string, string> = {
  created: "Creada", updated: "Modificada", validated: "Planeada", released: "Liberada", held: "Retenida", resumed: "Reanudada",
  cancelled: "Cancelada", rescheduled: "Reprogramada", split: "Dividida", created_by_split: "Creada al dividir otra orden",
  deviation_accepted: "Desviación aceptada", imported: "Importada", reimported: "Actualizada por importación",
  integration_received: "Recibida por integración", integration_updated: "Actualizada por integración",
  run_started: "Ejecución iniciada", held_by_abort: "Retenida al abortar la ejecución", completed: "Terminada",
};
const statusLabel = (status: string) => ORDER_STATUS_LABEL[status as OrderStatus] ?? status;

function History({ id, version }: { id: string; version: number }) {
  const state = useApi<Page<HistoryItem>>(`/production-orders/${id}/history/?page_size=50`, version);
  return (
    <section aria-labelledby="history">
      <h2 id="history" className="text-base font-semibold text-heading">Historial</h2>
      {state.error && <ApiErrorView error={state.error} onRetry={state.reload} compact />}
      <ol className="mt-2 space-y-2">
        {state.data?.results.map((h) => (
          <li key={h.id} className="rounded-xl border border-line px-4 py-3 text-sm">
            <div className="flex flex-wrap justify-between gap-2"><strong>{ACTION_LABEL[h.action] ?? h.action}</strong><span className="text-muted">{formatDateTime(h.created_at)} · {h.actor || "Sistema"}</span></div>
            {(h.from_status || h.to_status) && <p className="text-muted">{h.from_status ? `${statusLabel(h.from_status)} → ${statusLabel(h.to_status)}` : statusLabel(h.to_status)}</p>}
            {h.reason && <p>Motivo: {h.reason}</p>}
          </li>
        ))}
      </ol>
    </section>
  );
}

function Reschedule({ order, onClose, onSaved }: { order: Detail; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({ planned_start: isoToLocal(order.planned_start), planned_end: isoToLocal(order.planned_end), line: order.line?.id ?? "", priority: String(order.priority), reason: "" });
  const set = (c: Partial<typeof form>) => setForm((v) => ({ ...v, ...c }));
  return (
    <RecordForm
      title={`Reprogramar ${order.order_no}`}
      description="Cambia fechas, línea o prioridad. Una orden liberada se retiene antes de reprogramarla."
      submitLabel="Reprogramar"
      onClose={onClose}
      onSubmit={async () => {
        const body: Record<string, unknown> = { reason: form.reason };
        if (form.planned_start !== isoToLocal(order.planned_start)) body.planned_start = localToIso(form.planned_start);
        if (form.planned_end !== isoToLocal(order.planned_end)) body.planned_end = localToIso(form.planned_end);
        if (form.line !== (order.line?.id ?? "")) body.line = form.line || null;
        if (Number(form.priority) !== order.priority) body.priority = Number(form.priority);
        await api(`/production-orders/${order.id}/reschedule/`, { method: "POST", body });
        onSaved();
      }}
    >
      {(errors) => (
        <FormSection title="Nueva programación">
          <Field label="Inicio planeado" error={fieldError(errors, "planned_start")}>{({ id, invalid }) => <TextInput id={id} type="datetime-local" value={form.planned_start} onChange={(e) => set({ planned_start: e.target.value })} invalid={invalid} />}</Field>
          <Field label="Fin planeado" error={fieldError(errors, "planned_end")}>{({ id, invalid }) => <TextInput id={id} type="datetime-local" value={form.planned_end} onChange={(e) => set({ planned_end: e.target.value })} invalid={invalid} />}</Field>
          <Field label="Línea" error={fieldError(errors, "line")}>{({ id, invalid }) => (
            <Picker id={id} path={`/lines/?plant=${order.plant.id}&is_active=true&ordering=code`} value={form.line} onChange={(v) => set({ line: v })} current={order.line ? `${order.line.code} · ${order.line.name}` : undefined} empty="Sin línea" searchLabel="Buscar línea" invalid={invalid} />
          )}</Field>
          <Field label="Prioridad" error={fieldError(errors, "priority")}>{({ id, invalid }) => (
            <Select id={id} value={form.priority} onChange={(e) => set({ priority: e.target.value })} invalid={invalid}>{[1, 2, 3, 4, 5, 6, 7, 8, 9].map((p) => <option key={p} value={p}>{p}</option>)}</Select>
          )}</Field>
          <Field label="Motivo" span={6} required error={fieldError(errors, "reason") ?? fieldError(errors, "non_field_errors")}>{({ id, invalid }) => <TextArea id={id} value={form.reason} onChange={(e) => set({ reason: e.target.value })} invalid={invalid} maxLength={500} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}

function SplitOrder({ order, onClose, onSaved }: { order: Detail; onClose: () => void; onSaved: (n: number) => void }) {
  const [parts, setParts] = useState<string[]>([""]);
  const [reason, setReason] = useState("");
  return (
    <RecordForm
      title={`Dividir ${order.order_no}`}
      description={`Crea órdenes hijas con parte de la cantidad (${formatQty(order.planned_quantity)} ${order.uom.symbol}). El resto queda en la orden original; la suma de las partes debe ser menor que lo pendiente.`}
      submitLabel="Dividir"
      onClose={onClose}
      onSubmit={async () => {
        await api(`/production-orders/${order.id}/split/`, { method: "POST", body: { reason, parts: parts.map((q) => ({ quantity: q.trim().replace(",", ".") })) } });
        onSaved(parts.length);
      }}
    >
      {(errors) => (
        <FormSection title="Partes nuevas">
          {parts.map((value, index) => (
            <Field key={index} label={`Cantidad de la parte ${index + 1} (${order.uom.symbol})`} required error={index === 0 ? fieldError(errors, "parts") : undefined}>{({ id, invalid }) => (
              <TextInput id={id} inputMode="decimal" value={value} invalid={invalid} onChange={(e) => setParts((list) => list.map((v, i) => (i === index ? e.target.value : v)))} />
            )}</Field>
          ))}
          <div className="sm:col-span-6"><Button type="button" variant="ghost" onClick={() => setParts((list) => [...list, ""])}>Agregar parte</Button></div>
          <Field label="Motivo" span={6} required error={fieldError(errors, "reason")}>{({ id, invalid }) => <TextArea id={id} value={reason} onChange={(e) => setReason(e.target.value)} invalid={invalid} maxLength={500} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}
