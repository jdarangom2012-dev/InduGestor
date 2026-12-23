import { useState, type FormEvent } from "react";
import { ArrowDownToLine, ArrowLeftRight, Plus, Undo2 } from "lucide-react";
import { ApiError, api } from "../../api/client";
import { formatTime, type Batch } from "../../api/execution";
import {
  LOCATION_KIND_LABEL, LOT_STATUS_LABEL, MOVEMENT_LABEL, SOURCE_LABEL,
  type Balance, type Genealogy, type GenealogyNode, type LocationKind, type Lot, type LotStatus, type Movement, type MovementType, type Page, type StorageLocation,
} from "../../api/inventory";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, FormActions, Select, Switch, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { ErrorAlert, Picker, PlantSelect, toApiError, useNotice, usePlant } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { ActionDialog, F, decimalText, qty, useOnline } from "../execution/common";
import { NoAccess } from "../security/common";
import { InventoryLayout, LotStatusBadge, Table, cell, num } from "./common";

type Kind = "receive" | "issue" | "transfer" | "return" | "adjust-in" | "adjust-out";
const KIND_LABEL: Record<Kind, string> = {
  receive: "Recepción", issue: "Entrega a línea", transfer: "Traslado", return: "Devolución", "adjust-in": "Ajuste positivo", "adjust-out": "Ajuste negativo",
};
const NEEDS_FROM: Kind[] = ["issue", "transfer", "return", "adjust-out"];
const NEEDS_TO: Kind[] = ["receive", "issue", "transfer", "return", "adjust-in"];
const NEW_LOT: Kind[] = ["receive", "adjust-in"];

const PAGE_PARAMS = (params: URLSearchParams) => params.get("page") ?? "1";

// --- Saldos ------------------------------------------------------------------------------------------

export function BalancesPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const kind = params.get("tipo") ?? "";
  const page = PAGE_PARAMS(params);
  const [moving, setMoving] = useState<Kind | null>(null);
  const balances = useApi<Page<Balance>>(
    caps.view_inventory && plant.id ? `/inventory-balances/?plant=${plant.id}&page=${page}${kind ? `&kind=${kind}` : ""}` : null,
    plant.version + tick,
  );
  const layout = { route: "/materiales" as const, title: "Inventario", description: `Saldos por ubicación y lote${plant.label ? ` · ${plant.label}` : ""}.` };
  if (!caps.view_inventory) return <InventoryLayout {...layout}><NoAccess /></InventoryLayout>;
  const kinds: Kind[] = [
    ...(caps.move_inventory ? (["receive", "issue", "transfer", "return"] as Kind[]) : []),
    ...(caps.adjust_inventory ? (["adjust-in", "adjust-out"] as Kind[]) : []),
  ];
  return (
    <InventoryLayout {...layout} actions={kinds.length > 0 && (
      <>
        {caps.move_inventory && <Button type="button" onClick={() => setMoving("receive")}><ArrowDownToLine size={16} aria-hidden="true" />Recibir</Button>}
        <Button type="button" variant="secondary" onClick={() => setMoving(kinds.includes("issue") ? "issue" : kinds[0])}><ArrowLeftRight size={16} aria-hidden="true" />Mover o ajustar</Button>
      </>
    )}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Tipo de ubicación</span>
          <Select value={kind} onChange={(e) => updateParams({ tipo: e.target.value, page: null })}>
            <option value="">Todas</option>
            {(Object.keys(LOCATION_KIND_LABEL) as LocationKind[]).map((k) => <option key={k} value={k}>{LOCATION_KIND_LABEL[k]}</option>)}
          </Select></label>
      </div>
      {balances.error ? <ApiErrorView error={balances.error} onRetry={balances.reload} /> : !balances.data ? <StateView state="loading" title="Cargando saldos" /> : balances.data.results.length === 0 ? (
        <StateView state="empty" title="Sin saldos" description="Registra una recepción para empezar." />
      ) : (
        <Table caption="Saldos" head={["Ubicación", "Material o producto", "Lote", "Estado", "Vence", "Saldo"]}>
          {balances.data.results.map((b) => (
            <tr key={`${b.location.id}-${b.lot.id}`} className="border-t border-line">
              <td className={`${cell} font-technical`}>{b.location.code}</td>
              <td className={cell}>{(b.lot.material ?? b.lot.product)?.code} · {(b.lot.material ?? b.lot.product)?.name}</td>
              <td className={`${cell} font-technical font-semibold`}><a className="text-accent-text hover:underline" href={href("/materiales/lotes", { id: b.lot.id })}>{b.lot.lot_code}</a>{b.lot.owner ? ` · ${b.lot.owner.code}` : ""}</td>
              <td className={cell}><LotStatusBadge status={b.lot.status} /></td>
              <td className={cell}>{b.lot.expiry_date ?? "—"}</td>
              <td className={`${num} ${Number(b.quantity) < 0 ? "font-semibold text-danger" : ""}`}>{qty(b.quantity)} {b.lot.uom}</td>
            </tr>
          ))}
        </Table>
      )}
      {moving && <MoveDialog plantId={plant.id} company={plant.company} kinds={kinds} initial={moving} onClose={() => setMoving(null)} onDone={(m) => { setMoving(null); done(`${MOVEMENT_LABEL[m.movement_type]} registrada: ${qty(m.quantity)} ${m.uom} del lote ${m.lot.lot_code}.`); }} />}
    </InventoryLayout>
  );
}

