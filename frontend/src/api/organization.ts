/** Contratos de la API de estructura organizacional (ver docs/openapi/openapi-v1.yaml). */

export type Capabilities = { change: boolean; change_status: boolean; delete: boolean };

type Audit = {
  id: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  created_by: string | null;
  updated_by: string | null;
  deactivated_at: string | null;
  deactivated_by: string | null;
  deactivation_reason: string;
  capabilities: Capabilities;
};

export type Company = Audit & {
  code: string;
  legal_name: string;
  trade_name: string;
  tax_id: string;
  country: string;
  timezone: string;
  logo_url: string | null;
};

export type Site = Audit & {
  company: string;
  company_name: string;
  code: string;
  name: string;
  address: string;
  city: string;
  country: string;
  timezone: string;
};

export type Plant = Audit & {
  site: string;
  site_name: string;
  company: string;
  company_name: string;
  code: string;
  name: string;
  description: string;
  timezone: string;
};

export type Area = Audit & {
  plant: string;
  plant_name: string;
  company: string;
  parent: string | null;
  parent_name: string | null;
  code: string;
  name: string;
  sort_order: number;
};

export type ProductionLine = Audit & {
  area: string;
  area_name: string;
  plant: string;
  plant_name: string;
  company: string;
  code: string;
  name: string;
  description: string;
  nominal_capacity: string | null;
  capacity_unit: string;
  sort_order: number;
};

export type ShiftBreak = { name: string; start_time: string; end_time: string };

export type Shift = Audit & {
  plant: string;
  plant_name: string;
  plant_timezone: string;
  company: string;
  code: string;
  name: string;
  start_time: string;
  end_time: string;
  crosses_midnight: boolean;
  duration_minutes: number;
  effective_from: string;
  effective_to: string | null;
  breaks: ShiftBreak[];
};

export type Master = Company | Site | Plant | Area | ProductionLine | Shift;

export type Page<T> = { count: number; page: number; page_size: number; total_pages: number; results: T[] };

export type HistoryEvent = {
  id: number;
  created_at: string;
  action: string;
  action_label: string;
  username: string;
  result: string;
  reason: string;
  changes: Record<string, [unknown, unknown]>;
  correlation_id: string | null;
};

export type CompanyOption = { id: string; code: string; name: string; country: string; timezone: string; logo_url: string | null };
export type PlantOption = { id: string; code: string; name: string; timezone: string; company: string; site: string; site_name: string };

export type OrgContextData = {
  company: CompanyOption | null;
  plant: PlantOption | null;
  companies: CompanyOption[];
  plants: PlantOption[];
  permissions: string[];
};

export type TreeNode = {
  id: string;
  code: string;
  name: string;
  is_active: boolean;
  sites?: TreeNode[];
  plants?: TreeNode[];
  areas?: TreeNode[];
  children?: TreeNode[];
  lines?: TreeNode[];
  timezone?: string;
  city?: string;
  nominal_capacity?: string | null;
  capacity_unit?: string;
};

export type Catalogs = { countries: string[]; timezones: string[] };

export const PERMS = {
  addCompany: "organization.add_company",
  addSite: "organization.add_site",
  manageCompany: "organization.manage_company",
  managePlant: "organization.manage_plant",
  deactivate: "organization.deactivate_structure",
} as const;
