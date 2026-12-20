import { useState } from "react";
import { ClipboardCheck, Download, Eye, GitCompareArrows, Send } from "lucide-react";
import { api } from "../../api/client";
import { LONG_TIMEOUT_MS, SECTION_LABEL, VERSION_STATUS, labelOf, type Comparison, type Difference, type Draft, type Page, type Section, type ValidationReport, type Version, type VersionDetail } from "../../api/assets";
import { formatDateTime } from "../../api/security";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormActions, TextArea } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { fieldError, useCaps } from "../catalog/common";
import { FilterBar, ListSection, NoAccess, buildQuery, listParams, rowButton } from "../security/common";
import { AssetsLayout, ErrorAlert, Facts, PlantSelect, toApiError, useNotice, usePlant } from "./common";
import { IssueList, SummaryCards } from "./Issues";

/** Borrador de la planta, validación, publicación y versiones. Publicar no envía nada a los equipos. */
export function Configuration({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const ready = caps.view_resources && plant.id !== "";
  const base = `/assets/plants/${plant.id}/configuration/`;
  const draft = useApi<Draft>(ready ? `${base}draft/` : null, plant.version + tick);
  const layout = { route: "/recursos/configuracion", title: "Configuración de planta", params } as const;
  if (!caps.view_resources) return <AssetsLayout {...layout} description="Recursos industriales."><NoAccess /></AssetsLayout>;
  const d = draft.data?.plant.id === plant.id ? draft.data : null;
  const versionId = params.get("version");
  const otherId = params.get("con");
  return (
    <AssetsLayout {...layout} description="Revisa los cambios y publica una versión inmutable. Publicar no conecta, sincroniza ni activa dispositivos." context={plant.label}>
      {notice}
      {plant.plants.length > 1 && <FilterBar label="Planta de trabajo"><PlantSelect value={plant.id} plants={plant.plants} /></FilterBar>}
      {!plant.id && plant.ready && <StateView state="empty" description="No tienes plantas en tu alcance." />}
      {draft.error && <ApiErrorView error={draft.error} onRetry={draft.reload} />}
      {ready && !d && !draft.error && <StateView state="loading" />}
      {d && (
        <div className="space-y-6">
          <DraftPanel key={d.plant.id} base={base} draft={d} onPublished={(v) => done(`Versión ${v.version_number} publicada. No se envió nada a los equipos.`)} />
          {d.capabilities.view_history && <Versions base={base} params={params} version={plant.version + tick} />}
        </div>
      )}
      {versionId && !otherId && <VersionView key={versionId} id={versionId} onClose={() => updateParams({ version: null })} />}
      {versionId && otherId && <CompareView key={`${versionId}-${otherId}`} id={versionId} other={otherId} onClose={() => updateParams({ version: null, con: null })} />}
    </AssetsLayout>
  );
}

function DraftPanel({ base, draft: d, onPublished }: { base: string; draft: Draft; onPublished: (version: Version) => void }) {
  const [report, setReport] = useState<ValidationReport | null>(null);
  const [error, setError] = useState<ReturnType<typeof toApiError> | null>(null);
  const [busy, setBusy] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const last = d.last_published_version;
  // Una validación solo habilita publicar mientras el borrador sea el mismo.
  const current = report !== null && report.draft_revision === d.draft_revision;
  const validate = async () => {
    setBusy(true);
    setError(null);
    try {
      setReport(await api<ValidationReport>(`${base}validate/`, { method: "POST", body: {}, timeoutMs: LONG_TIMEOUT_MS }));
    } catch (reason) {
      setReport(null);
      setError(toApiError(reason));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-labelledby="draft-title" className="space-y-4">
      <div className="flex flex-col gap-4 rounded-2xl border border-line bg-card p-5 shadow-sm sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 space-y-1">
          <h2 id="draft-title" className="text-lg font-bold text-heading">Borrador</h2>
          <p className="text-sm">{last ? `Última versión publicada: ${last.version_number} (${formatDateTime(last.published_at)}, ${last.published_by || "—"}).` : "Todavía no hay ninguna versión publicada."}</p>
          <p className="text-sm text-muted">Revisión {d.draft_revision}{d.updated_at ? ` · Último cambio ${formatDateTime(d.updated_at)}${d.updated_by ? ` por ${d.updated_by}` : ""}` : ""}</p>
          <StatusBadge tone={d.has_changes ? "warning" : "success"}>{d.has_changes ? "Con cambios sin publicar" : "Sin cambios por publicar"}</StatusBadge>
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          {d.capabilities.validate && <Button type="button" variant="secondary" onClick={() => void validate()} disabled={busy}><ClipboardCheck size={17} aria-hidden="true" />{busy ? "Validando…" : "Validar"}</Button>}
          {d.capabilities.publish && <Button type="button" onClick={() => setPublishing(true)} disabled={!current || !report?.valid || !d.has_changes}><Send size={17} aria-hidden="true" />Publicar versión {d.next_version}</Button>}
        </div>
      </div>
      {d.capabilities.publish && d.has_changes && !current && <p className="text-sm text-muted">Valida el borrador antes de publicar.</p>}
      {error && <ErrorAlert error={error} />}
      {report && (
        <div className="space-y-4" data-testid="validation-report">
          <Alert tone={report.valid ? "success" : "danger"}>
            {report.valid ? "La configuración no tiene errores." : `La configuración tiene ${report.summary.errors} ${report.summary.errors === 1 ? "error" : "errores"} y no se puede publicar.`}
            {report.summary.warnings > 0 && ` Hay ${report.summary.warnings} ${report.summary.warnings === 1 ? "advertencia" : "advertencias"}.`}
            {!current && " El borrador cambió después de esta validación: vuelve a validar."}
          </Alert>
          <SummaryCards summary={report.summary} />
          <IssueList title="Errores" tone="danger" issues={report.errors} plant={d.plant.id} />
          <IssueList title="Advertencias" tone="warning" issues={report.warnings} plant={d.plant.id} />
        </div>
      )}
      <div className="rounded-2xl border border-line bg-card p-5 shadow-sm">
        <h2 className="text-base font-semibold text-heading">{last ? `Cambios desde la versión ${last.version_number}` : "Contenido de la primera versión"}</h2>
        <DifferenceView difference={d.changes} />
      </div>
      {publishing && report && <PublishDialog base={base} draft={d} report={report} onClose={() => setPublishing(false)} onPublished={(v) => { setPublishing(false); setReport(null); onPublished(v); }} />}
    </section>
  );
}

const totalsText = (d: Difference) => `${d.totals.added} altas, ${d.totals.changed} cambios y ${d.totals.removed} bajas`;

function PublishDialog({ base, draft, report, onClose, onPublished }: { base: string; draft: Draft; report: ValidationReport; onClose: () => void; onPublished: (v: Version) => void }) {
  const [summary, setSummary] = useState("");
  const [error, setError] = useState<ReturnType<typeof toApiError> | null>(null);
  const [busy, setBusy] = useState(false);
  const publish = async () => {
    setBusy(true);
    setError(null);
    try {
      onPublished(await api<VersionDetail>(`${base}publish/`, { method: "POST", body: { change_summary: summary.trim() }, timeoutMs: LONG_TIMEOUT_MS }));
    } catch (reason) {
      setError(toApiError(reason));
      setBusy(false);
    }
  };
  return (
    <Modal variant="dialog" title={`Publicar versión ${draft.next_version}`} description="La versión queda guardada y no se puede modificar. No conecta, sincroniza ni activa dispositivos." onClose={onClose}>
      <form onSubmit={(event) => { event.preventDefault(); void publish(); }} noValidate>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          {error && <ErrorAlert error={error} />}
          <ul className="list-disc space-y-1 pl-5 text-sm">
            <li>{totalsText(draft.changes)}.</li>
            <li>{report.summary.equipment} equipos, {report.summary.devices} dispositivos y {report.summary.signals} señales.</li>
            <li>{report.summary.warnings === 0 ? "Sin advertencias." : `${report.summary.warnings} ${report.summary.warnings === 1 ? "advertencia" : "advertencias"} por revisar.`}</li>
          </ul>
          <Field label="Resumen de cambios" required error={error ? fieldError(error.fields, "change_summary") : undefined} hint="Mínimo 10 caracteres. Queda en la versión y en la auditoría.">{({ id, invalid, describedBy }) => <TextArea id={id} data-autofocus value={summary} onChange={(event) => setSummary(event.target.value)} invalid={invalid} maxLength={1000} aria-describedby={describedBy} />}</Field>
        </div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy || summary.trim().length < 10}>{busy ? "Publicando…" : "Publicar"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

function Versions({ base, params, version }: { base: string; params: URLSearchParams; version: number }) {
  const paging = listParams(params, "-version_number");
  const list = useApi<Page<Version>>(buildQuery(`${base}versions/`, {}, paging), version);
  const [from, setFrom] = useState<Version | null>(null);
  const columns: Column<Version>[] = [
    { key: "number", label: "Versión", sort: "version_number", render: (v) => <strong>{v.version_number}</strong> },
    { key: "status", label: "Estado", render: (v) => <StatusBadge tone={v.status === "published" ? "success" : "neutral"}>{labelOf(VERSION_STATUS, v.status)}</StatusBadge> },
    { key: "summary", label: "Resumen", render: (v) => v.change_summary },
    { key: "who", label: "Publicada", sort: "published_at", render: (v) => <span>{formatDateTime(v.published_at)}<small className="block text-muted">{v.published_by || "—"}</small></span> },
    { key: "hash", label: "SHA-256", render: (v) => <span className="font-technical" title={v.sha256}>{v.sha256.slice(0, 12)}…</span> },
  ];
  return (
    <section aria-labelledby="versions-title" className="space-y-3">
      <h2 id="versions-title" className="text-lg font-bold text-heading">Versiones publicadas</h2>
      {from && (
        <p role="status" className="flex flex-wrap items-center gap-2 text-sm">
          Elige la versión que quieres comparar con la {from.version_number}.
          <Button type="button" variant="ghost" onClick={() => setFrom(null)}>Cancelar comparación</Button>
        </p>
      )}
      <ListSection
        label="Versiones publicadas"
        state={list}
        columns={columns}
        ordering={paging.ordering}
        defaultOrdering="-version_number"
        rowKey={(v) => v.id}
        filtered={false}
        emptyText="Todavía no hay versiones publicadas."
        actions={(v) => (
          <span className="flex justify-end gap-1">
            <button type="button" className={rowButton} onClick={() => updateParams({ version: v.id, con: null })} aria-label={`Ver versión ${v.version_number}`}><Eye size={15} aria-hidden="true" />Ver</button>
            {(list.data?.count ?? 0) > 1 && from?.id !== v.id && (
              <button
                type="button"
                className={rowButton}
                aria-label={from ? `Comparar la versión ${from.version_number} con la ${v.version_number}` : `Comparar versión ${v.version_number}`}
                onClick={() => {
                  if (!from) return setFrom(v);
                  // La base siempre es la más antigua: así «altas» significa lo que se agregó después.
                  const [older, newer] = from.version_number < v.version_number ? [from, v] : [v, from];
                  updateParams({ version: newer.id, con: older.id });
                  setFrom(null);
                }}
              >
                <GitCompareArrows size={15} aria-hidden="true" />{from ? "Comparar con esta" : "Comparar"}
              </button>
            )}
          </span>
        )}
      />
    </section>
  );
}

function VersionView({ id, onClose }: { id: string; onClose: () => void }) {
  const detail = useApi<VersionDetail>(`/assets/configuration-versions/${id}/`);
  const [section, setSection] = useState<Section>("equipment");
  const v = detail.data;
  const items = (v?.snapshot[section] as Record<string, unknown>[] | undefined) ?? [];
  const download = () => {
    if (!v) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(v.snapshot, null, 2)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `configuracion-v${v.version_number}.json`;
    link.click();
    URL.revokeObjectURL(url);
  };
  return (
    <Modal title={v ? `Versión ${v.version_number}` : "Versión"} description="Contenido inmutable de la publicación." onClose={onClose}>
      <div className="space-y-5 px-5 py-5 sm:px-6">
        {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} compact />}
        {!v && !detail.error && <StateView state="loading" compact />}
        {v && (
          <>
            <Facts
              rows={[
                ["Estado", labelOf(VERSION_STATUS, v.status)],
                ["Publicada", `${formatDateTime(v.published_at)} · ${v.published_by || "—"}`],
                ["Resumen de cambios", v.change_summary],
                ["Revisión del borrador", String(v.source_draft_revision)],
                ["SHA-256 del contenido", <span key="h" className="font-technical break-all">{v.sha256}</span>],
                ["Código de seguimiento", <span key="c" className="font-technical break-all">{v.correlation_id}</span>],
              ]}
            />
            <div className="flex flex-wrap items-end justify-between gap-3">
              <label className="block text-sm font-medium text-fg">
                Sección
                <select value={section} onChange={(event) => setSection(event.target.value as Section)} className="ig-control mt-1.5 block min-h-11 rounded-lg border border-line-strong bg-card px-3 text-sm">
                  {Object.entries(SECTION_LABEL).map(([key, label]) => <option key={key} value={key}>{label} ({(v.snapshot[key] as unknown[] | undefined)?.length ?? 0})</option>)}
                </select>
              </label>
              <Button type="button" variant="secondary" onClick={download}><Download size={16} aria-hidden="true" />Descargar JSON</Button>
            </div>
            {items.length === 0 ? <p className="text-sm text-muted">Sin registros en esta sección.</p> : (
              <pre tabIndex={0} aria-label={`Contenido: ${SECTION_LABEL[section]}`} data-testid="snapshot" className="max-h-96 overflow-auto rounded-xl border border-line bg-subtle p-4 font-technical text-xs">{JSON.stringify(items.slice(0, 50), null, 2)}</pre>
            )}
            {items.length > 50 && <p className="text-xs text-muted">Se muestran 50 de {items.length}. Descarga el JSON para ver todo.</p>}
          </>
        )}
      </div>
    </Modal>
  );
}

function CompareView({ id, other, onClose }: { id: string; other: string; onClose: () => void }) {
  const result = useApi<Comparison>(`/assets/configuration-versions/${id}/compare/?other=${other}`);
  const c = result.data;
  return (
    <Modal title={c ? `Versión ${c.base.version_number} → ${c.target.version_number}` : "Comparar versiones"} description={c ? totalsText(c) : undefined} onClose={onClose}>
      <div className="px-5 py-5 sm:px-6">
        {result.error && <ApiErrorView error={result.error} onRetry={result.reload} compact />}
        {!c && !result.error && <StateView state="loading" compact />}
        {c && <DifferenceView difference={c} />}
      </div>
    </Modal>
  );
}

const show = (value: unknown) => (value === null || value === undefined || value === "" ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value));
const LIMIT = 50;

/** Altas, cambios y bajas por sección, con texto además de color. */
function DifferenceView({ difference }: { difference: Difference }) {
  const sections = (Object.keys(SECTION_LABEL) as Section[]).filter((key) => {
    const s = difference.sections[key];
    return s.added.length + s.removed.length + s.changed.length > 0;
  });
  if (sections.length === 0) return <p className="mt-2 text-sm text-muted">No hay diferencias.</p>;
  return (
    <div className="mt-3 space-y-3" data-testid="difference">
      <p className="text-sm">{totalsText(difference)}.</p>
      {sections.map((key) => {
        const s = difference.sections[key];
        const rows = [
          ...s.added.map((item) => ({ kind: "Alta", tone: "success" as const, item, changes: null })),
          ...s.changed.map((item) => ({ kind: "Cambio", tone: "warning" as const, item, changes: item.changes })),
          ...s.removed.map((item) => ({ kind: "Baja", tone: "danger" as const, item, changes: null })),
        ];
        return (
          <details key={key} open={rows.length <= 20} className="rounded-xl border border-line px-4 py-3">
            <summary className="ig-touch cursor-pointer text-sm font-semibold text-heading">{SECTION_LABEL[key]} ({rows.length})</summary>
            <ul className="mt-2 space-y-2 text-sm">
              {rows.slice(0, LIMIT).map(({ kind, tone, item, changes }) => (
                <li key={`${kind}-${item.id}`}>
                  <StatusBadge tone={tone}>{kind}</StatusBadge> <span className="font-technical">{item.code}</span>{item.name && ` · ${item.name}`}
                  {changes && (
                    <ul className="mt-1 space-y-0.5 pl-4 text-xs">
                      {Object.entries(changes).map(([field, change]) => <li key={field} className="break-all"><span className="font-technical text-muted">{field}</span>: {show(change.before)} → {show(change.after)}</li>)}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
            {rows.length > LIMIT && <p className="mt-2 text-xs text-muted">Se muestran {LIMIT} de {rows.length}.</p>}
          </details>
        );
      })}
    </div>
  );
}
