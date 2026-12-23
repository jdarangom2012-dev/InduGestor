import { useEffect, useState } from "react";
import { Ban, CheckCircle2, CirclePause, CirclePlay, ClipboardList, Lock, PackagePlus, Play, RefreshCw, ScanLine, Users, UserRoundCheck } from "lucide-react";
import type { Page } from "../../api/catalog";
import { EXTERNAL_MODE, formatTime, type QueueItem, type Run, type TerminalLine, type TerminalState } from "../../api/execution";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextArea, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href } from "../../router";
import { PlantSelect, usePlant, useNotice } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { ConsumeDialog } from "../inventory/Consumption";
import { NoAccess } from "../security/common";
import { ActionDialog, F, ExecutionLayout, OfflineBanner, ReasonSelect, RunStatusBadge, decimalText, qty, useOnline } from "./common";

/** Sin SSE ni worker: la terminal vuelve a consultar su estado cada 15 s y tras cada acción. */
const REFRESH_MS = 15_000;

export function TerminalPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const line = params.get("linea");
  if (!caps.view_execution) {
    return <ExecutionLayout route="/produccion" title="Terminal de línea" description="Ejecución manual de órdenes."><NoAccess /></ExecutionLayout>;
  }
  return line ? <LineTerminal key={line} line={line} /> : <LinePicker params={params} />;
}

