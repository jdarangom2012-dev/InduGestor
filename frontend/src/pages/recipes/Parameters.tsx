import { useState, type FormEvent } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { ApiError, api } from "../../api/client";
import type { EquipmentType } from "../../api/assets";
import type { Unit } from "../../api/catalog";
import type { Page, Parameter, VersionDetail } from "../../api/recipes";
import { Button, FormActions, Select, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { useApi } from "../../hooks/useApi";
import { ErrorAlert, toApiError } from "../assets/common";
import { dangerRowButton } from "../security/common";
import { formatQty } from "./common";

type Row = { key: number; code: string; name: string; equipment_type: string; target: string; min_value: string; max_value: string; uom: string };
let nextKey = 1;
const toRow = (p: Parameter): Row => ({
  key: nextKey++, code: p.code, name: p.name, equipment_type: p.equipment_type?.id ?? "", target: p.target, min_value: p.min_value, max_value: p.max_value, uom: p.uom?.id ?? "",
});
const empty = (): Row => ({ key: nextKey++, code: "", name: "", equipment_type: "", target: "", min_value: "", max_value: "", uom: "" });

/** Parámetros de proceso: objetivo y rango por código. Sin direcciones ni datos de conexión. */
export function ParametersSection({ version: v, onDone }: { version: VersionDetail; onDone: (message: string) => void }) {
  const [editing, setEditing] = useState(false);
  return (
    <section aria-labelledby="parameters" className="overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 sm:px-6">
        <div>
          <h2 id="parameters" className="text-lg font-semibold text-heading">Parámetros de proceso</h2>
          <p className="text-sm text-muted">Valores objetivo con su rango. Opcionales; forman parte del hash.</p>
        </div>
        {v.capabilities.edit && <Button type="button" variant="secondary" onClick={() => setEditing(true)}><Pencil size={16} aria-hidden="true" />Editar parámetros</Button>}
      </div>
      {v.parameters.length === 0 ? <p className="border-t border-line px-5 py-4 text-sm text-muted sm:px-6">Sin parámetros.</p> : (
        <div className="overflow-x-auto border-t border-line">
          <table className="w-full min-w-[40rem] text-left text-sm">
            <caption className="sr-only">Parámetros de la versión {v.version_no}</caption>
            <thead className="bg-subtle/60 text-xs uppercase tracking-wide text-muted">
              <tr>
                <th scope="col" className="px-4 py-2">Código</th>
                <th scope="col" className="px-4 py-2">Nombre</th>
                <th scope="col" className="px-4 py-2">Tipo de equipo</th>
                <th scope="col" className="px-4 py-2 text-right">Mínimo</th>
                <th scope="col" className="px-4 py-2 text-right">Objetivo</th>
                <th scope="col" className="px-4 py-2 text-right">Máximo</th>
              </tr>
            </thead>
            <tbody>
              {v.parameters.map((p) => (
                <tr key={p.id} className="border-t border-line">
                  <td className="px-4 py-2 font-technical">{p.code}</td>
                  <td className="px-4 py-2">{p.name}</td>
                  <td className="px-4 py-2">{p.equipment_type?.name ?? "—"}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{formatQty(p.min_value)}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{formatQty(p.target)} {p.uom?.symbol ?? ""}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{formatQty(p.max_value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && <ParametersEditor version={v} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); onDone("Parámetros guardados."); }} />}
    </section>
  );
}

function ParametersEditor({ version: v, onClose, onSaved }: { version: VersionDetail; onClose: () => void; onSaved: () => void }) {
  const [rows, setRows] = useState<Row[]>(() => v.parameters.map(toRow));
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const units = useApi<Page<Unit>>("/catalog/units/?page_size=100&is_active=true&ordering=code");
  const types = useApi<Page<EquipmentType>>(`/assets/equipment-types/?company=${v.recipe.company.id}&is_active=true&page_size=100&ordering=code`);
  const update = (key: number, changes: Partial<Row>) => setRows((list) => list.map((r) => (r.key === key ? { ...r, ...changes } : r)));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const parameters = rows.map((r) => ({
        code: r.code.trim(), name: r.name.trim(), equipment_type: r.equipment_type || null, target: r.target.trim(), min_value: r.min_value.trim(), max_value: r.max_value.trim(), uom: r.uom || null,
      }));
      await api(`/recipe-versions/${v.id}/parameters/`, { method: "PUT", body: { parameters } });
      onSaved();
    } catch (reason) {
      setError(toApiError(reason));
      setBusy(false);
    }
  };
  const details = error ? [...new Set(Object.values(error.fields).flat())] : [];
  return (
    <Modal title={`Parámetros de v${v.version_no}`} description="Se guardan todos a la vez. Se exige mínimo ≤ objetivo ≤ máximo." onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          {error && <div><ErrorAlert error={error} />{details.length > 0 && <ul className="mt-2 list-disc pl-5 text-sm text-danger">{details.map((d) => <li key={d}>{d}</li>)}</ul>}</div>}
          {rows.length === 0 && <p className="text-sm text-muted">Sin parámetros. Agrega uno o guarda la lista vacía.</p>}
          {rows.map((r, index) => (
            <fieldset key={r.key} className="grid gap-3 rounded-xl border border-line p-4 sm:grid-cols-6">
              <legend className="px-1 text-sm font-semibold">Parámetro {index + 1}</legend>
              <label className="block text-sm sm:col-span-2"><span className="mb-1 block font-medium">Código</span><TextInput value={r.code} maxLength={50} onChange={(e) => update(r.key, { code: e.target.value })} /></label>
              <label className="block text-sm sm:col-span-3"><span className="mb-1 block font-medium">Nombre</span><TextInput value={r.name} maxLength={200} onChange={(e) => update(r.key, { name: e.target.value })} /></label>
              <div className="flex items-end justify-end sm:col-span-1">
                <button type="button" className={dangerRowButton} onClick={() => setRows((list) => list.filter((x) => x.key !== r.key))} aria-label={`Quitar el parámetro ${r.code || index + 1}`}><Trash2 size={15} aria-hidden="true" />Quitar</button>
              </div>
              <label className="block text-sm sm:col-span-2">
                <span className="mb-1 block font-medium">Tipo de equipo</span>
                <Select value={r.equipment_type} onChange={(e) => update(r.key, { equipment_type: e.target.value })}>
                  <option value="">Sin tipo</option>
                  {types.data?.results.map((t) => <option key={t.id} value={t.id}>{t.code} · {t.name}</option>)}
                </Select>
              </label>
              <label className="block text-sm sm:col-span-1"><span className="mb-1 block font-medium">Mínimo</span><TextInput inputMode="decimal" value={r.min_value} onChange={(e) => update(r.key, { min_value: e.target.value })} /></label>
              <label className="block text-sm sm:col-span-1"><span className="mb-1 block font-medium">Objetivo</span><TextInput inputMode="decimal" value={r.target} onChange={(e) => update(r.key, { target: e.target.value })} /></label>
              <label className="block text-sm sm:col-span-1"><span className="mb-1 block font-medium">Máximo</span><TextInput inputMode="decimal" value={r.max_value} onChange={(e) => update(r.key, { max_value: e.target.value })} /></label>
              <label className="block text-sm sm:col-span-1">
                <span className="mb-1 block font-medium">Unidad</span>
                <Select value={r.uom} onChange={(e) => update(r.key, { uom: e.target.value })}>
                  <option value="">—</option>
                  {units.data?.results.map((u) => <option key={u.id} value={u.id}>{u.symbol}</option>)}
                </Select>
              </label>
            </fieldset>
          ))}
          <Button type="button" variant="secondary" onClick={() => setRows((list) => [...list, empty()])}><Plus size={16} aria-hidden="true" />Agregar parámetro</Button>
        </div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar parámetros"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