function MoveDialog({ plantId, company, kinds, initial, onClose, onDone }: {
  plantId: string; company: string; kinds: Kind[]; initial: Kind; onClose: () => void; onDone: (m: Movement) => void;
}) {
  const [kind, setKind] = useState<Kind>(initial);
  const [material, setMaterial] = useState("");
  const [lotCode, setLotCode] = useState("");
  const [expiry, setExpiry] = useState("");
  const [lot, setLot] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [quantity, setQuantity] = useState("");
  const [uom, setUom] = useState("");
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const stock = useApi<Page<Balance>>(from ? `/inventory-balances/?location=${from}&page_size=100` : null);
  const chosen = stock.data?.results.find((b) => b.lot.id === lot);
  const locations = `/storage-locations/?plant=${plantId}&active=true`;
  const adjusting = kind.startsWith("adjust");
  const path = `/inventory-movements/${kind}/`;
  return (
    <ActionDialog<Movement>
      title={KIND_LABEL[kind]}
      description="Las cantidades se guardan en la unidad base del material. Un movimiento no se edita: se corrige con un contramovimiento."
      submitLabel="Registrar"
      path={path}
      body={() => ({
        plant: plantId,
        ...(NEW_LOT.includes(kind) ? { material, lot_code: lotCode.trim(), ...(expiry ? { expiry_date: expiry } : {}) } : { lot }),
        ...(kind === "adjust-out" ? { location: from } : NEEDS_FROM.includes(kind) ? { from_location: from } : {}),
        ...(kind === "adjust-in" ? { location: to } : kind !== "adjust-out" ? { to_location: to } : {}),
        quantity: decimalText(quantity), uom,
        ...(reason ? { reason } : {}), ...(reference ? { reference } : {}),
      })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          {kinds.length > 1 && (
            <F label="Movimiento" span={6}><Select value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
              {kinds.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
            </Select></F>
          )}
          {NEW_LOT.includes(kind) ? (
            <>
              <F label="Material" error={fieldError(fields, "material") ?? fieldError(fields, "lot")} span={6} required>
                <Picker id="move-material" path={company ? `/catalog/materials/?company=${company}` : null} value={material}
                  onChange={(id, item) => { setMaterial(id); if (item && "base_uom" in item) setUom((item as unknown as { base_uom: { id: string } }).base_uom.id); }}
                  empty="Elige el material" searchLabel="Buscar material" />
              </F>
              <F label="Lote" hint="Código impreso en la etiqueta. Si ya existe, se suma al mismo lote." error={fieldError(fields, "lot_code")} span={3} required><TextInput value={lotCode} maxLength={60} onChange={(e) => setLotCode(e.target.value)} /></F>
              <F label="Vencimiento" error={fieldError(fields, "expiry_date")} span={3}><TextInput type="date" value={expiry} onChange={(e) => setExpiry(e.target.value)} /></F>
            </>
          ) : (
            <>
              <F label="Origen" error={fieldError(fields, "from_location") ?? fieldError(fields, "location")} span={6} required>
                <Picker id="move-from" path={locations} value={from} onChange={(id) => { setFrom(id); setLot(""); }} empty="Elige la ubicación" searchLabel="Buscar ubicación" />
              </F>
              <F label="Lote" error={fieldError(fields, "lot")} span={6} required>
                <Select value={lot} disabled={!from} onChange={(e) => { setLot(e.target.value); const b = stock.data?.results.find((x) => x.lot.id === e.target.value); if (b) setUom(""); }}>
                  <option value="">{from ? "Elige el lote" : "Primero elige el origen"}</option>
                  {(stock.data?.results ?? []).map((b) => <option key={b.lot.id} value={b.lot.id}>{b.lot.lot_code} · {(b.lot.material ?? b.lot.product)?.code} · {qty(b.quantity)} {b.lot.uom}</option>)}
                </Select>
              </F>
            </>
          )}
          {NEEDS_TO.includes(kind) && (
            <F label="Destino" error={fieldError(fields, "to_location") ?? fieldError(fields, "location")} span={6} required>
              <Picker id="move-to" path={locations} value={to} onChange={(id) => setTo(id)} filter={(l: StorageLocation) => l.id !== from} empty="Elige la ubicación" searchLabel="Buscar ubicación" />
            </F>
          )}
          <F label={`Cantidad${chosen ? ` (${chosen.lot.uom})` : ""}`} error={fieldError(fields, "quantity")} span={3} required><TextInput inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} /></F>
          <F label="Unidad" error={fieldError(fields, "uom")} span={3} required>
            <Picker id="move-uom" path="/catalog/units/?is_active=true&ordering=code" value={uom} onChange={(id) => setUom(id)} empty="Elige la unidad" searchLabel="Buscar unidad" />
          </F>
          {adjusting || kind === "return" ? (
            <F label="Motivo" hint={adjusting ? "Obligatorio (10 a 500 caracteres)." : undefined} error={fieldError(fields, "reason")} span={6} required={adjusting}><TextInput value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></F>
          ) : (
            <F label="Documento de referencia" error={fieldError(fields, "reference")} span={6}><TextInput value={reference} maxLength={100} onChange={(e) => setReference(e.target.value)} /></F>
          )}
        </>
      )}
    </ActionDialog>
  );
}