function LinePicker({ params }: { params: URLSearchParams }) {
  const plant = usePlant(params);
  const lines = useApi<Page<TerminalLine>>(plant.id ? `/terminals/?plant=${plant.id}&page_size=100` : null, plant.version);
  return (
    <ExecutionLayout route="/produccion" title="Terminal de línea" description={`Elige la línea que vas a operar${plant.label ? ` · ${plant.label}` : ""}.`}>
      <div className="mb-4 max-w-sm"><PlantSelect value={plant.id} plants={plant.plants} /></div>
      {lines.error ? <ApiErrorView error={lines.error} onRetry={lines.reload} /> : !lines.data ? <StateView state="loading" title="Cargando líneas" /> : lines.data.results.length === 0 ? (
        <StateView state="empty" title="Sin líneas" description="No hay líneas activas en esta planta." />
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {lines.data.results.map((l) => (
            <li key={l.id}>
              <a href={href("/produccion", { linea: l.id })} className="ig-touch flex min-h-24 flex-col justify-between rounded-2xl border border-line bg-card p-4 hover:border-accent">
                <span className="text-lg font-semibold text-heading">{l.code} · {l.name}</span>
                <span className="mt-2 flex flex-wrap items-center gap-2 text-sm text-muted">
                  {l.owner_mode === "manual_terminal" ? "Terminal manual" : EXTERNAL_MODE}
                  {l.active_run && <RunStatusBadge status={l.active_run.status} />}
                </span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </ExecutionLayout>
  );
}

type Dialog = "declare" | "consume" | "resume" | "pause" | "complete" | "abort" | "operators" | "handover" | null;

function LineTerminal({ line }: { line: string }) {
  const { tick, done, view: notice } = useNotice();
  const user = useCaps();
  const [poll, setPoll] = useState(0);
  const state = useApi<TerminalState>(`/terminals/${line}/state/`, tick + poll);
  const online = useOnline();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [starting, setStarting] = useState<QueueItem | null>(null);
  useEffect(() => {
    const timer = window.setInterval(() => setPoll((v) => v + 1), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, []);
  const s = state.data;
  const title = s ? `${s.line.code} · ${s.line.name}` : "Terminal de línea";
  const finish = (message: string) => {
    setDialog(null);
    setStarting(null);
    done(message);
  };
  if (!s) {
    return (
      <ExecutionLayout route="/produccion" title={title} description="Terminal de línea." crumbs={[{ label: "Terminal" }]}>
        {state.error ? <ApiErrorView error={state.error} onRetry={state.reload} /> : <StateView state="loading" title="Cargando terminal" />}
      </ExecutionLayout>
    );
  }
  const run = s.active_run;
  const caps = s.capabilities;
  const canOperate = s.manual && (caps.supervise || (caps.operate_line && s.assigned));
  const blocked = Boolean(run?.handover_required);
  return (
    <ExecutionLayout
      route="/produccion"
      title={title}
      description={`${s.line.plant.name} · ${s.mode_label}`}
      crumbs={[{ label: "Terminal", route: "/produccion" }, { label: s.line.code }]}
      actions={<Button type="button" variant="secondary" onClick={state.reload}><RefreshCw size={16} aria-hidden="true" />Actualizar</Button>}
    >
      {!online && <OfflineBanner />}
      {notice}
      {!s.manual && (
        <div className="mb-4 flex items-center gap-2 rounded-xl border border-info/40 bg-info-soft px-4 py-3 text-sm font-semibold text-info">
          <Lock size={18} aria-hidden="true" />{EXTERNAL_MODE} Esta línea la ejecuta otro sistema; aquí no se inicia ni se declara.
        </div>
      )}
      <div className="grid gap-3 text-sm sm:grid-cols-3">
        <Info label="Turno vigente" value={s.current_shift ? `${s.current_shift.code} · ${s.current_shift.name} (${s.current_shift.date})` : "Sin turno vigente"} />
        <Info label="Modo de la línea" value={s.line_config.mode === "cycles" ? `Por baches · ${qty(s.line_config.cycle_capacity)} ${s.line_config.cycle_capacity_uom ?? ""}` : "Continuo"} />
        <Info label="Hora del servidor" value={formatTime(s.server_time)} />
      </div>

      {run ? (
        <section aria-labelledby="run-title" className="mt-5 rounded-2xl border border-line bg-card p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="run-title" className="text-xl font-bold text-heading">
              Lote <span className="font-technical">{run.batch.code}</span> · Orden {run.order.order_no}
            </h2>
            <RunStatusBadge status={run.status} />
          </div>
          <p className="mt-1 text-sm text-muted">{run.product?.code} · {run.product?.name} · Ejecución {run.run_no} · Inicio {formatTime(run.started_at)}</p>
          {blocked && (
            <div className="mt-3"><Alert tone="danger">Cambio de turno: falta el relevo. Hasta confirmarlo solo se puede pausar, abortar o consultar.</Alert></div>
          )}
          {run.open_pause && (
            <p className="mt-3 rounded-xl bg-warning-soft px-4 py-3 text-sm font-medium text-warning">
              En pausa desde {formatTime(run.open_pause.started_at)} · {run.open_pause.reason?.name}{run.open_pause.comment ? ` · ${run.open_pause.comment}` : ""}
            </p>
          )}
          <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Big label={`Asignado (${run.uom.code})`} value={qty(run.summary.assigned)} />
            <Big label="Buena" value={qty(run.summary.good)} />
            <Big label="Rechazo" value={qty(run.summary.rejected)} />
            <Big label="Reproceso" value={qty(run.summary.rework)} />
            {run.summary.cycles && <Big label="Baches" value={`${run.summary.cycles.declared} / ${run.summary.cycles.planned}`} />}
            <Big label="Pendiente" value={qty(run.summary.shortfall)} />
          </dl>
          <p className="mt-3 text-sm text-muted">
            Operadores: {run.operators.filter((o) => !o.assigned_to).map((o) => o.user?.display_name || o.user?.username).join(", ") || "—"} · Turno actual {run.current_shift.code}
          </p>
          {s.manual && (
            <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
              <TouchButton icon={PackagePlus} label="Declarar" disabled={!online || !canOperate || blocked || run.status !== "running"} onClick={() => setDialog("declare")} />
              {user.record_consumption && <TouchButton icon={ScanLine} label="Consumo" disabled={!online || blocked} onClick={() => setDialog("consume")} />}
              {run.status === "running"
                ? <TouchButton icon={CirclePause} label="Pausar" disabled={!online || !canOperate} onClick={() => setDialog("pause")} />
                : <TouchButton icon={CirclePlay} label="Reanudar" disabled={!online || !canOperate || blocked} onClick={() => setDialog("resume")} />}
              <TouchButton icon={CheckCircle2} label="Cerrar lote" disabled={!online || !canOperate || blocked || run.status !== "running"} onClick={() => setDialog("complete")} />
              {(caps.supervise || caps.assign_operators) && <TouchButton icon={UserRoundCheck} label="Relevo" tone={blocked ? "primary" : "secondary"} disabled={!online} onClick={() => setDialog("handover")} />}
              {caps.supervise && <TouchButton icon={Users} label="Operadores" disabled={!online || blocked} onClick={() => setDialog("operators")} />}
              {caps.abort && <TouchButton icon={Ban} label="Abortar" tone="danger" disabled={!online} onClick={() => setDialog("abort")} />}
            </div>
          )}
          <p className="mt-4 text-sm"><a className="font-semibold text-accent-text hover:underline" href={href("/produccion/ejecucion", { id: run.id })}><ClipboardList size={15} className="mr-1 inline" aria-hidden="true" />Ver declaraciones y línea de tiempo</a></p>
        </section>
      ) : (
        <section aria-labelledby="queue-title" className="mt-5">
          <h2 id="queue-title" className="text-lg font-semibold text-heading">Órdenes liberadas para esta línea</h2>
          {s.queue.length === 0 ? <StateView state="empty" title="Sin órdenes" description="No hay órdenes liberadas o en proceso para esta línea." /> : (
            <ul className="mt-3 grid gap-3">
              {s.queue.map((o) => (
                <li key={o.id} className="flex flex-col gap-3 rounded-2xl border border-line bg-card p-4 sm:flex-row sm:items-center sm:justify-between">
                  <div>
                    <p className="text-base font-semibold text-heading"><span className="font-technical">{o.order_no}</span> · {o.product.code} · {o.product.name}</p>
                    <p className="text-sm text-muted">Pendiente {qty(o.pending_quantity)} {o.uom.code} de {qty(o.planned_quantity)} · Prioridad {o.priority}{o.recipe ? ` · Receta ${o.recipe.code} v${o.recipe.version_no}` : ""}</p>
                  </div>
                  {s.manual && caps.operate_line && (
                    <Button type="button" className="min-h-14 px-6 text-base" disabled={!online} onClick={() => setStarting(o)}><Play size={18} aria-hidden="true" />Iniciar</Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {starting && <StartDialog state={s} order={starting} onClose={() => setStarting(null)} onDone={(r) => finish(`Lote ${r.batch.code} iniciado.`)} />}
      {run && dialog === "consume" && <ConsumeDialog run={run} onClose={() => setDialog(null)} onDone={(c) => finish(`Consumo registrado: lote ${c.lot.lot_code}.`)} />}
      {run && dialog === "declare" && <DeclareDialog state={s} run={run} onClose={() => setDialog(null)} onDone={() => finish("Cantidad declarada.")} />}
      {run && dialog === "resume" && (
        <ActionDialog<Run> title="Reanudar" description="Cierra la pausa abierta y la ejecución continúa." submitLabel="Reanudar" path={`/production-runs/${run.id}/resume/`} body={() => ({})} onClose={() => setDialog(null)} onDone={() => finish("Ejecución reanudada.")}>
          {() => <p className="text-sm text-muted">Pausa abierta: {run.open_pause?.reason?.name ?? "—"}.</p>}
        </ActionDialog>
      )}
      {run && dialog === "pause" && <PauseDialog state={s} run={run} onClose={() => setDialog(null)} onDone={() => finish("Ejecución en pausa.")} />}
      {run && dialog === "complete" && <CompleteDialog state={s} run={run} onClose={() => setDialog(null)} onDone={(r) => finish(`Lote ${r.batch.code} cerrado.`)} />}
      {run && dialog === "abort" && <AbortDialog state={s} run={run} onClose={() => setDialog(null)} onDone={() => finish("Ejecución abortada; la orden quedó retenida.")} />}
      {run && (dialog === "operators" || dialog === "handover") && (
        <TeamDialog mode={dialog} state={s} run={run} onClose={() => setDialog(null)} onDone={() => finish(dialog === "handover" ? "Relevo confirmado." : "Operadores actualizados.")} />
      )}
    </ExecutionLayout>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return <div className="rounded-xl border border-line px-4 py-3"><p className="text-xs font-medium text-muted">{label}</p><p className="mt-0.5 font-semibold text-fg">{value}</p></div>;
}

function Big({ label, value }: { label: string; value: string }) {
  return <div className="rounded-xl bg-subtle px-4 py-3"><dt className="text-xs font-medium text-muted">{label}</dt><dd className="mt-1 text-2xl font-bold tabular-nums text-heading">{value}</dd></div>;
}

function TouchButton({ icon: Icon, label, onClick, disabled, tone = "secondary" }: { icon: typeof Play; label: string; onClick: () => void; disabled?: boolean; tone?: "primary" | "secondary" | "danger" }) {
  const styles = { primary: "bg-accent text-on-accent", secondary: "border border-line-strong bg-card text-fg", danger: "border border-danger/50 bg-danger-soft text-danger" }[tone];
  return (
    <button type="button" onClick={onClick} disabled={disabled} className={`ig-touch flex min-h-20 flex-col items-center justify-center gap-1 rounded-2xl text-base font-semibold disabled:cursor-not-allowed disabled:opacity-50 ${styles}`}>
      <Icon size={24} aria-hidden="true" />{label}
    </button>
  );
}

type DialogProps<T = Run> = { state: TerminalState; run: Run; onClose: () => void; onDone: (result: T) => void };

function StartDialog({ state, order, onClose, onDone }: { state: TerminalState; order: QueueItem; onClose: () => void; onDone: (run: Run) => void }) {
  const [quantity, setQuantity] = useState("");
  const [shift, setShift] = useState("");
  const [shiftReason, setShiftReason] = useState("");
  const [batchCode, setBatchCode] = useState("");
  const noShift = !state.current_shift;
  return (
    <ActionDialog<Run>
      title={`Iniciar orden ${order.order_no}`}
      description="Crea el lote, congela la receta y asigna tu usuario como operador."
      submitLabel="Iniciar lote"
      path={`/production-orders/${order.id}/start-run/`}
      body={() => ({
        line: state.line.id,
        ...(quantity ? { quantity: decimalText(quantity) } : {}),
        ...(shift ? { shift, shift_reason: shiftReason } : {}),
        ...(batchCode ? { batch_code: batchCode } : {}),
      })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label={`Cantidad (${order.uom.code})`} hint={`Vacío: todo lo pendiente (${qty(order.pending_quantity)}).`} error={fieldError(fields, "quantity")} span={6}>
            <TextInput inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} invalid={Boolean(fieldError(fields, "quantity"))} />
          </F>
          {(noShift || shift) && state.capabilities.supervise && (
            <>
              <F label="Turno (supervisor)" hint="Sin turno vigente, el supervisor elige uno y deja el motivo." error={fieldError(fields, "shift")} span={6}>
                <Select value={shift} onChange={(e) => setShift(e.target.value)}>
                  <option value="">Turno vigente</option>
                  {state.shifts.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}
                </Select>
              </F>
              {shift && (
                <F label="Motivo del turno elegido" error={fieldError(fields, "shift_reason")} span={6}>
                  <TextInput value={shiftReason} onChange={(e) => setShiftReason(e.target.value)} />
                </F>
              )}
            </>
          )}
          {noShift && !state.capabilities.supervise && <Alert tone="danger">No hay turno vigente. Un supervisor debe iniciar indicando el turno.</Alert>}
          {state.policy.allow_external_batch_code && (
            <F label="Código de lote externo (opcional)" hint="Vacío: el sistema asigna el siguiente consecutivo." error={fieldError(fields, "batch_code")} span={6}>
              <TextInput value={batchCode} onChange={(e) => setBatchCode(e.target.value)} />
            </F>
          )}
        </>
      )}
    </ActionDialog>
  );
}

function DeclareDialog({ state, run, onClose, onDone }: DialogProps<unknown>) {
  const [good, setGood] = useState("");
  const [rejected, setRejected] = useState("");
  const [rework, setRework] = useState("");
  const [cycle, setCycle] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const [reworkReason, setReworkReason] = useState("");
  const [comment, setComment] = useState("");
  const cycles = run.line_mode === "cycles";
  return (
    <ActionDialog
      title="Declarar producción"
      description={`Cantidades en ${run.uom.code}. Las declaraciones no se editan: un error se corrige con una compensación.`}
      submitLabel="Declarar"
      path={`/production-runs/${run.id}/declare/`}
      body={() => ({
        good_qty: decimalText(good || "0"),
        rejected_qty: decimalText(rejected || "0"),
        rework_qty: decimalText(rework || "0"),
        ...(cycles ? { cycle_no: cycle ? Number(cycle) : null } : {}),
        ...(rejectReason ? { reject_reason: rejectReason } : {}),
        ...(reworkReason ? { rework_reason: reworkReason } : {}),
        ...(comment ? { comment } : {}),
      })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          {cycles && (
            <F label={`Bache (1 a ${run.planned_cycles})`} error={fieldError(fields, "cycle_no")} span={6} required>
              <TextInput inputMode="numeric" value={cycle} onChange={(e) => setCycle(e.target.value)} invalid={Boolean(fieldError(fields, "cycle_no"))} />
            </F>
          )}
          <F label="Buena" error={fieldError(fields, "good_qty")} span={6}><TextInput inputMode="decimal" className="text-lg" value={good} onChange={(e) => setGood(e.target.value)} /></F>
          <F label="Rechazo" error={fieldError(fields, "rejected_qty")} span={6}><TextInput inputMode="decimal" className="text-lg" value={rejected} onChange={(e) => setRejected(e.target.value)} /></F>
          {rejected && <F label="Causa del rechazo" error={fieldError(fields, "reject_reason")} span={6}><ReasonSelect id="reject-reason" optional reasons={state.reasons.reject} value={rejectReason} onChange={setRejectReason} /></F>}
          <F label="Reproceso" error={fieldError(fields, "rework_qty")} span={6}><TextInput inputMode="decimal" className="text-lg" value={rework} onChange={(e) => setRework(e.target.value)} /></F>
          {rework && <F label="Causa del reproceso" error={fieldError(fields, "rework_reason")} span={6}><ReasonSelect id="rework-reason" optional reasons={state.reasons.rework} value={reworkReason} onChange={setReworkReason} /></F>}
          <F label="Comentario" error={fieldError(fields, "comment")} span={6}><TextInput value={comment} onChange={(e) => setComment(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

function PauseDialog({ state, run, onClose, onDone }: DialogProps) {
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  return (
    <ActionDialog<Run> title="Pausar" submitLabel="Pausar" path={`/production-runs/${run.id}/pause/`} body={() => ({ reason, ...(comment ? { comment } : {}) })} onClose={onClose} onDone={onDone}>
      {(fields) => (
        <>
          <F label="Causa" error={fieldError(fields, "reason")} span={6} required><ReasonSelect id="pause-reason" reasons={state.reasons.pause} value={reason} onChange={setReason} invalid={Boolean(fieldError(fields, "reason"))} /></F>
          <F label="Comentario" error={fieldError(fields, "comment")} span={6}><TextInput value={comment} onChange={(e) => setComment(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

function CompleteDialog({ state, run, onClose, onDone }: DialogProps) {
  const sum = run.summary;
  const short = Number(sum.good) < Number(sum.assigned);
  const [shortClose, setShortClose] = useState(false);
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  return (
    <ActionDialog<Run>
      title={`Cerrar lote ${run.batch.code}`}
      submitLabel="Cerrar lote"
      disabled={!confirmed}
      path={`/production-runs/${run.id}/complete/`}
      body={() => ({ confirm_summary: confirmed, ...(shortClose ? { short_close: true } : {}), ...(reason ? { reason } : {}) })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <Big label={`Asignado (${sum.uom})`} value={qty(sum.assigned)} />
            <Big label="Buena" value={qty(sum.good)} />
            <Big label="Rechazo" value={qty(sum.rejected)} />
            <Big label="Reproceso" value={qty(sum.rework)} />
            <Big label="Pendiente" value={`${qty(sum.shortfall)} (${qty(sum.shortfall_percent)} %)`} />
            {sum.cycles && <Big label="Baches" value={`${sum.cycles.declared} / ${sum.cycles.planned}`} />}
          </dl>
          {short && (
            <>
              <p className="text-sm text-muted">Tolerancia de cierre corto: {qty(sum.short_close_tolerance)} %. {sum.within_short_close_tolerance ? "El faltante está dentro de la tolerancia." : "El faltante supera la tolerancia: solo un supervisor cierra, con motivo, y queda como desviación."}</p>
              {state.capabilities.supervise && (
                <label className="flex min-h-11 items-center gap-3 text-sm font-medium"><input type="checkbox" checked={shortClose} onChange={(e) => setShortClose(e.target.checked)} className="h-5 w-5" />Cerrar corto</label>
              )}
              {shortClose && <F label="Motivo del cierre corto" error={fieldError(fields, "reason")} span={6}><TextArea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} /></F>}
            </>
          )}
          <label className="flex min-h-11 items-center gap-3 text-sm font-semibold"><input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="h-5 w-5" />Revisé el resumen y confirmo el cierre</label>
        </>
      )}
    </ActionDialog>
  );
}

function AbortDialog({ state, run, onClose, onDone }: DialogProps) {
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  return (
    <ActionDialog<Run>
      title={`Abortar lote ${run.batch.code}`}
      description="La ejecución termina y la orden queda retenida. Lo declarado se conserva."
      submitLabel="Abortar" destructive
      path={`/production-runs/${run.id}/abort/`}
      body={() => ({ reason, ...(comment ? { comment } : {}) })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Causa" error={fieldError(fields, "reason")} span={6} required><ReasonSelect id="abort-reason" reasons={state.reasons.abort} value={reason} onChange={setReason} /></F>
          <F label="Comentario" error={fieldError(fields, "comment")} span={6}><TextArea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

type UserRow = { id: string; username: string; display_name?: string };

function TeamDialog({ mode, state, run, onClose, onDone }: DialogProps & { mode: "operators" | "handover" }) {
  const people = useApi<{ results: UserRow[] }>(`/terminals/${state.line.id}/operators/`);
  const current = run.operators.filter((o) => !o.assigned_to && o.user).map((o) => o.user!.id);
  const [selected, setSelected] = useState<string[]>(current);
  const [reason, setReason] = useState("");
  const [shift, setShift] = useState("");
  const toggle = (id: string) => setSelected((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));
  const handover = mode === "handover";
  const body = () =>
    handover
      ? { operators: selected, ...(reason ? { reason } : {}), ...(shift ? { shift, shift_reason: reason } : {}) }
      : { add: selected.filter((id) => !current.includes(id)), remove: current.filter((id) => !selected.includes(id)), reason };
  return (
    <ActionDialog<Run>
      title={handover ? "Relevo de turno" : "Operadores asignados"}
      description={handover ? "Confirma el equipo que continúa la ejecución en el turno vigente." : "Agrega o retira operadores. Queda auditado con el motivo."}
      submitLabel={handover ? "Confirmar relevo" : "Guardar"}
      path={`/production-runs/${run.id}/${handover ? "handover" : "operators"}/`}
      body={body}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          {people.error && <ApiErrorView error={people.error} compact />}
          <fieldset>
            <legend className="mb-2 text-sm font-medium text-fg">Operadores</legend>
            <ul className="grid gap-2">
              {(people.data?.results ?? []).map((u) => (
                <li key={u.id}>
                  <label className="flex min-h-11 items-center gap-3 rounded-xl border border-line px-3 text-sm">
                    <input type="checkbox" className="h-5 w-5" checked={selected.includes(u.id)} onChange={() => toggle(u.id)} />
                    {u.display_name || u.username} <span className="text-muted">({u.username})</span>
                  </label>
                </li>
              ))}
            </ul>
            {(fieldError(fields, "operators") || fieldError(fields, "add")) && <p className="mt-1 text-sm text-danger">{fieldError(fields, "operators") ?? fieldError(fields, "add")}</p>}
          </fieldset>
          {handover && !state.current_shift && state.capabilities.supervise && (
            <F label="Turno (sin turno vigente)" error={fieldError(fields, "shift")} span={6}>
              <Select value={shift} onChange={(e) => setShift(e.target.value)}>
                <option value="">Elige el turno</option>
                {state.shifts.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}
              </Select>
            </F>
          )}
          <F label={handover ? "Comentario" : "Motivo"} error={fieldError(fields, "reason") ?? fieldError(fields, "shift_reason")} span={6} required={!handover}>
            <TextInput value={reason} onChange={(e) => setReason(e.target.value)} />
          </F>
        </>
      )}
    </ActionDialog>
  );
}
