import { useState } from "react";
import { FileUp, Lock, Plus, ShieldCheck } from "lucide-react";
import { formatTime } from "../../api/execution";
import {
  DATA_TYPE_LABEL, QUALITY_STATUS_LABEL, STAGE_LABEL, evidenceUrl, limitsText, uploadEvidence,
  type BatchQuality, type Inspection, type Page, type PendingItem, type QualityStatus, type Stage,
} from "../../api/quality";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextArea, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { ErrorAlert, Facts, PlantSelect, toApiError, useNotice, usePlant } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { ActionDialog, F, OfflineBanner, decimalText, useOnline } from "../execution/common";
import { Table, cell } from "../inventory/common";
import { NoAccess } from "../security/common";
import { ConformityBadge, NcStatusBadge, Note, QualityBadge, QualityLayout, SeverityBadge, localInput, toIso } from "./common";

// --- Bandeja de pendientes ------------------------------------------------------------------------

export function PendingPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const line = params.get("linea") ?? "";
  const { tick, done, view: notice } = useNotice();
  const [sampling, setSampling] = useState<PendingItem | null>(null);
  const pending = useApi<{ results: PendingItem[] }>(
    caps.view_quality && plant.id ? `/quality/pending/?plant=${plant.id}${line ? `&line=${line}` : ""}` : null,
    plant.version + tick,
  );
  const lines = useApi<Page<{ id: string; code: string; name: string }>>(caps.view_quality && plant.id ? `/lines/?plant=${plant.id}&page_size=100` : null);
  const layout = { route: "/calidad" as const, title: "Calidad", description: `Muestras que tocan según el plan y lotes que esperan decisión${plant.label ? ` · ${plant.label}` : ""}.` };
  if (!caps.view_quality) return <QualityLayout {...layout}><NoAccess /></QualityLayout>;
  return (
    <QualityLayout {...layout}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Línea</span>
          <Select value={line} onChange={(e) => updateParams({ linea: e.target.value })}>
            <option value="">Todas</option>
            {(lines.data?.results ?? []).map((l) => <option key={l.id} value={l.id}>{l.code} · {l.name}</option>)}
          </Select></label>
      </div>
      {pending.error ? <ApiErrorView error={pending.error} onRetry={pending.reload} /> : !pending.data ? <StateView state="loading" title="Calculando pendientes" /> : pending.data.results.length === 0 ? (
        <StateView state="empty" title="Nada pendiente" description="No hay muestras por tomar ni lotes por decidir en esta planta." />
      ) : (
        <Table caption="Pendientes de calidad" head={["Lote", "Producto", "Línea · orden", "Pendiente", "Estado del lote", ""]}>
          {pending.data.results.map((item) => (
            <tr key={`${item.batch.id}-${item.kind}-${item.stage ?? ""}`} className="border-t border-line">
              <td className={`${cell} font-technical font-semibold`}><a className="text-accent-text hover:underline" href={href("/calidad/lote", { id: item.batch.id })}>{item.batch.code}</a></td>
              <td className={cell}>{item.batch.product.code} · {item.batch.product.name}</td>
              <td className={cell}>{item.line.code} · {item.order.order_no}</td>
              <td className={cell}>{item.kind === "sample" ? `${item.due} muestra(s) de ${STAGE_LABEL[item.stage as Stage].toLowerCase()} · plan ${item.plan?.code}` : "Decidir liberación"}</td>
              <td className={cell}><QualityBadge status={item.batch.quality_status} /></td>
              <td className={`${cell} text-right`}>
                {item.kind === "sample" && caps.inspect_quality
                  ? <Button type="button" variant="secondary" onClick={() => setSampling(item)}><Plus size={16} aria-hidden="true" />Tomar muestra</Button>
                  : <a className="font-semibold text-accent-text hover:underline" href={href("/calidad/lote", { id: item.batch.id })}>Ver lote</a>}
              </td>
            </tr>
          ))}
        </Table>
      )}
      {sampling && (
        <NewInspectionDialog batch={sampling.batch.id} batchCode={sampling.batch.code} stage={sampling.stage ?? "in_process"} onClose={() => setSampling(null)}
          onDone={(i) => { setSampling(null); done(`Muestra creada para el lote ${i.batch.code}.`); window.location.hash = href("/calidad/inspeccion", { id: i.id }); }} />
      )}
    </QualityLayout>
  );
}