// --- Movimientos -------------------------------------------------------------------------------------

export function MovementsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const type = params.get("tipo") ?? "";
  const lot = params.get("lote") ?? "";
  const page = PAGE_PARAMS(params);
  const [reversing, setReversing] = useState<Movement | null>(null);
  const movements = useApi<Page<Movement>>(
    caps.view_inventory && plant.id ? `/inventory-movements/?plant=${plant.id}&page=${page}${type ? `&type=${type}` : ""}${lot ? `&lot=${lot}` : ""}` : null,
    plant.version + tick,
  );
  const layout = { route: "/materiales/movimientos" as const, title: "Movimientos", description: "Historial de solo inserción: una corrección es un contramovimiento con motivo." };
  if (!caps.view_inventory) return <InventoryLayout {...layout}><NoAccess /></InventoryLayout>;
  return (
    <InventoryLayout {...layout}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Tipo</span>
          <Select value={type} onChange={(e) => updateParams({ tipo: e.target.value, page: null })}>
            <option value="">Todos</option>
            {(Object.keys(MOVEMENT_LABEL) as MovementType[]).map((k) => <option key={k} value={k}>{MOVEMENT_LABEL[k]}</option>)}
          </Select></label>
      </div>
      {movements.error ? <ApiErrorView error={movements.error} onRetry={movements.reload} /> : !movements.data ? <StateView state="loading" title="Cargando movimientos" /> : movements.data.results.length === 0 ? (
        <StateView state="empty" title="Sin movimientos" description="Aún no hay movimientos con estos filtros." />
      ) : (
        <Table caption="Movimientos" head={["Fecha", "Tipo", "Lote", "Origen → destino", "Cantidad", "Origen del registro", "Usuario", ""]} min="56rem">
          {movements.data.results.map((m) => (
            <tr key={m.id} className="border-t border-line">
              <td className={cell}>{formatTime(m.created_at)}</td>
              <td className={cell}>{MOVEMENT_LABEL[m.movement_type]}{m.reason ? <span className="block text-xs text-muted">{m.reason}</span> : null}</td>
              <td className={`${cell} font-technical`}>{m.lot.lot_code}<span className="block text-xs text-muted">{m.item.code}</span></td>
              <td className={`${cell} font-technical`}>{m.from_location?.code ?? "—"} → {m.to_location?.code ?? "—"}</td>
              <td className={num}>{qty(m.quantity)} {m.uom}</td>
              <td className={cell}>{SOURCE_LABEL[m.source]}{m.run ? <a className="block text-xs text-accent-text hover:underline" href={href("/produccion/ejecucion", { id: m.run })}>Ver ejecución</a> : null}</td>
              <td className={cell}>{m.actor?.username ?? "—"}</td>
              <td className={cell}>{caps.adjust_inventory && !m.reversed && m.movement_type !== "reversal" && m.movement_type !== "consumption" && (
                <Button type="button" variant="ghost" onClick={() => setReversing(m)}><Undo2 size={15} aria-hidden="true" />Revertir</Button>
              )}</td>
            </tr>
          ))}
        </Table>
      )}
      {reversing && <ReasonDialog title="Revertir movimiento" description={`Registra un contramovimiento de ${qty(reversing.quantity)} ${reversing.uom} del lote ${reversing.lot.lot_code}.`}
        path={`/inventory-movements/${reversing.id}/reverse/`} submitLabel="Revertir" onClose={() => setReversing(null)} onDone={() => { setReversing(null); done("Contramovimiento registrado."); }} />}
    </InventoryLayout>
  );
}

