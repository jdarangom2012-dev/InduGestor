import { useEffect, useState } from "react";
import { Ban, CheckCheck, Download, Eye, RefreshCw, Upload } from "lucide-react";
import { api } from "../../api/client";
import { downloadFile } from "../../api/catalog";
import {
  BATCH_STATUS_LABEL, COMPARISON_LABEL, clearPendingUpload, readPendingUpload, reconcileUpload, uploadImport,
  type UploadProgress, type Batch, type BatchDetail, type BatchStatus, type ImportMessage, type Page, type Profile, type ProfileVersion, type StagedOrder,
} from "../../api/orders";
import { formatDateTime } from "../../api/security";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, TextInput } from "../../components/form/Form";
import { StatusBadge } from "../../components/StatusBadge";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href } from "../../router";
import { ErrorAlert, Facts, PlantSelect, RecordForm, toApiError, useNotice, usePlant } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, buildQuery, listParams, rowButton } from "../security/common";
import { BatchStatusBadge, OrdersLayout } from "./common";

const STATUS_OPTIONS = Object.entries(BATCH_STATUS_LABEL) as [BatchStatus, string][];
const count = (value: unknown) => (typeof value === "number" ? value : 0);

/** Lotes de importación de la planta y asistente de carga. */
export function Imports({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const [wizard, setWizard] = useState(false);
  const [lost, setLost] = useState(false);
  // Una recarga durante la carga pierde la respuesta: se busca el lote en el servidor.
  useEffect(() => {
    const pending = readPendingUpload();
    if (!pending || !caps.view_imports) return;
    let active = true;
    reconcileUpload(pending)
      .then((found) => {
        if (!active) return;
        clearPendingUpload();
        if (found) window.location.hash = href("/ordenes/importaciones/lote", { id: found.id });
        else setLost(true);
      })
      .catch(() => undefined);
    return () => { active = false; };
  }, [caps.view_imports]);
  const status = params.get("estado") ?? "";
  const paging = listParams(params, "");
  const list = useApi<Page<Batch>>(caps.view_imports && plant.id ? buildQuery("/imports/", { plant: plant.id, status }, paging) : null, plant.version);
  const layout = { route: "/ordenes/importaciones", title: "Importación de órdenes" } as const;
  if (!caps.view_imports) return <OrdersLayout {...layout} description="Importación."><NoAccess /></OrdersLayout>;
  const columns: Column<Batch>[] = [
    { key: "created", label: "Cargado", render: (b) => `${formatDateTime(b.created_at)} · ${b.created_by}` },
    { key: "profile", label: "Perfil", render: (b) => `${b.profile.code} v${b.profile.version_no} · ${b.source_system}` },
    { key: "mode", label: "Modo", render: (b) => (b.mode === "partial" ? "Parcial" : "Atómico") },
    { key: "counts", label: "Órdenes", render: (b) => `${count(b.counts.orders)} (${count(b.counts.errors)} errores)` },
    { key: "status", label: "Estado", render: (b) => <BatchStatusBadge status={b.status} /> },
  ];
  return (
    <OrdersLayout
      {...layout}
      description="Carga archivos del ERP con un perfil aprobado. El análisis no escribe órdenes: revisa la vista previa y confirma. Sin conexión directa a SAP ni a otras bases."
      actions={caps.upload_imports && plant.id && <Button type="button" onClick={() => setWizard(true)}><Upload size={17} aria-hidden="true" />Cargar archivos</Button>}
    >
      {lost && <div className="mb-4"><Alert tone="danger">La carga anterior se interrumpió antes de que el servidor la registrara. Puedes volver a cargarla: la protección de duplicados evita crear órdenes dos veces.</Alert></div>}
      <FilterBar label="Filtrar lotes">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <FilterSelect label="Estado" param="estado" value={status} options={STATUS_OPTIONS} />
      </FilterBar>
      <ListSection
        label="Lotes"
        state={list}
        columns={columns}
        rowKey={(b) => b.id}
        filtered={Boolean(status)}
        emptyText="Aún no hay importaciones en esta planta."
        actions={(b) => <a className={rowButton} href={href("/ordenes/importaciones/lote", { id: b.id })} aria-label="Ver lote"><Eye size={15} aria-hidden="true" />Ver</a>}
      />
      {wizard && <UploadWizard plant={plant.id} company={plant.company} onClose={() => setWizard(false)} onDone={(b) => { window.location.hash = href("/ordenes/importaciones/lote", { id: b.id }); }} />}
    </OrdersLayout>
  );
}

/** Paso 1 y 2 del asistente: perfil aprobado y archivos. El servidor analiza y responde con el lote. */
export function UploadWizard({ plant, company, reprocess, onClose, onDone }: {
  plant: string; company: string; reprocess?: BatchDetail; onClose: () => void; onDone: (b: BatchDetail) => void;
}) {
  const profiles = useApi<Page<Profile>>(company ? `/import-profiles/?company=${company}&is_active=true&page_size=100` : null);
  const approved = (profiles.data?.results ?? []).filter((p) => p.approved_version);
  const [versionId, setVersionId] = useState(reprocess?.profile.version_id ?? "");
  const version = useApi<ProfileVersion>(versionId ? `/import-profile-versions/${versionId}/` : null);
  const [files, setFiles] = useState<Record<string, File>>({});
  const [reason, setReason] = useState("");
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const split = version.data?.layout === "header_detail";
  const slots: [string, string][] = split ? [["header_file", "Archivo de cabeceras"], ["detail_file", "Archivo de detalle"]] : [["file", "Archivo"]];
  return (
    <RecordForm
      title={reprocess ? "Volver a analizar" : "Cargar archivos"}
      description="Se analiza al cargar; nada se escribe en las órdenes hasta confirmar la vista previa."
      submitLabel="Analizar"
      onClose={onClose}
      onSubmit={async () => {
        const fields: Record<string, string> = { plant, profile_version: versionId, duplicate_reason: reason };
        if (reprocess) fields.reprocess_of = reprocess.id;
        try {
          onDone(await uploadImport(fields, files, setProgress));
        } finally {
          setProgress(null);
        }
      }}
    >
      {(errors) => (
        <FormSection title="Perfil y archivos">
          {progress && <UploadSteps progress={progress} />}
          <Field label="Perfil" required span={6} error={fieldError(errors, "profile_version")}>{({ id, invalid }) => (
            <Select id={id} value={versionId} onChange={(e) => { setVersionId(e.target.value); setFiles({}); }} invalid={invalid}>
              <option value="">Elige un perfil aprobado</option>
              {approved.map((p) => <option key={p.id} value={p.approved_version!.id}>{p.code} · {p.name} (v{p.approved_version!.version_no}, {p.source_system})</option>)}
            </Select>
          )}</Field>
          {profiles.data && approved.length === 0 && <p className="text-sm text-muted sm:col-span-6">No hay perfiles aprobados en esta empresa.</p>}
          {version.data && <p className="text-sm text-muted sm:col-span-6">Formato {version.data.format} · {split ? "cabecera y detalle en archivos separados" : "un archivo"} · modo {version.data.mode === "partial" ? "parcial" : "atómico"}.</p>}
          {version.data && slots.map(([name, label]) => (
            <Field key={name} label={label} required span={3} error={fieldError(errors, name)}>{({ id, invalid }) => (
              <input id={id} type="file" aria-invalid={invalid} className="block w-full text-sm" onChange={(e) => {
                const file = e.target.files?.[0];
                setFiles((current) => { const next = { ...current }; if (file) next[name] = file; else delete next[name]; return next; });
              }} />
            )}</Field>
          ))}
          <Field label="Motivo de recarga" span={6} hint="Solo si el perfil permite cargar un archivo ya importado." error={fieldError(errors, "duplicate_reason")}>{({ id, invalid }) => <TextInput id={id} value={reason} onChange={(e) => setReason(e.target.value)} invalid={invalid} maxLength={500} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}

/**
 * Progreso de la carga: porcentaje real solo durante la transferencia; después, pasos sin porcentaje
 * porque el servidor analiza sin publicar avance.
 */
export function UploadSteps({ progress }: { progress: UploadProgress }) {
  const uploading = progress.phase === "upload";
  const steps: [string, "done" | "active" | "todo"][] = [
    ["Subiendo", uploading ? "active" : "done"],
    ["Validando", uploading ? "todo" : "active"],
    ["Analizando", uploading ? "todo" : "active"],
  ];
  return (
    <div role="status" aria-live="polite" className="sm:col-span-6 rounded-xl border border-line bg-subtle px-4 py-3">
      <ol className="flex flex-wrap gap-4 text-sm">
        {steps.map(([label, state]) => (
          <li key={label} className={`flex items-center gap-2 font-medium ${state === "todo" ? "text-muted" : "text-fg"}`}>
            <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-full ${state === "done" ? "bg-success" : state === "active" ? "animate-pulse bg-accent" : "bg-line-strong"}`} />
            {label}{state === "done" ? " ✓" : ""}
          </li>
        ))}
      </ol>
      {uploading ? (
        <div className="mt-3">
          <div className="h-2 overflow-hidden rounded-full bg-line" role="progressbar" aria-label="Subida de archivos" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress.percent}>
            <div className="h-full bg-accent transition-[width]" style={{ width: `${progress.percent}%` }} />
          </div>
          <p className="mt-1 text-xs text-muted">{progress.percent} % transferido</p>
        </div>
      ) : (
        <div className="mt-3">
          <div className="h-2 overflow-hidden rounded-full bg-line" role="progressbar" aria-label="Validando y analizando" aria-busy="true">
            <div className="ig-indeterminate h-full w-1/3 bg-accent" />
          </div>
          <p className="mt-1 text-xs text-muted">Archivo recibido. El servidor valida y analiza; puede tardar unos segundos.</p>
        </div>
      )}
    </div>
  );
}

const SEVERITY_TONE = { error: "danger", warning: "warning", info: "info" } as const;
const SEVERITY_LABEL = { error: "Error", warning: "Advertencia", info: "Información" } as const;

/** Lote: vista previa por orden, componentes, mensajes, confirmación, cancelación y reporte. */
export function BatchPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const id = params.get("id") ?? "";
  const { tick, done, view: notice } = useNotice();
  const batch = useApi<BatchDetail>(caps.view_imports && id ? `/imports/${id}/` : null, tick);
  const orders = useApi<Page<StagedOrder>>(caps.view_imports && id ? `/imports/${id}/orders/?page_size=100` : null, tick);
  const messages = useApi<Page<ImportMessage>>(caps.view_imports && id ? `/imports/${id}/messages/?page_size=200` : null, tick);
  const [dialog, setDialog] = useState<"confirm" | "cancel" | "reprocess" | null>(null);
  const [error, setError] = useState<ReturnType<typeof toApiError> | null>(null);
  const layout = { route: "/ordenes/importaciones/lote" as const, title: "Lote de importación", crumbs: [{ label: "Importaciones", route: "/ordenes/importaciones" as const }] };
  if (!caps.view_imports) return <OrdersLayout {...layout} description="Importación."><NoAccess /></OrdersLayout>;
  const b = batch.data;
  const conf = b?.counts.confirm as Record<string, number> | undefined;
  return (
    <OrdersLayout
      {...layout}
      description={b ? `${b.plant.name} · perfil ${b.profile.code} v${b.profile.version_no} · ${b.mode === "partial" ? "modo parcial" : "modo atómico"}` : "Vista previa."}
      actions={b && (
        <>
          {b.capabilities.confirm && <Button type="button" onClick={() => setDialog("confirm")}><CheckCheck size={16} aria-hidden="true" />Confirmar</Button>}
          {b.status === "with_errors" && caps.upload_imports && <Button type="button" variant="secondary" onClick={() => setDialog("reprocess")}><RefreshCw size={16} aria-hidden="true" />Volver a analizar</Button>}
          {b.capabilities.cancel && <Button type="button" variant="secondary" onClick={() => setDialog("cancel")}><Ban size={16} aria-hidden="true" />Cancelar lote</Button>}
          <Button type="button" variant="ghost" onClick={() => void downloadFile(`/imports/${b.id}/report.csv`, "reporte-importacion.csv").catch((r) => setError(toApiError(r)))}><Download size={16} aria-hidden="true" />Reporte CSV</Button>
        </>
      )}
    >
      {notice}
      {error && <div className="mb-4"><ErrorAlert error={error} /></div>}
      {batch.error && <ApiErrorView error={batch.error} onRetry={batch.reload} />}
      {!b && !batch.error && <StateView state="loading" />}
      {b && (
        <div className="space-y-6">
          {b.status === "with_errors" && <Alert tone="danger">El lote tiene errores y no se puede confirmar. Corrige el archivo o las equivalencias y vuelve a analizarlo.</Alert>}
          {b.status === "failed" && <Alert tone="danger">La confirmación falló y se revirtió por completo: {b.failure_message || b.failure_code}</Alert>}
          <Facts
            rows={[
              ["Estado", <BatchStatusBadge status={b.status} />],
              ["Órdenes", `${count(b.counts.orders)} · nuevas ${count(b.counts.new)} · cambiadas ${count(b.counts.changed)} · sin cambios ${count(b.counts.unchanged)} · conflictos ${count(b.counts.conflict)}`],
              ["Mensajes", `${count(b.counts.errors)} errores · ${count(b.counts.warnings)} advertencias`],
              ["Vence", b.status === "preview" ? formatDateTime(b.expires_at) : "—"],
              ["Confirmado", b.confirmed_at ? `${formatDateTime(b.confirmed_at)} · ${b.confirmed_by}${conf ? ` · creadas ${conf.created}, actualizadas ${conf.updated}, omitidas ${conf.skipped}, rechazadas ${conf.rejected}` : ""}` : "—"],
              ["Archivos", b.files.map((f) => `${f.original_name} (${f.size} B, SHA-256 ${f.sha256.slice(0, 12)}…${f.retained ? "" : ", depurado"})`).join(" · ")],
            ]}
          />
          <section aria-labelledby="staged">
            <h2 id="staged" className="text-base font-semibold text-heading">Vista previa por orden</h2>
            {orders.error && <ApiErrorView error={orders.error} onRetry={orders.reload} compact />}
            <div className="mt-2 space-y-2">
              {orders.data?.results.map((s) => <StagedCard key={s.id} item={s} messages={(messages.data?.results ?? []).filter((m) => m.staged_order === s.id)} />)}
              {orders.data?.count === 0 && <p className="text-sm text-muted">No se reconoció ninguna orden.</p>}
            </div>
          </section>
          <section aria-labelledby="messages">
            <h2 id="messages" className="text-base font-semibold text-heading">Mensajes del archivo</h2>
            <ul className="mt-2 space-y-1 text-sm">
              {messages.data?.results.filter((m) => !m.staged_order).map((m) => (
                <li key={m.id} className="flex flex-wrap items-center gap-2"><StatusBadge tone={SEVERITY_TONE[m.severity]}>{SEVERITY_LABEL[m.severity]}</StatusBadge>{m.row ? <span className="text-muted">Fila {m.row}</span> : null}{m.message}</li>
              ))}
            </ul>
            {messages.data?.results.some((m) => m.code.startsWith("unknown_")) && (
              <p className="mt-2 text-sm">Hay códigos sin equivalencia. Revisa los <a className="text-accent-text underline" href={href("/catalogos/materiales")}>códigos alternos del catálogo</a> o las <a className="text-accent-text underline" href={href("/ordenes/equivalencias")}>equivalencias</a> y vuelve a analizar.</p>
            )}
          </section>
        </div>
      )}
      {b && dialog === "confirm" && (
        <ConfirmDialog
          title="Confirmar importación"
          message={b.mode === "partial" ? "Se escriben las órdenes válidas y se rechazan las demás. Se vuelve a validar todo contra los datos actuales." : "Se escriben todas las órdenes o ninguna. Se vuelve a validar todo contra los datos actuales; un cambio desde la vista previa es conflicto y revierte el lote."}
          confirmLabel="Confirmar"
          onClose={() => setDialog(null)}
          onConfirm={async () => {
            const result = await api<BatchDetail>(`/imports/${b.id}/confirm/`, { method: "POST" });
            setDialog(null);
            done(`Lote ${BATCH_STATUS_LABEL[result.status].toLowerCase()}.`);
          }}
        />
      )}
      {b && dialog === "cancel" && (
        <ConfirmDialog title="Cancelar lote" message="El lote se cierra sin escribir órdenes." confirmLabel="Cancelar lote" requireReason minReason={10} destructive onClose={() => setDialog(null)}
          onConfirm={async (reason) => { await api(`/imports/${b.id}/cancel/`, { method: "POST", body: { reason } }); setDialog(null); done("Lote cancelado."); }} />
      )}
      {b && dialog === "reprocess" && <UploadWizard plant={b.plant.id} company={b.company} reprocess={b} onClose={() => setDialog(null)} onDone={(n) => { setDialog(null); window.location.hash = href("/ordenes/importaciones/lote", { id: n.id }); }} />}
    </OrdersLayout>
  );
}

const COMPARISON_TONE: Record<string, "success" | "neutral" | "warning" | "danger"> = { new: "success", unchanged: "neutral", changed: "warning", conflict: "danger" };

function StagedCard({ item, messages }: { item: StagedOrder; messages: ImportMessage[] }) {
  const [open, setOpen] = useState(false);
  const data = item.data ?? {};
  const lines = data.lines ?? [];
  const show = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : typeof v === "object" ? String((v as { code?: string }).code ?? "—") : String(v));
  return (
    <article className="rounded-xl border border-line bg-card px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex flex-wrap items-center gap-2">
          <span className="font-technical font-semibold">{item.external_no || "(sin número)"}</span>
          {item.comparison && <StatusBadge tone={COMPARISON_TONE[item.comparison] ?? "neutral"}>{COMPARISON_LABEL[item.comparison] ?? item.comparison}</StatusBadge>}
          {item.status === "invalid" && <StatusBadge tone="danger">Con errores</StatusBadge>}
          {item.result && <span className="text-muted">Resultado: {item.result}</span>}
          {item.result_order && <a className="text-accent-text underline" href={href("/ordenes/detalle", { id: item.result_order })}>Ver orden</a>}
        </span>
        <span className="text-muted">{show(data.product)} · {show(data.quantity)} {show(data.uom)}</span>
      </div>
      {messages.length > 0 && (
        <ul className="mt-2 space-y-1">{messages.map((m) => <li key={m.id} className="flex flex-wrap items-center gap-2"><StatusBadge tone={SEVERITY_TONE[m.severity]}>{SEVERITY_LABEL[m.severity]}</StatusBadge>{m.row ? <span className="text-muted">Fila {m.row}</span> : null}{m.message}</li>)}</ul>
      )}
      {lines.length > 0 && <Button type="button" variant="ghost" aria-expanded={open} onClick={() => setOpen((v) => !v)}>{open ? "Ocultar componentes" : `Ver ${lines.length} componentes`}</Button>}
      {open && (
        <table className="mt-2 w-full text-left text-xs">
          <caption className="sr-only">Componentes de {item.external_no}</caption>
          <thead className="text-muted"><tr><th scope="col">Posición</th><th scope="col">Material</th><th scope="col">Cantidad</th><th scope="col">Fila</th></tr></thead>
          <tbody>{lines.map((l, i) => <tr key={i} className="border-t border-line"><td className="py-1">{show(l.position)}</td><td>{show(l.material ?? l.external_code)}</td><td>{show(l.quantity)} {show(l.uom)}</td><td>{show(l.source_row)}</td></tr>)}</tbody>
        </table>
      )}
    </article>
  );
}