export function NewInspectionDialog({ batch, batchCode, stage: initial, onClose, onDone }: {
  batch: string; batchCode: string; stage: Stage; onClose: () => void; onDone: (i: Inspection) => void;
}) {
  const [stage, setStage] = useState<Stage>(initial);
  const [sample, setSample] = useState("");
  const [cycle, setCycle] = useState("");
  const [time, setTime] = useState(localInput(new Date()));
  return (
    <ActionDialog<Inspection>
      title={`Tomar muestra del lote ${batchCode}`}
      description="La inspección copia el plan aprobado vigente: cambios posteriores del plan no la afectan."
      submitLabel="Crear inspección"
      path="/inspections/"
      body={() => ({ batch, stage, ...(sample.trim() ? { sample_code: sample.trim() } : {}), ...(cycle ? { cycle_no: Number(cycle) } : {}), ...(time ? { sampling_time: toIso(time) } : {}) })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Etapa" error={fieldError(fields, "stage")} span={6} required>
            <Select value={stage} onChange={(e) => setStage(e.target.value as Stage)}>
              {(Object.keys(STAGE_LABEL) as Stage[]).map((s) => <option key={s} value={s}>{STAGE_LABEL[s]}</option>)}
            </Select>
          </F>
          <F label="Código de muestra" error={fieldError(fields, "sample_code")} span={3}><TextInput value={sample} maxLength={60} onChange={(e) => setSample(e.target.value)} /></F>
          <F label="Bache" hint="Solo en líneas por baches." error={fieldError(fields, "cycle_no")} span={3}><TextInput inputMode="numeric" value={cycle} onChange={(e) => setCycle(e.target.value.replace(/\D/g, ""))} /></F>
          <F label="Hora de muestreo" error={fieldError(fields, "sampling_time")} span={6}><TextInput type="datetime-local" value={time} onChange={(e) => setTime(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

// --- Lista de inspecciones ----------------------------------------------------------------------------

export function InspectionsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const state = params.get("estado") ?? "";
  const page = params.get("page") ?? "1";
  const list = useApi<Page<Inspection>>(
    caps.view_quality && plant.id ? `/inspections/?plant=${plant.id}&page=${page}${state ? `&status=${state}` : ""}` : null,
    plant.version,
  );
  const layout = { route: "/calidad/inspecciones" as const, title: "Inspecciones", description: "Muestras registradas, con su plan y resultado." };
  if (!caps.view_quality) return <QualityLayout {...layout}><NoAccess /></QualityLayout>;
  return (
    <QualityLayout {...layout}>
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Estado</span>
          <Select value={state} onChange={(e) => updateParams({ estado: e.target.value, page: null })}>
            <option value="">Todas</option><option value="open">Abiertas</option><option value="completed">Completadas</option>
          </Select></label>
      </div>
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" title="Cargando inspecciones" /> : list.data.results.length === 0 ? (
        <StateView state="empty" title="Sin inspecciones" description="Las muestras se crean desde la bandeja de pendientes o desde el lote." />
      ) : (
        <Table caption="Inspecciones" head={["Muestreo", "Lote", "Etapa", "Plan", "Estado", "Conformidad"]}>
          {list.data.results.map((i) => (
            <tr key={i.id} className="border-t border-line">
              <td className={cell}><a className="font-semibold text-accent-text hover:underline" href={href("/calidad/inspeccion", { id: i.id })}>{formatTime(i.sampling_time)}</a>{i.sample_code ? ` · ${i.sample_code}` : ""}</td>
              <td className={`${cell} font-technical`}>{i.batch.code}</td>
              <td className={cell}>{STAGE_LABEL[i.stage]}</td>
              <td className={cell}>{i.plan.code} v{i.version.version_no}</td>
              <td className={cell}>{i.status === "open" ? "Abierta" : "Completada"}</td>
              <td className={cell}><ConformityBadge value={i.conformity} /></td>
            </tr>
          ))}
        </Table>
      )}
    </QualityLayout>
  );
}

// --- Captura de una inspección ----------------------------------------------------------------------

export function InspectionPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const online = useOnline();
  const id = params.get("id") ?? "";
  const { tick, done, view: notice } = useNotice();
  const item = useApi<Inspection>(caps.view_quality && id ? `/inspections/${id}/` : null, tick);
  const [values, setValues] = useState<Record<string, string>>({});
  const [action, setAction] = useState<"results" | "complete" | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<ReturnType<typeof toApiError> | null>(null);
  const layout = { route: "/calidad/inspecciones" as const, title: "Inspección", description: "Resultados por parámetro con la conformidad calculada por el servidor.", crumbs: [{ label: "Inspecciones", route: "/calidad/inspecciones" as const }, { label: "Muestra" }] };
  if (!caps.view_quality) return <QualityLayout {...layout}><NoAccess /></QualityLayout>;
  if (item.error) return <QualityLayout {...layout}><ApiErrorView error={item.error} onRetry={item.reload} /></QualityLayout>;
  if (!item.data) return <QualityLayout {...layout}><StateView state="loading" title="Cargando inspección" /></QualityLayout>;
  const inspection = item.data;
  const open = inspection.status === "open";
  const canInspect = Boolean(inspection.capabilities?.inspect) && open;
  const pendingParams = (inspection.parameters ?? []).filter((p) => !p.result);
  const filled = pendingParams.filter((p) => (values[p.code] ?? "") !== "");
  const upload = async (file: File | undefined) => {
    if (!file) return;
    setUploading(true);
    setUploadError(null);
    try {
      const evidence = await uploadEvidence(inspection.id, file);
      done(`Evidencia ${evidence.file_name} cargada.`);
    } catch (reason) {
      setUploadError(toApiError(reason));
    } finally {
      setUploading(false);
    }
  };
  return (
    <QualityLayout {...layout} title={`Inspección del lote ${inspection.batch.code}`} actions={canInspect && (
      <>
        <Button type="button" disabled={filled.length === 0 || !online} onClick={() => setAction("results")}>Guardar resultados</Button>
        <Button type="button" variant="secondary" disabled={!online} onClick={() => setAction("complete")}><Lock size={16} aria-hidden="true" />Completar</Button>
      </>
    )}>
      {!online && <OfflineBanner />}
      {notice}
      <Facts rows={[
        ["Lote", <a key="b" className="text-accent-text hover:underline" href={href("/calidad/lote", { id: inspection.batch.id })}>{inspection.batch.code} · {QUALITY_STATUS_LABEL[inspection.batch.quality_status]}</a>],
        ["Plan", `${inspection.plan.code} · ${inspection.plan.name} (versión ${inspection.version.version_no})`],
        ["Etapa", STAGE_LABEL[inspection.stage]],
        ["Muestreo", `${formatTime(inspection.sampling_time)}${inspection.sample_code ? ` · ${inspection.sample_code}` : ""}${inspection.cycle_no ? ` · bache ${inspection.cycle_no}` : ""}`],
        ["Estado", open ? "Abierta" : `Completada ${formatTime(inspection.completed_at)}`],
        ["Conformidad", <ConformityBadge key="c" value={inspection.conformity} />],
      ]} />
      {!open && <div className="mt-4"><Note tone="info">La inspección está completada. Para corregir un resultado toma otra muestra: los resultados no se sobrescriben.</Note></div>}
      <h2 className="mt-6 text-lg font-semibold text-heading">Parámetros</h2>
      <div className="mt-3">
        <Table caption="Parámetros de la inspección" head={["Parámetro", "Tipo", "Especificación", "Resultado", "Conformidad"]} min="52rem">
          {(inspection.parameters ?? []).map((p) => (
            <tr key={p.code} className="border-t border-line align-top">
              <td className={cell}><span className="font-technical font-semibold">{p.code}</span> · {p.name}{p.required ? "" : " (opcional)"}{p.critical && <span className="ml-2 text-xs font-semibold text-danger">Crítico</span>}{p.method && <div className="text-xs text-muted">{p.method}</div>}</td>
              <td className={cell}>{DATA_TYPE_LABEL[p.data_type]}</td>
              <td className={cell}>{p.data_type === "numeric" ? limitsText(p) : p.data_type === "boolean" ? (p.expected_boolean === null ? "Revisión humana" : `Esperado: ${p.expected_boolean ? "sí" : "no"}`) : p.data_type === "option" ? p.options.map((o) => `${o.value}${o.conforming ? "" : " ✗"}`).join(", ") : "Revisión humana"}</td>
              <td className={cell}>
                {p.result ? (
                  <span className="font-medium">{typeof p.result.value === "boolean" ? (p.result.value ? "Sí" : "No") : p.result.value}{p.result.uom ? ` ${p.result.uom}` : ""}</span>
                ) : canInspect ? (
                  <ValueInput label={`Resultado de ${p.code}`} type={p.data_type} options={p.options.map((o) => o.value)} value={values[p.code] ?? ""} onChange={(v) => setValues((current) => ({ ...current, [p.code]: v }))} />
                ) : "—"}
              </td>
              <td className={cell}>{p.result ? <ConformityBadge value={p.result.conformity} /> : "—"}</td>
            </tr>
          ))}
        </Table>
      </div>
      <h2 className="mt-6 text-lg font-semibold text-heading">Evidencias</h2>
      <p className="mt-1 text-sm text-muted">PDF, JPG o PNG de hasta 10 MB. El servidor valida el contenido real del archivo.</p>
      {uploadError && <div className="mt-3"><ErrorAlert error={uploadError} /></div>}
      {canInspect && (
        <label className="mt-3 inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-xl border border-line px-4 text-sm font-semibold hover:bg-subtle">
          <FileUp size={16} aria-hidden="true" />{uploading ? "Cargando…" : "Cargar evidencia"}
          <input type="file" className="sr-only" accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg" disabled={uploading || !online} onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
      )}
      <ul className="mt-3 space-y-2">
        {(inspection.evidences ?? []).length === 0 && <li className="text-sm text-muted">Sin evidencias.</li>}
        {(inspection.evidences ?? []).map((e) => (
          <li key={e.id} className="text-sm"><a className="font-semibold text-accent-text hover:underline" href={evidenceUrl(e.id)}>{e.file_name}</a> · {(e.size / 1024).toFixed(0)} KB · {formatTime(e.uploaded_at)}</li>
        ))}
      </ul>
      {action === "results" && (
        <ActionDialog<Inspection>
          title="Guardar resultados"
          description="Cada parámetro se registra una sola vez en esta muestra. Un parámetro crítico fuera de límites bloquea el lote de inmediato."
          submitLabel="Guardar"
          path={`/inspections/${inspection.id}/results/`}
          body={() => ({ results: filled.map((p) => ({ parameter: p.code, value: p.data_type === "numeric" ? decimalText(values[p.code]) : p.data_type === "boolean" ? values[p.code] === "true" : values[p.code] })) })}
          onClose={() => setAction(null)}
          onDone={() => { setAction(null); setValues({}); done(`${filled.length} resultado(s) registrado(s).`); }}
        >
          {() => <p className="text-sm">Vas a registrar {filled.length} resultado(s): {filled.map((p) => p.code).join(", ")}.</p>}
        </ActionDialog>
      )}
      {action === "complete" && (
        <ActionDialog<Inspection>
          title="Completar inspección"
          description="Al completarla no admite más resultados. La conformidad de la muestra resume la de sus resultados."
          submitLabel="Completar"
          path={`/inspections/${inspection.id}/complete/`}
          body={() => ({})}
          onClose={() => setAction(null)}
          onDone={(i) => { setAction(null); done(`Inspección completada: ${i.conformity === "conform" ? "conforme" : i.conformity === "nonconform" ? "no conforme" : "requiere revisión"}.`); }}
        >
          {(fields) => <>{fields.results && <Alert tone="danger">{fields.results[0]}</Alert>}<p className="text-sm">Faltan {pendingParams.filter((p) => p.required).length} parámetro(s) obligatorio(s) sin resultado.</p></>}
        </ActionDialog>
      )}
    </QualityLayout>
  );
}

function ValueInput({ label, type, options, value, onChange }: { label: string; type: string; options: string[]; value: string; onChange: (value: string) => void }) {
  if (type === "boolean") {
    return <Select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}><option value="">Sin registrar</option><option value="true">Sí</option><option value="false">No</option></Select>;
  }
  if (type === "option") {
    return <Select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}><option value="">Sin registrar</option>{options.map((o) => <option key={o} value={o}>{o}</option>)}</Select>;
  }
  return <TextInput aria-label={label} inputMode={type === "numeric" ? "decimal" : undefined} value={value} maxLength={type === "numeric" ? 30 : 500} onChange={(e) => onChange(e.target.value)} />;
}