export function ReasonDialog({ title, description, path, submitLabel, onClose, onDone }: { title: string; description: string; path: string; submitLabel: string; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState("");
  return (
    <ActionDialog title={title} description={description} submitLabel={submitLabel} destructive path={path} body={() => ({ reason })} onClose={onClose} onDone={onDone}>
      {(fields) => <F label="Motivo" hint="Entre 10 y 500 caracteres; queda en la auditoría." error={fieldError(fields, "reason")} span={6} required><TextInput value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></F>}
    </ActionDialog>
  );
}

// --- Ubicaciones -------------------------------------------------------------------------------------

export function LocationsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const page = PAGE_PARAMS(params);
  const [creating, setCreating] = useState(false);
  const locations = useApi<Page<StorageLocation>>(caps.view_inventory && plant.id ? `/storage-locations/?plant=${plant.id}&page=${page}` : null, plant.version + tick);
  const layout = { route: "/materiales/ubicaciones" as const, title: "Ubicaciones", description: "Bodegas, ubicaciones de línea y de proceso. El nivel de una tolva, silo o tanque es su saldo." };
  if (!caps.view_inventory) return <InventoryLayout {...layout}><NoAccess /></InventoryLayout>;
  return (
    <InventoryLayout {...layout} actions={caps.manage_inventory_locations && <Button type="button" onClick={() => setCreating(true)}><Plus size={16} aria-hidden="true" />Nueva ubicación</Button>}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2"><PlantSelect value={plant.id} plants={plant.plants} /></div>
      {locations.error ? <ApiErrorView error={locations.error} onRetry={locations.reload} /> : !locations.data ? <StateView state="loading" title="Cargando ubicaciones" /> : locations.data.results.length === 0 ? (
        <StateView state="empty" title="Sin ubicaciones" description="Crea la primera bodega o ubicación de línea." />
      ) : (
        <Table caption="Ubicaciones" head={["Código", "Nombre", "Tipo", "Línea", "Material asignado", "Nivel", "Estado"]}>
          {locations.data.results.map((l) => {
            const capacity = l.equipment?.storage_capacity ? Number(l.equipment.storage_capacity) : null;
            const percent = capacity ? Math.min(100, Math.round((Number(l.level ?? 0) / capacity) * 100)) : null;
            return (
              <tr key={l.id} className="border-t border-line">
                <td className={`${cell} font-technical font-semibold`}>{l.code}</td>
                <td className={cell}>{l.name}{l.equipment ? <span className="block text-xs text-muted">Recipiente {l.equipment.code}</span> : null}</td>
                <td className={cell}>{LOCATION_KIND_LABEL[l.kind]}</td>
                <td className={cell}>{l.line?.code ?? "—"}</td>
                <td className={cell}>{l.assigned_material ? `${l.assigned_material.code}${l.exclusive_material ? " (exclusivo)" : ""}` : "—"}</td>
                <td className={num}>
                  {qty(l.level ?? "0")}
                  {percent !== null && <span className="block text-xs text-muted">{percent}% de {qty(l.equipment?.storage_capacity)} {l.equipment?.storage_capacity_uom}</span>}
                </td>
                <td className={cell}>{l.is_active ? "Activa" : "Inactiva"}</td>
              </tr>
            );
          })}
        </Table>
      )}
      {creating && <LocationDialog plantId={plant.id} company={plant.company} onClose={() => setCreating(false)} onDone={(l) => { setCreating(false); done(`Ubicación ${l.code} creada.`); }} />}
    </InventoryLayout>
  );
}

