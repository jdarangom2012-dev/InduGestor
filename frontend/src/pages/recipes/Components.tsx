import { useState, type FormEvent } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { ApiError, api } from "../../api/client";
import type { Unit } from "../../api/catalog";
import { TOLERANCE_MODES, type Component, type Page, type Ref, type ToleranceMode, type VersionDetail } from "../../api/recipes";
import { Button, FormActions, Select, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { useApi } from "../../hooks/useApi";
import { ErrorAlert, Picker, toApiError } from "../assets/common";
import { dangerRowButton } from "../security/common";
import { formatQty } from "./common";

type Row = {
  key: number;
  line_no: string;
  sequence: string;
  phase: string;
  material: string;
  material_label: string;
  quantity: string;
  uom: string;
  tolerance_mode: ToleranceMode;
  lower_tolerance: string;
  upper_tolerance: string;
  optional: boolean;
  is_balance: boolean;
};

let nextKey = 1;
const toRow = (c: Component): Row => ({
  key: nextKey++,
  line_no: String(c.line_no),
  sequence: String(c.sequence),
  phase: c.phase,
  material: c.material.id,
  material_label: `${c.material.code} · ${c.material.name}`,
  quantity: c.quantity,
  uom: c.uom.id,
  tolerance_mode: c.tolerance_mode,
  lower_tolerance: c.lower_tolerance,
  upper_tolerance: c.upper_tolerance,
  optional: c.optional,
  is_balance: c.is_balance,
});

/** Cuerpo de PUT /components/: cantidades como texto decimal, nunca como número. */
export const rowsBody = (rows: Row[]) => ({
  components: rows.map((r) => ({
    line_no: Number(r.line_no),
    sequence: Number(r.sequence || r.line_no),
    phase: r.phase.trim(),
    material: r.material,
    quantity: r.quantity.trim(),
    uom: r.uom,
    tolerance_mode: r.tolerance_mode,
    lower_tolerance: r.lower_tolerance.trim() || "0",
    upper_tolerance: r.upper_tolerance.trim() || "0",
    optional: r.optional,
    is_balance: r.is_balance,
  })),
});

const toleranceText = (c: Component) => {
  const suffix = c.tolerance_mode === "percentage" ? " %" : ` ${c.uom.symbol}`;
  return `−${formatQty(c.lower_tolerance)} / +${formatQty(c.upper_tolerance)}${suffix}`;
};

/** Componentes de la versión: lectura para todos; edición transaccional (todas las líneas a la vez) en borrador. */
export function ComponentsSection({ version: v, onDone }: { version: VersionDetail; onDone: (message: string) => void }) {
  const [editing, setEditing] = useState(false);
  return (
    <section aria-labelledby="components" className="overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 sm:px-6">
        <div>
          <h2 id="components" className="text-lg font-semibold text-heading">Componentes</h2>
          <p className="text-sm text-muted">{v.components.length} líneas · suma {formatQty(v.total)} de {formatQty(v.base_quantity)} {v.base_uom.symbol}. El porcentaje es solo de consulta.</p>
        </div>
        {v.capabilities.edit && <Button type="button" variant="secondary" onClick={() => setEditing(true)}><Pencil size={16} aria-hidden="true" />Editar componentes</Button>}
      </div>
      {v.components.length === 0 ? <p className="border-t border-line px-5 py-4 text-sm text-muted sm:px-6">Aún no hay componentes.</p> : (
        <div className="overflow-x-auto border-t border-line">
          <table className="w-full min-w-[56rem] text-left text-sm">
            <caption className="sr-only">Componentes de la versión {v.version_no}</caption>
            <thead className="bg-subtle/60 text-xs uppercase tracking-wide text-muted">
              <tr>
                <th scope="col" className="px-4 py-2">Línea</th>
                <th scope="col" className="px-4 py-2">Sec.</th>
                <th scope="col" className="px-4 py-2">Fase</th>
                <th scope="col" className="px-4 py-2">Material</th>
                <th scope="col" className="px-4 py-2 text-right">Cantidad</th>
                <th scope="col" className="px-4 py-2 text-right">%</th>
                <th scope="col" className="px-4 py-2">Tolerancia</th>
                <th scope="col" className="px-4 py-2">Notas</th>
              </tr>
            </thead>
            <tbody>
              {v.components.map((c) => (
                <tr key={c.id} className="border-t border-line">
                  <td className="px-4 py-2 font-technical">{c.line_no}</td>
                  <td className="px-4 py-2">{c.sequence}</td>
                  <td className="px-4 py-2">{c.phase || "—"}</td>
                  <td className="px-4 py-2"><span className="font-technical">{c.material.code}</span> · {c.material.name}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{formatQty(c.quantity)} {c.uom.symbol}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{formatQty(c.percent)}</td>
                  <td className="px-4 py-2">{toleranceText(c)}</td>
                  <td className="px-4 py-2">{[c.is_balance && "Línea de balance", c.optional && "Opcional"].filter(Boolean).join(" · ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && <ComponentsEditor version={v} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); onDone("Componentes guardados."); }} />}
    </section>
  );
}

const empty = (lineNo: number): Row => ({
  key: nextKey++, line_no: String(lineNo), sequence: String(lineNo), phase: "", material: "", material_label: "", quantity: "", uom: "",
  tolerance_mode: "percentage", lower_tolerance: "0", upper_tolerance: "0", optional: false, is_balance: false,
});

function ComponentsEditor({ version: v, onClose, onSaved }: { version: VersionDetail; onClose: () => void; onSaved: () => void }) {
  const [rows, setRows] = useState<Row[]>(() => (v.components.length ? v.components.map(toRow) : [empty(1)]));
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const units = useApi<Page<Unit>>("/catalog/units/?page_size=100&is_active=true&ordering=code");
  const company = v.recipe.company.id;
  const update = (key: number, changes: Partial<Row>) => setRows((list) => list.map((r) => (r.key === key ? { ...r, ...changes } : r)));
  const add = () => setRows((list) => [...list, empty(Math.max(0, ...list.map((r) => Number(r.line_no) || 0)) + 1)]);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api(`/recipe-versions/${v.id}/components/`, { method: "PUT", body: rowsBody(rows) });
      onSaved();
    } catch (reason) {
      setError(toApiError(reason));
      setBusy(false);
    }
  };
  const details = error ? [...new Set(Object.entries(error.fields).flatMap(([key, messages]) => messages.map((m) => (key.startsWith("components.") ? `Línea ${key.split(".")[1]}: ${m}` : m))))] : [];
  return (
    <Modal title={`Componentes de v${v.version_no}`} description="Se guardan todas las líneas a la vez. Si una falla, no se guarda ninguna." onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          {error && <div><ErrorAlert error={error} />{details.length > 0 && <ul className="mt-2 list-disc pl-5 text-sm text-danger">{details.map((d) => <li key={d}>{d}</li>)}</ul>}</div>}
          {rows.map((r) => (
            <fieldset key={r.key} className="grid gap-3 rounded-xl border border-line p-4 sm:grid-cols-6">
              <legend className="px-1 text-sm font-semibold">Línea {r.line_no || "nueva"}</legend>
              <label className="block text-sm sm:col-span-1"><span className="mb-1 block font-medium">Línea</span><TextInput inputMode="numeric" value={r.line_no} onChange={(e) => update(r.key, { line_no: e.target.value })} aria-label={`Número de línea ${r.line_no}`} /></label>
              <label className="block text-sm sm:col-span-1"><span className="mb-1 block font-medium">Secuencia</span><TextInput inputMode="numeric" value={r.sequence} onChange={(e) => update(r.key, { sequence: e.target.value })} aria-label={`Secuencia de la línea ${r.line_no}`} /></label>
              <label className="block text-sm sm:col-span-2"><span className="mb-1 block font-medium">Fase</span><TextInput value={r.phase} maxLength={50} onChange={(e) => update(r.key, { phase: e.target.value })} aria-label={`Fase de la línea ${r.line_no}`} /></label>
              <div className="flex items-end justify-end sm:col-span-2">
                <button type="button" className={dangerRowButton} onClick={() => setRows((list) => list.filter((x) => x.key !== r.key))} aria-label={`Quitar la línea ${r.line_no}`}><Trash2 size={15} aria-hidden="true" />Quitar</button>
              </div>
              <div className="block text-sm sm:col-span-3">
                <label htmlFor={`material-${r.key}`} className="mb-1 block font-medium">Material de la línea {r.line_no}</label>
                <Picker<Ref>
                  id={`material-${r.key}`}
                  path={`/catalog/materials/?company=${company}&is_active=true&ordering=code`}
                  value={r.material}
                  current={r.material_label}
                  onChange={(value, item) => update(r.key, { material: value, material_label: item ? `${item.code} · ${item.name}` : "" })}
                  empty="Elige un material"
                  searchLabel={`Buscar material de la línea ${r.line_no}`}
                />
              </div>
              <label className="block text-sm sm:col-span-2"><span className="mb-1 block font-medium">Cantidad</span><TextInput inputMode="decimal" value={r.quantity} onChange={(e) => update(r.key, { quantity: e.target.value })} aria-label={`Cantidad de la línea ${r.line_no}`} /></label>
              <label className="block text-sm sm:col-span-1">
                <span className="mb-1 block font-medium">Unidad</span>
                <Select value={r.uom} onChange={(e) => update(r.key, { uom: e.target.value })} aria-label={`Unidad de la línea ${r.line_no}`}>
                  <option value="">—</option>
                  {units.data?.results.map((u) => <option key={u.id} value={u.id}>{u.symbol}</option>)}
                </Select>
              </label>
              <label className="block text-sm sm:col-span-2">
                <span className="mb-1 block font-medium">Modo de tolerancia</span>
                <Select value={r.tolerance_mode} onChange={(e) => update(r.key, { tolerance_mode: e.target.value as ToleranceMode })} aria-label={`Modo de tolerancia de la línea ${r.line_no}`}>
                  {TOLERANCE_MODES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </Select>
              </label>
              <label className="block text-sm sm:col-span-1"><span className="mb-1 block font-medium">Inferior</span><TextInput inputMode="decimal" value={r.lower_tolerance} onChange={(e) => update(r.key, { lower_tolerance: e.target.value })} aria-label={`Tolerancia inferior de la línea ${r.line_no}`} /></label>
              <label className="block text-sm sm:col-span-1"><span className="mb-1 block font-medium">Superior</span><TextInput inputMode="decimal" value={r.upper_tolerance} onChange={(e) => update(r.key, { upper_tolerance: e.target.value })} aria-label={`Tolerancia superior de la línea ${r.line_no}`} /></label>
              <label className="flex items-center gap-2 text-sm sm:col-span-1"><input type="checkbox" checked={r.optional} onChange={(e) => update(r.key, { optional: e.target.checked })} /> Opcional</label>
              <label className="flex items-center gap-2 text-sm sm:col-span-1"><input type="checkbox" checked={r.is_balance} onChange={(e) => update(r.key, { is_balance: e.target.checked })} /> Balance</label>
            </fieldset>
          ))}
          <Button type="button" variant="secondary" onClick={add}><Plus size={16} aria-hidden="true" />Agregar línea</Button>
          <p className="text-xs text-muted">La línea de balance (como máximo una) absorbe el residuo del redondeo al escalar, dentro de su tolerancia. Sin ella, un residuo fuera de tolerancia bloquea el escalado.</p>
        </div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar componentes"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
