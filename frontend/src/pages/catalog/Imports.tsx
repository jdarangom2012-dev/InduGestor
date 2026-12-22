import { useState, type FormEvent } from "react";
import { CheckCircle2, Download, FileWarning, Play, Upload } from "lucide-react";
import { ApiError, api } from "../../api/client";
import type { CatalogImport, ImportRow, Page } from "../../api/catalog";
import { downloadFile, IMPORT_COLUMNS, MAX_IMPORT_BYTES, validateImport } from "../../api/catalog";
import { formatDateTime } from "../../api/security";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Select } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { FilterSelect, ListSection, listParams, NoAccess } from "../security/common";
import { CatalogLayout, CompanySelect, useCaps, useCompany } from "./common";

const ROUTE = "/catalogos/importaciones" as const;
const KIND_LABEL = { materials: "Materiales", products: "Productos" } as const;
const STATUS_TONE: Record<CatalogImport["status"], "success" | "danger" | "warning" | "info"> = {
  uploaded: "info", validating: "info", invalid: "danger", validated: "info", executing: "info", completed: "success", failed: "danger", expired: "warning",
};
const ROW_STATUS: [ImportRow["status"], string][] = [["valid", "Válida"], ["invalid", "Con errores"], ["created", "Creada"], ["updated", "Actualizada"], ["skipped", "Sin cambios"]];

/** Carga CSV → validación sin escrituras → revisión de errores → ejecución atómica. */
export function Imports({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const importId = params.get("importacion");
  const [kind, setKind] = useState<CatalogImport["catalog_type"]>((params.get("tipo") as CatalogImport["catalog_type"]) || "materials");
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<ApiError | string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!caps.import_catalog) return <CatalogLayout route={ROUTE} title="Importaciones" description="Importación CSV."><NoAccess /></CatalogLayout>;
  const canKind = kind === "materials" ? caps.manage_materials : caps.manage_products;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!file) return setError("Selecciona un archivo CSV.");
    if (file.size > MAX_IMPORT_BYTES) return setError("El archivo supera 5 MiB.");
    setBusy(true);
    setError(null);
    try {
      const result = await validateImport(company.id, kind, file);
      updateParams({ importacion: result.id, filas: null, pagina: null });
    } catch (reason) {
      setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
    } finally {
      setBusy(false);
    }
  };
  const columns = IMPORT_COLUMNS[kind];
  const errorText = typeof error === "string" ? error : error ? [error.message, ...Object.values(error.fields).flat()].join(" ") : null;

  return (
    <CatalogLayout route={ROUTE} title="Importaciones" description="Valida un CSV antes de ejecutarlo. La validación no escribe datos; la ejecución aplica todas las filas o ninguna.">
      <section aria-labelledby="import-upload" className="mb-6 rounded-2xl border border-line bg-card p-5 shadow-sm sm:p-6">
        <h2 id="import-upload" className="flex items-center gap-2 text-base font-semibold text-heading"><Upload size={18} aria-hidden="true" />Cargar archivo</h2>
        <form onSubmit={(event) => void submit(event)} className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:flex lg:flex-wrap lg:items-end" noValidate>
          <CompanySelect value={company.id} companies={company.companies} />
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-fg">Catálogo</span>
            <Select value={kind} onChange={(event) => { setKind(event.target.value as CatalogImport["catalog_type"]); updateParams({ tipo: event.target.value }, { replace: true }); }}>
              <option value="materials">Materiales</option>
              <option value="products">Productos</option>
            </Select>
          </label>
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-fg">Archivo CSV (UTF-8, máx. 5 MiB y 10.000 filas)</span>
            <input type="file" accept=".csv,text/csv" onChange={(event) => setFile(event.target.files?.[0] ?? null)} className="block min-h-11 w-full text-sm file:mr-3 file:min-h-10 file:rounded-lg file:border file:border-line-strong file:bg-card file:px-3 file:text-sm file:font-semibold" />
          </label>
          <Button type="submit" disabled={busy || !file || !company.id || !canKind}>{busy ? "Validando…" : "Validar"}</Button>
        </form>
        {!canKind && <p className="mt-3 text-sm text-muted">No tienes permiso para administrar {KIND_LABEL[kind].toLowerCase()}.</p>}
        {errorText && <div className="mt-3"><Alert tone="danger">{errorText}</Alert></div>}
        <details className="mt-4 text-sm">
          <summary className="cursor-pointer font-medium text-accent-text">Columnas del archivo</summary>
          <p className="mt-2">Obligatorias: <code className="font-technical">{columns.required.join(", ")}</code></p>
          <p className="mt-1">Opcionales: <code className="font-technical">{columns.optional.join(", ")}</code></p>
          <p className="mt-1 text-muted">Booleanos: true/false o 1/0. Decimales con punto. Un código existente se actualiza; uno nuevo se crea; uno inactivo es un error.</p>
        </details>
      </section>
      {importId && <ImportResult key={importId} id={importId} params={params} />}
    </CatalogLayout>
  );
}

