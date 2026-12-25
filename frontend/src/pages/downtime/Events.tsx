import { useState } from "react";
import { AlertTriangle, Plus } from "lucide-react";
import { SOURCE_LABEL, duration, type DowntimeEvent, type DowntimeReason, type Page } from "../../api/downtime";
import { formatTime } from "../../api/execution";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { Picker, PlantSelect, useNotice, usePlant } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { ActionDialog, F } from "../execution/common";
import { Table, cell } from "../inventory/common";
import { localInput, toIso } from "../quality/common";
import { NoAccess } from "../security/common";
import { DowntimeLayout, ReasonBadge, dayRange, today } from "./common";

type Mode = "classify" | "end" | "correct" | "history";

/** Línea de tiempo del día y bandeja de paros sin clasificar. */
export function EventsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const day = params.get("dia") ?? today();
  const line = params.get("linea") ?? "";
  const inbox = params.get("bandeja") === "1";
  const page = params.get("page") ?? "1";
  const { tick, done, view: notice } = useNotice();
  const [creating, setCreating] = useState(false);
  const [acting, setActing] = useState<{ event: DowntimeEvent; mode: Mode } | null>(null);
  const range = dayRange(day);
  const query = new URLSearchParams({ plant: plant.id, page });
  if (line) query.set("line", line);
  if (inbox) query.set("status", "unclassified");
  else {
    query.set("from", range.from);
    query.set("to", range.to);
  }
  const list = useApi<Page<DowntimeEvent>>(caps.view_downtime && plant.id ? `/downtime-events/?${query.toString()}` : null, tick);
  const layout = { route: "/paros" as const, title: "Paros", description: "Línea de tiempo de paros por línea y bandeja de paros sin clasificar." };
  if (!caps.view_downtime) return <DowntimeLayout {...layout}><NoAccess /></DowntimeLayout>;
  const events = list.data?.results ?? [];
  return (
    <DowntimeLayout {...layout} actions={caps.classify_downtime && <Button type="button" onClick={() => setCreating(true)}><Plus size={16} aria-hidden="true" />Registrar paro</Button>}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <F label="Línea" span={6}>
          <Picker id="dt-line" path={plant.id ? `/lines/?plant=${plant.id}&is_active=true&ordering=code` : null} value={line} onChange={(id) => updateParams({ linea: id, page: null })} empty="Todas las líneas" searchLabel="Buscar línea" />
        </F>
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Vista</span>
          <Select value={inbox ? "1" : ""} onChange={(e) => updateParams({ bandeja: e.target.value || null, page: null })}>
            <option value="">Línea de tiempo del día</option><option value="1">Bandeja sin clasificar</option>
          </Select></label>
        {!inbox && (
          <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Día</span>
            <TextInput type="date" value={day} onChange={(e) => updateParams({ dia: e.target.value || null, page: null })} /></label>
        )}
      </div>
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" title="Cargando paros" /> : events.length === 0 ? (
        <StateView state="empty" title={inbox ? "Bandeja vacía" : "Sin paros"} description={inbox ? "Todos los paros tienen causa." : "No hubo paros en el día elegido."} />
      ) : (
        <>
          {!inbox && <Timeline events={events} from={range.from} to={range.to} />}
          <Table caption={inbox ? "Paros sin clasificar" : "Paros del día"} head={["Línea", "Inicio", "Duración", "Origen", "Causa", ""]} min="56rem">
            {events.map((event) => (
              <tr key={event.id} className="border-t border-line">
                <td className={cell}><span className="font-technical font-semibold">{event.line.code}</span>{event.equipment ? <div className="text-xs text-muted">{event.equipment.code}</div> : null}</td>
                <td className={cell}>{formatTime(event.started_at)}</td>
                <td className={cell}>{duration(event.duration_seconds)}{event.corrects ? <div className="text-xs text-muted">Corregido</div> : null}</td>
                <td className={cell}>{SOURCE_LABEL[event.source]}{event.conflict && <div className="mt-1"><StatusBadge tone="warning">Se cruza con otra fuente</StatusBadge></div>}</td>
                <td className={cell}><ReasonBadge reason={event.reason} /></td>
                <td className={`${cell} text-right`}>
                  <div className="flex flex-wrap justify-end gap-2">
                    {caps.classify_downtime && !event.reason && <Button type="button" onClick={() => setActing({ event, mode: "classify" })}>Clasificar</Button>}
                    {caps.classify_downtime && event.source === "manual" && !event.ended_at && <Button type="button" variant="secondary" onClick={() => setActing({ event, mode: "end" })}>Terminar</Button>}
                    {caps.correct_downtime && event.ended_at && <Button type="button" variant="secondary" onClick={() => setActing({ event, mode: "correct" })}>Corregir</Button>}
                    {event.corrects && <Button type="button" variant="secondary" onClick={() => setActing({ event, mode: "history" })}>Antes y después</Button>}
                  </div>
                </td>
              </tr>
            ))}
          </Table>
        </>
      )}
      {creating && <ManualDialog plant={plant.id} company={plant.company} onClose={() => setCreating(false)} onDone={() => { setCreating(false); done("Paro registrado."); }} />}
      {acting?.mode === "classify" && <ClassifyDialog event={acting.event} company={plant.company} onClose={() => setActing(null)} onDone={() => { setActing(null); done("Paro clasificado."); }} />}
      {acting?.mode === "end" && <EndDialog event={acting.event} onClose={() => setActing(null)} onDone={() => { setActing(null); done("Paro terminado."); }} />}
      {acting?.mode === "correct" && <CorrectDialog event={acting.event} company={plant.company} onClose={() => setActing(null)} onDone={() => { setActing(null); done("Corrección registrada: el paro original se conserva."); }} />}
      {acting?.mode === "history" && <HistoryDialog event={acting.event} onClose={() => setActing(null)} />}
    </DowntimeLayout>
  );
}

