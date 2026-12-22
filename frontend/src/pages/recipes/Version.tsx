import { useState } from "react";
import { CheckCircle2, Copy, GitCompare, Pencil, Send, XCircle, Archive, Undo2 } from "lucide-react";
import { ApiError, api } from "../../api/client";
import { SUM_RULES, shortHash, type Page, type Version, type VersionDetail } from "../../api/recipes";
import { formatDateTime } from "../../api/security";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Field, FormSection, Select, TextArea, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href } from "../../router";
import { Facts, RecordForm, useNotice } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { NoAccess } from "../security/common";
import { Attachments } from "./Attachments";
import { ComponentsSection } from "./Components";
import { HashText, RecipesLayout, VersionBadge, formatDay, formatQty } from "./common";
import { ParametersSection } from "./Parameters";
import { HeaderInputs, headerBody, type HeaderFields } from "./Recipes";
import { ScalePanel } from "./Scale";

const ROUTE = "/recetas/version";

/** Detalle de una versión: cabecera, componentes, parámetros, adjuntos, flujo de aprobación, escalado y trazabilidad. */
export function VersionPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const id = params.get("id") ?? "";
  const { tick, done, view: notice } = useNotice();
  const detail = useApi<VersionDetail>(caps.view_recipes && id ? `/recipe-versions/${id}/` : null, tick);
  const v = detail.data;
  const title = v ? `${v.recipe.code} · v${v.version_no}` : "Versión de receta";
  const crumbs = v ? [{ label: v.recipe.code, route: "/recetas" as const, params: { ver: v.recipe.id } }] : [];
  if (!caps.view_recipes) return <RecipesLayout route={ROUTE} title={title} description="Recetas y fórmulas."><NoAccess /></RecipesLayout>;
  if (!id) return <RecipesLayout route={ROUTE} title={title} description="Elige una versión desde la lista de recetas."><StateView state="empty" description="No se indicó ninguna versión." /></RecipesLayout>;
  return (
    <RecipesLayout
      route={ROUTE}
      title={title}
      crumbs={crumbs}
      description={v ? `${v.recipe.name} · ${v.product.code} · ${v.product.name}` : "Cargando la versión…"}
      actions={v && <Workflow key={v.id} version={v} onDone={done} />}
    >
      {notice}
      {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} />}
      {!v && !detail.error && <StateView state="loading" />}
      {v && (
        <div key={v.id} className="space-y-6">
          <Summary version={v} onDone={done} />
          {v.issues.length > 0 && (
            <section aria-labelledby="issues" className="rounded-2xl border border-warning/40 bg-warning-soft/40 px-5 py-4">
              <h2 id="issues" className="text-base font-semibold text-heading">Pendiente para enviar a revisión</h2>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
                {v.issues.map((issue, index) => <li key={`${issue.code}-${index}`}>{issue.line_no ? `Línea ${issue.line_no}: ` : ""}{issue.message}</li>)}
              </ul>
            </section>
          )}
          <ComponentsSection version={v} onDone={done} />
          <ParametersSection version={v} onDone={done} />
          <Attachments version={v} onDone={done} />
          <ScalePanel version={v} />
          <Decisions version={v} />
        </div>
      )}
    </RecipesLayout>
  );
}