function LocationDialog({ plantId, company, onClose, onDone }: { plantId: string; company: string; onClose: () => void; onDone: (l: StorageLocation) => void }) {
  const online = useOnline();
  const [form, setForm] = useState({ code: "", name: "", kind: "warehouse" as LocationKind, line: "", equipment: "", assigned_material: "", exclusive_material: false });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (changes: Partial<typeof form>) => setForm((f) => ({ ...f, ...changes }));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = {
        plant: plantId, code: form.code.trim(), name: form.name.trim(), kind: form.kind,
        line: form.line || null, equipment: form.kind === "process" ? form.equipment || null : null,
        assigned_material: form.assigned_material || null, exclusive_material: form.exclusive_material,
      };
      onDone(await api<StorageLocation>("/storage-locations/", { method: "POST", body }));
    } catch (reason) {
      setError(toApiError(reason));
      setBusy(false);
    }
  };
  const fields = error?.fields ?? {};
  return (
    <Modal title="Nueva ubicación" description="Las ubicaciones son lógicas: no guardan direcciones de PLC ni tags." onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          {error && <ErrorAlert error={error} />}
          <F label="Código" error={fieldError(fields, "code")} span={3} required><TextInput value={form.code} maxLength={40} onChange={(e) => set({ code: e.target.value })} /></F>
          <F label="Nombre" error={fieldError(fields, "name")} span={3} required><TextInput value={form.name} maxLength={150} onChange={(e) => set({ name: e.target.value })} /></F>
          <F label="Tipo" error={fieldError(fields, "kind")} span={6} required>
            <Select value={form.kind} onChange={(e) => set({ kind: e.target.value as LocationKind })}>
              {(Object.keys(LOCATION_KIND_LABEL) as LocationKind[]).map((k) => <option key={k} value={k}>{LOCATION_KIND_LABEL[k]}</option>)}
            </Select>
          </F>
          {form.kind !== "warehouse" && (
            <F label="Línea" error={fieldError(fields, "line")} span={6} required={form.kind === "line"}>
              <Picker id="loc-line" path={`/lines/?plant=${plantId}&is_active=true&ordering=code`} value={form.line} onChange={(id) => set({ line: id })} empty="Elige la línea" searchLabel="Buscar línea" />
            </F>
          )}
          {form.kind === "process" && (
            <F label="Recipiente" hint="Equipo con capacidad de almacenamiento (tolva, silo o tanque)." error={fieldError(fields, "equipment")} span={6}>
              <Picker id="loc-equipment" path={`/assets/equipment/?plant=${plantId}&ordering=code`} value={form.equipment} onChange={(id) => set({ equipment: id })} empty="Sin recipiente" searchLabel="Buscar equipo" />
            </F>
          )}
          <F label="Material asignado" error={fieldError(fields, "assigned_material")} span={6}>
            <Picker id="loc-material" path={company ? `/catalog/materials/?company=${company}` : null} value={form.assigned_material} onChange={(id) => set({ assigned_material: id })} empty="Sin material asignado" searchLabel="Buscar material" />
          </F>
          {form.assigned_material && <Switch label="Solo recibe el material asignado" checked={form.exclusive_material} onChange={(value) => set({ exclusive_material: value })} />}
        </div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy || !online}>{busy ? "Guardando…" : "Crear ubicación"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

// --- Lotes -------------------------------------------------------------------------------------------

export function LotsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const search = params.get("q") ?? "";
  const status = params.get("estado") ?? "";
  const page = PAGE_PARAMS(params);
  const [changing, setChanging] = useState<Lot | null>(null);
  const lots = useApi<Page<Lot>>(
    caps.view_inventory && plant.company ? `/inventory-lots/?company=${plant.company}&page=${page}${search ? `&q=${encodeURIComponent(search)}` : ""}${status ? `&status=${status}` : ""}` : null,
    plant.version + tick,
  );
  const layout = { route: "/materiales/lotes" as const, title: "Lotes", description: "Lotes de materiales y productos con su propietario, vencimiento y estado." };
  if (!caps.view_inventory) return <InventoryLayout {...layout}><NoAccess /></InventoryLayout>;
  return (
    <InventoryLayout {...layout}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Buscar lote</span>
          <TextInput value={search} onChange={(e) => updateParams({ q: e.target.value, page: null }, { replace: true })} /></label>
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Estado</span>
          <Select value={status} onChange={(e) => updateParams({ estado: e.target.value, page: null })}>
            <option value="">Todos</option>
            {(Object.keys(LOT_STATUS_LABEL) as LotStatus[]).map((k) => <option key={k} value={k}>{LOT_STATUS_LABEL[k]}</option>)}
          </Select></label>
      </div>
      {lots.error ? <ApiErrorView error={lots.error} onRetry={lots.reload} /> : !lots.data ? <StateView state="loading" title="Cargando lotes" /> : lots.data.results.length === 0 ? (
        <StateView state="empty" title="Sin lotes" description="Los lotes nacen al recibir material." />
      ) : (
        <Table caption="Lotes" head={["Lote", "Material o producto", "Propietario", "Vence", "Estado", ""]}>
          {lots.data.results.map((l) => (
            <tr key={l.id} className="border-t border-line">
              <td className={`${cell} font-technical font-semibold`}>{l.lot_code}</td>
              <td className={cell}>{(l.material ?? l.product)?.code} · {(l.material ?? l.product)?.name}</td>
              <td className={cell}>{l.owner ? `${l.owner.code} · ${l.owner.name}` : "Propio"}</td>
              <td className={cell}>{l.expiry_date ?? "—"}</td>
              <td className={cell}><LotStatusBadge status={l.status} /></td>
              <td className={cell}>
                <div className="flex flex-wrap gap-2">
                  {caps.view_traceability && <a className="ig-touch inline-flex min-h-9 items-center rounded-lg px-2 text-sm font-semibold text-accent-text hover:underline" href={href("/materiales/trazabilidad", { lote: l.id })}>Trazar</a>}
                  {caps.adjust_inventory && <Button type="button" variant="ghost" onClick={() => setChanging(l)}>Cambiar estado</Button>}
                </div>
              </td>
            </tr>
          ))}
        </Table>
      )}
      {changing && <LotStatusDialog lot={changing} onClose={() => setChanging(null)} onDone={() => { setChanging(null); done(`Estado del lote ${changing.lot_code} actualizado.`); }} />}
    </InventoryLayout>
  );
}

