import { useMemo, useState, type FormEvent, type ReactNode } from "react";
import { ClipboardCheck, FlagTriangleRight, Plus, ShieldCheck } from "lucide-react";
import { ApiError } from "../../api/client";
import type { Page } from "../../api/catalog";
import {
  createKnownIssue, createRun, incidentEvent, openIncident, recordResult, signAcceptance, updateKnownIssue,
  type Acceptance, type Incident, type KnownIssue, type Option, type PilotRun, type PilotRunDetail, type ResultStatus, type Scenario, type Severity,
} from "../../api/release";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import type { Tone } from "../../data/mock";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { href, updateParams } from "../../router";
import { useCaps } from "../catalog/common";
import { Panel, formatDateTime } from "../reporting/common";
import { NoAccess } from "../security/common";

const RESULT_TONE: Record<ResultStatus | "pending", Tone> = { passed: "success", failed: "danger", blocked: "warning", pending: "neutral" };
const RESULT_LABEL: Record<ResultStatus | "pending", string> = { passed: "Aprobado", failed: "Fallido", blocked: "Bloqueado", pending: "Pendiente" };
const SEVERITY_TONE: Record<Severity, Tone> = { S1: "danger", S2: "danger", S3: "warning", S4: "info" };
const TONE_TEXT = { success: "text-success", danger: "text-danger", warning: "text-warning", neutral: "text-heading" } as const;
const DECISION_TONE: Record<Acceptance["decision"], Tone> = { go: "success", no_go: "danger", postpone: "warning" };

function errorText(reason: unknown) {
  const e = reason instanceof ApiError ? reason : new ApiError(0, String(reason));
  return [e.message, ...Object.values(e.fields).flat()].join(" ");
}

function Label({ text, children }: { text: string; children: ReactNode }) {
  return <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">{text}</span>{children}</label>;
}

function useSubmit() {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy(false);
    }
  };
  return { error, busy, run };
}

