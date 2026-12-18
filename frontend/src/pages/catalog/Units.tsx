import { useState, type FormEvent } from "react";
import { ArrowRightLeft, Pencil, Plus, Power } from "lucide-react";
import { ApiError, api } from "../../api/client";
import type { Conversion, Dimension, Page, Unit } from "../../api/catalog";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormActions, FormSection, Select, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { buildQuery, FilterBar, FilterSelect, ListSection, listParams, NoAccess, rowButton, SearchField } from "../security/common";
import { CatalogLayout, fieldError, HistoryList, StatusFilter, useCaps } from "./common";

const ROUTE = "/catalogos/unidades" as const;

/** Unidades globales y conversor decimal (el cálculo siempre lo hace el servidor). */
export function Units({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const [tick, setTick] = useState(0);
  const [editing, setEditing] = useState<Unit | "new" | null>(null);
  const [status, setStatus] = useState<Unit | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const dimension = params.get("dimension") ?? "";
  const active = params.get("estado") ?? "";
  const search = params.get("buscar") ?? "";
  const history = params.get("historial");
  const paging = listParams(params, "");
  const dimensions = useApi<Dimension[]>(caps.view_catalog ? "/catalog/dimensions/" : null);
  const list = useApi<Page<Unit>>(
    caps.view_catalog ? buildQuery("/catalog/units/", { dimension, is_active: active, search }, { ...paging, ordering: paging.ordering || undefined }) : null,
    tick,
  );
  if (!caps.view_catalog) return <CatalogLayout route={ROUTE} title="Unidades y conversor" description="Unidades globales."><NoAccess /></CatalogLayout>;

  const dimensionOptions: [string, string][] = (dimensions.data ?? []).map((d) => [d.code, d.name]);
  const columns: Column<Unit>[] = [
    { key: "code", label: "Código", sort: "code", render: (u) => <span className="font-technical">{u.code}</span> },
    { key: "name", label: "Nombre", sort: "name", render: (u) => <span>{u.name} <small className="text-muted">({u.symbol})</small></span> },
    { key: "dimension", label: "Dimensión", sort: "dimension", render: (u) => u.dimension_name },
    { key: "factor", label: "Factor a la base", render: (u) => <span className="font-technical">{u.is_base ? "Base" : `× ${trim(u.factor)}${Number(u.offset) ? ` + ${trim(u.offset)}` : ""}`}</span> },
    { key: "decimals", label: "Decimales", render: (u) => u.display_decimals },
    { key: "status", label: "Estado", sort: "is_active", render: (u) => <ActiveBadge active={u.is_active} /> },
  ];
  const done = (message: string) => {
    setNotice(message);
    setTick((t) => t + 1);
  };

  return (
    <CatalogLayout
      route={ROUTE}
      title="Unidades y conversor"
      description="Unidades globales por dimensión, con una unidad base cada una. Las conversiones usan aritmética decimal exacta."
      actions={caps.manage_units && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nueva unidad</Button>}
    >
      <Converter version={tick} />
      {notice && <div className="mb-4"><Alert tone="success">{notice}</Alert></div>}
      <FilterBar label="Filtrar unidades">
        <FilterSelect label="Dimensión" param="dimension" value={dimension} options={dimensionOptions} all="Todas" />
        <StatusFilter value={active} />
        <SearchField value={search} placeholder="Código, nombre o símbolo" />
      </FilterBar>
      <ListSection
        label="Unidades de medida"
        state={list}
        columns={columns}
        ordering={paging.ordering}
        rowKey={(u) => u.id}
        filtered={Boolean(dimension || active || search)}
        emptyText="No hay unidades."
        actions={(u) => (
          <span className="flex justify-end gap-1">
            {u.capabilities.view_history && <button type="button" className={rowButton} onClick={() => updateParams({ historial: u.id })}>Historial</button>}
            {u.capabilities.change && <button type="button" className={rowButton} onClick={() => setEditing(u)} aria-label={`Editar ${u.code}`}><Pencil size={15} aria-hidden="true" />Editar</button>}
            {u.capabilities.change_status && <button type="button" className={rowButton} onClick={() => setStatus(u)} aria-label={`${u.is_active ? "Desactivar" : "Activar"} ${u.code}`}><Power size={15} aria-hidden="true" />{u.is_active ? "Desactivar" : "Activar"}</button>}
          </span>
        )}
      />
      {editing && <UnitForm unit={editing === "new" ? null : editing} dimensions={dimensions.data ?? []} onClose={() => setEditing(null)} onSaved={(u) => { setEditing(null); done(`Unidad ${u.code} guardada.`); }} />}
      {status && (
        <ConfirmDialog
          title={`${status.is_active ? "Desactivar" : "Activar"} ${status.code}`}
          message={status.is_active ? "Una unidad inactiva no se asigna a registros nuevos ni se usa en conversiones." : "La unidad vuelve a estar disponible."}
          confirmLabel={status.is_active ? "Desactivar" : "Activar"}
          requireReason
          minReason={10}
          destructive={status.is_active}
          onClose={() => setStatus(null)}
          onConfirm={async (reason) => {
            await api(`/catalog/units/${status.id}/${status.is_active ? "deactivate" : "activate"}/`, { method: "POST", body: { reason } });
            setStatus(null);
            done(`Unidad ${status.code} ${status.is_active ? "desactivada" : "activada"}.`);
          }}
        />
      )}
      {history && (
        <Modal title="Historial de la unidad" onClose={() => updateParams({ historial: null })}>
          <div className="px-5 py-5 sm:px-6"><HistoryList path={`/catalog/units/${history}/history/`} /></div>
        </Modal>
      )}
    </CatalogLayout>
  );
}

const trim = (value: string) => value.replace(/(\.\d*?[1-9])0+$/, "$1").replace(/\.0+$/, "");

function Converter({ version }: { version: number }) {
  const units = useApi<Page<Unit>>("/catalog/units/?is_active=true&page_size=100", version);
  const [value, setValue] = useState("1");
  const [from, setFrom] = useState("kg");
  const [to, setTo] = useState("g");
  const [result, setResult] = useState<Conversion | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const options = units.data?.results ?? [];
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await api<Conversion>("/catalog/units/convert/", { method: "POST", body: { value: value.trim(), from_uom: from, to_uom: to } }));
    } catch (reason) {
      setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
    } finally {
      setBusy(false);
    }
  };
  const message = error ? error.fields.value?.[0] ?? error.fields.from_uom?.[0] ?? error.fields.to_uom?.[0] ?? error.message : null;
  return (
    <section aria-labelledby="converter-title" className="mb-6 rounded-2xl border border-line bg-card p-5 shadow-sm sm:p-6">
      <h2 id="converter-title" className="flex items-center gap-2 text-base font-semibold text-heading"><ArrowRightLeft size={18} aria-hidden="true" />Conversor</h2>
      <form onSubmit={(event) => void submit(event)} className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,10rem)_minmax(0,12rem)_minmax(0,12rem)_auto] sm:items-end" noValidate>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium text-fg">Cantidad</span>
          <TextInput inputMode="decimal" value={value} onChange={(event) => setValue(event.target.value)} invalid={Boolean(error?.fields.value)} aria-describedby={message ? "converter-error" : undefined} />
        </label>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium text-fg">De</span>
          <Select value={from} onChange={(event) => setFrom(event.target.value)}>
            {options.map((u) => <option key={u.id} value={u.code}>{u.name} ({u.symbol})</option>)}
          </Select>
        </label>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium text-fg">A</span>
          <Select value={to} onChange={(event) => setTo(event.target.value)}>
            {options.map((u) => <option key={u.id} value={u.code}>{u.name} ({u.symbol})</option>)}
          </Select>
        </label>
        <Button type="submit" disabled={busy || !value.trim()}>{busy ? "Calculando…" : "Convertir"}</Button>
      </form>
      <div aria-live="polite" className="mt-3 text-sm">
        {result && <p className="font-medium text-fg" data-testid="conversion-result">{result.input_value} {result.from_uom} = <b className="font-technical">{result.value}</b> {result.to_uom}</p>}
        {message && <p id="converter-error" className="font-medium text-danger">{message}</p>}
      </div>
      <p className="mt-2 text-xs text-muted">Usa punto como separador decimal. El resultado se redondea (mitad hacia arriba) a los decimales de la unidad destino.</p>
    </section>
  );
}

