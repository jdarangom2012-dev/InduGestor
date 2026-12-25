import { useState } from "react";
import { CalendarPlus, Coffee } from "lucide-react";
import { EXCEPTION_LABEL, type CalendarException, type ExceptionKind, type ProductionCalendar, type ShiftBreak } from "../../api/downtime";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { PlantSelect, useNotice, usePlant } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { ActionDialog, F } from "../execution/common";
import { Table, cell } from "../inventory/common";
import { Note } from "../quality/common";
import { NoAccess } from "../security/common";
import { DowntimeLayout } from "./common";

/** Calendario productivo versionado de la planta: descansos por turno, festivos y excepciones. */
export function CalendarPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const version = params.get("version") ?? "";
  const { tick, done, view: notice } = useNotice();
  const [adding, setAdding] = useState<"break" | "exception" | null>(null);
  const [removing, setRemoving] = useState<{ kind: "break" | "exception"; row: ShiftBreak | CalendarException } | null>(null);
  const allowed = caps.view_downtime || caps.manage_calendar;
  const calendar = useApi<ProductionCalendar>(allowed && plant.id ? `/production-calendars/${plant.id}/${version ? `?version=${version}` : ""}` : null, tick);
  const layout = { route: "/paros/calendario" as const, title: "Calendario productivo", description: "Tiempo planificado = horas de turno − descansos − festivos y días sin producción + turnos extra." };
  if (!allowed) return <DowntimeLayout {...layout}><NoAccess /></DowntimeLayout>;
  const data = calendar.data;
  const editable = caps.manage_calendar && data !== null && data.version === data.current_version;
  return (
    <DowntimeLayout {...layout} actions={editable && (
      <>
        <Button type="button" variant="secondary" onClick={() => setAdding("break")}><Coffee size={16} aria-hidden="true" />Agregar descanso</Button>
        <Button type="button" onClick={() => setAdding("exception")}><CalendarPlus size={16} aria-hidden="true" />Agregar excepción</Button>
      </>
    )}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <PlantSelect value={plant.id} plants={plant.plants} />
        {data && data.current_version > 1 && (
          <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Versión</span>
            <Select value={version} onChange={(e) => updateParams({ version: e.target.value || null })}>
              <option value="">Vigente (v{data.current_version})</option>
              {Array.from({ length: data.current_version - 1 }, (_, i) => data.current_version - 1 - i).map((v) => <option key={v} value={String(v)}>v{v}</option>)}
            </Select></label>
        )}
      </div>
      {calendar.error ? <ApiErrorView error={calendar.error} onRetry={calendar.reload} /> : !data ? <StateView state="loading" title="Cargando calendario" /> : (
        <div className="space-y-6">
          {data.version !== data.current_version && <Note tone="info">Estás viendo la versión {data.version}. Los snapshots OEE guardan la versión con la que se calcularon.</Note>}
          <section>
            <h2 className="text-lg font-semibold text-heading">Turnos y descansos</h2>
            <p className="mt-1 text-sm text-muted">Zona horaria de la planta: {data.timezone}. Los turnos se administran en Organización.</p>
            {data.shifts.length === 0 ? <div className="mt-3"><StateView state="empty" title="Sin turnos" description="Sin turnos no hay tiempo planificado." /></div> : (
              <div className="mt-3">
                <Table caption="Turnos" head={["Turno", "Horario", "Descansos planificados", ""]} min="44rem">
                  {data.shifts.map((s) => {
                    const breaks = data.breaks.filter((b) => b.shift.id === s.id);
                    return (
                      <tr key={s.id} className="border-t border-line">
                        <td className={cell}><span className="font-technical font-semibold">{s.code}</span> {s.name}</td>
                        <td className={cell}>{s.start_time}–{s.end_time}{s.crosses_midnight ? " (cruza medianoche)" : ""}</td>
                        <td className={cell}>
                          {breaks.length === 0 ? <span className="text-muted">Sin descansos</span> : (
                            <ul className="space-y-1">
                              {breaks.map((b) => (
                                <li key={b.id} className="flex flex-wrap items-center gap-2">
                                  {b.name}: {b.start_time} · {b.minutes} min
                                  {editable && <button type="button" className="text-sm text-danger underline" onClick={() => setRemoving({ kind: "break", row: b })}>Retirar</button>}
                                </li>
                              ))}
                            </ul>
                          )}
                        </td>
                        <td className={cell} />
                      </tr>
                    );
                  })}
                </Table>
              </div>
            )}
          </section>
          <section>
            <h2 className="text-lg font-semibold text-heading">Festivos y excepciones</h2>
            {data.exceptions.length === 0 ? <div className="mt-3"><StateView state="empty" title="Sin excepciones" description="Todos los días siguen los turnos." /></div> : (
              <div className="mt-3">
                <Table caption="Excepciones por fecha" head={["Fecha", "Tipo", "Detalle", ""]} min="40rem">
                  {data.exceptions.map((e) => (
                    <tr key={e.id} className="border-t border-line">
                      <td className={cell}>{e.date}</td>
                      <td className={cell}>{EXCEPTION_LABEL[e.kind]}</td>
                      <td className={cell}>{e.name}{e.shift ? ` · turno ${e.shift.code}` : ""}{e.start_time ? ` · ${e.start_time}–${e.end_time}` : ""}</td>
                      <td className={`${cell} text-right`}>{editable && <Button type="button" variant="secondary" onClick={() => setRemoving({ kind: "exception", row: e })}>Retirar</Button>}</td>
                    </tr>
                  ))}
                </Table>
              </div>
            )}
          </section>
        </div>
      )}
      {adding === "break" && data && <BreakDialog calendar={data} onClose={() => setAdding(null)} onDone={() => { setAdding(null); done("Descanso agregado: el calendario sube de versión."); }} />}
      {adding === "exception" && data && <ExceptionDialog calendar={data} onClose={() => setAdding(null)} onDone={() => { setAdding(null); done("Excepción agregada: el calendario sube de versión."); }} />}
      {removing && (
        <ActionDialog<unknown>
          title={removing.kind === "break" ? "Retirar descanso" : "Retirar excepción"}
          description="No se borra: queda en las versiones anteriores del calendario."
          submitLabel="Retirar"
          destructive
          path={`/${removing.kind === "break" ? "calendar-breaks" : "calendar-exceptions"}/${removing.row.id}/remove/`}
          body={() => ({})}
          onClose={() => setRemoving(null)}
          onDone={() => { setRemoving(null); done("Retirado: el calendario sube de versión."); }}
        >
          {() => <p className="text-sm text-fg">{removing.row.name}</p>}
        </ActionDialog>
      )}
    </DowntimeLayout>
  );
}