/** Barra por línea con los paros del día (proporcional al tiempo). */
export function Timeline({ events, from, to }: { events: DowntimeEvent[]; from: string; to: string }) {
  const start = new Date(from).getTime();
  const span = new Date(to).getTime() - start;
  const lines = [...new Set(events.map((e) => e.line.code))].sort();
  const now = Date.now();
  return (
    <figure className="mb-5 rounded-2xl border border-line bg-surface p-4">
      <figcaption className="mb-3 text-sm font-semibold text-heading">Línea de tiempo</figcaption>
      <div className="space-y-3">
        {lines.map((code) => (
          <div key={code} className="flex items-center gap-3">
            <span className="w-16 shrink-0 font-technical text-sm font-semibold">{code}</span>
            <div className="relative h-6 flex-1 overflow-hidden rounded-lg bg-success-soft" role="img" aria-label={`Paros de la línea ${code}`}>
              {events.filter((e) => e.line.code === code).map((e) => {
                const s = Math.max(new Date(e.started_at).getTime(), start);
                const f = Math.min(e.ended_at ? new Date(e.ended_at).getTime() : now, start + span);
                const left = ((s - start) / span) * 100;
                const width = Math.max(((f - s) / span) * 100, 0.4);
                const tone = !e.reason ? "bg-warning" : e.reason.planned ? "bg-info" : "bg-danger";
                return <span key={e.id} title={`${formatTime(e.started_at)} · ${duration(e.duration_seconds)}`} className={`absolute inset-y-0 ${tone}`} style={{ left: `${left}%`, width: `${width}%` }} />;
              })}
            </div>
          </div>
        ))}
      </div>
      <p className="mt-3 flex flex-wrap gap-4 text-xs text-muted">
        <span><span className="mr-1 inline-block h-2 w-3 rounded bg-success-soft align-middle" />Sin paro</span>
        <span><span className="mr-1 inline-block h-2 w-3 rounded bg-danger align-middle" />No planificado</span>
        <span><span className="mr-1 inline-block h-2 w-3 rounded bg-info align-middle" />Planificado</span>
        <span><span className="mr-1 inline-block h-2 w-3 rounded bg-warning align-middle" />Sin clasificar</span>
      </p>
    </figure>
  );
}

/** `id` llega del campo (F) para que la etiqueta nombre la lista. */
function ReasonPicker({ id = "dt-reason", company, value, onChange, invalid }: { id?: string; company: string; value: string; onChange: (id: string) => void; invalid?: boolean }) {
  return (
    <Picker<DowntimeReason>
      id={id}
      path={company ? `/downtime-reasons/?company=${company}&active=true&leaf=true` : null}
      value={value}
      onChange={(id) => onChange(id)}
      itemLabel={(r) => `${r.code} · ${r.name}${r.planned ? " (planificado)" : ""}`}
      empty="Elige la causa"
      searchLabel="Buscar causa"
      invalid={invalid}
    />
  );
}