function LotStatusDialog({ lot, onClose, onDone }: { lot: Lot; onClose: () => void; onDone: () => void }) {
  const [status, setStatus] = useState<LotStatus>(lot.status === "available" ? "quarantine" : "available");
  const [reason, setReason] = useState("");
  return (
    <ActionDialog title={`Estado del lote ${lot.lot_code}`} description="Un lote bloqueado, en cuarentena o vencido solo se consume con una excepción autorizada." submitLabel="Guardar"
      path={`/inventory-lots/${lot.id}/set-status/`} body={() => ({ status, reason })} onClose={onClose} onDone={onDone}>
      {(fields) => (
        <>
          <F label="Nuevo estado" error={fieldError(fields, "status")} span={6} required>
            <Select value={status} onChange={(e) => setStatus(e.target.value as LotStatus)}>
              {(Object.keys(LOT_STATUS_LABEL) as LotStatus[]).filter((k) => k !== lot.status).map((k) => <option key={k} value={k}>{LOT_STATUS_LABEL[k]}</option>)}
            </Select>
          </F>
          <F label="Motivo" error={fieldError(fields, "reason")} span={6} required><TextInput value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></F>
        </>
      )}
    </ActionDialog>
  );
}

// --- Trazabilidad ------------------------------------------------------------------------------------

