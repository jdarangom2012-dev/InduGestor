import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Download, FileSpreadsheet, RefreshCw, X } from "lucide-react";
import { ApiError } from "../../api/client";
import { cancelJob, downloadJob, listJobs, requestReport, type ReportDefinition, type ReportJob } from "../../api/reporting";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import type { Tone } from "../../data/mock";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { useCaps } from "../catalog/common";
import { NoAccess } from "../security/common";
import { PERIODS, bytes, formatDateTime } from "./common";

const STATUS_TONE: Record<ReportJob["status"], Tone> = {
  queued: "info", running: "accent", succeeded: "success", failed: "danger", cancelled: "neutral", expired: "neutral",
};
const CHOICE_LABELS: Record<string, string> = {
  minor: "Menor", major: "Mayor", critical: "Crítica", open: "Abierta", in_treatment: "En tratamiento", closed: "Cerrada",
};

function RequestForm({ report, onDone }: { report: ReportDefinition; onDone: (job: ReportJob) => void }) {
  const { plants, companies } = useOrgContext();
  const [values, setValues] = useState<Record<string, string>>({ period: report.snapshot ? "" : "30d" });
  const [format, setFormat] = useState<"csv" | "xlsx">("xlsx");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (name: string, value: string) => setValues((current) => ({ ...current, [name]: value }));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const params: Record<string, unknown> = {};
    for (const p of report.params) {
      const value = values[p.name];
      if (!value) continue;
      params[p.name] = p.type === "bool" ? value === "true" : value;
    }
    try {
      onDone(await requestReport(report.code, format, params));
    } catch (reason) {
      setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
    } finally {
      setBusy(false);
    }
  };
  const field = (name: string, label: string, control: ReactNode) => (
    <label key={name} className="block"><span className="mb-1.5 block text-sm font-medium text-fg">{label}</span>{control}</label>
  );
  return (
    <form onSubmit={submit} className="mt-4 space-y-4 rounded-xl border border-line p-4" aria-label={`Generar ${report.name}`}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {report.params.map((p) => {
          if (p.name === "company")
            return companies.length > 1 ? field(p.name, p.label, (
              <Select value={values.company ?? ""} onChange={(e) => set("company", e.target.value)}>
                <option value="">Según la planta</option>
                {companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </Select>
            )) : null;
          if (p.name === "plant")
            return field(p.name, p.label, (
              <Select value={values.plant ?? ""} onChange={(e) => set("plant", e.target.value)}>
                <option value="">Todas mis plantas</option>
                {plants.map((pl) => <option key={pl.id} value={pl.id}>{pl.name}</option>)}
              </Select>
            ));
          if (p.name === "line" || p.name === "product")
            return field(p.name, `${p.label} (identificador, opcional)`, <TextInput value={values[p.name] ?? ""} onChange={(e) => set(p.name, e.target.value.trim())} placeholder="UUID" />);
          if (p.name === "period") {
            if (report.snapshot) return null;
            return field(p.name, p.label, (
              <Select value={values.period ?? "30d"} onChange={(e) => set("period", e.target.value)}>
                {PERIODS.filter((x) => x.code !== "shift").map((x) => <option key={x.code} value={x.code}>{x.label}</option>)}
              </Select>
            ));
          }
          if (p.type === "date") {
            if (report.snapshot || values.period !== "custom") return null;
            return field(p.name, p.label, <TextInput type="date" value={values[p.name] ?? ""} onChange={(e) => set(p.name, e.target.value)} />);
          }
          if (p.type === "bool")
            return field(p.name, p.label, (
              <Select value={values[p.name] ?? ""} onChange={(e) => set(p.name, e.target.value)}>
                <option value="">No</option><option value="true">Sí</option>
              </Select>
            ));
          if (p.type === "choice")
            return field(p.name, p.label, (
              <Select value={values[p.name] ?? ""} onChange={(e) => set(p.name, e.target.value)}>
                <option value="">Todos</option>
                {(p.choices ?? []).map((c) => <option key={c} value={c}>{CHOICE_LABELS[c] ?? c}</option>)}
              </Select>
            ));
          return null;
        })}
        {field("format", "Formato", (
          <Select value={format} onChange={(e) => setFormat(e.target.value as "csv" | "xlsx")}>
            <option value="xlsx">Excel (.xlsx)</option><option value="csv">CSV (UTF-8, punto y coma)</option>
          </Select>
        ))}
      </div>
      {error && <Alert tone="danger">{error.message}{Object.values(error.fields).flat().length ? ` ${Object.values(error.fields).flat().join(" ")}` : ""}</Alert>}
      <Button type="submit" disabled={busy}><FileSpreadsheet size={16} aria-hidden="true" />{busy ? "Enviando…" : "Generar reporte"}</Button>
    </form>
  );
}

