/** Tipos y etiquetas de recursos industriales (API v1 /assets/, ver docs/openapi/openapi-v1.yaml). */
import type { CompanyRef, Ref, UnitRef } from "./catalog";

export type { HistoryEvent, Page, Ref, Unit, UnitRef } from "./catalog";

type Common = {
  id: string;
  code: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string;
  created_by: string;
  updated_by: string;
};
type RowCapabilities = { change: boolean; view_history: boolean };

export type DataType = "decimal" | "integer" | "boolean" | "text";
export type EquipmentStatus = "draft" | "active" | "out_of_service" | "retired";
export type NodeStatus = "planned" | "installed" | "suspended" | "retired";
export type DeviceStatus = "draft" | "active" | "suspended" | "retired";
export type Lifecycle = EquipmentStatus | NodeStatus | DeviceStatus;
export type SignalType = "boolean" | "integer" | "decimal" | "string" | "datetime";

/** Referencia a un equipo, nodo o dispositivo con su estado administrativo. */
export type LifecycleRef = { id: string; code: string; name: string; lifecycle_status: Lifecycle };

export type EquipmentType = Common & { company: string; company_detail: CompanyRef; is_active: boolean; capabilities: RowCapabilities };

export type TypeCapability = Common & {
  equipment_type: string;
  data_type: DataType;
  unit_dimension: string | null;
  required: boolean;
  minimum_value: string | null;
  maximum_value: string | null;
  sort_order: number;
  is_active: boolean;
  capabilities: RowCapabilities;
};

export type Equipment = Common & {
  plant: string;
  plant_detail: Ref;
  area: string;
  area_detail: Ref;
  line: string | null;
  line_detail: Ref | null;
  parent: string | null;
  parent_detail: (LifecycleRef & { area: Ref; line: Ref | null }) | null;
  equipment_type: string;
  equipment_type_detail: Ref;
  criticality: string;
  lifecycle_status: EquipmentStatus;
  replaced_by: string | null;
  replaced_by_detail: LifecycleRef | null;
  manufacturer: string;
  model: string;
  serial_number: string;
  asset_tag: string;
  installation_date: string | null;
  capabilities: RowCapabilities & { manage_devices: boolean; manage_signals: boolean };
};

export type EquipmentNode = LifecycleRef & {
  area: Ref;
  line: Ref | null;
  criticality: string;
  equipment_type: string;
  parent_id: string | null;
  children: EquipmentNode[];
};
export type EquipmentTree = { plant: string; count: number; results: EquipmentNode[] };

export type CapabilityValue = {
  definition: string;
  code: string;
  name: string;
  data_type: DataType;
  unit_dimension: string | null;
  required: boolean;
  minimum_value: string | null;
  maximum_value: string | null;
  is_active: boolean;
  value: string | boolean | null;
  uom: string | null;
  uom_detail: UnitRef | null;
};
export type CapabilityValues = { equipment: string; equipment_type: string; results: CapabilityValue[] };

export type EdgeNode = Common & {
  plant: string;
  plant_detail: Ref;
  installation_key: string;
  location_description: string;
  lifecycle_status: NodeStatus;
  capabilities: RowCapabilities;
};

export type Device = Common & {
  plant: string;
  plant_detail: Ref;
  edge_node: string | null;
  edge_node_detail: LifecycleRef | null;
  planned_driver: string;
  /** La referencia siempre llega redactada: solo se sabe si existe y su número de revisión. */
  connection_profile: { configured: boolean; reference: string; revision: number };
  enabled_requested: boolean;
  lifecycle_status: DeviceStatus;
  capabilities: RowCapabilities;
};

export type Association = {
  id: string;
  equipment: string;
  equipment_detail: LifecycleRef;
  device: string;
  device_detail: LifecycleRef & { planned_driver: string; edge_node: LifecycleRef | null };
  role: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  capabilities: RowCapabilities;
};

export type Signal = Common & {
  plant: string;
  equipment: string;
  equipment_detail: LifecycleRef;
  purpose: string;
  data_type: SignalType;
  uom: string | null;
  uom_detail: UnitRef | null;
  dimensionless_reason: string;
  device_definition: string | null;
  device_detail: LifecycleRef | null;
  writable_requested: boolean;
  effective_writable: false;
  is_required_for_operation: boolean;
  is_active: boolean;
  capabilities: RowCapabilities;
};

export type StateDefinition = { code: string; name: string; category: string; category_label: string; sort_order: number };
export type StateMapping = {
  id: string;
  logical_signal: string;
  raw_value: string;
  state_definition: string;
  state_detail: StateDefinition;
  label: string;
  is_active: boolean;
  capabilities: RowCapabilities;
};

export type Issue = { code: string; entity_type: string; entity_id: string; entity_code: string; field: string; message: string };
export type Summary = {
  equipment: number;
  draft_equipment: number;
  edge_nodes: number;
  devices: number;
  associations: number;
  signals: number;
  errors: number;
  warnings: number;
};
export type ValidationReport = {
  valid: boolean;
  errors: Issue[];
  warnings: Issue[];
  summary: Summary;
  draft_revision: number;
  compared_to_version: number | null;
};

