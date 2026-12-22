import { useState, type FormEvent } from "react";
import { Calculator } from "lucide-react";
import { ApiError, api } from "../../api/client";
import type { Unit } from "../../api/catalog";
import type { Page, ScaleResult, VersionDetail } from "../../api/recipes";
import { Alert } from "../../components/Alert";
import { Button, Select, TextInput } from "../../components/form/Form";
import { useApi } from "../../hooks/useApi";
import { ErrorAlert, toApiError } from "../assets/common";
import { formatQty } from "./common";

/** Escalado proporcional a una cantidad pedida. Solo consulta: no crea órdenes ni reserva materiales. */
export function ScalePanel({ version: v }: { version: VersionDetail }) {
  const [quantity, setQuantity] = useState("");
  const [uom, setUom] = useState(v.base_uom.id);
  const [result, setResult] = useState<ScaleResult | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const units = useApi<Page<Unit>>("/catalog/units/?page_size=100&is_active=true&ordering=code");
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const query = new URLSearchParams({ quantity: quantity.trim(), uom });
      setResult(await api<ScaleResult>(`/recipe-versions/${v.id}/scale/?${query.toString()}`));
    } catch (reason) {
      setError(toApiError(reason));
    } finally {
      setBusy(false);
    }
  };
  const fieldText = error ? [...new Set(Object.values(error.fields).flat())] : [];
  return (
    <section aria-labelledby="scale" className="rounded-2xl border border-line bg-card px-5 py-5 shadow-sm sm:px-6">
      <h2 id="scale" className="text-lg font-semibold text-heading">Escalado</h2>
      <p className="text-sm text-muted">Calcula las cantidades para otra cantidad total. Es solo una consulta: no crea órdenes. Las órdenes de producción llegan en el Sprint 06.</p>
      <form onSubmit={(event) => void submit(event)} noValidate className="mt-4 flex flex-wrap items-end gap-3">
        <label className="block text-sm">
          <span className="mb-1 block font-medium">Cantidad a producir</span>
          <TextInput inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} className="w-44" />
        </label>
        <label className="block text-sm">
          <span className="mb-1 block font-medium">Unidad</span>
          <Select value={uom} onChange={(e) => setUom(e.target.value)} className="w-40">
            {!units.data?.results.some((u) => u.id === v.base_uom.id) && <option value={v.base_uom.id}>{v.base_uom.symbol}</option>}
            {units.data?.results.map((u) => <option key={u.id} value={u.id}>{u.symbol} · {u.name}</option>)}
          </Select>
        </label>
        <Button type="submit" disabled={busy || !quantity.trim()}><Calculator size={16} aria-hidden="true" />{busy ? "Calculando…" : "Escalar"}</Button>
      </form>
      {error && <div className="mt-4"><ErrorAlert error={error} />{fieldText.length > 0 && <ul className="mt-2 list-disc pl-5 text-sm text-danger">{fieldText.map((t) => <li key={t}>{t}</li>)}</ul>}</div>}
      {result && (
        <div className="mt-4 space-y-3">
          <p className="text-sm">
            {formatQty(result.requested_quantity)} {result.requested_uom.symbol} = {formatQty(result.quantity)} {result.base_uom.symbol} · factor {formatQty(result.factor)} · total {formatQty(result.total)} {result.base_uom.symbol}
          </p>
          {result.balance_line !== null && Number(result.residual) !== 0 && (
            <Alert tone="success">La línea {result.balance_line} (balance) absorbió el residuo de redondeo de {formatQty(result.residual)} {result.base_uom.symbol}.</Alert>
          )}
          {result.balance_line === null && Number(result.residual) !== 0 && (
            <p className="text-sm text-muted">Residuo de redondeo {formatQty(result.residual)} {result.base_uom.symbol}, dentro de la tolerancia ({formatQty(result.residual_tolerance)}). No se asigna a ninguna línea.</p>
          )}
          <div className="overflow-x-auto rounded-xl border border-line">
            <table className="w-full min-w-[44rem] text-left text-sm">
              <caption className="sr-only">Cantidades escaladas</caption>
              <thead className="bg-subtle/60 text-xs uppercase tracking-wide text-muted">
                <tr>
                  <th scope="col" className="px-4 py-2">Línea</th>
                  <th scope="col" className="px-4 py-2">Material</th>
                  <th scope="col" className="px-4 py-2 text-right">Base</th>
                  <th scope="col" className="px-4 py-2 text-right">Escalada</th>
                  <th scope="col" className="px-4 py-2 text-right">Mín.</th>
                  <th scope="col" className="px-4 py-2 text-right">Máx.</th>
                </tr>
              </thead>
              <tbody>
                {result.lines.map((line) => (
                  <tr key={line.line_no} className="border-t border-line">
                    <td className="px-4 py-2 font-technical">{line.line_no}{line.is_balance ? " · balance" : ""}</td>
                    <td className="px-4 py-2"><span className="font-technical">{line.material.code}</span> · {line.material.name}{line.phase ? ` (${line.phase})` : ""}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{formatQty(line.base_quantity)} {line.uom.symbol}</td>
                    <td className="px-4 py-2 text-right font-semibold tabular-nums">{formatQty(line.quantity)} {line.uom.symbol}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{formatQty(line.min_quantity)}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{formatQty(line.max_quantity)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