function ManualDialog({ plant, company, onClose, onDone }: { plant: string; company: string; onClose: () => void; onDone: () => void }) {
  const [line, setLine] = useState("");
  const [start, setStart] = useState(localInput(new Date()));
  const [end, setEnd] = useState("");
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  return (
    <ActionDialog<DowntimeEvent>
      title="Registrar paro"
      description="Sin causa, el paro queda en la bandeja para clasificarlo después. Sin fin, queda abierto hasta que lo termines."
      submitLabel="Registrar"
      path="/downtime-events/"
      body={() => ({ line, started_at: toIso(start), ...(end ? { ended_at: toIso(end) } : {}), ...(reason ? { reason } : {}), ...(comment.trim() ? { comment: comment.trim() } : {}) })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Línea" error={fieldError(fields, "line")} span={6} required>
            <Picker id="dt-new-line" path={plant ? `/lines/?plant=${plant}&is_active=true&ordering=code` : null} value={line} onChange={(id) => setLine(id)} empty="Elige la línea" searchLabel="Buscar línea" />
          </F>
          <F label="Inicio" error={fieldError(fields, "started_at")} span={3} required><TextInput type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} /></F>
          <F label="Fin" error={fieldError(fields, "ended_at")} span={3}><TextInput type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} /></F>
          <F label="Causa" error={fieldError(fields, "reason")} span={6}><ReasonPicker company={company} value={reason} onChange={setReason} /></F>
          <F label="Comentario" error={fieldError(fields, "comment")} span={6}><TextInput value={comment} maxLength={500} onChange={(e) => setComment(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

function ClassifyDialog({ event, company, onClose, onDone }: { event: DowntimeEvent; company: string; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState("");
  return (
    <ActionDialog<DowntimeEvent>
      title={`Clasificar el paro de ${event.line.code}`}
      description={`${formatTime(event.started_at)} · ${duration(event.duration_seconds)}. Elige la causa más específica.`}
      submitLabel="Clasificar"
      path={`/downtime-events/${event.id}/classify/`}
      body={() => ({ reason })}
      onClose={onClose}
      onDone={onDone}
      disabled={!reason}
    >
      {(fields) => <F label="Causa" error={fieldError(fields, "reason")} span={6} required><ReasonPicker company={company} value={reason} onChange={setReason} invalid={Boolean(fieldError(fields, "reason"))} /></F>}
    </ActionDialog>
  );
}

function EndDialog({ event, onClose, onDone }: { event: DowntimeEvent; onClose: () => void; onDone: () => void }) {
  const [end, setEnd] = useState(localInput(new Date()));
  return (
    <ActionDialog<DowntimeEvent>
      title={`Terminar el paro de ${event.line.code}`}
      submitLabel="Terminar"
      path={`/downtime-events/${event.id}/end/`}
      body={() => ({ ended_at: toIso(end) })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => <F label="Fin" error={fieldError(fields, "ended_at")} span={6} required><TextInput type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} /></F>}
    </ActionDialog>
  );
}

function CorrectDialog({ event, company, onClose, onDone }: { event: DowntimeEvent; company: string; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [start, setStart] = useState(localInput(new Date(event.started_at)));
  const [end, setEnd] = useState(event.ended_at ? localInput(new Date(event.ended_at)) : "");
  const [why, setWhy] = useState("");
  return (
    <ActionDialog<DowntimeEvent>
      title={`Corregir el paro de ${event.line.code}`}
      description="La corrección crea un registro nuevo; el original se conserva para auditoría."
      submitLabel="Corregir"
      path={`/downtime-events/${event.id}/correct/`}
      body={() => ({ ...(reason ? { reason } : {}), started_at: toIso(start), ended_at: toIso(end), correction_reason: why.trim() })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Causa nueva" hint={event.reason ? `Actual: ${event.reason.code}. Vacío la conserva.` : undefined} error={fieldError(fields, "reason")} span={6}><ReasonPicker company={company} value={reason} onChange={setReason} /></F>
          <F label="Inicio" error={fieldError(fields, "started_at")} span={3} required><TextInput type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} /></F>
          <F label="Fin" error={fieldError(fields, "ended_at")} span={3} required><TextInput type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} /></F>
          <F label="Motivo de la corrección" hint="Mínimo 10 caracteres." error={fieldError(fields, "correction_reason")} span={6} required><TextInput value={why} maxLength={500} onChange={(e) => setWhy(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

function HistoryDialog({ event, onClose }: { event: DowntimeEvent; onClose: () => void }) {
  const detail = useApi<DowntimeEvent>(`/downtime-events/${event.id}/`);
  return (
    <Modal title="Antes y después" description="Cada corrección es un registro nuevo; ninguno se borra." onClose={onClose}>
      <div className="px-5 py-5 sm:px-6">
        {detail.error ? <ApiErrorView error={detail.error} onRetry={detail.reload} /> : !detail.data ? <StateView state="loading" title="Cargando historial" /> : (
          <ol className="space-y-3">
            {(detail.data.history ?? []).map((h, index) => (
              <li key={h.id} className="rounded-xl border border-line p-3 text-sm">
                <div className="font-semibold text-heading">{index === 0 ? "Original" : `Corrección ${index}`}{h.superseded_by ? " (reemplazado)" : " (vigente)"}</div>
                <div className="mt-1"><ReasonBadge reason={h.reason} /></div>
                <div className="mt-1 text-muted">{formatTime(h.started_at)} → {formatTime(h.ended_at)} · {duration(h.duration_seconds)}</div>
                {h.correction_reason && <div className="mt-1 flex items-start gap-1 text-muted"><AlertTriangle size={14} aria-hidden="true" className="mt-0.5" />{h.correction_reason}</div>}
              </li>
            ))}
          </ol>
        )}
      </div>
    </Modal>
  );
}