function UnitForm({ unit, dimensions, onClose, onSaved }: { unit: Unit | null; dimensions: Dimension[]; onClose: () => void; onSaved: (unit: Unit) => void }) {
  const [form, setForm] = useState({
    code: unit?.code ?? "",
    name: unit?.name ?? "",
    symbol: unit?.symbol ?? "",
    dimension: unit?.dimension ?? dimensions[0]?.code ?? "",
    factor: unit?.factor ?? "1",
    offset: unit?.offset ?? "0",
    display_decimals: String(unit?.display_decimals ?? 3),
  });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: event.target.value }));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const body = { ...form, display_decimals: Number(form.display_decimals) };
    try {
      const saved = unit
        ? await api<Unit>(`/catalog/units/${unit.id}/`, { method: "PATCH", body })
        : await api<Unit>("/catalog/units/", { method: "POST", body });
      onSaved(saved);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
      setBusy(false);
    }
  };
  const f = error?.fields ?? {};
  return (
    <Modal title={unit ? `Editar ${unit.code}` : "Nueva unidad"} description="Base: valor × factor + desplazamiento." onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        {error && <div className="px-5 pt-5 sm:px-6"><Alert tone="danger">{error.message}</Alert></div>}
        <FormSection title="Unidad" description={unit?.is_base ? "Es la unidad base de su dimensión: factor 1 y desplazamiento 0." : undefined}>
          <Field label="Código" required error={fieldError(f, "code")}>{({ id, invalid }) => <TextInput id={id} data-autofocus value={form.code} onChange={set("code")} invalid={invalid} maxLength={20} />}</Field>
          <Field label="Nombre" required error={fieldError(f, "name")}>{({ id, invalid }) => <TextInput id={id} value={form.name} onChange={set("name")} invalid={invalid} maxLength={100} />}</Field>
          <Field label="Símbolo" required span={2} error={fieldError(f, "symbol")}>{({ id, invalid }) => <TextInput id={id} value={form.symbol} onChange={set("symbol")} invalid={invalid} maxLength={20} />}</Field>
          <Field label="Dimensión" required span={2} error={fieldError(f, "dimension")}>{({ id, invalid }) => (
            <Select id={id} value={form.dimension} onChange={set("dimension")} invalid={invalid}>{dimensions.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}</Select>
          )}</Field>
          <Field label="Decimales a mostrar" required span={2} error={fieldError(f, "display_decimals")}>{({ id, invalid }) => <TextInput id={id} type="number" min={0} max={12} value={form.display_decimals} onChange={set("display_decimals")} invalid={invalid} />}</Field>
          <Field label="Factor" required error={fieldError(f, "factor")} hint="Mayor que cero.">{({ id, invalid, describedBy }) => <TextInput id={id} inputMode="decimal" value={form.factor} onChange={set("factor")} invalid={invalid} aria-describedby={describedBy} />}</Field>
          <Field label="Desplazamiento" error={fieldError(f, "offset")}>{({ id, invalid }) => <TextInput id={id} inputMode="decimal" value={form.offset} onChange={set("offset")} invalid={invalid} />}</Field>
        </FormSection>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
