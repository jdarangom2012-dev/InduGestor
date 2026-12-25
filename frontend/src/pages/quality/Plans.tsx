import { useEffect, useState } from "react";
import { Plus, Send, Trash2 } from "lucide-react";
import { formatTime } from "../../api/execution";
import {
  DATA_TYPE_LABEL, FREQUENCY_LABEL, STAGE_LABEL, limitsText,
  type DataType, type Frequency, type Option, type Page, type Parameter, type Plan, type PlanVersion, type Stage,
} from "../../api/quality";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, Switch, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { api } from "../../api/client";
import { href, updateParams } from "../../router";
import { ErrorAlert, Facts, Picker, toApiError, useNotice } from "../assets/common";
import { CompanySelect, fieldError, useCaps, useCompany } from "../catalog/common";
import { ActionDialog, F, decimalText, useOnline } from "../execution/common";
import { Table, cell } from "../inventory/common";
import { NoAccess } from "../security/common";
import { Note, PlanStatusBadge, QualityLayout } from "./common";

export function PlansPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const stage = params.get("etapa") ?? "";
  const page = params.get("page") ?? "1";
  const { tick, done, view: notice } = useNotice();
  const [creating, setCreating] = useState(false);
  const list = useApi<Page<Plan>>(
    caps.view_quality && company.id ? `/quality-plans/?company=${company.id}&page=${page}${stage ? `&stage=${stage}` : ""}` : null,
    tick,
  );
  const layout = { route: "/calidad/planes" as const, title: "Planes de calidad", description: "Especificaciones por producto y etapa, con versiones aprobadas e inmutables." };
  if (!caps.view_quality) return <QualityLayout {...layout}><NoAccess /></QualityLayout>;
  return (
    <QualityLayout {...layout} actions={caps.design_quality_plan && <Button type="button" onClick={() => setCreating(true)}><Plus size={16} aria-hidden="true" />Nuevo plan</Button>}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <CompanySelect value={company.id} companies={company.companies} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Etapa</span>
          <Select value={stage} onChange={(e) => updateParams({ etapa: e.target.value, page: null })}>
            <option value="">Todas</option>
            {(Object.keys(STAGE_LABEL) as Stage[]).map((s) => <option key={s} value={s}>{STAGE_LABEL[s]}</option>)}
          </Select></label>
      </div>
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" title="Cargando planes" /> : list.data.results.length === 0 ? (
        <StateView state="empty" title="Sin planes" description="Crea un plan para un producto y una etapa." />
      ) : (
        <Table caption="Planes de calidad" head={["Código", "Producto", "Etapa", "Versión aprobada", "En edición", "Activo"]}>
          {list.data.results.map((p) => (
            <tr key={p.id} className="border-t border-line">
              <td className={cell}><a className="font-technical font-semibold text-accent-text hover:underline" href={href("/calidad/plan", { id: p.id })}>{p.code}</a> · {p.name}</td>
              <td className={cell}>{p.product.code} · {p.product.name}</td>
              <td className={cell}>{STAGE_LABEL[p.stage]}</td>
              <td className={cell}>{p.approved_version ? `v${p.approved_version.version_no} · ${FREQUENCY_LABEL[p.approved_version.frequency]}` : "—"}</td>
              <td className={cell}>{p.open_version ? <PlanStatusBadge status={p.open_version.status} /> : "—"}</td>
              <td className={cell}>{p.is_active ? "Sí" : "No"}</td>
            </tr>
          ))}
        </Table>
      )}
      {creating && (
        <NewPlanDialog company={company.id} onClose={() => setCreating(false)} onDone={(plan) => { setCreating(false); done(`Plan ${plan.code} creado.`); window.location.hash = href("/calidad/plan", { id: plan.id }); }} />
      )}
    </QualityLayout>
  );
}