// --- Calidad del lote ------------------------------------------------------------------------------

const DECISIONS: { status: QualityStatus; label: string; needs: "decide" | "override_block" }[] = [
  { status: "released", label: "Liberar", needs: "decide" },
  { status: "blocked", label: "Bloquear", needs: "decide" },
  { status: "conditionally_released", label: "Liberar con condición", needs: "override_block" },
];

export function BatchQualityPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const online = useOnline();
  const id = params.get("id") ?? "";
  const { tick, done, view: notice } = useNotice();
  const data = useApi<BatchQuality>(caps.view_quality && id ? `/batches/${id}/quality/` : null, tick);
  const [deciding, setDeciding] = useState<QualityStatus | null>(null);
  const [sampling, setSampling] = useState(false);
  const [reason, setReason] = useState("");
  const layout = { route: "/calidad" as const, title: "Calidad del lote", description: "Estado, inspecciones, decisiones y no conformidades del lote producido.", crumbs: [{ label: "Lote" }] };
  if (!caps.view_quality) return <QualityLayout {...layout}><NoAccess /></QualityLayout>;
  if (data.error) return <QualityLayout {...layout}><ApiErrorView error={data.error} onRetry={data.reload} /></QualityLayout>;
  if (!data.data) return <QualityLayout {...layout}><StateView state="loading" title="Cargando lote" /></QualityLayout>;
  const { batch, capabilities } = data.data;
  const options = DECISIONS.filter((d) => capabilities[d.needs] && d.status !== batch.quality_status);
  return (
    <QualityLayout {...layout} title={`Lote ${batch.code}`} actions={(
      <>
        {capabilities.inspect && <Button type="button" variant="secondary" disabled={!online} onClick={() => setSampling(true)}><Plus size={16} aria-hidden="true" />Tomar muestra</Button>}
        {options.map((d) => <Button key={d.status} type="button" variant={d.status === "released" ? "primary" : "secondary"} disabled={!online} onClick={() => { setReason(""); setDeciding(d.status); }}><ShieldCheck size={16} aria-hidden="true" />{d.label}</Button>)}
      </>
    )}>
      {!online && <OfflineBanner />}
      {notice}
      <Facts rows={[
        ["Producto", `${batch.product.code} · ${batch.product.name}`],
        ["Estado de calidad", <QualityBadge key="q" status={batch.quality_status} />],
      ]} />
      {data.data.release_problems.length > 0 && (
        <div className="mt-4"><Note tone="warning">Para liberar falta: {data.data.release_problems.join(" ")}</Note></div>
      )}
      <h2 className="mt-6 text-lg font-semibold text-heading">Inspecciones</h2>
      <div className="mt-3">
        {data.data.inspections.length === 0 ? <p className="text-sm text-muted">Sin inspecciones.</p> : (
          <Table caption="Inspecciones del lote" head={["Muestreo", "Etapa", "Plan", "Estado", "Conformidad"]}>
            {data.data.inspections.map((i) => (
              <tr key={i.id} className="border-t border-line">
                <td className={cell}><a className="font-semibold text-accent-text hover:underline" href={href("/calidad/inspeccion", { id: i.id })}>{formatTime(i.sampling_time)}</a></td>
                <td className={cell}>{STAGE_LABEL[i.stage]}</td>
                <td className={cell}>{i.plan.code} v{i.version.version_no}</td>
                <td className={cell}>{i.status === "open" ? "Abierta" : "Completada"}</td>
                <td className={cell}><ConformityBadge value={i.conformity} /></td>
              </tr>
            ))}
          </Table>
        )}
      </div>
      <h2 className="mt-6 text-lg font-semibold text-heading">Historial de decisiones</h2>
      <ol className="mt-3 space-y-2">
        {data.data.decisions.length === 0 && <li className="text-sm text-muted">Sin decisiones: el lote sigue pendiente de calidad.</li>}
        {data.data.decisions.map((d) => (
          <li key={d.id} className="rounded-xl border border-line px-4 py-3 text-sm">
            <div className="flex flex-wrap items-center gap-2"><QualityBadge status={d.status} /><span className="text-muted">antes: {QUALITY_STATUS_LABEL[d.previous_status]}</span>
              {d.automatic && <span className="text-xs font-semibold text-danger">Automática</span>}{d.override && <span className="text-xs font-semibold text-warning">Con permiso especial</span>}</div>
            <div className="mt-1 text-muted">{formatTime(d.created_at)} · {d.actor?.display_name || d.actor?.username || "—"}{d.reason ? ` · ${d.reason}` : ""}</div>
          </li>
        ))}
      </ol>
      <h2 className="mt-6 text-lg font-semibold text-heading">No conformidades</h2>
      <ul className="mt-3 space-y-2">
        {data.data.non_conformances.length === 0 && <li className="text-sm text-muted">Sin no conformidades.</li>}
        {data.data.non_conformances.map((n) => (
          <li key={n.id} className="flex flex-wrap items-center gap-2 text-sm"><a className="font-technical font-semibold text-accent-text hover:underline" href={href("/calidad/no-conformidades", { id: n.id })}>{n.code}</a><SeverityBadge value={n.severity} /><NcStatusBadge status={n.status} /><span className="text-muted">{n.description}</span></li>
        ))}
      </ul>
      {sampling && <NewInspectionDialog batch={batch.id} batchCode={batch.code} stage="finished" onClose={() => setSampling(false)} onDone={(i) => { setSampling(false); window.location.hash = href("/calidad/inspeccion", { id: i.id }); }} />}
      {deciding && (
        <ActionDialog<BatchQuality>
          title={`${DECISIONS.find((d) => d.status === deciding)?.label} el lote ${batch.code}`}
          description={deciding === "conditionally_released" ? "Exige motivo y permiso especial. Queda en el historial y no borra decisiones anteriores." : "La decisión queda en el historial y actualiza el estado del lote de inventario."}
          submitLabel="Confirmar"
          destructive={deciding === "blocked"}
          path={`/batches/${batch.id}/quality-decision/`}
          body={() => ({ status: deciding, expected_status: batch.quality_status, ...(reason.trim() ? { reason: reason.trim() } : {}) })}
          onClose={() => setDeciding(null)}
          onDone={() => { setDeciding(null); done(`Decisión registrada: ${QUALITY_STATUS_LABEL[deciding]}.`); }}
        >
          {(fields) => (
            <>
              {fields.status && <Note tone="warning">{fields.status.join(" ")}</Note>}
              <F label="Motivo" hint={deciding === "released" ? "Opcional al liberar." : "Obligatorio."} error={fieldError(fields, "reason")} span={6} required={deciding !== "released"}>
                <TextArea rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
              </F>
            </>
          )}
        </ActionDialog>
      )}
    </QualityLayout>
  );
}