function PageTitle({ title, description, actions }: { title: string; description: string; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <p className="text-sm font-semibold text-accent-text">Liberación</p>
        <h1 className="mt-1 text-2xl font-bold tracking-tight text-heading sm:text-3xl">{title}</h1>
        <p className="mt-2 text-sm text-muted">{description}</p>
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

// --- Rondas ---------------------------------------------------------------------------------

function NewRunDialog({ onClose, onDone }: { onClose: () => void; onDone: (run: PilotRun) => void }) {
  const { plants } = useOrgContext();
  const [plant, setPlant] = useState(plants[0]?.id ?? "");
  const [name, setName] = useState("");
  const [segment, setSegment] = useState("");
  const { error, busy, run } = useSubmit();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => onDone(await createRun({ plant, name, segment })));
  };
  return (
    <Modal title="Nueva ronda de piloto" description="Una planta prueba la versión instalada con los escenarios por rol." onClose={onClose}>
      <form onSubmit={submit} className="space-y-4 px-5 py-5 sm:px-6">
        <Label text="Planta"><Select value={plant} onChange={(e) => setPlant(e.target.value)} required>
          {plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </Select></Label>
        <Label text="Nombre"><TextInput value={name} onChange={(e) => setName(e.target.value)} required maxLength={120} placeholder="Piloto planta 1 · enero" /></Label>
        <Label text="Segmento (opcional)"><TextInput value={segment} onChange={(e) => setSegment(e.target.value)} maxLength={80} placeholder="Concentrados, lácteos…" /></Label>
        {error && <Alert tone="danger">{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy || !plant || !name.trim()}>Crear ronda</Button>
        </div>
      </form>
    </Modal>
  );
}

export function PilotPage() {
  const caps = useCaps();
  const [tick, setTick] = useState(0);
  const runs = useApi<Page<PilotRun>>(caps.view_pilot ? "/pilot/runs/?page_size=50" : null, tick);
  const [creating, setCreating] = useState(false);
  if (!caps.view_pilot) return <NoAccess />;
  return (
    <>
      <PageTitle
        title="Piloto"
        description="Rondas de prueba por planta: escenarios por rol con evidencia, incidencias S1 a S4 y el acta de go/no-go que firma el administrador corporativo."
        actions={<>
          <a className="ig-touch inline-flex min-h-11 items-center rounded-lg border border-line-strong bg-card px-4 text-sm font-semibold text-fg hover:bg-subtle" href={href("/piloto/problemas")}>Problemas conocidos</a>
          {caps.record_pilot && <Button type="button" onClick={() => setCreating(true)}><Plus size={16} aria-hidden="true" />Nueva ronda</Button>}
        </>}
      />
      {runs.error ? <ApiErrorView error={runs.error} onRetry={runs.reload} /> : !runs.data ? <StateView state="loading" /> : runs.data.results.length === 0 ? (
        <StateView state="empty" title="Sin rondas de piloto" description={caps.record_pilot ? "Crea la primera ronda para una planta." : "Aún no hay rondas en tu alcance."} />
      ) : (
        <ul className="grid gap-3 md:grid-cols-2">
          {runs.data.results.map((r) => (
            <li key={r.id}>
              <a href={href("/piloto/ronda", { id: r.id })} className="block rounded-2xl border border-line bg-card p-4 hover:border-accent">
                <div className="flex items-start justify-between gap-2">
                  <div><p className="font-semibold text-heading">{r.name}</p><p className="text-sm text-muted">{r.company.name} · {r.plant.name}{r.segment ? ` · ${r.segment}` : ""}</p></div>
                  <StatusBadge tone={r.status === "accepted" ? "success" : "info"}>{r.status_label}</StatusBadge>
                </div>
                <p className="mt-2 text-xs text-muted">Versión {r.version} · creada {formatDateTime(r.created_at)}</p>
              </a>
            </li>
          ))}
        </ul>
      )}
      {creating && <NewRunDialog onClose={() => setCreating(false)} onDone={(run) => { setCreating(false); setTick((t) => t + 1); window.location.hash = href("/piloto/ronda", { id: run.id }); }} />}
    </>
  );
}

// --- Detalle de una ronda ---------------------------------------------------------------------

function ResultDialog({ run, scenario, incidents, onClose, onDone }: { run: PilotRunDetail; scenario: Scenario; incidents: Incident[]; onClose: () => void; onDone: () => void }) {
  const [status, setStatus] = useState<ResultStatus>("passed");
  const [evidence, setEvidence] = useState("");
  const [notes, setNotes] = useState("");
  const [incident, setIncident] = useState("");
  const { error, busy, run: submitWith } = useSubmit();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void submitWith(async () => {
      await recordResult({ run: run.id, scenario: scenario.id, status, evidence, notes, incident: incident || null });
      onDone();
    });
  };
  return (
    <Modal title={`${scenario.code} · ${scenario.title}`} description={`Rol: ${scenario.role}. Resultado esperado: ${scenario.expected}`} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4 px-5 py-5 sm:px-6">
        <ol className="list-decimal space-y-1 pl-5 text-sm">{scenario.steps.map((s) => <li key={s}>{s}</li>)}</ol>
        <fieldset>
          <legend className="mb-1.5 text-sm font-medium text-fg">Resultado</legend>
          <div className="flex flex-wrap gap-2">
            {(["passed", "failed", "blocked"] as ResultStatus[]).map((s) => (
              <label key={s} className={`ig-touch inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border px-3 text-sm ${status === s ? "border-accent bg-accent-soft" : "border-line"}`}>
                <input type="radio" name="status" value={s} checked={status === s} onChange={() => setStatus(s)} />{RESULT_LABEL[s]}
              </label>
            ))}
          </div>
        </fieldset>
        <Label text="Evidencia"><TextArea value={evidence} onChange={(e) => setEvidence(e.target.value)} rows={2} required maxLength={2000} placeholder="Qué se vio y dónde quedó la captura o el archivo." /></Label>
        <Label text={status === "passed" ? "Observaciones (opcional)" : "Qué falló o qué lo bloqueó"}><TextArea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} required={status !== "passed"} maxLength={2000} /></Label>
        {status !== "passed" && incidents.length > 0 && (
          <Label text="Incidencia relacionada (opcional)"><Select value={incident} onChange={(e) => setIncident(e.target.value)}>
            <option value="">Ninguna</option>{incidents.map((i) => <option key={i.id} value={i.id}>{i.code} · {i.title}</option>)}
          </Select></Label>
        )}
        {error && <Alert tone="danger">{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy || !evidence.trim() || (status !== "passed" && !notes.trim())}>Registrar</Button>
        </div>
      </form>
    </Modal>
  );
}

function NewIncidentDialog({ runId, components, onClose, onDone }: { runId: string; components: Option[]; onClose: () => void; onDone: () => void }) {
  const [severity, setSeverity] = useState<Severity>("S3");
  const [component, setComponent] = useState(components[0]?.code ?? "");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const { error, busy, run } = useSubmit();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => { await openIncident(runId, { severity, component, title, description }); onDone(); });
  };
  return (
    <Modal title="Abrir incidencia" description="S1 detiene la operación; S2 no tiene alternativa; S3 tiene alternativa; S4 es cosmética." onClose={onClose}>
      <form onSubmit={submit} className="space-y-4 px-5 py-5 sm:px-6">
        <div className="grid gap-3 sm:grid-cols-2">
          <Label text="Severidad"><Select value={severity} onChange={(e) => setSeverity(e.target.value as Severity)}>
            {(["S1", "S2", "S3", "S4"] as Severity[]).map((s) => <option key={s} value={s}>{s}</option>)}
          </Select></Label>
          <Label text="Componente"><Select value={component} onChange={(e) => setComponent(e.target.value)}>
            {components.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
          </Select></Label>
        </div>
        <Label text="Título"><TextInput value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} /></Label>
        <Label text="Descripción"><TextArea value={description} onChange={(e) => setDescription(e.target.value)} rows={3} required maxLength={2000} placeholder="Pasos para reproducir, qué se esperaba y qué pasó." /></Label>
        {error && <Alert tone="danger">{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy || !title.trim() || !description.trim()}>Abrir</Button>
        </div>
      </form>
    </Modal>
  );
}