function NewPlanDialog({ company, onClose, onDone }: { company: string; onClose: () => void; onDone: (plan: Plan) => void }) {
  const [product, setProduct] = useState("");
  const [stage, setStage] = useState<Stage>("finished");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  return (
    <ActionDialog<Plan>
      title="Nuevo plan de calidad"
      description="Nace con la versión 1 en borrador. Un producto tiene un solo plan activo por etapa."
      submitLabel="Crear"
      path="/quality-plans/"
      body={() => ({ company, product, stage, code: code.trim(), name: name.trim() })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Producto" error={fieldError(fields, "product")} span={6} required>
            <Picker id="plan-product" path={company ? `/catalog/products/?company=${company}&is_active=true&ordering=code` : null} value={product} onChange={(id) => setProduct(id)} empty="Elige un producto" searchLabel="Buscar producto" />
          </F>
          <F label="Etapa" error={fieldError(fields, "stage")} span={6} required>
            <Select value={stage} onChange={(e) => setStage(e.target.value as Stage)}>{(Object.keys(STAGE_LABEL) as Stage[]).map((s) => <option key={s} value={s}>{STAGE_LABEL[s]}</option>)}</Select>
          </F>
          <F label="Código" error={fieldError(fields, "code")} span={2} required><TextInput value={code} maxLength={40} onChange={(e) => setCode(e.target.value)} /></F>
          <F label="Nombre" error={fieldError(fields, "name")} span={4} required><TextInput value={name} maxLength={150} onChange={(e) => setName(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

// --- Detalle del plan y editor de versión ---------------------------------------------------------------

type Draft = {
  code: string; name: string; method: string; data_type: DataType; uom: string; uomLabel?: string; target: string; min_value: string; max_value: string;
  min_inclusive: boolean; max_inclusive: boolean; expected_boolean: "" | "true" | "false"; options: Option[]; required: boolean; critical: boolean;
};

const toDraft = (p: Parameter): Draft => ({
  code: p.code, name: p.name, method: p.method, data_type: p.data_type, uom: p.uom?.id ?? "", uomLabel: p.uom ? `${p.uom.code}` : undefined,
  target: p.target ?? "", min_value: p.min_value ?? "", max_value: p.max_value ?? "", min_inclusive: p.min_inclusive, max_inclusive: p.max_inclusive,
  expected_boolean: p.expected_boolean === null ? "" : p.expected_boolean ? "true" : "false", options: p.options, required: p.required, critical: p.critical,
});

const blank = (): Draft => ({
  code: "", name: "", method: "", data_type: "numeric", uom: "", target: "", min_value: "", max_value: "",
  min_inclusive: true, max_inclusive: true, expected_boolean: "true", options: [{ value: "", conforming: true }, { value: "", conforming: false }], required: true, critical: false,
});

const toPayload = (d: Draft) => {
  const numeric = d.data_type === "numeric";
  const number = (value: string) => (value.trim() ? decimalText(value) : null);
  return {
    code: d.code.trim(), name: d.name.trim(), method: d.method.trim(), data_type: d.data_type,
    uom: numeric && d.uom ? d.uom : null,
    target: numeric ? number(d.target) : null, min_value: numeric ? number(d.min_value) : null, max_value: numeric ? number(d.max_value) : null,
    min_inclusive: d.min_inclusive, max_inclusive: d.max_inclusive,
    expected_boolean: d.data_type === "boolean" ? (d.expected_boolean === "" ? null : d.expected_boolean === "true") : null,
    options: d.data_type === "option" ? d.options.map((o) => ({ value: o.value.trim(), conforming: o.conforming })) : [],
    required: d.required, critical: d.critical,
  };
};

export function PlanPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const online = useOnline();
  const id = params.get("id") ?? "";
  const { tick, done, view: notice } = useNotice();
  const plan = useApi<Plan>(caps.view_quality && id ? `/quality-plans/${id}/` : null, tick);
  const selected = params.get("version") ?? plan.data?.open_version?.id ?? plan.data?.approved_version?.id ?? plan.data?.versions[0]?.id ?? "";
  const version = useApi<PlanVersion>(selected ? `/quality-plan-versions/${selected}/` : null, tick);
  const [action, setAction] = useState<"new" | "submit" | "approve" | "return" | "obsolete" | null>(null);
  const [text, setText] = useState("");
  const layout = { route: "/calidad/planes" as const, title: "Plan de calidad", description: "Parámetros, límites, frecuencia y versiones.", crumbs: [{ label: "Planes", route: "/calidad/planes" as const }, { label: "Plan" }] };
  if (!caps.view_quality) return <QualityLayout {...layout}><NoAccess /></QualityLayout>;
  if (plan.error) return <QualityLayout {...layout}><ApiErrorView error={plan.error} onRetry={plan.reload} /></QualityLayout>;
  if (!plan.data) return <QualityLayout {...layout}><StateView state="loading" title="Cargando plan" /></QualityLayout>;
  const p = plan.data;
  const v = version.data;
  const can = p.capabilities ?? { design: false, approve: false };
  const status = v?.status;
  const actions = [
    can.design && !p.open_version && p.is_active && { key: "new" as const, label: "Nueva versión" },
    can.design && status === "draft" && { key: "submit" as const, label: "Enviar a aprobación" },
    can.approve && status === "submitted" && { key: "approve" as const, label: "Aprobar" },
    can.approve && status === "submitted" && { key: "return" as const, label: "Devolver a borrador" },
    can.approve && status === "approved" && { key: "obsolete" as const, label: "Declarar obsoleta" },
  ].filter(Boolean) as { key: NonNullable<typeof action>; label: string }[];
  const paths: Record<NonNullable<typeof action>, string> = {
    new: `/quality-plans/${p.id}/new-version/`, submit: `/quality-plan-versions/${selected}/submit/`, approve: `/quality-plan-versions/${selected}/approve/`,
    return: `/quality-plan-versions/${selected}/return/`, obsolete: `/quality-plan-versions/${selected}/obsolete/`,
  };
  return (
    <QualityLayout {...layout} title={`${p.code} · ${p.name}`} description={`${p.product.code} · ${p.product.name} · ${STAGE_LABEL[p.stage]}`} actions={actions.map((a) => (
      <Button key={a.key} type="button" variant={a.key === "approve" || a.key === "submit" ? "primary" : "secondary"} disabled={!online} onClick={() => { setText(""); setAction(a.key); }}>{a.key === "submit" && <Send size={16} aria-hidden="true" />}{a.label}</Button>
    ))}>
      {notice}
      <nav aria-label="Versiones" className="mb-4 flex flex-wrap gap-2">
        {p.versions.map((item) => (
          <a key={item.id} href={href("/calidad/plan", { id: p.id, version: item.id })} aria-current={item.id === selected ? "page" : undefined}
            className={`ig-touch inline-flex min-h-10 items-center gap-2 rounded-xl border px-3 text-sm ${item.id === selected ? "border-accent font-semibold" : "border-line"}`}>
            v{item.version_no} <PlanStatusBadge status={item.status} />
          </a>
        ))}
      </nav>
      {version.error ? <ApiErrorView error={version.error} onRetry={version.reload} /> : !v ? <StateView state="loading" title="Cargando versión" /> : (
        <VersionEditor key={`${v.id}-${tick}`} version={v} editable={can.design && v.status === "draft"} onSaved={() => done("Versión guardada.")} />
      )}
      {action && (
        <ActionDialog<PlanVersion>
          title={actions.find((a) => a.key === action)?.label ?? ""}
          description={action === "approve" ? "La versión aprobada queda inmutable; la aprobada anterior pasa a obsoleta." : action === "new" ? "Copia la última versión como borrador nuevo." : undefined}
          submitLabel="Confirmar"
          path={paths[action]}
          body={() => (action === "obsolete" ? { reason: text.trim() } : action === "approve" || action === "return" ? (text.trim() ? { comment: text.trim() } : {}) : {})}
          onClose={() => setAction(null)}
          onDone={(result) => { setAction(null); done(`Versión ${result.version_no}: ${actions.find((a) => a.key === action)?.label.toLowerCase()} hecho.`); updateParams({ version: result.id }); }}
        >
          {(fields) => (action === "obsolete" || action === "return" || action === "approve" ? (
            <F label={action === "obsolete" ? "Motivo" : "Comentario"} error={fieldError(fields, action === "obsolete" ? "reason" : "comment")} span={6} required={action !== "approve"}>
              <TextInput value={text} maxLength={500} onChange={(e) => setText(e.target.value)} />
            </F>
          ) : <p className="text-sm">¿Confirmas la acción?</p>)}
        </ActionDialog>
      )}
    </QualityLayout>
  );
}

function VersionEditor({ version, editable, onSaved }: { version: PlanVersion; editable: boolean; onSaved: () => void }) {
  const [frequency, setFrequency] = useState<Frequency>(version.frequency);
  const [frequencyValue, setFrequencyValue] = useState(version.frequency_value ? String(version.frequency_value) : "");
  const [from, setFrom] = useState(version.effective_from);
  const [to, setTo] = useState(version.effective_to ?? "");
  const [summary, setSummary] = useState(version.change_summary);
  const [rows, setRows] = useState<Draft[]>(version.parameters.map(toDraft));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ReturnType<typeof toApiError> | null>(null);
  useEffect(() => setError(null), [version.id]);
  const set = (index: number, change: Partial<Draft>) => setRows((current) => current.map((row, i) => (i === index ? { ...row, ...change } : row)));
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await api(`/quality-plan-versions/${version.id}/`, {
        method: "PATCH",
        body: {
          frequency, frequency_value: frequency === "every_n_cycles" || frequency === "every_minutes" ? Number(frequencyValue) || null : null,
          effective_from: from, effective_to: to || null, change_summary: summary, parameters: rows.map(toPayload),
        },
      });
      onSaved();
    } catch (reason) {
      setError(toApiError(reason));
    } finally {
      setBusy(false);
    }
  };
  if (!editable) {
    return (
      <>
        <Facts rows={[
          ["Frecuencia", `${FREQUENCY_LABEL[version.frequency]}${version.frequency_value ? `: ${version.frequency_value}` : ""}`],
          ["Vigencia", `${version.effective_from}${version.effective_to ? ` a ${version.effective_to}` : " en adelante"}`],
          ["Aprobada", version.approved_by ? `${formatTime(version.approved_at)} · ${version.approved_by.display_name || version.approved_by.username}` : "—"],
          ["Huella", version.content_hash ? <span key="h" className="font-technical text-xs">{version.content_hash.slice(0, 16)}…</span> : "—"],
        ]} />
        {version.status === "approved" && <div className="mt-4"><Note tone="info">La versión aprobada es inmutable. Para cambiarla crea una versión nueva.</Note></div>}
        <div className="mt-4">
          <Table caption="Parámetros" head={["Código", "Nombre", "Tipo", "Especificación", "Obligatorio", "Crítico"]}>
            {version.parameters.map((p) => (
              <tr key={p.code} className="border-t border-line">
                <td className={`${cell} font-technical font-semibold`}>{p.code}</td>
                <td className={cell}>{p.name}{p.method ? <div className="text-xs text-muted">{p.method}</div> : null}</td>
                <td className={cell}>{DATA_TYPE_LABEL[p.data_type]}</td>
                <td className={cell}>{p.data_type === "numeric" ? limitsText(p) : p.data_type === "boolean" ? (p.expected_boolean === null ? "Revisión humana" : p.expected_boolean ? "Sí" : "No") : p.data_type === "option" ? p.options.map((o) => `${o.value}${o.conforming ? " ✓" : ""}`).join(", ") : "Revisión humana"}</td>
                <td className={cell}>{p.required ? "Sí" : "No"}</td>
                <td className={cell}>{p.critical ? "Sí" : "No"}</td>
              </tr>
            ))}
          </Table>
        </div>
      </>
    );
  }
  const fields = error?.fields ?? {};
  return (
    <div className="space-y-4">
      {error && <ErrorAlert error={error} />}
      <div className="grid gap-3 sm:grid-cols-4">
        <F label="Frecuencia de muestreo" error={fieldError(fields, "frequency")} span={2}>
          <Select value={frequency} onChange={(e) => setFrequency(e.target.value as Frequency)}>{(Object.keys(FREQUENCY_LABEL) as Frequency[]).map((f) => <option key={f} value={f}>{FREQUENCY_LABEL[f]}</option>)}</Select>
        </F>
        {(frequency === "every_n_cycles" || frequency === "every_minutes") && (
          <F label={frequency === "every_n_cycles" ? "Cada cuántos baches" : "Cada cuántos minutos"} error={fieldError(fields, "frequency_value")} span={2} required>
            <TextInput inputMode="numeric" value={frequencyValue} onChange={(e) => setFrequencyValue(e.target.value.replace(/\D/g, ""))} />
          </F>
        )}
        <F label="Vigente desde" error={fieldError(fields, "effective_from")} span={2}><TextInput type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></F>
        <F label="Vigente hasta" error={fieldError(fields, "effective_to")} span={2}><TextInput type="date" value={to} onChange={(e) => setTo(e.target.value)} /></F>
        <F label="Resumen del cambio" error={fieldError(fields, "change_summary")} span={4}><TextInput value={summary} maxLength={500} onChange={(e) => setSummary(e.target.value)} /></F>
      </div>
      <h2 className="text-lg font-semibold text-heading">Parámetros</h2>
      {rows.map((row, index) => (
        <fieldset key={index} className="rounded-2xl border border-line p-4">
          <legend className="px-1 text-sm font-semibold">Parámetro {index + 1}</legend>
          {Object.entries(fields).filter(([key]) => key === `parameters[${index}]`).map(([key, messages]) => <Alert key={key} tone="danger">{messages.join(" ")}</Alert>)}
          <div className="grid gap-3 sm:grid-cols-6">
            <F label="Código" span={2} required><TextInput value={row.code} maxLength={40} onChange={(e) => set(index, { code: e.target.value })} /></F>
            <F label="Nombre" span={2} required><TextInput value={row.name} maxLength={150} onChange={(e) => set(index, { name: e.target.value })} /></F>
            <F label="Método" span={2}><TextInput value={row.method} maxLength={150} onChange={(e) => set(index, { method: e.target.value })} /></F>
            <F label="Tipo" span={2}><Select value={row.data_type} onChange={(e) => set(index, { data_type: e.target.value as DataType })}>{(Object.keys(DATA_TYPE_LABEL) as DataType[]).map((t) => <option key={t} value={t}>{DATA_TYPE_LABEL[t]}</option>)}</Select></F>
            {row.data_type === "numeric" && (
              <>
                <F label="Unidad" span={2}><Picker id={`uom-${index}`} path="/catalog/units/?is_active=true&ordering=code" value={row.uom} current={row.uomLabel} onChange={(id) => set(index, { uom: id })} empty="Sin unidad" searchLabel="Buscar unidad" /></F>
                <F label="Mínimo" span={2}><TextInput inputMode="decimal" value={row.min_value} onChange={(e) => set(index, { min_value: e.target.value })} /></F>
                <F label="Objetivo" span={2}><TextInput inputMode="decimal" value={row.target} onChange={(e) => set(index, { target: e.target.value })} /></F>
                <F label="Máximo" span={2}><TextInput inputMode="decimal" value={row.max_value} onChange={(e) => set(index, { max_value: e.target.value })} /></F>
                <div className="space-y-2 sm:col-span-2">
                  <Switch label="Mínimo inclusivo" checked={row.min_inclusive} onChange={(value) => set(index, { min_inclusive: value })} />
                  <Switch label="Máximo inclusivo" checked={row.max_inclusive} onChange={(value) => set(index, { max_inclusive: value })} />
                </div>
              </>
            )}
            {row.data_type === "boolean" && (
              <F label="Valor esperado" span={2}><Select value={row.expected_boolean} onChange={(e) => set(index, { expected_boolean: e.target.value as Draft["expected_boolean"] })}><option value="true">Sí</option><option value="false">No</option><option value="">Sin esperado: revisión humana</option></Select></F>
            )}
            {row.data_type === "option" && (
              <div className="space-y-2 sm:col-span-6">
                {row.options.map((option, o) => (
                  <div key={o} className="flex flex-wrap items-center gap-3">
                    <TextInput aria-label={`Opción ${o + 1}`} className="max-w-xs" value={option.value} maxLength={100} onChange={(e) => set(index, { options: row.options.map((x, i) => (i === o ? { ...x, value: e.target.value } : x)) })} />
                    <Switch label="Conforme" checked={option.conforming} onChange={(value) => set(index, { options: row.options.map((x, i) => (i === o ? { ...x, conforming: value } : x)) })} />
                    {row.options.length > 2 && <Button type="button" variant="secondary" aria-label={`Quitar opción ${o + 1}`} onClick={() => set(index, { options: row.options.filter((_, i) => i !== o) })}><Trash2 size={16} aria-hidden="true" /></Button>}
                  </div>
                ))}
                <Button type="button" variant="secondary" onClick={() => set(index, { options: [...row.options, { value: "", conforming: false }] })}><Plus size={16} aria-hidden="true" />Agregar opción</Button>
              </div>
            )}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-4">
            <Switch label="Obligatorio" checked={row.required} onChange={(value) => set(index, { required: value })} />
            <Switch label="Crítico" description="Fuera de límites bloquea el lote de inmediato." checked={row.critical} onChange={(value) => set(index, { critical: value })} />
            <Button type="button" variant="secondary" onClick={() => setRows((current) => current.filter((_, i) => i !== index))}><Trash2 size={16} aria-hidden="true" />Quitar parámetro</Button>
          </div>
        </fieldset>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="secondary" onClick={() => setRows((current) => [...current, blank()])}><Plus size={16} aria-hidden="true" />Agregar parámetro</Button>
        <Button type="button" disabled={busy} onClick={() => void save()}>{busy ? "Guardando…" : "Guardar borrador"}</Button>
      </div>
    </div>
  );
}