function BreakDialog({ calendar, onClose, onDone }: { calendar: ProductionCalendar; onClose: () => void; onDone: () => void }) {
  const [shift, setShift] = useState(calendar.shifts[0]?.id ?? "");
  const [name, setName] = useState("");
  const [start, setStart] = useState("");
  const [minutes, setMinutes] = useState("30");
  return (
    <ActionDialog<ShiftBreak>
      title="Agregar descanso planificado"
      description="Se resta del tiempo planificado en cada día de ese turno."
      submitLabel="Agregar"
      path={`/production-calendars/${calendar.plant.id}/breaks/`}
      body={() => ({ shift, name: name.trim(), start_time: start, minutes: Number(minutes) })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Turno" error={fieldError(fields, "shift")} span={3} required><Select value={shift} onChange={(e) => setShift(e.target.value)}>{calendar.shifts.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}</Select></F>
          <F label="Nombre" error={fieldError(fields, "name")} span={3} required><TextInput value={name} maxLength={150} onChange={(e) => setName(e.target.value)} /></F>
          <F label="Inicio" error={fieldError(fields, "start_time")} span={3} required><TextInput type="time" value={start} onChange={(e) => setStart(e.target.value)} /></F>
          <F label="Minutos" error={fieldError(fields, "minutes")} span={3} required><TextInput type="number" min={1} max={480} value={minutes} onChange={(e) => setMinutes(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

function ExceptionDialog({ calendar, onClose, onDone }: { calendar: ProductionCalendar; onClose: () => void; onDone: () => void }) {
  const [day, setDay] = useState("");
  const [kind, setKind] = useState<ExceptionKind>("holiday");
  const [shift, setShift] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [name, setName] = useState("");
  return (
    <ActionDialog<CalendarException>
      title="Agregar excepción"
      description="Festivo: no hay producción en todo el día. Sin producción: todo el día o un turno. Turno extra: horario adicional."
      submitLabel="Agregar"
      path={`/production-calendars/${calendar.plant.id}/exceptions/`}
      body={() => ({
        date: day, kind, name: name.trim(),
        ...(kind === "no_production" && shift ? { shift } : {}),
        ...(kind === "extra_shift" ? { start_time: start, end_time: end } : {}),
      })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Fecha" error={fieldError(fields, "date")} span={3} required><TextInput type="date" value={day} onChange={(e) => setDay(e.target.value)} /></F>
          <F label="Tipo" error={fieldError(fields, "kind")} span={3}><Select value={kind} onChange={(e) => setKind(e.target.value as ExceptionKind)}>{(Object.keys(EXCEPTION_LABEL) as ExceptionKind[]).map((k) => <option key={k} value={k}>{EXCEPTION_LABEL[k]}</option>)}</Select></F>
          {kind === "no_production" && (
            <F label="Turno" hint="Vacío: todo el día." error={fieldError(fields, "shift")} span={6}><Select value={shift} onChange={(e) => setShift(e.target.value)}><option value="">Todo el día</option>{calendar.shifts.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}</Select></F>
          )}
          {kind === "extra_shift" && (
            <>
              <F label="Inicio" error={fieldError(fields, "start_time")} span={3} required><TextInput type="time" value={start} onChange={(e) => setStart(e.target.value)} /></F>
              <F label="Fin" error={fieldError(fields, "end_time")} span={3} required><TextInput type="time" value={end} onChange={(e) => setEnd(e.target.value)} /></F>
            </>
          )}
          <F label="Nombre" error={fieldError(fields, "name")} span={6} required><TextInput value={name} maxLength={150} onChange={(e) => setName(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}