export type Version = {
  id: string;
  plant: string;
  version_number: number;
  schema_version: number;
  status: "published" | "superseded";
  sha256: string;
  change_summary: string;
  published_by: string;
  published_at: string;
  source_draft_revision: number;
  correlation_id: string;
};
export type VersionDetail = Version & { snapshot: Record<string, unknown> };

export type Section = "equipment_types" | "equipment" | "edge_nodes" | "devices" | "associations" | "signals" | "states";
export type DiffItem = { id: string; code: string; name: string; equipment_id?: string; device_id?: string };
export type Totals = { added: number; removed: number; changed: number };
export type Difference = {
  totals: Totals;
  sections: Record<Section, {
    added: DiffItem[];
    removed: DiffItem[];
    changed: (DiffItem & { changes: Record<string, { before: unknown; after: unknown }> })[];
  }>;
};
export type Comparison = Difference & { base: Version; target: Version };

type PlantInfo = { id: string; code: string; name: string; is_active: boolean };
export type Draft = {
  plant: PlantInfo;
  draft_revision: number;
  dirty: boolean;
  has_changes: boolean;
  updated_at: string | null;
  updated_by: string;
  last_published_version: Version | null;
  next_version: number;
  changes: Difference;
  capabilities: { validate: boolean; publish: boolean; view_history: boolean; view_diagnostics: boolean };
};
export type Diagnostics = {
  kind: "static";
  live_data: false;
  plant: PlantInfo;
  draft_revision: number;
  has_changes: boolean;
  compared_to_version: number | null;
  changes: Totals;
  summary: Summary;
  errors: Issue[];
  warnings: Issue[];
};

type Options = [string, string][];

export const DATA_TYPES: Options = [["decimal", "Decimal"], ["integer", "Entero"], ["boolean", "Sí / No"], ["text", "Texto"]];
export const CRITICALITY: Options = [["low", "Baja"], ["medium", "Media"], ["high", "Alta"], ["critical", "Crítica"]];
export const EQUIPMENT_STATUS: Options = [["draft", "Borrador"], ["active", "Activo"], ["out_of_service", "Fuera de servicio"], ["retired", "Retirado"]];
export const NODE_STATUS: Options = [["planned", "Planificado"], ["installed", "Instalado"], ["suspended", "Suspendido"], ["retired", "Retirado"]];
export const DEVICE_STATUS: Options = [["draft", "Borrador"], ["active", "Activo"], ["suspended", "Suspendido"], ["retired", "Retirado"]];
export const DRIVERS: Options = [["unassigned", "Sin asignar"], ["simulator", "Simulador"], ["modbus_tcp", "Modbus TCP"], ["opcua", "OPC UA"]];
export const ROLES: Options = [["primary", "Principal"], ["secondary", "Secundario"], ["monitoring", "Monitoreo"]];
export const PURPOSES: Options = [
  ["measurement", "Medición"], ["state", "Estado"], ["counter", "Contador"], ["setpoint", "Consigna"],
  ["command_request", "Solicitud de comando"], ["alarm_source", "Fuente de alarma"], ["quality", "Calidad"], ["other", "Otro"],
];
export const SIGNAL_TYPES: Options = [["boolean", "Sí / No"], ["integer", "Entero"], ["decimal", "Decimal"], ["string", "Texto"], ["datetime", "Fecha y hora"]];
export const VERSION_STATUS: Options = [["published", "Publicada"], ["superseded", "Reemplazada"]];
export const SECTION_LABEL: Record<Section, string> = {
  equipment_types: "Tipos de equipo", equipment: "Equipos", edge_nodes: "Nodos edge", devices: "Dispositivos",
  associations: "Asociaciones", signals: "Señales", states: "Estados",
};

const LIFECYCLE: Options = [...NODE_STATUS, ...EQUIPMENT_STATUS];
export const labelOf = (options: Options, value: string | null | undefined) => options.find(([key]) => key === value)?.[1] ?? value ?? "—";
export const lifecycleLabel = (value: string) => labelOf(LIFECYCLE, value);

/** Cambios de estado permitidos (el servidor los valida de nuevo). «Retirado» es definitivo. */
export const TRANSITIONS: Record<"equipment" | "node" | "device", Record<string, string[]>> = {
  equipment: { draft: ["active", "retired"], active: ["out_of_service", "retired"], out_of_service: ["active", "retired"], retired: [] },
  node: { planned: ["installed", "retired"], installed: ["suspended", "retired"], suspended: ["installed", "retired"], retired: [] },
  device: { draft: ["active", "retired"], active: ["suspended", "retired"], suspended: ["active", "retired"], retired: [] },
};

/** Propósitos y tipos que exigen unidad o un motivo para no tenerla. */
export const needsUnit = (purpose: string, type: string) => ["measurement", "counter", "setpoint"].includes(purpose) && ["decimal", "integer"].includes(type);

/** Validar y publicar una planta grande puede tardar más que una consulta normal. */
export const LONG_TIMEOUT_MS = 60_000;