function ImportResult({ id, params }: { id: string; params: URLSearchParams }) {
  const [tick, setTick] = useState(0);
  const [running, setRunning] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const detail = useApi<CatalogImport>(`/catalog/imports/${id}/`, tick);
  const rowStatus = params.get("filas") ?? "";
  const paging = listParams(params, "");
  const query = new URLSearchParams({ page: String(paging.page), page_size: String(paging.pageSize) });
  if (rowStatus) query.set("status", rowStatus);
  const rows = useApi<Page<ImportRow>>(`/catalog/imports/${id}/rows/?${query.toString()}`, tick);
  const imp = detail.data;

  const execute = async () => {
    setRunning(true);
    setActionError(null);
    try {
      await api<CatalogImport>(`/catalog/imports/${id}/execute/`, { method: "POST" });
    } catch (reason) {
      setActionError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
    } finally {
      setRunning(false);
      setTick((t) => t + 1);
    }
  };
  const download = async () => {
    setActionError(null);
    try {
      await downloadFile(`/catalog/imports/${id}/errors.csv`, "errores-importacion.csv");
    } catch (reason) {
      setActionError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
    }
  };
  const columns: Column<ImportRow>[] = [
    { key: "row", label: "Fila", render: (r) => r.row_number },
    { key: "code", label: "Código", render: (r) => <span className="font-technical">{r.identifier || "—"}</span> },
    { key: "status", label: "Estado", render: (r) => ROW_STATUS.find(([k]) => k === r.status)?.[1] ?? r.status },
    { key: "op", label: "Operación", render: (r) => (r.operation === "create" ? "Crear" : r.operation === "update" ? "Actualizar" : "—") },
    { key: "errors", label: "Errores", render: (r) => r.errors.length ? <ul className="space-y-0.5">{r.errors.map((e, i) => <li key={i}><span className="font-technical text-muted">{e.field}</span>: {e.message}</li>)}</ul> : "—" },
  ];

  return (
    <section aria-labelledby="import-result" className="space-y-4">
      {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} />}
      {!imp && !detail.error && <StateView state="loading" />}
      {imp && (
        <div className="rounded-2xl border border-line bg-card p-5 shadow-sm sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h2 id="import-result" className="text-lg font-bold text-heading">{imp.original_name}</h2>
              <p className="text-sm text-muted">{KIND_LABEL[imp.catalog_type]} · {imp.company_detail.name} · {formatDateTime(imp.created_at)} · {imp.created_by}</p>
            </div>
            <StatusBadge tone={STATUS_TONE[imp.status]}>{imp.status_label}</StatusBadge>
          </div>
          <dl className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4" data-testid="import-summary">
            {[
              ["Filas", imp.total_rows], ["Válidas", imp.valid_rows], ["Con errores", imp.invalid_rows],
              ...(imp.status === "completed" ? [["Creadas", imp.created_rows], ["Actualizadas", imp.updated_rows]] : [["Por crear", imp.planned_creates], ["Por actualizar", imp.planned_updates]]),
            ].map(([label, value]) => (
              <div key={String(label)} className="rounded-xl border border-line px-4 py-3"><dt className="text-xs text-muted">{label}</dt><dd className="text-xl font-bold text-fg">{value}</dd></div>
            ))}
          </dl>
          {imp.status === "invalid" && <div className="mt-4"><Alert tone="danger" icon={FileWarning}>Hay {imp.invalid_rows} filas con errores. No se escribió nada: descarga los errores, corrige el archivo y valídalo de nuevo.</Alert></div>}
          {imp.status === "validated" && <p className="mt-4 text-sm text-muted">Validación vigente hasta {formatDateTime(imp.expires_at)}. Al ejecutar se vuelve a comprobar cada fila; si algo cambió, no se escribe nada.</p>}
          {imp.status === "completed" && <div className="mt-4"><Alert tone="success" icon={CheckCircle2}>Importación ejecutada el {formatDateTime(imp.executed_at)} por {imp.executed_by}. Correlación: {imp.correlation_id}</Alert></div>}
          {(imp.status === "failed" || imp.status === "expired") && <div className="mt-4"><Alert tone="danger">{imp.failure_message || "La validación venció: valida el archivo de nuevo."}</Alert></div>}
          {actionError && <div className="mt-4"><Alert tone="danger">{actionError.message}</Alert></div>}
          <div className="mt-4 flex flex-wrap gap-2">
            {imp.capabilities.execute && <Button type="button" onClick={() => void execute()} disabled={running}><Play size={17} aria-hidden="true" />{running ? "Ejecutando…" : `Ejecutar ${imp.valid_rows} filas`}</Button>}
            {imp.invalid_rows > 0 && <Button type="button" variant="secondary" onClick={() => void download()}><Download size={17} aria-hidden="true" />Descargar errores</Button>}
          </div>
        </div>
      )}
      <div className="flex flex-wrap items-end gap-3">
        <FilterSelect label="Filas" param="filas" value={rowStatus} options={ROW_STATUS} all="Todas" />
      </div>
      <ListSection label="Filas de la importación" state={rows} columns={columns} rowKey={(r) => r.id} filtered={Boolean(rowStatus)} emptyText="Sin filas." />
    </section>
  );
}