function Summary({ version: v, onDone }: { version: VersionDetail; onDone: (message: string) => void }) {
  const [editing, setEditing] = useState(false);
  const rule = SUM_RULES.find(([value]) => value === v.policy.sum_rule)?.[1] ?? v.policy.sum_rule;
  return (
    <section aria-labelledby="summary" className="rounded-2xl border border-line bg-card px-5 py-5 shadow-sm sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="summary" className="flex items-center gap-3 text-lg font-semibold text-heading">Versión {v.version_no} <VersionBadge status={v.status} /></h2>
        {v.capabilities.edit && <Button type="button" variant="secondary" onClick={() => setEditing(true)}><Pencil size={16} aria-hidden="true" />Modificar cabecera</Button>}
      </div>
      {v.status !== "draft" && (
        <p className="mt-2 text-sm text-muted">
          {v.status === "approved" || v.status === "obsolete"
            ? "Versión aprobada: su contenido y su vigencia no cambian. Para modificarla, clónala."
            : v.status === "in_review" ? "En revisión: el contenido está congelado hasta que se apruebe o se rechace." : "Rechazada: para corregirla, clónala en un borrador nuevo."}
        </p>
      )}
      <div className="mt-4">
        <Facts
          rows={[
            ["Cantidad base", `${formatQty(v.base_quantity)} ${v.base_uom.symbol}`],
            ["Suma de componentes", `${formatQty(v.total)} ${v.base_uom.symbol}`],
            ["Rendimiento esperado", v.expected_yield_percent ? `${formatQty(v.expected_yield_percent)} % (informativo)` : "—"],
            ["Rango de escalado", v.min_scale_quantity || v.max_scale_quantity ? `${formatQty(v.min_scale_quantity)} a ${formatQty(v.max_scale_quantity)} ${v.base_uom.symbol}` : "Sin límites"],
            ["Vigencia", `${formatDay(v.effective_from)} → ${formatDay(v.effective_to)}`],
            ["Tipo de receta", v.recipe.recipe_type.name],
            ["Regla de suma", `${rule}${v.policy.sum_rule === "equal_base" ? ` (± ${formatQty(v.policy.sum_tolerance_percent)} %)` : ""}`],
            ["Política", `${v.policy.allow_repeated_materials ? "Materiales repetidos permitidos" : "Sin materiales repetidos"} · ${v.policy.require_dual_control ? "control dual" : "sin control dual"}${v.policy.source === "snapshot" ? " aplicado al aprobar (fuera del hash)" : " de la empresa"}`],
            ["Hash de contenido", <HashText key="hash" hash={v.content_hash} />],
            ["Clonada de", v.cloned_from ? <a key="clone" className="hover:underline" href={href("/recetas/version", { id: v.cloned_from.id })}>v{v.cloned_from.version_no}</a> : "—"],
            ["Creada", `${formatDateTime(v.created_at)} · ${v.created_by || "—"}`],
            ["Aprobada", v.approved_at ? `${formatDateTime(v.approved_at)} · ${v.approved_by}` : "—"],
          ]}
        />
      </div>
      {v.change_summary && <p className="mt-4 text-sm"><span className="font-medium">Resumen del cambio:</span> {v.change_summary}</p>}
      {editing && <EditHeader version={v} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); onDone("Cabecera guardada."); }} />}
    </section>
  );
}

