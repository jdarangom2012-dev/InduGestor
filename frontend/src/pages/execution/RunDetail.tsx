import { useState } from "react";
import { Undo2 } from "lucide-react";
import type { Page } from "../../api/catalog";
import { formatTime, type Batch, type Declaration, type ExecutionEvent, type Reason, type Run } from "../../api/execution";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { Facts, PlantSelect, usePlant, useNotice } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { ConsumptionSection } from "../inventory/Consumption";
import { NoAccess } from "../security/common";
import { ActionDialog, F, ExecutionLayout, ReasonSelect, RunStatusBadge, decimalText, qty } from "./common";

/** Detalle de una ejecución: resumen, declaraciones (con compensaciones) y línea de tiempo ordenada por secuencia. */
export function RunDetailPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const id = params.get("id") ?? "";
  const { tick, done, view: notice } = useNotice();
  const run = useApi<Run>(caps.view_execution && id ? `/production-runs/${id}/` : null, tick);
  const declarations = useApi<Page<Declaration>>(caps.view_execution && id ? `/production-runs/${id}/declarations/?page_size=100` : null, tick);
  const timeline = useApi<Page<ExecutionEvent>>(caps.view_execution && id ? `/production-runs/${id}/timeline/?page_size=100` : null, tick);
  const reasons = useApi<Page<Reason>>(caps.supervise_execution ? "/execution-reasons/?category=correction&is_active=true&page_size=100" : null);
  const [correcting, setCorrecting] = useState<Declaration | null>(null);
  const r = run.data;
  const layout = { route: "/produccion" as const, title: r ? `Lote ${r.batch.code}` : "Ejecución", crumbs: [{ label: "Ejecución" }] };
  if (!caps.view_execution) return <ExecutionLayout {...layout} description="Detalle de la ejecución."><NoAccess /></ExecutionLayout>;
  if (!r) {
    return <ExecutionLayout {...layout} description="Detalle de la ejecución.">{run.error ? <ApiErrorView error={run.error} onRetry={run.reload} /> : <StateView state="loading" title="Cargando ejecución" />}</ExecutionLayout>;
  }
  const open = r.status === "running" || r.status === "paused";
  return (
    <ExecutionLayout {...layout} description={`Orden ${r.order.order_no} · ${r.line.code} · ${r.product?.name ?? ""}`}
      actions={<a className="ig-touch inline-flex min-h-11 items-center rounded-lg border border-line-strong px-4 text-sm font-semibold" href={href("/produccion", { linea: r.line.id })}>Ir a la terminal</a>}>
      {notice}
      <div className="mb-4 flex items-center gap-2"><RunStatusBadge status={r.status} />{r.deviation && <span className="text-sm font-semibold text-warning">Con desviación</span>}</div>
      <Facts rows={[
        ["Orden", <a key="o" className="text-accent-text hover:underline" href={href("/ordenes/detalle", { id: r.order.id })}>{r.order.order_no}</a>],
        ["Ejecución", String(r.run_no)],
        ["Asignado", `${qty(r.assigned_quantity)} ${r.uom.code}`],
        ["Buena · rechazo · reproceso", `${qty(r.summary.good)} · ${qty(r.summary.rejected)} · ${qty(r.summary.rework)}`],
        ["Turno de inicio", `${r.shift.code} (${r.shift.date})`],
        ["Inicio", formatTime(r.started_at)],
        ["Fin", formatTime(r.ended_at)],
        ["Baches", r.summary.cycles ? `${r.summary.cycles.declared} / ${r.summary.cycles.planned}` : "Línea continua"],
        ["Cierre", r.end_reason ? `${r.end_reason.name}${r.end_comment ? ` · ${r.end_comment}` : ""}` : r.end_comment || "—"],
      ]} />

      <ConsumptionSection run={r} tick={tick} onDone={done} />

      <section aria-labelledby="decl-title" className="mt-6">
        <h2 id="decl-title" className="text-lg font-semibold text-heading">Declaraciones</h2>
        <p className="text-sm text-muted">No se editan ni se eliminan: una corrección registra una compensación que referencia la original.</p>
        {declarations.error ? <ApiErrorView error={declarations.error} compact /> : (
          <div className="mt-3 overflow-x-auto rounded-2xl border border-line">
            <table className="w-full min-w-[44rem] text-left text-sm">
              <caption className="sr-only">Declaraciones de la ejecución</caption>
              <thead className="bg-subtle text-xs font-semibold text-muted"><tr>
                <th scope="col" className="px-4 py-3">Hora</th><th scope="col" className="px-4 py-3">Tipo</th><th scope="col" className="px-4 py-3">Bache</th>
                <th scope="col" className="px-4 py-3 text-right">Buena</th><th scope="col" className="px-4 py-3 text-right">Rechazo</th><th scope="col" className="px-4 py-3 text-right">Reproceso</th>
                <th scope="col" className="px-4 py-3">Usuario · turno</th><th scope="col" className="px-4 py-3"><span className="sr-only">Acciones</span></th>
              </tr></thead>
              <tbody>
                {(declarations.data?.results ?? []).map((d) => (
                  <tr key={d.id} className="border-t border-line">
                    <td className="px-4 py-3">{formatTime(d.created_at)}</td>
                    <td className="px-4 py-3">{d.kind === "correction" ? `Corrección · ${d.correction_reason?.name ?? ""}` : "Declaración"}</td>
                    <td className="px-4 py-3">{d.cycle_no ?? "—"}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{qty(d.good_qty)}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{qty(d.rejected_qty)}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{qty(d.rework_qty)}</td>
                    <td className="px-4 py-3">{d.actor?.username} · {d.shift}</td>
                    <td className="px-4 py-3">{open && d.kind === "normal" && caps.supervise_execution && (
                      <Button type="button" variant="ghost" onClick={() => setCorrecting(d)}><Undo2 size={15} aria-hidden="true" />Corregir</Button>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="timeline-title" className="mt-6">
        <h2 id="timeline-title" className="text-lg font-semibold text-heading">Línea de tiempo</h2>
        <p className="text-sm text-muted">Ordenada por la secuencia del servidor; la hora del dispositivo es solo informativa.</p>
        {timeline.error ? <ApiErrorView error={timeline.error} compact /> : (
          <ol className="mt-3 space-y-2">
            {(timeline.data?.results ?? []).map((e) => (
              <li key={e.id} className="rounded-xl border border-line px-4 py-3 text-sm">
                <p className="font-semibold text-fg"><span className="font-technical text-muted">#{e.seq}</span> {e.label}</p>
                <p className="text-muted">{formatTime(e.occurred_at)} · {e.actor?.username ?? "sistema"}{e.device_time ? ` · dispositivo ${formatTime(e.device_time)}` : ""}</p>
              </li>
            ))}
          </ol>
        )}
      </section>

      {correcting && <CorrectionDialog run={r} declaration={correcting} reasons={reasons.data?.results ?? []} onClose={() => setCorrecting(null)} onDone={() => { setCorrecting(null); done("Corrección registrada."); }} />}
    </ExecutionLayout>
  );
}

function CorrectionDialog({ run, declaration, reasons, onClose, onDone }: { run: Run; declaration: Declaration; reasons: Reason[]; onClose: () => void; onDone: () => void }) {
  const [good, setGood] = useState("");
  const [rejected, setRejected] = useState("");
  const [rework, setRework] = useState("");
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  return (
    <ActionDialog
      title="Corregir declaración"
      description={`Indica la diferencia con signo (por ejemplo −50). Original: buena ${qty(declaration.good_qty)}, rechazo ${qty(declaration.rejected_qty)}, reproceso ${qty(declaration.rework_qty)} ${run.uom.code}.`}
      submitLabel="Registrar corrección"
      path={`/production-runs/${run.id}/declare/`}
      body={() => ({
        corrects: declaration.id, reason,
        good_qty: decimalText(good || "0"), rejected_qty: decimalText(rejected || "0"), rework_qty: decimalText(rework || "0"),
        ...(comment ? { comment } : {}),
      })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Buena (±)" error={fieldError(fields, "good_qty") ?? fieldError(fields, "non_field_errors")} span={6}><TextInput inputMode="decimal" value={good} onChange={(e) => setGood(e.target.value)} /></F>
          <F label="Rechazo (±)" error={fieldError(fields, "rejected_qty")} span={6}><TextInput inputMode="decimal" value={rejected} onChange={(e) => setRejected(e.target.value)} /></F>
          <F label="Reproceso (±)" error={fieldError(fields, "rework_qty")} span={6}><TextInput inputMode="decimal" value={rework} onChange={(e) => setRework(e.target.value)} /></F>
          <F label="Causa" error={fieldError(fields, "reason")} span={6} required><ReasonSelect id="correction-reason" reasons={reasons} value={reason} onChange={setReason} /></F>
          <F label="Comentario" error={fieldError(fields, "comment")} span={6}><TextInput value={comment} onChange={(e) => setComment(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

/** Lotes generados por la ejecución. El estado de calidad nace «pendiente» (Sprint 07 no lo cambia). */
export function BatchesPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const search = params.get("q") ?? "";
  const page = params.get("page") ?? "1";
  const batches = useApi<Page<Batch>>(caps.view_execution && plant.id ? `/batches/?plant=${plant.id}&page=${page}${search ? `&search=${encodeURIComponent(search)}` : ""}` : null, plant.version);
  const layout = { route: "/produccion/lotes" as const, title: "Lotes", crumbs: [{ label: "Lotes" }] };
  if (!caps.view_execution) return <ExecutionLayout {...layout} description="Lotes de producción."><NoAccess /></ExecutionLayout>;
  return (
    <ExecutionLayout {...layout} description={`Lotes generados por la ejecución${plant.label ? ` · ${plant.label}` : ""}.`}>
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Buscar código</span>
          <TextInput value={search} onChange={(e) => updateParams({ q: e.target.value, page: null }, { replace: true })} /></label>
      </div>
      {batches.error ? <ApiErrorView error={batches.error} onRetry={batches.reload} /> : !batches.data ? <StateView state="loading" title="Cargando lotes" /> : batches.data.results.length === 0 ? (
        <StateView state="empty" title="Sin lotes" description="Aún no hay lotes en esta planta." />
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-line">
          <table className="w-full min-w-[40rem] text-left text-sm">
            <caption className="sr-only">Lotes</caption>
            <thead className="bg-subtle text-xs font-semibold text-muted"><tr>
              <th scope="col" className="px-4 py-3">Lote</th><th scope="col" className="px-4 py-3">Producto</th><th scope="col" className="px-4 py-3">Orden</th>
              <th scope="col" className="px-4 py-3">Fabricación</th><th scope="col" className="px-4 py-3">Calidad</th>
            </tr></thead>
            <tbody>
              {batches.data.results.map((b) => (
                <tr key={b.id} className="border-t border-line">
                  <td className="px-4 py-3 font-technical font-semibold">{b.run ? <a className="text-accent-text hover:underline" href={href("/produccion/ejecucion", { id: b.run })}>{b.code}</a> : b.code}</td>
                  <td className="px-4 py-3">{b.product.code} · {b.product.name}</td>
                  <td className="px-4 py-3">{b.order?.order_no ?? "—"}</td>
                  <td className="px-4 py-3">{b.manufacturing_date}</td>
                  <td className="px-4 py-3">{b.quality_status === "pending" ? "Pendiente" : b.quality_status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </ExecutionLayout>
  );
}
