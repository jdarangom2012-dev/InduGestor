import { useState } from "react";
import { CheckCheck, ScanLine, Undo2 } from "lucide-react";
import { api } from "../../api/client";
import { execute, formatTime, newKey, type Run } from "../../api/execution";
import {
  EXCEPTION_LABEL, RECONCILIATION_LABEL, RECONCILIATION_TONE, SOURCE_LABEL,
  type Consumption, type Lot, type Page, type Reconciliation, type StationType,
} from "../../api/inventory";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextInput } from "../../components/form/Form";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { Picker, toApiError } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { ActionDialog, F, decimalText, qty } from "../execution/common";
import { ReasonDialog } from "./Inventory";
import { Table, cell, num } from "./common";

type Requirement = { line_no: number; material: { id: string; code: string; name: string }; quantity: string; uom: string; planned_lot?: string | null; phase?: string | null };

const requirementsOf = (run: Run) => ((run.snapshot?.requirements as Requirement[] | undefined) ?? []);

/** Registrar un consumo manual: línea del requerimiento, lote (escaneado o elegido), cantidad y bache. */
export function ConsumeDialog({ run, onClose, onDone }: { run: Run; onClose: () => void; onDone: (c: Consumption) => void }) {
  const caps = useCaps();
  const company = useOrgContext().plants.find((p) => p.id === run.plant)?.company ?? "";
  const requirements = requirementsOf(run);
  const [line, setLine] = useState(requirements[0] ? String(requirements[0].line_no) : "");
  const [code, setCode] = useState("");
  const [scanned, setScanned] = useState<Lot | null>(null);
  const [scanError, setScanError] = useState("");
  const [quantity, setQuantity] = useState("");
  const [uom, setUom] = useState("");
  const [cycle, setCycle] = useState("");
  const [station, setStation] = useState("");
  const [exception, setException] = useState("");
  const requirement = requirements.find((r) => String(r.line_no) === line);
  const stations = useApi<Page<StationType>>(company ? `/station-types/?company=${company}&active=true&page_size=100` : null);
  const scan = async () => {
    setScanError("");
    setScanned(null);
    try {
      const found = await api<{ results: Lot[] }>(`/inventory-lots/scan/?plant=${run.plant}&code=${encodeURIComponent(code.trim())}`);
      const lot = found.results.find((l) => !requirement || l.material?.id === requirement.material.id) ?? null;
      if (!lot) setScanError("El lote no es del material de esta línea.");
      setScanned(lot);
    } catch (reason) {
      setScanError(toApiError(reason).fields.code?.[0] ?? toApiError(reason).message);
    }
  };
  const problems = scanned?.problems ?? [];
  return (
    <ActionDialog<Consumption>
      title="Registrar consumo"
      description="Descuenta el lote de la ubicación de la línea y lo vincula al lote producido."
      submitLabel="Registrar consumo"
      path={`/production-runs/${run.id}/consumptions/`}
      body={() => ({
        ...(requirement ? { requirement_line_no: requirement.line_no } : {}),
        ...(scanned ? { lot: scanned.id } : { lot_code: code.trim() }),
        quantity: decimalText(quantity), uom,
        ...(cycle ? { cycle_no: Number(cycle) } : {}),
        ...(station ? { station_type: station } : {}),
        ...(exception ? { exception_reason: exception } : {}),
      })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Componente" error={fieldError(fields, "requirement_line_no") ?? fieldError(fields, "material")} span={6} required>
            <Select value={line} onChange={(e) => { setLine(e.target.value); setScanned(null); }}>
              {requirements.map((r) => <option key={r.line_no} value={r.line_no}>{r.line_no} · {r.material.code} · {r.material.name}{r.planned_lot ? ` · lote previsto ${r.planned_lot}` : ""}</option>)}
            </Select>
          </F>
          <F label="Lote (escanea la etiqueta)" hint={requirement?.planned_lot ? `Lote previsto: ${requirement.planned_lot}. Otro lote se permite y queda en la conciliación.` : undefined} error={scanError || fieldError(fields, "lot") || fieldError(fields, "lot_code")} span={6} required>
            <TextInput value={code} maxLength={60} autoComplete="off" onChange={(e) => { setCode(e.target.value); setScanned(null); }} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void scan(); } }} />
          </F>
          <div className="flex justify-end">
            <Button type="button" variant="secondary" onClick={() => void scan()} disabled={!code.trim()}><ScanLine size={16} aria-hidden="true" />Leer</Button>
          </div>
          {scanned && (
            <p className="text-sm text-muted">Lote {scanned.lot_code} · {scanned.material?.code} · saldo en planta {qty(scanned.plant_balance)} {scanned.uom}{scanned.owner ? ` · propietario ${scanned.owner.code}` : ""}</p>
          )}
          {(problems.length > 0 || fields.exceptions) && (
            <Alert tone="danger">
              {[...new Set([...problems, ...(fields.exceptions ?? [])])].map((p) => EXCEPTION_LABEL[p] ?? p).join(" · ")}. {caps.approve_consumption ? "Para consumirlo indica el motivo de la excepción." : "Necesita una excepción autorizada por un supervisor."}
            </Alert>
          )}
          <F label={`Cantidad${requirement ? ` (receta: ${qty(requirement.quantity)} ${requirement.uom})` : ""}`} error={fieldError(fields, "quantity")} span={3} required><TextInput inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} /></F>
          <F label="Unidad" error={fieldError(fields, "uom")} span={3} required>
            <Picker id="consume-uom" path="/catalog/units/?is_active=true&ordering=code" value={uom} onChange={(id) => setUom(id)} empty="Elige la unidad" searchLabel="Buscar unidad" />
          </F>
          {run.line_mode === "cycles" && (
            <F label="Bache" error={fieldError(fields, "cycle_no")} span={3}><TextInput inputMode="numeric" value={cycle} onChange={(e) => setCycle(e.target.value.replace(/\D/g, ""))} /></F>
          )}
          {(stations.data?.results.length ?? 0) > 0 && (
            <F label="Tipo de estación" error={fieldError(fields, "station_type")} span={3}>
              <Select value={station} onChange={(e) => setStation(e.target.value)}>
                <option value="">Sin estación</option>
                {stations.data?.results.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}
              </Select>
            </F>
          )}
          {caps.approve_consumption && (problems.length > 0 || fields.exceptions) && (
            <F label="Motivo de la excepción" error={fieldError(fields, "exception_reason")} span={6} required><TextInput value={exception} maxLength={500} onChange={(e) => setException(e.target.value)} /></F>
          )}
        </>
      )}
    </ActionDialog>
  );
}