export function TraceabilityPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const batchId = params.get("lote_producido") ?? "";
  const lotId = params.get("lote") ?? "";
  const [text, setText] = useState("");
  const [search, setSearch] = useState("");
  const batches = useApi<Page<Batch>>(caps.view_traceability && plant.id && search ? `/batches/?plant=${plant.id}&search=${encodeURIComponent(search)}&page_size=10` : null);
  const lots = useApi<Page<Lot>>(caps.view_traceability && plant.company && search ? `/inventory-lots/?company=${plant.company}&q=${encodeURIComponent(search)}&page_size=10` : null);
  const graph = useApi<Genealogy>(
    batchId ? `/traceability/backward/?batch=${batchId}` : lotId ? `/traceability/forward/?lot=${lotId}` : null,
  );
  const layout = { route: "/materiales/trazabilidad" as const, title: "Trazabilidad", description: "Hacia atrás desde un lote producido; hacia adelante desde un lote de material." };
  if (!caps.view_traceability) return <InventoryLayout {...layout}><NoAccess /></InventoryLayout>;
  const exportPath = batchId ? `/api/v1/traceability/export/?batch=${batchId}` : lotId ? `/api/v1/traceability/export/?lot=${lotId}` : null;
  return (
    <InventoryLayout {...layout} actions={exportPath && <a className="ig-touch inline-flex min-h-11 items-center rounded-lg border border-line-strong px-4 text-sm font-semibold" href={exportPath}>Exportar CSV</a>}>
      <form className="mb-4 grid gap-3 sm:grid-cols-[1fr_2fr_auto] sm:items-end" onSubmit={(e) => { e.preventDefault(); setSearch(text.trim()); }}>
        <PlantSelect value={plant.id} plants={plant.plants} />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Código de lote producido o de material</span>
          <TextInput value={text} maxLength={60} onChange={(e) => setText(e.target.value)} /></label>
        <Button type="submit">Buscar</Button>
      </form>
      {search && (
        <div className="mb-5 grid gap-3 sm:grid-cols-2">
          <ResultList title="Lotes producidos" items={(batches.data?.results ?? []).map((b) => ({ id: b.id, label: `${b.code} · ${b.product.code}`, target: { lote_producido: b.id } }))} />
          <ResultList title="Lotes de material" items={(lots.data?.results ?? []).map((l) => ({ id: l.id, label: `${l.lot_code} · ${(l.material ?? l.product)?.code}`, target: { lote: l.id } }))} />
        </div>
      )}
      {graph.error ? <ApiErrorView error={graph.error} onRetry={graph.reload} /> : graph.data ? <GenealogyView graph={graph.data} /> : !search && (
        <StateView state="empty" title="Busca un lote" description="Escribe el código impreso en la etiqueta o el del lote producido." />
      )}
    </InventoryLayout>
  );
}

function ResultList({ title, items }: { title: string; items: { id: string; label: string; target: Record<string, string> }[] }) {
  return (
    <section className="rounded-2xl border border-line p-4">
      <h2 className="text-sm font-semibold text-heading">{title}</h2>
      {items.length === 0 ? <p className="mt-2 text-sm text-muted">Sin resultados.</p> : (
        <ul className="mt-2 space-y-1">
          {items.map((i) => <li key={i.id}><a className="font-technical text-sm text-accent-text hover:underline" href={href("/materiales/trazabilidad", i.target)}>{i.label}</a></li>)}
        </ul>
      )}
    </section>
  );
}

function nodeLabel(node: GenealogyNode | undefined) {
  if (!node) return "—";
  const item = node.item ?? node.product;
  return `${node.type === "batch" ? "Lote producido" : "Lote"} ${node.code}${item ? ` · ${item.code}` : ""}`;
}

function GenealogyView({ graph }: { graph: Genealogy }) {
  const nodes = new Map(graph.nodes.map((n) => [`${n.type}:${n.id}`, n]));
  const root = nodes.get(graph.root);
  return (
    <section aria-labelledby="genealogy-title">
      <h2 id="genealogy-title" className="text-lg font-semibold text-heading">{nodeLabel(root)}</h2>
      {graph.hidden > 0 && <p className="mt-2 text-sm text-muted">Hay {graph.hidden} vínculo(s) en plantas fuera de tu alcance.</p>}
      {graph.truncated && <div className="mt-2"><Alert tone="danger">La genealogía supera el límite de niveles; se muestra una parte.</Alert></div>}
      {graph.edges.length === 0 ? <p className="mt-2 text-sm text-muted">Sin consumos registrados.</p> : (
        <div className="mt-3">
          <Table caption="Vínculos de genealogía" head={["Nivel", "Desde", "Hacia", "Cantidad"]}>
            {graph.edges.map((e, index) => (
              <tr key={`${e.from}-${e.to}-${index}`} className="border-t border-line">
                <td className={cell}>{e.depth}</td>
                <td className={`${cell} font-technical`}>{nodeLabel(nodes.get(e.from))}</td>
                <td className={`${cell} font-technical`}>{nodeLabel(nodes.get(e.to))}</td>
                <td className={num}>{e.quantity ? `${qty(e.quantity)} ${e.uom ?? ""}` : "—"}</td>
              </tr>
            ))}
          </Table>
        </div>
      )}
    </section>
  );
}
