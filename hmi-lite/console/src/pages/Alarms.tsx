import { BellRing, CheckCheck, Pencil, Plus, Trash2, WifiOff } from "lucide-react";
import { useState } from "react";
import { useSession } from "../App";
import {
  ALARM_KIND,
  ALARM_STATE,
  ApiError,
  EVENT_KIND,
  SEVERITY,
  api,
  formatTime,
  type AlarmEvent,
  type AlarmItem,
  type AlarmRule,
  type Page,
  type Severity,
} from "../api";
import { TagPicker, useTagNames } from "../hmi/TagPicker";
import { useLive } from "../hmi/live";
import { Badge, Button, Card, Confirm, Field, Modal, PageHeader, Pager, StateView, Table, inputClass, useParams, useQuery } from "../ui";

const TABS = [
  { key: "activas", label: "Activas" },
  { key: "historial", label: "Historial" },
  { key: "reglas", label: "Reglas" },
];

function formatAlarmValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "Activo" : "Inactivo";
  if (typeof value === "number") return value.toLocaleString("es-CO", { maximumFractionDigits: 3 });
  return String(value);
}

export function Alarms() {
  const [params, setParams] = useParams();
  const tab = params.get("vista") ?? "activas";
  return (
    <>
      <PageHeader title="Alarmas" subtitle="Alarmas del nodo. Reconocer deja constancia con tu comentario; la alarma sigue hasta que el proceso vuelve a normal." />
      <div role="tablist" aria-label="Vistas de alarmas" className="mb-4 flex gap-1">
        {TABS.map((t) => (
          <button key={t.key} role="tab" type="button" aria-selected={tab === t.key} onClick={() => setParams({ vista: t.key })}
            className={`ig-touch min-h-11 rounded-lg px-4 text-sm font-semibold ${tab === t.key ? "bg-accent text-on-accent" : "border border-line bg-card text-fg hover:bg-subtle"}`}>
            {t.label}
          </button>
        ))}
      </div>
      {tab === "activas" && <Active />}
      {tab === "historial" && <History />}
      {tab === "reglas" && <Rules />}
    </>
  );
}

function Active() {
  const me = useSession();
  const live = useLive([], true);
  const [acknowledging, setAcknowledging] = useState<AlarmItem | null>(null);
  const items = live.alarms?.results ?? [];
  return (
    <Card title={live.alarms ? `${live.alarms.summary.active} activas · ${live.alarms.summary.unacknowledged} sin reconocer` : "Alarmas activas"}>
      {!live.connected && (
        <p role="alert" className="mb-3 flex items-center gap-2 rounded-lg bg-danger-soft p-2 text-sm text-danger">
          <WifiOff size={16} aria-hidden="true" /> Desconectado. Reintentando.
        </p>
      )}
      <StateView loading={!live.alarms} empty={items.length === 0} emptyText="No hay alarmas activas ni pendientes de reconocer.">
        <Table head={["Severidad", "Alarma", "Estado", "Valor", "Desde", ""]}>
          {items.map((a) => (
            <tr key={a.rule_id}>
              <td className="px-3 py-2"><Badge tone={SEVERITY[a.severity].tone}>{SEVERITY[a.severity].label}</Badge></td>
              <td className="px-3 py-2"><span className="font-medium">{a.message}</span><br /><span className="text-xs text-muted">{a.rule_code} · {a.tag_code}</span></td>
              <td className="px-3 py-2">
                <Badge tone={ALARM_STATE[a.state].tone}>{ALARM_STATE[a.state].label}</Badge>
                {!a.evaluable && <><br /><span className="text-xs text-muted">Sin dato confiable: no se evalúa</span></>}
              </td>
              <td className="px-3 py-2 font-technical">{formatAlarmValue(a.value)}</td>
              <td className="px-3 py-2 text-muted">{formatTime(a.since)}</td>
              <td className="px-3 py-2">
                {me.can_acknowledge && (a.state === "active_unack" || a.state === "returned_unack") && (
                  <Button icon={CheckCheck} onClick={() => setAcknowledging(a)}>Reconocer</Button>
                )}
              </td>
            </tr>
          ))}
        </Table>
      </StateView>
      {acknowledging && <AckDialog alarm={acknowledging} onClose={() => setAcknowledging(null)} />}
    </Card>
  );
}