function JobsCenter({ tick, canExport }: { tick: number; canExport: boolean }) {
  const [page, setPage] = useState<ReportJob[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [own, setOwn] = useState(0);
  useEffect(() => {
    let alive = true;
    const load = () =>
      listJobs()
        .then((value) => alive && (setPage(value.results), setError(null)))
        .catch((reason: unknown) => alive && setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason))));
    load();
    // Mientras haya reportes en cola, se consulta cada 5 s.
    const timer = window.setInterval(load, 5_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [tick, own]);
  const act = async (fn: () => Promise<unknown>, done: string) => {
    try {
      await fn();
      setMessage(done);
      setOwn((v) => v + 1);
    } catch (reason) {
      setMessage(reason instanceof ApiError ? reason.message : String(reason));
    }
  };
  if (error && !page) return <ApiErrorView error={error} />;
  if (!page) return <StateView state="loading" compact />;
  if (!page.length) return <StateView state="empty" compact title="Sin reportes" description="Los reportes que generes aparecen aquí durante 7 días." />;
  return (
    <div className="space-y-3">
      {message && <Alert tone="success">{message}</Alert>}
      <ul className="divide-y divide-line rounded-2xl border border-line bg-card">
        {page.map((job) => (
          <li key={job.id} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <p className="font-semibold text-heading">{job.report.name} <span className="text-xs font-normal text-muted">v{job.report.version} · {job.format.toUpperCase()}</span></p>
              <p className="text-xs text-muted">
                {job.period.date_from ? `${job.period.date_from} a ${job.period.date_to}` : "Al corte"} · {job.plants.join(", ")} · pedido {formatDateTime(job.created_at)}
                {job.row_count !== null && job.status === "succeeded" ? ` · ${job.row_count} filas · ${bytes(job.output_size)}` : ""}
                {job.expires_at && job.status === "succeeded" ? ` · vence ${formatDateTime(job.expires_at)}` : ""}
              </p>
              {job.error && <p className="text-xs text-danger">{job.error.message}</p>}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <StatusBadge tone={STATUS_TONE[job.status]}>{job.status_label}</StatusBadge>
              {job.status === "succeeded" && canExport && (
                <Button type="button" variant="secondary" onClick={() => void act(() => downloadJob(job), "Descarga iniciada.")}><Download size={15} aria-hidden="true" />Descargar</Button>
              )}
              {job.status === "queued" && (
                <Button type="button" variant="ghost" onClick={() => void act(() => cancelJob(job.id), "Reporte cancelado.")}><X size={15} aria-hidden="true" />Cancelar</Button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ReportsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const catalog = useApi<{ reports: ReportDefinition[] }>(caps.run_reports ? "/reports/" : null);
  const [open, setOpen] = useState<string | null>(params.get("reporte"));
  const [tick, setTick] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  if (!caps.run_reports && !caps.export_reports) return <NoAccess />;
  return (
    <>
      <div className="mb-5">
        <p className="text-sm font-semibold text-accent-text">Indicadores</p>
        <h1 className="mt-1 text-2xl font-bold tracking-tight text-heading sm:text-3xl">Reportes</h1>
        <p className="mt-2 text-sm text-muted">Reportes predefinidos con los filtros de tu alcance. Se generan en segundo plano y quedan disponibles 7 días; solo tú puedes descargarlos.</p>
      </div>
      {notice && <div className="mb-4"><Alert tone="success">{notice}</Alert></div>}
      <div className="grid gap-6 xl:grid-cols-[1.2fr_1fr]">
        <section aria-labelledby="catalog-title">
          <h2 id="catalog-title" className="mb-3 text-lg font-semibold text-heading">Catálogo</h2>
          {catalog.error ? <ApiErrorView error={catalog.error} onRetry={catalog.reload} /> : !catalog.data ? <StateView state="loading" compact /> : (
            <ul className="space-y-3">
              {catalog.data.reports.map((report) => (
                <li key={report.code} className="rounded-2xl border border-line bg-card p-4 shadow-sm">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="font-semibold text-heading">{report.name} <span className="text-xs font-normal text-muted">v{report.version}</span></h3>
                      <p className="mt-1 text-sm text-muted">{report.description}</p>
                      <p className="mt-1 text-xs text-muted">Columnas: {report.columns.map((c) => c.label).join(", ")}</p>
                    </div>
                    <Button type="button" variant="secondary" onClick={() => setOpen(open === report.code ? null : report.code)} aria-expanded={open === report.code}>
                      {open === report.code ? "Cerrar" : "Generar"}
                    </Button>
                  </div>
                  {open === report.code && (
                    <RequestForm
                      report={report}
                      onDone={(job) => {
                        setNotice(`«${job.report.name}» quedó en cola. Te avisaremos en la campana cuando esté listo.`);
                        setOpen(null);
                        setTick((t) => t + 1);
                      }}
                    />
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
        <section aria-labelledby="jobs-title">
          <div className="mb-3 flex items-center justify-between">
            <h2 id="jobs-title" className="text-lg font-semibold text-heading">Mis reportes</h2>
            <Button type="button" variant="ghost" onClick={() => setTick((t) => t + 1)}><RefreshCw size={15} aria-hidden="true" />Actualizar</Button>
          </div>
          <JobsCenter tick={tick} canExport={caps.export_reports} />
        </section>
      </div>
    </>
  );
}
