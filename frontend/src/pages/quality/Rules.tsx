import { useState } from "react";
import { Plus } from "lucide-react";
import { formatTime } from "../../api/execution";
import {
  DISPOSITION_LABEL, NC_STATUS_LABEL, RULE_ACTION_LABEL, SEVERITY_LABEL,
  type CleaningRecord, type Disposition, type NcStatus, type NonConformance, type Page, type RuleAction, type SequenceRule, type Severity,
} from "../../api/quality";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextArea, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { Picker, PlantSelect, useNotice, usePlant } from "../assets/common";
import { CompanySelect, fieldError, useCaps, useCompany } from "../catalog/common";
import { ActionDialog, F } from "../execution/common";
import { Table, cell } from "../inventory/common";
import { NoAccess } from "../security/common";
import { NcStatusBadge, QualityLayout, SeverityBadge, localInput, toIso } from "./common";

// --- Reglas de secuencia (ADR-0005) ---------------------------------------------------------------

export function RulesPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const active = params.get("activas") ?? "true";
  const page = params.get("page") ?? "1";
  const { tick, done, view: notice } = useNotice();
  const [creating, setCreating] = useState(false);
  const [deactivating, setDeactivating] = useState<SequenceRule | null>(null);
  const [reason, setReason] = useState("");
  const list = useApi<Page<SequenceRule>>(
    caps.view_quality && company.id ? `/sequence-rules/?company=${company.id}&page=${page}${active ? `&active=${active}` : ""}` : null,
    tick,
  );
  const layout = { route: "/calidad/secuencias" as const, title: "Reglas de secuencia", description: "Qué receta no puede seguir a otra receta o material en la línea sin bloqueo o limpieza." };
  if (!caps.view_quality) return <QualityLayout {...layout}><NoAccess /></QualityLayout>;
  return (
    <QualityLayout {...layout} actions={caps.manage_sequence_rules && <Button type="button" onClick={() => setCreating(true)}><Plus size={16} aria-hidden="true" />Nueva regla</Button>}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <CompanySelect value={company.id} companies={company.companies} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Estado</span>
          <Select value={active} onChange={(e) => updateParams({ activas: e.target.value, page: null })}>
            <option value="true">Activas</option><option value="false">Inactivas</option><option value="">Todas</option>
          </Select></label>
      </div>
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" title="Cargando reglas" /> : list.data.results.length === 0 ? (
        <StateView state="empty" title="Sin reglas" description="Sin reglas, cualquier receta puede seguir a cualquier otra." />
      ) : (
        <Table caption="Reglas de secuencia" head={["Código", "Línea", "Después de", "Antes de producir", "Acción", "Estado", ""]} min="56rem">
          {list.data.results.map((r) => (
            <tr key={r.id} className="border-t border-line">
              <td className={cell}><span className="font-technical font-semibold">{r.code}</span> v{r.version_no}{r.description ? <div className="text-xs text-muted">{r.description}</div> : null}</td>
              <td className={cell}>{r.line ? r.line.code : "Todas"}</td>
              <td className={cell}>{r.source_recipe ? `Receta ${r.source_recipe.code}` : `Material ${r.source_material?.code}`}</td>
              <td className={cell}>Receta {r.target_recipe.code}</td>
              <td className={cell}>{RULE_ACTION_LABEL[r.action]}{r.cleaning_valid_hours ? ` (vale ${r.cleaning_valid_hours} h)` : ""}</td>
              <td className={cell}>{r.is_active ? "Activa" : `Inactiva ${formatTime(r.deactivated_at)}`}</td>
              <td className={`${cell} text-right`}>{caps.manage_sequence_rules && r.is_active && <Button type="button" variant="secondary" onClick={() => { setReason(""); setDeactivating(r); }}>Desactivar</Button>}</td>
            </tr>
          ))}
        </Table>
      )}
      {creating && <NewRuleDialog company={company.id} onClose={() => setCreating(false)} onDone={(r) => { setCreating(false); done(`Regla ${r.code} versión ${r.version_no} creada.`); }} />}
      {deactivating && (
        <ActionDialog<SequenceRule>
          title={`Desactivar la regla ${deactivating.code}`}
          description="La regla no se borra: queda en el historial y deja de aplicarse."
          submitLabel="Desactivar"
          destructive
          path={`/sequence-rules/${deactivating.id}/deactivate/`}
          body={() => ({ reason: reason.trim() })}
          onClose={() => setDeactivating(null)}
          onDone={() => { setDeactivating(null); done("Regla desactivada."); }}
        >
          {(fields) => <F label="Motivo" error={fieldError(fields, "reason")} span={6} required><TextInput value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></F>}
        </ActionDialog>
      )}
    </QualityLayout>
  );
}