function AckDialog({ alarm, onClose }: { alarm: AlarmItem; onClose: () => void }) {
  const [comment, setComment] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit() {
    setBusy(true);
    try {
      await api(`/alarms/${alarm.rule_id}/acknowledge`, { method: "POST", body: { comment } });
      onClose();
    } catch (exc) {
      setError(exc as ApiError);
      setBusy(false);
    }
  }
  return (
    <Modal title={`Reconocer ${alarm.rule_code}`} onClose={onClose}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" icon={CheckCheck} disabled={busy || comment.trim().length < 3} onClick={submit}>Reconocer</Button></>}>
      <p className="mb-3 text-sm">{alarm.message} · <Badge tone={SEVERITY[alarm.severity].tone}>{SEVERITY[alarm.severity].label}</Badge></p>
      <Field label="Comentario" hint="Obligatorio: qué se revisó o qué se hizo (3 a 500 caracteres)." error={error?.fields.comment}>
        {(id) => <textarea id={id} className={`${inputClass} min-h-24 py-2`} maxLength={500} value={comment} onChange={(e) => setComment(e.target.value)} />}
      </Field>
      {error && !error.fields.comment && <p role="alert" className="mt-2 text-sm text-danger">{error.message}</p>}
    </Modal>
  );
}

function History() {
  const [params, setParams] = useParams();
  const page = Number(params.get("page") ?? "1");
  const query = new URLSearchParams({ page: String(page), page_size: "50" });
  for (const key of ["kind", "severity"]) if (params.get(key)) query.set(key, params.get(key)!);
  const { data, error, loading } = useQuery<Page<AlarmEvent>>(`/alarms/events?${query}`, 5000);
  return (
    <Card>
      <div className="mb-3 flex flex-wrap gap-2">
        <select aria-label="Filtrar por evento" className={`${inputClass} max-w-64`} value={params.get("kind") ?? ""} onChange={(e) => setParams({ kind: e.target.value })}>
          <option value="">Todos los eventos</option>
          {Object.entries(EVENT_KIND).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <select aria-label="Filtrar por severidad" className={`${inputClass} max-w-48`} value={params.get("severity") ?? ""} onChange={(e) => setParams({ severity: e.target.value })}>
          <option value="">Todas las severidades</option>
          {(Object.keys(SEVERITY) as Severity[]).map((s) => <option key={s} value={s}>{SEVERITY[s].label}</option>)}
        </select>
      </div>
      <StateView loading={loading} error={error} empty={!data || data.count === 0} emptyText="Sin eventos de alarma en los últimos 90 días.">
        {data && (
          <>
            <Table head={["Momento", "Evento", "Alarma", "Severidad", "Valor", "Quién y comentario"]}>
              {data.results.map((e) => (
                <tr key={e.id}>
                  <td className="px-3 py-2 text-muted">{formatTime(e.at)}</td>
                  <td className="px-3 py-2">{EVENT_KIND[e.kind]}<br /><span className="text-xs text-muted">{ALARM_STATE[e.state_after].label}</span></td>
                  <td className="px-3 py-2"><span className="font-medium">{e.message}</span><br /><span className="text-xs text-muted">{e.rule_code} · {e.tag_code}</span></td>
                  <td className="px-3 py-2"><Badge tone={SEVERITY[e.severity].tone}>{SEVERITY[e.severity].label}</Badge></td>
                  <td className="px-3 py-2 font-technical">{formatAlarmValue(e.value)}</td>
                  <td className="px-3 py-2">{e.actor ?? "Sistema"}{e.comment && <><br /><span className="text-xs text-muted">{e.comment}</span></>}</td>
                </tr>
              ))}
            </Table>
            <Pager count={data.count} page={page} size={50} onPage={(p) => setParams({ page: String(p) })} />
          </>
        )}
      </StateView>
    </Card>
  );
}

function Rules() {
  const me = useSession();
  const { data, error, loading, reload } = useQuery<{ count: number; results: AlarmRule[] }>("/alarms/rules");
  const [editing, setEditing] = useState<AlarmRule | "new" | null>(null);
  const [deleting, setDeleting] = useState<AlarmRule | null>(null);
  return (
    <Card title={data ? `${data.count} reglas` : "Reglas"} actions={me.can_configure && <Button variant="primary" icon={Plus} onClick={() => setEditing("new")}>Nueva regla</Button>}>
      <StateView loading={loading} error={error} empty={!data || data.count === 0} emptyText="Aún no hay reglas de alarma.">
        {data && (
          <Table head={["Regla", "Tag", "Condición", "Severidad", "Estado", ""]}>
            {data.results.map((r) => (
              <tr key={r.id}>
                <td className="px-3 py-2"><span className="font-medium">{r.code}</span><br /><span className="text-xs text-muted">{r.message}</span></td>
                <td className="px-3 py-2">{r.tag_code}</td>
                <td className="px-3 py-2 text-sm">
                  {r.kind === "digital" ? `Cuando es ${r.threshold === "true" ? "activo" : "inactivo"}` : `${r.kind === "high" ? ">" : "<"} ${r.threshold} · histéresis ${r.hysteresis}`}
                  {r.delay_s > 0 && <><br /><span className="text-xs text-muted">Retardo {r.delay_s} s</span></>}
                </td>
                <td className="px-3 py-2"><Badge tone={SEVERITY[r.severity].tone}>{SEVERITY[r.severity].label}</Badge></td>
                <td className="px-3 py-2">{r.enabled ? <Badge tone="success">Habilitada</Badge> : <Badge tone="neutral">Deshabilitada</Badge>}</td>
                <td className="px-3 py-2">
                  {me.can_configure && (
                    <div className="flex justify-end gap-1">
                      <Button variant="ghost" icon={Pencil} onClick={() => setEditing(r)}>Editar</Button>
                      <Button variant="ghost" icon={Trash2} onClick={() => setDeleting(r)}>Eliminar</Button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </Table>
        )}
      </StateView>
      {editing && <RuleForm rule={editing === "new" ? null : editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); reload(); }} />}
      {deleting && (
        <Confirm title="Eliminar regla" danger confirm="Eliminar" onClose={() => setDeleting(null)}
          text={`Se eliminará ${deleting.code}. Sus eventos quedan en el historial; si la alarma estaba activa se registra el cierre.`}
          onConfirm={async () => { await api(`/alarms/rules/${deleting.id}`, { method: "DELETE" }); reload(); }} />
      )}
    </Card>
  );
}

function RuleForm({ rule, onClose, onDone }: { rule: AlarmRule | null; onClose: () => void; onDone: () => void }) {
  const [form, setForm] = useState({
    code: rule?.code ?? "",
    tag_id: rule?.tag_id ?? "",
    kind: rule?.kind ?? "high",
    threshold: rule?.threshold ?? "",
    hysteresis: rule?.hysteresis ?? "0",
    delay_s: String(rule?.delay_s ?? 0),
    severity: rule?.severity ?? "high",
    message: rule?.message ?? "",
    enabled: rule?.enabled ?? true,
  });
  const [error, setError] = useState<ApiError | null>(null);
  const [names, remember] = useTagNames(form.tag_id ? [form.tag_id] : []);
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const digital = form.kind === "digital";
  async function save() {
    const body = {
      tag_id: form.tag_id,
      kind: form.kind,
      threshold: digital ? form.threshold === "true" : form.threshold,
      hysteresis: digital ? 0 : form.hysteresis || 0,
      delay_s: Number(form.delay_s),
      severity: form.severity,
      message: form.message,
      enabled: form.enabled,
    };
    try {
      if (rule) await api(`/alarms/rules/${rule.id}`, { method: "PATCH", body: { ...body, row_version: rule.row_version } });
      else await api("/alarms/rules", { method: "POST", body: { ...body, code: form.code } });
      onDone();
    } catch (exc) {
      setError(exc as ApiError);
    }
  }
  return (
    <Modal title={rule ? `Editar ${rule.code}` : "Nueva regla de alarma"} onClose={onClose}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" icon={BellRing} onClick={save}>Guardar</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        {!rule && <Field label="Código" error={error?.fields.code}>{(id) => <input id={id} className={inputClass} value={form.code} onChange={(e) => set({ code: e.target.value })} />}</Field>}
        <Field label="Tipo" error={error?.fields.kind}>
          {(id) => (
            <select id={id} className={inputClass} value={form.kind} onChange={(e) => set({ kind: e.target.value as AlarmRule["kind"], tag_id: "", threshold: e.target.value === "digital" ? "true" : "" })}>
              {Object.entries(ALARM_KIND).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </select>
          )}
        </Field>
        <div className="sm:col-span-2">
          <Field label="Tag" error={error?.fields.tag_id}>
            {(id) => <TagPicker id={id} value={form.tag_id || undefined} types={digital ? ["bool"] : ["int", "float"]} names={names} onRemember={remember} allowEmpty={false} onChange={(t) => set({ tag_id: t ?? "" })} />}
          </Field>
        </div>
        {digital ? (
          <Field label="Se activa cuando el tag está" error={error?.fields.threshold}>
            {(id) => <select id={id} className={inputClass} value={form.threshold} onChange={(e) => set({ threshold: e.target.value })}><option value="true">Activo</option><option value="false">Inactivo</option></select>}
          </Field>
        ) : (
          <>
            <Field label={form.kind === "high" ? "Se activa por encima de" : "Se activa por debajo de"} error={error?.fields.threshold}>
              {(id) => <input id={id} inputMode="decimal" className={inputClass} value={form.threshold} onChange={(e) => set({ threshold: e.target.value })} />}
            </Field>
            <Field label="Histéresis" hint="Margen para volver a normal y evitar que oscile." error={error?.fields.hysteresis}>
              {(id) => <input id={id} inputMode="decimal" className={inputClass} value={form.hysteresis} onChange={(e) => set({ hysteresis: e.target.value })} />}
            </Field>
          </>
        )}
        <Field label="Retardo (segundos)" hint="La condición debe durar este tiempo para activar (0 a 3.600)." error={error?.fields.delay_s}>
          {(id) => <input id={id} type="number" min={0} max={3600} className={inputClass} value={form.delay_s} onChange={(e) => set({ delay_s: e.target.value })} />}
        </Field>
        <Field label="Severidad" error={error?.fields.severity}>
          {(id) => (
            <select id={id} className={inputClass} value={form.severity} onChange={(e) => set({ severity: e.target.value as Severity })}>
              {(Object.keys(SEVERITY) as Severity[]).map((s) => <option key={s} value={s}>{SEVERITY[s].label}</option>)}
            </select>
          )}
        </Field>
        <div className="sm:col-span-2">
          <Field label="Mensaje" error={error?.fields.message}>{(id) => <input id={id} className={inputClass} maxLength={200} value={form.message} onChange={(e) => set({ message: e.target.value })} />}</Field>
        </div>
        <label className="flex min-h-11 items-center gap-2 text-sm">
          <input type="checkbox" className="h-5 w-5" checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> Habilitada
        </label>
        {error && !Object.keys(error.fields).length && <p role="alert" className="text-sm text-danger sm:col-span-2">{error.message}</p>}
      </div>
    </Modal>
  );
}