function IncidentDialog({ id, canRecord, onClose, onChanged }: { id: string; canRecord: boolean; onClose: () => void; onChanged: () => void }) {
  const [tick, setTick] = useState(0);
  const incident = useApi<Incident>(`/pilot/incidents/${id}/`, tick);
  const [text, setText] = useState("");
  const { error, busy, run } = useSubmit();
  const act = (action: string, extra: Record<string, string> = {}) =>
    void run(async () => { await incidentEvent(id, { action, text, ...extra }); setText(""); setTick((t) => t + 1); onChanged(); });
  const item = incident.data;
  return (
    <Modal title={item ? `${item.code} · ${item.title}` : "Incidencia"} description={item ? `${item.severity_label} · ${item.component_label} · ${item.status_label}` : undefined} onClose={onClose}>
      <div className="space-y-4 px-5 py-5 sm:px-6">
        {incident.error ? <ApiErrorView error={incident.error} onRetry={incident.reload} /> : !item ? <StateView state="loading" /> : (
          <>
            <p className="whitespace-pre-line text-sm">{item.description}</p>
            {item.resolution && <Alert tone="success">Resolución: {item.resolution}</Alert>}
            <ol className="space-y-2 border-l-2 border-line pl-4 text-sm">
              {(item.events ?? []).map((e) => (
                <li key={e.id}>
                  <p className="text-xs text-muted">{formatDateTime(e.created_at)} · {e.actor?.display_name ?? ""}</p>
                  <p><b className="text-heading">{{ opened: "Abierta", note: "Nota", status: "Estado", severity: "Severidad", resolved: "Resuelta", reopened: "Reabierta" }[e.kind] ?? e.kind}</b>
                    {e.data.from ? ` ${e.data.from} → ${e.data.to}` : ""}{e.text ? `: ${e.text}` : ""}</p>
                </li>
              ))}
            </ol>
            {canRecord && (
              <div className="space-y-2">
                <Label text="Texto"><TextArea value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={2000} placeholder="Nota, resolución o motivo para reabrir." /></Label>
                {error && <Alert tone="danger">{error}</Alert>}
                <div className="flex flex-wrap gap-2">
                  <Button type="button" variant="secondary" disabled={busy || !text.trim()} onClick={() => act("note")}>Agregar nota</Button>
                  {item.status === "open" && <Button type="button" variant="secondary" disabled={busy} onClick={() => act("status", { status: "in_progress" })}>En atención</Button>}
                  {item.status !== "resolved" ? (
                    <Button type="button" disabled={busy || !text.trim()} onClick={() => act("resolve")}>Resolver</Button>
                  ) : (
                    <Button type="button" variant="secondary" disabled={busy || !text.trim()} onClick={() => act("reopen")}>Reabrir</Button>
                  )}
                  {item.status !== "resolved" && (
                    <Select aria-label="Cambiar severidad" className="w-auto" value="" onChange={(e) => e.target.value && act("severity", { severity: e.target.value })}>
                      <option value="">Cambiar severidad</option>
                      {(["S1", "S2", "S3", "S4"] as Severity[]).filter((s) => s !== item.severity).map((s) => <option key={s} value={s}>{s}</option>)}
                    </Select>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}

function AcceptancePanel({ run, onSigned }: { run: PilotRunDetail; onSigned: () => void }) {
  const [tick, setTick] = useState(0);
  const records = useApi<{ items: Acceptance[] }>(`/pilot/runs/${run.id}/acceptance/`, tick);
  const [decision, setDecision] = useState<Acceptance["decision"]>("postpone");
  const [reason, setReason] = useState("");
  const [conditions, setConditions] = useState("");
  const { error, busy, run: submitWith } = useSubmit();
  const s = run.summary;
  const rows: [string, boolean, string][] = [
    ["Escenarios aprobados", s.passed === s.scenarios, `${s.passed} de ${s.scenarios}`],
    ["Sin escenarios fallidos ni bloqueados", s.failed + s.blocked === 0, `${s.failed} fallidos · ${s.blocked} bloqueados`],
    ["Sin escenarios pendientes", s.pending === 0, `${s.pending} pendientes`],
    ["Sin incidencias S1 o S2 abiertas", s.blocking_incidents === 0, `S1 ${s.open_incidents.S1} · S2 ${s.open_incidents.S2}`],
    ["Problemas conocidos documentados", true, `${s.known_issues_open} vigentes`],
  ];
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void submitWith(async () => { await signAcceptance(run.id, { decision, reason, conditions }); setReason(""); setConditions(""); setTick((t) => t + 1); onSigned(); });
  };
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="Matriz go/no-go">
        <table className="w-full text-sm">
          <caption className="sr-only">Criterios para liberar</caption>
          <tbody className="divide-y divide-line">
            {rows.map(([label, ok, detail]) => (
              <tr key={label}><th scope="row" className="py-2 text-left font-medium">{label}</th><td className="py-2 text-muted">{detail}</td><td className="py-2 text-right"><StatusBadge tone={ok ? "success" : "danger"}>{ok ? "Cumple" : "No cumple"}</StatusBadge></td></tr>
            ))}
          </tbody>
        </table>
        {run.go_blockers.length > 0 && <p className="mt-3 text-sm text-muted">Para un go falta: {run.go_blockers.join("; ")}.</p>}
      </Panel>
      <Panel title="Actas">
        {run.can_approve && (
          <form onSubmit={submit} className="mb-4 space-y-3">
            <Label text="Decisión"><Select value={decision} onChange={(e) => setDecision(e.target.value as Acceptance["decision"])}>
              <option value="go" disabled={run.go_blockers.length > 0}>Go (liberar)</option><option value="no_go">No-go (no liberar)</option><option value="postpone">Aplazar</option>
            </Select></Label>
            <Label text="Motivo"><TextArea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} required maxLength={2000} /></Label>
            <Label text={decision === "go" ? "Plan de soporte (obligatorio)" : "Condiciones (opcional)"}><TextArea value={conditions} onChange={(e) => setConditions(e.target.value)} rows={2} required={decision === "go"} maxLength={2000} placeholder="Quién atiende, horario, canal y duración del acompañamiento." /></Label>
            {error && <Alert tone="danger">{error}</Alert>}
            <Button type="submit" disabled={busy || !reason.trim() || (decision === "go" && !conditions.trim())}><ShieldCheck size={16} aria-hidden="true" />Firmar acta</Button>
            <p className="text-xs text-muted">El acta es inmutable: queda con el resumen de este momento, la versión y tu nombre.</p>
          </form>
        )}
        {!run.can_approve && run.status === "open" && <p className="mb-3 text-sm text-muted">Solo un administrador corporativo firma el go/no-go.</p>}
        {records.data && records.data.items.length === 0 && <p className="text-sm text-muted">Sin actas firmadas.</p>}
        <ul className="space-y-3">
          {(records.data?.items ?? []).map((a) => (
            <li key={a.id} className="rounded-xl border border-line p-3 text-sm">
              <p className="flex flex-wrap items-center justify-between gap-2"><StatusBadge tone={DECISION_TONE[a.decision]}>{a.decision_label}</StatusBadge><span className="text-xs text-muted">{formatDateTime(a.created_at)} · {a.approved_by?.display_name ?? ""}</span></p>
              <p className="mt-2">{a.reason}</p>
              {a.conditions && <p className="mt-1 text-muted">Soporte: {a.conditions}</p>}
              <p className="mt-1 text-xs text-muted">Versión {a.version} · {a.summary.passed}/{a.summary.scenarios} aprobados · {a.summary.blocking_incidents} S1/S2 abiertas</p>
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  );
}

export function PilotRunPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const id = params.get("id") ?? "";
  const tab = params.get("tab") ?? "escenarios";
  const role = params.get("rol") ?? "";
  const [tick, setTick] = useState(0);
  const run = useApi<PilotRunDetail>(caps.view_pilot && id ? `/pilot/runs/${id}/` : null, tick);
  const incidents = useApi<Page<Incident>>(caps.view_pilot && id ? `/pilot/runs/${id}/incidents/?page_size=100` : null, tick);
  const catalog = useApi<{ components: Option[] }>(caps.view_pilot ? "/pilot/scenarios/" : null);
  const [recording, setRecording] = useState<Scenario | null>(null);
  const [newIncident, setNewIncident] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const roles = useMemo(() => [...new Set((run.data?.scenarios ?? []).map((s) => s.role))], [run.data]);
  if (!caps.view_pilot) return <NoAccess />;
  if (run.error) return <ApiErrorView error={run.error} onRetry={run.reload} />;
  if (!run.data) return <StateView state="loading" />;
  const r = run.data;
  const refresh = () => setTick((t) => t + 1);
  const shown = r.scenarios.filter((s) => !role || s.role === role);
  const tabs = [["escenarios", "Escenarios"], ["incidencias", "Incidencias"], ["aceptacion", "Aceptación"]] as const;
  return (
    <>
      <PageTitle
        title={r.name}
        description={`${r.company.name} · ${r.plant.name}${r.segment ? ` · ${r.segment}` : ""} · versión ${r.version}`}
        actions={<StatusBadge tone={r.status === "accepted" ? "success" : "info"}>{r.status_label}</StatusBadge>}
      />
      <dl className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-5">
        {([["Aprobados", r.summary.passed, "success"], ["Fallidos", r.summary.failed, "danger"], ["Bloqueados", r.summary.blocked, "warning"], ["Pendientes", r.summary.pending, "neutral"], ["S1/S2 abiertas", r.summary.blocking_incidents, "danger"]] as const).map(([label, value, tone]) => (
          <div key={label} className="rounded-2xl border border-line bg-card p-4"><dt className="text-sm text-muted">{label}</dt><dd className={`mt-1 text-2xl font-bold ${value && tone !== "neutral" ? TONE_TEXT[tone] : "text-heading"}`}>{value}</dd></div>
        ))}
      </dl>
      <nav aria-label="Secciones de la ronda" className="mb-4 border-b border-line">
        <ul className="flex gap-1">
          {tabs.map(([code, label]) => (
            <li key={code}><a href={href("/piloto/ronda", { id, tab: code })} aria-current={tab === code ? "page" : undefined} className={`ig-touch inline-flex min-h-11 items-center border-b-2 px-4 text-sm font-semibold ${tab === code ? "border-accent text-heading" : "border-transparent text-muted hover:text-fg"}`}>{label}</a></li>
          ))}
        </ul>
      </nav>
      {tab === "escenarios" && (
        <>
          <div className="mb-3 max-w-xs">
            <Label text="Rol"><Select value={role} onChange={(e) => updateParams({ rol: e.target.value || null })}>
              <option value="">Todos los roles</option>{roles.map((x) => <option key={x} value={x}>{x} ({r.summary.by_role[x]?.passed ?? 0}/{(r.summary.by_role[x]?.passed ?? 0) + (r.summary.by_role[x]?.failed ?? 0) + (r.summary.by_role[x]?.blocked ?? 0) + (r.summary.by_role[x]?.pending ?? 0)})</option>)}
            </Select></Label>
          </div>
          <ul className="space-y-2">
            {shown.map((s) => {
              const status = s.result?.status ?? "pending";
              return (
                <li key={s.id} className="flex flex-wrap items-start justify-between gap-3 rounded-2xl border border-line bg-card p-4">
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold text-heading"><span className="font-technical text-xs text-muted">{s.code}</span> {s.title}</p>
                    <p className="text-sm text-muted">{s.role} · {s.component_label}</p>
                    {s.result && <p className="mt-1 text-xs text-muted">{formatDateTime(s.result.created_at)} · {s.result.recorded_by?.display_name ?? ""} · {s.result.evidence}{s.result.notes ? ` · ${s.result.notes}` : ""}{s.result.incident ? ` · ${s.result.incident.code}` : ""}</p>}
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge tone={RESULT_TONE[status]}>{RESULT_LABEL[status]}</StatusBadge>
                    {r.can_record && <Button type="button" variant="secondary" onClick={() => setRecording(s)}><ClipboardCheck size={16} aria-hidden="true" />Registrar</Button>}
                  </div>
                </li>
              );
            })}
          </ul>
        </>
      )}
      {tab === "incidencias" && (
        <>
          {r.can_record && <div className="mb-3"><Button type="button" onClick={() => setNewIncident(true)}><FlagTriangleRight size={16} aria-hidden="true" />Abrir incidencia</Button></div>}
          {incidents.error ? <ApiErrorView error={incidents.error} onRetry={incidents.reload} /> : !incidents.data ? <StateView state="loading" /> : incidents.data.results.length === 0 ? (
            <StateView state="empty" title="Sin incidencias" description="Las incidencias del piloto aparecen aquí con su línea de tiempo." />
          ) : (
            <ul className="space-y-2">
              {incidents.data.results.map((i) => (
                <li key={i.id}>
                  <button type="button" onClick={() => setOpenId(i.id)} className="flex w-full flex-wrap items-center justify-between gap-2 rounded-2xl border border-line bg-card p-4 text-left hover:border-accent">
                    <span><span className="font-technical text-xs text-muted">{i.code}</span> <b className="text-heading">{i.title}</b><span className="block text-sm text-muted">{i.component_label} · {formatDateTime(i.opened_at)}</span></span>
                    <span className="flex gap-2"><StatusBadge tone={SEVERITY_TONE[i.severity]}>{i.severity}</StatusBadge><StatusBadge tone={i.status === "resolved" ? "success" : "warning"}>{i.status_label}</StatusBadge></span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {tab === "aceptacion" && <AcceptancePanel run={r} onSigned={refresh} />}
      {recording && <ResultDialog run={r} scenario={recording} incidents={(incidents.data?.results ?? []).filter((i) => i.status !== "resolved")} onClose={() => setRecording(null)} onDone={() => { setRecording(null); refresh(); }} />}
      {newIncident && <NewIncidentDialog runId={r.id} components={catalog.data?.components ?? []} onClose={() => setNewIncident(false)} onDone={() => { setNewIncident(false); refresh(); }} />}
      {openId && <IncidentDialog id={openId} canRecord={r.can_record} onClose={() => setOpenId(null)} onChanged={refresh} />}
    </>
  );
}

// --- Problemas conocidos ------------------------------------------------------------------------

function KnownIssueDialog({ item, components, onClose, onDone }: { item: KnownIssue | null; components: Option[]; onClose: () => void; onDone: () => void }) {
  const [title, setTitle] = useState(item?.title ?? "");
  const [description, setDescription] = useState(item?.description ?? "");
  const [workaround, setWorkaround] = useState(item?.workaround ?? "");
  const [severity, setSeverity] = useState<Severity>(item?.severity ?? "S3");
  const [component, setComponent] = useState(item?.component ?? components[0]?.code ?? "");
  const [status, setStatus] = useState<KnownIssue["status"]>(item?.status ?? "open");
  const [fixedIn, setFixedIn] = useState(item?.fixed_in ?? "");
  const { error, busy, run } = useSubmit();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      if (item) await updateKnownIssue(item.id, { title, description, workaround, severity, status, fixed_in: fixedIn });
      else await createKnownIssue({ title, description, workaround, severity, component });
      onDone();
    });
  };
  return (
    <Modal title={item ? `${item.code} · ${item.title}` : "Nuevo problema conocido"} description="Lo que se libera sabiendo que existe, con su alternativa." onClose={onClose}>
      <form onSubmit={submit} className="space-y-4 px-5 py-5 sm:px-6">
        <Label text="Título"><TextInput value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} /></Label>
        <Label text="Descripción"><TextArea value={description} onChange={(e) => setDescription(e.target.value)} rows={3} required maxLength={2000} /></Label>
        <Label text="Alternativa"><TextArea value={workaround} onChange={(e) => setWorkaround(e.target.value)} rows={2} maxLength={2000} /></Label>
        <div className="grid gap-3 sm:grid-cols-2">
          <Label text="Severidad"><Select value={severity} onChange={(e) => setSeverity(e.target.value as Severity)}>{(["S1", "S2", "S3", "S4"] as Severity[]).map((s) => <option key={s} value={s}>{s}</option>)}</Select></Label>
          {!item && <Label text="Componente"><Select value={component} onChange={(e) => setComponent(e.target.value)}>{components.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}</Select></Label>}
          {item && <Label text="Estado"><Select value={status} onChange={(e) => setStatus(e.target.value as KnownIssue["status"])}><option value="open">Vigente</option><option value="fixed">Corregido</option></Select></Label>}
        </div>
        {status === "fixed" && <Label text="Corregido en la versión"><TextInput value={fixedIn} onChange={(e) => setFixedIn(e.target.value)} required maxLength={40} placeholder="1.0.1" /></Label>}
        {error && <Alert tone="danger">{error}</Alert>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy || !title.trim() || !description.trim()}>Guardar</Button>
        </div>
      </form>
    </Modal>
  );
}

export function KnownIssuesPage() {
  const caps = useCaps();
  const [tick, setTick] = useState(0);
  const list = useApi<Page<KnownIssue> & { can_manage: boolean }>(caps.view_pilot || caps.view_release ? "/pilot/known-issues/?page_size=100" : null, tick);
  const catalog = useApi<{ components: Option[] }>(caps.view_pilot ? "/pilot/scenarios/" : null);
  const [editing, setEditing] = useState<KnownIssue | null | "new">(null);
  if (!caps.view_pilot && !caps.view_release) return <NoAccess />;
  return (
    <>
      <PageTitle
        title="Problemas conocidos"
        description="Limitaciones conocidas de la versión con su alternativa. Las gestiona el administrador corporativo; no se borran: se marcan como corregidas."
        actions={list.data?.can_manage && <Button type="button" onClick={() => setEditing("new")}><Plus size={16} aria-hidden="true" />Nuevo</Button>}
      />
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" /> : list.data.results.length === 0 ? (
        <StateView state="empty" title="Sin problemas conocidos" description="Ninguna limitación registrada para esta versión." />
      ) : (
        <ul className="space-y-2">
          {list.data.results.map((k) => (
            <li key={k.id} className="rounded-2xl border border-line bg-card p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <p className="font-semibold text-heading"><span className="font-technical text-xs text-muted">{k.code}</span> {k.title}</p>
                <span className="flex gap-2"><StatusBadge tone={SEVERITY_TONE[k.severity]}>{k.severity}</StatusBadge><StatusBadge tone={k.status === "fixed" ? "success" : "warning"}>{k.status === "fixed" ? `Corregido en ${k.fixed_in}` : k.status_label}</StatusBadge></span>
              </div>
              <p className="mt-1 text-sm">{k.description}</p>
              {k.workaround && <p className="mt-1 text-sm text-muted">Alternativa: {k.workaround}</p>}
              <p className="mt-1 text-xs text-muted">{k.component_label}{k.incident ? ` · ${k.incident.code}` : ""} · actualizado {formatDateTime(k.updated_at)}</p>
              {list.data!.can_manage && <Button type="button" variant="ghost" className="mt-2" onClick={() => setEditing(k)}>Editar</Button>}
            </li>
          ))}
        </ul>
      )}
      {editing && <KnownIssueDialog item={editing === "new" ? null : editing} components={catalog.data?.components ?? []} onClose={() => setEditing(null)} onDone={() => { setEditing(null); setTick((t) => t + 1); }} />}
    </>
  );
}