/** Consumos y conciliación teórico-real de una ejecución. */
export function ConsumptionSection({ run, tick, onDone }: { run: Run; tick: number; onDone: (message: string) => void }) {
  const caps = useCaps();
  const [local, setLocal] = useState(0);
  const [recording, setRecording] = useState(false);
  const [reversing, setReversing] = useState<Consumption | null>(null);
  const consumptions = useApi<Page<Consumption>>(caps.view_inventory ? `/production-runs/${run.id}/consumptions/?page_size=100` : null, tick + local);
  const reconciliation = useApi<Reconciliation>(caps.view_traceability ? `/production-runs/${run.id}/reconciliation/` : null, tick + local);
  if (!caps.view_inventory && !caps.view_traceability) return null;
  const open = run.status === "running" || run.status === "paused";
  const manual = run.owner_mode === "manual_terminal";
  const finish = (message: string) => { setLocal((v) => v + 1); onDone(message); };
  const validate = async (item: Consumption) => {
    try {
      await execute(`/material-consumptions/${item.id}/validate/`, {}, newKey());
      finish("Consumo validado.");
    } catch (reason) {
      onDone(toApiError(reason).message);
    }
  };
  return (
    <>
      {reconciliation.data && <ReconciliationView data={reconciliation.data} />}
      {reconciliation.error && <div className="mt-6"><ApiErrorView error={reconciliation.error} compact /></div>}
      {caps.view_inventory && (
        <section aria-labelledby="cons-title" className="mt-6">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div>
              <h2 id="cons-title" className="text-lg font-semibold text-heading">Consumos</h2>
              <p className="text-sm text-muted">{manual ? "Registrados desde la terminal." : "La línea tiene control externo: los consumos llegan de HMI Lite o del SCADA; solo se corrigen con motivo."}</p>
            </div>
            {open && manual && caps.record_consumption && <Button type="button" onClick={() => setRecording(true)}>Registrar consumo</Button>}
          </div>
          {consumptions.error ? <ApiErrorView error={consumptions.error} compact /> : (
            <div className="mt-3">
              <Table caption="Consumos de la ejecución" head={["Hora", "Componente", "Lote", "Ubicación", "Cantidad", "Bache", "Origen", ""]} min="56rem">
                {(consumptions.data?.results ?? []).map((c) => (
                  <tr key={c.id} className={`border-t border-line ${c.reverses ? "text-muted" : ""}`}>
                    <td className={cell}>{formatTime(c.recorded_at)}</td>
                    <td className={cell}>{c.requirement_line_no ?? "—"} · {c.material.code}{c.reverses ? <span className="block text-xs">Corrección · {c.reason}</span> : null}</td>
                    <td className={`${cell} font-technical`}>{c.lot.lot_code}{c.exceptions.length > 0 && <span className="block text-xs text-warning">{c.exceptions.map((e) => EXCEPTION_LABEL[e] ?? e).join(" · ")}</span>}</td>
                    <td className={`${cell} font-technical`}>{c.location.code}</td>
                    <td className={num}>{c.reverses ? "−" : ""}{qty(c.quantity)} {c.uom}</td>
                    <td className={cell}>{c.cycle_no ?? "—"}</td>
                    <td className={cell}>{SOURCE_LABEL[c.source]}{c.requires_validation && !c.reverses ? <span className={`block text-xs ${c.validated ? "text-success" : "text-warning"}`}>{c.validated ? "Validado" : "Pendiente de validación"}</span> : null}</td>
                    <td className={cell}>
                      <div className="flex flex-wrap gap-1">
                        {caps.approve_consumption && c.requires_validation && !c.validated && !c.reverses && (
                          <Button type="button" variant="ghost" onClick={() => void validate(c)}><CheckCheck size={15} aria-hidden="true" />Validar</Button>
                        )}
                        {caps.approve_consumption && !c.reverses && !c.reversed && (
                          <Button type="button" variant="ghost" onClick={() => setReversing(c)}><Undo2 size={15} aria-hidden="true" />Corregir</Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </Table>
            </div>
          )}
        </section>
      )}
      {recording && <ConsumeDialog run={run} onClose={() => setRecording(false)} onDone={(c) => { setRecording(false); finish(`Consumo registrado: ${qty(c.quantity)} ${c.uom} del lote ${c.lot.lot_code}.`); }} />}
      {reversing && <ReasonDialog title="Corregir consumo" description={`El lote ${reversing.lot.lot_code} vuelve a ${reversing.location.code} (${qty(reversing.quantity)} ${reversing.uom}).`}
        path={`/material-consumptions/${reversing.id}/reverse/`} submitLabel="Corregir" onClose={() => setReversing(null)} onDone={() => { setReversing(null); finish("Consumo corregido."); }} />}
    </>
  );
}

function ReconciliationView({ data }: { data: Reconciliation }) {
  return (
    <section aria-labelledby="rec-title" className="mt-6">
      <h2 id="rec-title" className="text-lg font-semibold text-heading">Conciliación teórico-real</h2>
      <p className="text-sm text-muted">Teórico según lo producido ({qty(data.produced)} {data.uom} de {qty(data.order_planned)} planeados) · tolerancia {qty(data.tolerance)} %.</p>
      {data.pending_validation > 0 && <div className="mt-2"><Alert tone="danger">{data.pending_validation} consumo(s) automático(s) esperan validación.</Alert></div>}
      <div className="mt-3">
        <Table caption="Conciliación por componente" head={["Línea", "Componente", "Teórico", "Real", "Diferencia", "Lotes", "Estado"]} min="52rem">
          {data.lines.map((l) => (
            <tr key={l.line_no} className="border-t border-line">
              <td className={cell}>{l.line_no}{l.phase ? <span className="block text-xs text-muted">Fase {l.phase}</span> : null}</td>
              <td className={cell}>{l.material.code} · {l.material.name}</td>
              <td className={num}>{qty(l.theoretical)} {l.uom}</td>
              <td className={num}>{qty(l.actual)} {l.uom}</td>
              <td className={num}>{qty(l.difference)}</td>
              <td className={`${cell} font-technical`}>{Object.keys(l.lots).join(", ") || "—"}{l.lot_differs && <span className="block text-xs text-warning">Distinto del previsto ({l.planned_lot})</span>}</td>
              <td className={cell}><StatusBadge tone={RECONCILIATION_TONE[l.status]}>{RECONCILIATION_LABEL[l.status]}</StatusBadge></td>
            </tr>
          ))}
          {data.unplanned.map((u) => (
            <tr key={u.material.id} className="border-t border-line">
              <td className={cell}>—</td><td className={cell}>{u.material.code}</td><td className={num}>0</td>
              <td className={num}>{qty(u.actual)} {u.uom}</td><td className={num}>{qty(u.actual)}</td><td className={cell}>—</td>
              <td className={cell}><StatusBadge tone="warning">{RECONCILIATION_LABEL.unplanned}</StatusBadge></td>
            </tr>
          ))}
        </Table>
      </div>
      {data.cycles.length > 0 && (
        <div className="mt-3">
          <Table caption="Conciliación por bache" head={["Bache", "Componente", "Teórico", "Real", "Estado"]}>
            {data.cycles.map((c) => (
              <tr key={`${c.cycle_no}-${c.material.id}`} className="border-t border-line">
                <td className={cell}>{c.cycle_no}</td><td className={cell}>{c.material.code}</td>
                <td className={num}>{qty(c.theoretical)}</td><td className={num}>{qty(c.actual)}</td>
                <td className={cell}><StatusBadge tone={RECONCILIATION_TONE[c.status] ?? "neutral"}>{RECONCILIATION_LABEL[c.status] ?? c.status}</StatusBadge></td>
              </tr>
            ))}
          </Table>
        </div>
      )}
    </section>
  );
}