function NewRuleDialog({ company, onClose, onDone }: { company: string; onClose: () => void; onDone: (r: SequenceRule) => void }) {
  const [code, setCode] = useState("");
  const [line, setLine] = useState("");
  const [sourceKind, setSourceKind] = useState<"recipe" | "material">("recipe");
  const [source, setSource] = useState("");
  const [target, setTarget] = useState("");
  const [action, setAction] = useState<RuleAction>("require_cleaning");
  const [hours, setHours] = useState("");
  const [description, setDescription] = useState("");
  return (
    <ActionDialog<SequenceRule>
      title="Nueva regla de secuencia"
      description="Si ya existe una regla activa con el mismo código, esta queda como su versión siguiente y la anterior se desactiva."
      submitLabel="Crear"
      path="/sequence-rules/"
      body={() => ({
        company, code: code.trim(), ...(line ? { line } : {}),
        ...(sourceKind === "recipe" ? { source_recipe: source } : { source_material: source }),
        target_recipe: target, action, ...(action === "require_cleaning" && hours ? { cleaning_valid_hours: Number(hours) } : {}),
        ...(description.trim() ? { description: description.trim() } : {}),
      })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Código" error={fieldError(fields, "code")} span={2} required><TextInput value={code} maxLength={40} onChange={(e) => setCode(e.target.value)} /></F>
          <F label="Línea" hint="Sin línea, aplica en todas las de la empresa." error={fieldError(fields, "line")} span={4}>
            <Picker id="rule-line" path={company ? `/lines/?company=${company}&is_active=true&ordering=code` : null} value={line} onChange={(id) => setLine(id)} empty="Todas las líneas" searchLabel="Buscar línea" />
          </F>
          <F label="Lo anterior es" span={2}><Select value={sourceKind} onChange={(e) => { setSourceKind(e.target.value as "recipe" | "material"); setSource(""); }}><option value="recipe">Una receta</option><option value="material">Un material</option></Select></F>
          <F label={sourceKind === "recipe" ? "Receta anterior" : "Material anterior"} error={fieldError(fields, "source") ?? fieldError(fields, "source_recipe") ?? fieldError(fields, "source_material")} span={4} required>
            <Picker key={sourceKind} id="rule-source" path={company ? (sourceKind === "recipe" ? `/recipes/?company=${company}` : `/catalog/materials/?company=${company}`) : null} value={source} onChange={(id) => setSource(id)} empty="Elige" searchLabel="Buscar" />
          </F>
          <F label="Receta a producir" error={fieldError(fields, "target_recipe")} span={6} required>
            <Picker id="rule-target" path={company ? `/recipes/?company=${company}` : null} value={target} onChange={(id) => setTarget(id)} empty="Elige la receta" searchLabel="Buscar receta" />
          </F>
          <F label="Acción" span={3}><Select value={action} onChange={(e) => setAction(e.target.value as RuleAction)}>{(Object.keys(RULE_ACTION_LABEL) as RuleAction[]).map((a) => <option key={a} value={a}>{RULE_ACTION_LABEL[a]}</option>)}</Select></F>
          {action === "require_cleaning" && (
            <F label="Validez de la limpieza (horas)" hint="Vacío: vale hasta el siguiente inicio." error={fieldError(fields, "cleaning_valid_hours")} span={3}><TextInput inputMode="numeric" value={hours} onChange={(e) => setHours(e.target.value.replace(/\D/g, ""))} /></F>
          )}
          <F label="Descripción" error={fieldError(fields, "description")} span={6}><TextInput value={description} maxLength={500} onChange={(e) => setDescription(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

// --- Limpiezas de línea ------------------------------------------------------------------------------

export function CleaningsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const page = params.get("page") ?? "1";
  const { tick, done, view: notice } = useNotice();
  const [recording, setRecording] = useState(false);
  const list = useApi<Page<CleaningRecord>>(caps.view_quality && plant.id ? `/cleaning-records/?plant=${plant.id}&page=${page}` : null, plant.version + tick);
  const layout = { route: "/calidad/limpiezas" as const, title: "Limpiezas de línea", description: "Registro que habilita el inicio cuando una regla exige limpieza." };
  if (!caps.view_quality) return <QualityLayout {...layout}><NoAccess /></QualityLayout>;
  return (
    <QualityLayout {...layout} actions={caps.record_cleaning && <Button type="button" onClick={() => setRecording(true)}><Plus size={16} aria-hidden="true" />Registrar limpieza</Button>}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2"><PlantSelect value={plant.id} plants={plant.plants} /></div>
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" title="Cargando limpiezas" /> : list.data.results.length === 0 ? (
        <StateView state="empty" title="Sin limpiezas registradas" />
      ) : (
        <Table caption="Limpiezas" head={["Línea", "Tipo", "Inicio", "Fin", "Responsable", "Observación"]}>
          {list.data.results.map((c) => (
            <tr key={c.id} className="border-t border-line">
              <td className={`${cell} font-technical`}>{c.line.code}</td>
              <td className={cell}>{c.cleaning_type}</td>
              <td className={cell}>{formatTime(c.started_at)}</td>
              <td className={cell}>{formatTime(c.ended_at)}</td>
              <td className={cell}>{c.responsible?.display_name || c.responsible?.username || "—"}</td>
              <td className={cell}>{c.observation || "—"}</td>
            </tr>
          ))}
        </Table>
      )}
      {recording && <CleaningDialog plant={plant.id} onClose={() => setRecording(false)} onDone={(c) => { setRecording(false); done(`Limpieza registrada en ${c.line.code}.`); }} />}
    </QualityLayout>
  );
}

function CleaningDialog({ plant, onClose, onDone }: { plant: string; onClose: () => void; onDone: (c: CleaningRecord) => void }) {
  const now = new Date();
  const [line, setLine] = useState("");
  const [kind, setKind] = useState("");
  const [start, setStart] = useState(localInput(new Date(now.getTime() - 30 * 60_000)));
  const [end, setEnd] = useState(localInput(now));
  const [observation, setObservation] = useState("");
  return (
    <ActionDialog<CleaningRecord>
      title="Registrar limpieza"
      description="Queda a tu nombre como responsable. El registro no se edita."
      submitLabel="Registrar"
      path="/cleaning-records/"
      body={() => ({ line, cleaning_type: kind.trim(), started_at: toIso(start), ended_at: toIso(end), ...(observation.trim() ? { observation: observation.trim() } : {}) })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Línea" error={fieldError(fields, "line")} span={6} required>
            <Picker id="cleaning-line" path={plant ? `/lines/?plant=${plant}&is_active=true&ordering=code` : null} value={line} onChange={(id) => setLine(id)} empty="Elige la línea" searchLabel="Buscar línea" />
          </F>
          <F label="Tipo de limpieza" error={fieldError(fields, "cleaning_type")} span={6} required><TextInput value={kind} maxLength={150} onChange={(e) => setKind(e.target.value)} /></F>
          <F label="Inicio" error={fieldError(fields, "started_at")} span={3} required><TextInput type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} /></F>
          <F label="Fin" error={fieldError(fields, "ended_at")} span={3} required><TextInput type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} /></F>
          <F label="Observación" error={fieldError(fields, "observation")} span={6}><TextInput value={observation} maxLength={500} onChange={(e) => setObservation(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

// --- No conformidades -------------------------------------------------------------------------------

export function NonConformancesPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const state = params.get("estado") ?? "";
  const page = params.get("page") ?? "1";
  const { tick, done, view: notice } = useNotice();
  const [creating, setCreating] = useState(false);
  const [acting, setActing] = useState<{ nc: NonConformance; kind: "treat" | "close" } | null>(null);
  const list = useApi<Page<NonConformance>>(
    caps.view_quality && plant.id ? `/non-conformances/?plant=${plant.id}&page=${page}${state ? `&status=${state}` : ""}` : null,
    plant.version + tick,
  );
  const layout = { route: "/calidad/no-conformidades" as const, title: "No conformidades", description: "Desviaciones con severidad, disposición y cierre." };
  if (!caps.view_quality) return <QualityLayout {...layout}><NoAccess /></QualityLayout>;
  return (
    <QualityLayout {...layout} actions={caps.inspect_quality && <Button type="button" onClick={() => setCreating(true)}><Plus size={16} aria-hidden="true" />Abrir no conformidad</Button>}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Estado</span>
          <Select value={state} onChange={(e) => updateParams({ estado: e.target.value, page: null })}>
            <option value="">Todas</option>
            {(Object.keys(NC_STATUS_LABEL) as NcStatus[]).map((s) => <option key={s} value={s}>{NC_STATUS_LABEL[s]}</option>)}
          </Select></label>
      </div>
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" title="Cargando no conformidades" /> : list.data.results.length === 0 ? (
        <StateView state="empty" title="Sin no conformidades" />
      ) : (
        <Table caption="No conformidades" head={["Código", "Lote", "Severidad", "Descripción", "Disposición", "Estado", ""]} min="56rem">
          {list.data.results.map((n) => (
            <tr key={n.id} className="border-t border-line align-top">
              <td className={`${cell} font-technical font-semibold`}>{n.code}</td>
              <td className={cell}>{n.batch ? <a className="text-accent-text hover:underline" href={href("/calidad/lote", { id: n.batch.id })}>{n.batch.code}</a> : "—"}</td>
              <td className={cell}><SeverityBadge value={n.severity} /></td>
              <td className={cell}>{n.description}{n.closing_comment ? <div className="text-xs text-muted">Cierre: {n.closing_comment}</div> : null}</td>
              <td className={cell}>{n.disposition ? DISPOSITION_LABEL[n.disposition] : "—"}</td>
              <td className={cell}><NcStatusBadge status={n.status} /></td>
              <td className={`${cell} text-right`}>
                {n.capabilities?.decide && n.status === "open" && <Button type="button" variant="secondary" onClick={() => setActing({ nc: n, kind: "treat" })}>Tratar</Button>}
                {n.capabilities?.decide && n.status !== "closed" && <Button type="button" variant="secondary" className="ml-2" onClick={() => setActing({ nc: n, kind: "close" })}>Cerrar</Button>}
              </td>
            </tr>
          ))}
        </Table>
      )}
      {creating && <NewNcDialog plant={plant.id} onClose={() => setCreating(false)} onDone={(n) => { setCreating(false); done(`No conformidad ${n.code} abierta.`); }} />}
      {acting && <NcActionDialog nc={acting.nc} kind={acting.kind} onClose={() => setActing(null)} onDone={(n) => { setActing(null); done(`${n.code}: ${NC_STATUS_LABEL[n.status].toLowerCase()}.`); }} />}
    </QualityLayout>
  );
}

function NewNcDialog({ plant, onClose, onDone }: { plant: string; onClose: () => void; onDone: (n: NonConformance) => void }) {
  const [severity, setSeverity] = useState<Severity>("major");
  const [description, setDescription] = useState("");
  const [batch, setBatch] = useState("");
  return (
    <ActionDialog<NonConformance>
      title="Abrir no conformidad"
      submitLabel="Abrir"
      path="/non-conformances/"
      body={() => ({ plant, severity, description: description.trim(), ...(batch ? { batch } : {}) })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Severidad" error={fieldError(fields, "severity")} span={2} required><Select value={severity} onChange={(e) => setSeverity(e.target.value as Severity)}>{(Object.keys(SEVERITY_LABEL) as Severity[]).map((s) => <option key={s} value={s}>{SEVERITY_LABEL[s]}</option>)}</Select></F>
          <F label="Lote" error={fieldError(fields, "batch")} span={4}>
            <Picker<{ id: string; code: string; name: string }> id="nc-batch" path={plant ? `/batches/?plant=${plant}` : null} value={batch} onChange={(id) => setBatch(id)} itemLabel={(b) => b.code} empty="Sin lote" searchLabel="Buscar lote" />
          </F>
          <F label="Descripción" error={fieldError(fields, "description")} span={6} required><TextArea rows={4} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

function NcActionDialog({ nc, kind, onClose, onDone }: { nc: NonConformance; kind: "treat" | "close"; onClose: () => void; onDone: (n: NonConformance) => void }) {
  const [disposition, setDisposition] = useState<Disposition | "">(nc.disposition ?? "");
  const [text, setText] = useState("");
  return (
    <ActionDialog<NonConformance>
      title={kind === "treat" ? `Tratar ${nc.code}` : `Cerrar ${nc.code}`}
      description={kind === "close" ? "Una no conformidad cerrada no vuelve a abrirse." : undefined}
      submitLabel={kind === "treat" ? "Pasar a tratamiento" : "Cerrar"}
      path={`/non-conformances/${nc.id}/${kind}/`}
      body={() => (kind === "treat" ? { disposition, ...(text.trim() ? { treatment: text.trim() } : {}) } : { comment: text.trim(), ...(disposition && disposition !== nc.disposition ? { disposition } : {}) })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Disposición" error={fieldError(fields, "disposition")} span={6} required={kind === "treat" || !nc.disposition}>
            <Select value={disposition} onChange={(e) => setDisposition(e.target.value as Disposition)}>
              <option value="">Elige la disposición</option>
              {(Object.keys(DISPOSITION_LABEL) as Disposition[]).map((d) => <option key={d} value={d}>{DISPOSITION_LABEL[d]}</option>)}
            </Select>
          </F>
          <F label={kind === "treat" ? "Tratamiento" : "Comentario de cierre"} error={fieldError(fields, kind === "treat" ? "treatment" : "comment")} span={6} required={kind === "close"}>
            <TextArea rows={3} maxLength={kind === "treat" ? 2000 : 500} value={text} onChange={(e) => setText(e.target.value)} />
          </F>
        </>
      )}
    </ActionDialog>
  );
}
