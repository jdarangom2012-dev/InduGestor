/** Inventario operativo, consumos y trazabilidad (API v1, Sprint 08). Nada lee ni escribe un PLC. */
import type { UserRef } from "./execution";

export type { Page } from "./catalog";

type Ref = { id: string; code: string; name?: string };

export type LocationKind = "warehouse" | "line" | "process";
export const LOCATION_KIND_LABEL: Record<LocationKind, string> = { warehouse: "Bodega", line: "Línea", process: "Proceso" };

export type LotStatus = "available" | "quarantine" | "blocked";
export const LOT_STATUS_LABEL: Record<LotStatus, string> = { available: "Disponible", quarantine: "En cuarentena", blocked: "Bloqueado" };
export const LOT_STATUS_TONE: Record<LotStatus, "success" | "warning" | "danger"> = { available: "success", quarantine: "warning", blocked: "danger" };

export type MovementType = "receipt" | "production" | "issue" | "transfer" | "return" | "consumption" | "adjust_in" | "adjust_out" | "reversal";
export const MOVEMENT_LABEL: Record<MovementType, string> = {
  receipt: "Recepción", production: "Entrada de producción", issue: "Entrega a línea", transfer: "Traslado", return: "Devolución",
  consumption: "Consumo", adjust_in: "Ajuste positivo", adjust_out: "Ajuste negativo", reversal: "Contramovimiento",
};

export type Source = "manual" | "hmi_lite" | "existing_scada";
export const SOURCE_LABEL: Record<Source, string> = { manual: "Manual", hmi_lite: "HMI Lite", existing_scada: "SCADA existente" };

export const EXCEPTION_LABEL: Record<string, string> = {
  lot_status: "Lote bloqueado o en cuarentena", lot_expired: "Lote vencido", mixed_owner: "Propietario distinto al de los lotes ya consumidos",
};

export type StorageLocation = {
  id: string; company: string; plant: Ref; code: string; name: string; kind: LocationKind;
  line: Ref | null; assigned_material: Ref | null; exclusive_material: boolean; allow_negative: boolean; is_active: boolean;
  equipment: { id: string; code: string; name: string; storage_capacity: string | null; storage_capacity_uom: string | null } | null;
  level?: string; balances?: Balance[];
};

export type Lot = {
  id: string; company: string; lot_code: string; material: Ref | null; product: Ref | null; uom: string;
  owner: Ref | null; expiry_date: string | null; status: LotStatus; source_batch: Ref | null; created_at: string;
  balances?: { location: Ref; plant: string; quantity: string }[]; plant_balance?: string; problems?: string[];
};

export type Balance = { location: Ref & { kind?: LocationKind }; lot: Lot; quantity: string; updated_at: string };

export type Movement = {
  id: string; plant: string; movement_type: MovementType; lot: { id: string; lot_code: string }; item: Ref;
  from_location: Ref | null; to_location: Ref | null; quantity: string; uom: string; entered_quantity: string; entered_uom: string;
  run: string | null; reverses: string | null; reversed: boolean; reason: string; reference: string; source: Source;
  actor: UserRef; approved_by: UserRef; created_at: string;
};

export type Consumption = {
  id: string; run: string; batch: string; requirement_line_no: number | null; material: Ref; lot: { id: string; lot_code: string };
  location: Ref; quantity: string; uom: string; entered_quantity: string; entered_uom: string; cycle_no: number | null;
  station_type: Ref | null; source: Source; requires_validation: boolean; validated: boolean; validated_by: UserRef;
  reverses: string | null; reversed: boolean; exceptions: string[]; exception_reason: string; approved_by: UserRef; reason: string;
  recorded_by: UserRef; recorded_at: string;
};

export type ReconciliationLine = {
  line_no: number; material: Ref; uom: string; theoretical_assigned: string; theoretical: string; actual: string; difference: string;
  status: "ok" | "over" | "under" | "unplanned"; planned_lot: string | null; phase: string | null; lots: Record<string, string>; lot_differs: boolean;
};

export type Reconciliation = {
  run: string; batch: { id: string; code: string }; produced: string; assigned: string; order_planned: string; uom: string; tolerance: string;
  pending_validation: number; lines: ReconciliationLine[];
  unplanned: { material: Ref; uom: string; actual: string; status: string }[];
  cycles: { cycle_no: number; material: Ref; theoretical: string; actual: string; status: string }[];
  stations: { station_type: string | null; material: Ref; actual: string }[];
};

export type GenealogyNode = {
  type: "lot" | "batch"; id: string; code: string; item?: Ref; product?: Ref; owner?: Ref | null; status?: string; quality_status?: string;
  expiry_date?: string | null; manufacturing_date?: string; source_batch?: string | null;
};
export type Genealogy = {
  root: string; nodes: GenealogyNode[]; edges: { from: string; to: string; quantity?: string; uom?: string; depth: number }[];
  hidden: number; truncated: boolean;
};

export type InventoryPolicy = {
  plant: string; allow_negative_line: boolean; require_routes: boolean; validate_automatic: boolean;
  require_component_location: boolean; consumption_tolerance: string; configured: boolean;
  capabilities?: Record<string, boolean>;
};

export type StationType = { id: string; company: string; code: string; name: string; is_active: boolean };

export const RECONCILIATION_LABEL: Record<string, string> = { ok: "En tolerancia", over: "Sobreconsumo", under: "Subconsumo", unplanned: "No planeado" };
export const RECONCILIATION_TONE: Record<string, "success" | "warning" | "danger" | "neutral"> = { ok: "success", over: "danger", under: "warning", unplanned: "warning" };