function EditHeader({ version: v, onClose, onSaved }: { version: VersionDetail; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState<HeaderFields>({
    base_quantity: v.base_quantity, base_uom: v.base_uom.id, expected_yield_percent: v.expected_yield_percent ?? "",
    min_scale_quantity: v.min_scale_quantity ?? "", max_scale_quantity: v.max_scale_quantity ?? "",
    effective_from: v.effective_from, effective_to: v.effective_to ?? "", change_summary: v.change_summary,
  });
  return (
    <RecordForm
      title={`Modificar cabecera de v${v.version_no}`}
      onClose={onClose}
      onSubmit={async () => { await api(`/recipe-versions/${v.id}/`, { method: "PATCH", body: headerBody(form) }); onSaved(); }}
    >
      {(errors) => <HeaderInputs form={form} set={(changes) => setForm((current) => ({ ...current, ...changes }))} errors={errors} current={`${v.base_uom.symbol} · ${v.base_uom.name}`} />}
    </RecordForm>
  );
}

/** Mensaje del servidor y detalle de cada problema (409 con varios motivos). */
export function withDetails(reason: unknown): never {
  if (!(reason instanceof ApiError)) throw reason;
  const details = [...new Set(Object.entries(reason.fields).filter(([key]) => key !== "reason").flatMap(([, messages]) => messages))];
  if (!details.length) throw reason;
  throw new ApiError(reason.status, [reason.message, ...details].join(" "), reason.code, reason.fields, reason.correlationId);
}

type Step = "submit" | "approve" | "return" | "reject" | "obsolete" | "clone" | "compare" | null;

const STEP_TEXT = {
  submit: { title: "Enviar a revisión", message: "El contenido queda congelado hasta que se apruebe, se devuelva o se rechace. Se valida la suma, las unidades y la política del tipo.", label: "Enviar" },
  approve: { title: "Aprobar versión", message: "Se calcula el hash del contenido con la política productiva del tipo y se registra el control dual aplicado, que no entra en el hash. Desde ese momento la versión no se modifica.", label: "Aprobar" },
  return: { title: "Devolver a borrador", message: "La versión vuelve a borrador con el mismo número para que el formulador la corrija y la envíe de nuevo. El motivo queda en el historial.", label: "Devolver" },
  reject: { title: "Rechazar versión", message: "La versión queda rechazada y no se modifica. Para corregirla se clona en un borrador nuevo.", label: "Rechazar" },
  obsolete: { title: "Marcar obsoleta", message: "Deja de ser elegible para órdenes nuevas. Su contenido y su historial se conservan. No se puede revertir.", label: "Marcar obsoleta" },
} as const;

/** Acciones del flujo de aprobación según el estado y los permisos de la versión. */
function Workflow({ version: v, onDone }: { version: VersionDetail; onDone: (message: string) => void }) {
  const [step, setStep] = useState<Step>(null);
  const close = () => setStep(null);
  const post = (action: string, body: object) => api(`/recipe-versions/${v.id}/${action}/`, { method: "POST", body }).catch(withDetails);
  const caps = v.capabilities;
  return (
    <>
      {caps.submit && <Button type="button" onClick={() => setStep("submit")}><Send size={16} aria-hidden="true" />Enviar a revisión</Button>}
      {caps.approve && <Button type="button" onClick={() => setStep("approve")}><CheckCircle2 size={16} aria-hidden="true" />Aprobar</Button>}
      {caps.return && <Button type="button" variant="secondary" onClick={() => setStep("return")}><Undo2 size={16} aria-hidden="true" />Devolver a borrador</Button>}
      {caps.reject && <Button type="button" variant="secondary" onClick={() => setStep("reject")}><XCircle size={16} aria-hidden="true" />Rechazar</Button>}
      {caps.clone && <Button type="button" variant="secondary" onClick={() => setStep("clone")}><Copy size={16} aria-hidden="true" />Clonar</Button>}
      {caps.compare && <Button type="button" variant="secondary" onClick={() => setStep("compare")}><GitCompare size={16} aria-hidden="true" />Comparar</Button>}
      {caps.obsolete && <Button type="button" variant="secondary" onClick={() => setStep("obsolete")}><Archive size={16} aria-hidden="true" />Marcar obsoleta</Button>}
      {(step === "submit" || step === "approve") && (
        <ConfirmDialog
          title={`${STEP_TEXT[step].title}: v${v.version_no}`}
          message={STEP_TEXT[step].message}
          confirmLabel={STEP_TEXT[step].label}
          requireReason={false}
          onClose={close}
          onConfirm={async (comment) => {
            await post(step, { comment });
            close();
            onDone(step === "submit" ? `v${v.version_no} enviada a revisión.` : `v${v.version_no} aprobada.`);
          }}
        />
      )}
      {(step === "return" || step === "reject" || step === "obsolete") && (
        <ConfirmDialog
          title={`${STEP_TEXT[step].title}: v${v.version_no}`}
          message={STEP_TEXT[step].message}
          confirmLabel={STEP_TEXT[step].label}
          requireReason
          minReason={10}
          destructive={step !== "return"}
          onClose={close}
          onConfirm={async (reason) => {
            await post(step, { reason });
            close();
            onDone({ return: `v${v.version_no} devuelta a borrador.`, reject: `v${v.version_no} rechazada.`, obsolete: `v${v.version_no} marcada obsoleta.` }[step]);
          }}
        />
      )}
      {step === "clone" && <CloneForm version={v} onClose={close} />}
      {step === "compare" && <CompareChooser version={v} onClose={close} />}
    </>
  );
}

function CloneForm({ version: v, onClose }: { version: VersionDetail; onClose: () => void }) {
  const [form, setForm] = useState({ effective_from: "", effective_to: "", change_summary: "" });
  const set = (changes: Partial<typeof form>) => setForm((current) => ({ ...current, ...changes }));
  return (
    <RecordForm
      title={`Clonar v${v.version_no}`}
      description="Crea un borrador con la misma cabecera, componentes, parámetros y adjuntos. La versión original no cambia."
      submitLabel="Clonar"
      onClose={onClose}
      onSubmit={async () => {
        const body: Record<string, string | null> = { change_summary: form.change_summary };
        if (form.effective_from) body.effective_from = form.effective_from;
        if (form.effective_to) body.effective_to = form.effective_to;
        const created = await api<Version>(`/recipe-versions/${v.id}/clone/`, { method: "POST", body });
        onClose();
        window.location.hash = href("/recetas/version", { id: created.id });
      }}
    >
      {(errors) => (
        <FormSection title="Vigencia del borrador" description="Vacío: conserva la vigencia de la versión original (puedes cambiarla después en el borrador).">
          <Field label="Vigente desde" error={fieldError(errors, "effective_from")}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus type="date" value={form.effective_from} onChange={(e) => set({ effective_from: e.target.value })} invalid={invalid} aria-describedby={describedBy} />}</Field>
          <Field label="Vigente hasta" error={fieldError(errors, "effective_to")}>{({ id, invalid, describedBy }) => <TextInput id={id} type="date" value={form.effective_to} onChange={(e) => set({ effective_to: e.target.value })} invalid={invalid} aria-describedby={describedBy} />}</Field>
          <Field label="Resumen del cambio" span={6} error={fieldError(errors, "change_summary")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.change_summary} onChange={(e) => set({ change_summary: e.target.value })} invalid={invalid} maxLength={1000} aria-describedby={describedBy} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}

function CompareChooser({ version: v, onClose }: { version: VersionDetail; onClose: () => void }) {
  const versions = useApi<Page<Version>>(`/recipes/${v.recipe.id}/versions/?page_size=100`);
  const others = (versions.data?.results ?? []).filter((item) => item.id !== v.id);
  const [other, setOther] = useState("");
  return (
    <RecordForm
      title={`Comparar v${v.version_no}`}
      description="Elige la otra versión de la misma receta."
      submitLabel="Comparar"
      onClose={onClose}
      onSubmit={async () => {
        if (!other) throw new ApiError(400, "Elige la versión con la que se compara.", "invalid", { other: ["Elige una versión."] });
        window.location.hash = href("/recetas/comparar", { base: v.id, otra: other });
      }}
    >
      {(errors) => (
        <FormSection title="Versión a comparar">
          <Field label="Otra versión" required span={6} error={fieldError(errors, "other")}>{({ id, invalid, describedBy }) => (
            <Select id={id} value={other} onChange={(e) => setOther(e.target.value)} invalid={invalid} aria-describedby={describedBy}>
              <option value="">{versions.data ? (others.length ? "Elige una versión" : "No hay otras versiones") : "Cargando…"}</option>
              {others.map((item) => <option key={item.id} value={item.id}>v{item.version_no} · {item.status_label}</option>)}
            </Select>
          )}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}

function Decisions({ version: v }: { version: VersionDetail }) {
  return (
    <section aria-labelledby="decisions" className="rounded-2xl border border-line bg-card px-5 py-5 shadow-sm sm:px-6">
      <h2 id="decisions" className="text-lg font-semibold text-heading">Decisiones</h2>
      {v.decisions.length === 0 ? <p className="mt-2 text-sm text-muted">Sin decisiones registradas.</p> : (
        <ol className="mt-3 space-y-3">
          {v.decisions.map((d) => (
            <li key={d.id} className="rounded-xl border border-line px-4 py-3 text-sm">
              <p className="font-medium text-fg">{d.decision_label}</p>
              <p className="text-xs text-muted">{formatDateTime(d.created_at)} · {d.actor || "—"}{d.content_hash ? <> · <span className="font-technical" title={d.content_hash}>{shortHash(d.content_hash)}</span></> : null}</p>
              {d.comment && <p className="mt-1">{d.comment}</p>}
            </li>
          ))}
        </ol>
      )}
      {v.status === "approved" && <div className="mt-4"><Alert tone="success">Aprobada el {formatDateTime(v.approved_at ?? "")} por {v.approved_by}. Hash {shortHash(v.content_hash)}.</Alert></div>}
    </section>
  );
}
