import type { ReactNode } from "react";
import { MoonStar } from "lucide-react";
import type { Area, Company, Master, Plant, ProductionLine, Shift, Site } from "../../api/organization";
import { PERMS } from "../../api/organization";
import type { Column } from "../../components/data/DataTable";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import type { Route } from "../../router";

export type EntityKey = "companies" | "sites" | "plants" | "areas" | "lines" | "shifts";

/** Filtro de ámbito que se toma del contexto activo si la URL no lo indica. */
export type ScopeParam = "company" | "plant" | null;

export type FieldSpec = {
  name: string;
  label: string;
  type: "text" | "textarea" | "number" | "decimal" | "time" | "date" | "country" | "timezone" | "company" | "site" | "plant" | "area" | "parentArea" | "breaks";
  required?: boolean;
  span?: 2 | 3 | 4 | 6;
  maxLength?: number;
  hint?: string;
  /** Campo de padre que no cambia después de crear. */
  immutable?: boolean;
  mono?: boolean;
};

export type EntityConfig = {
  key: EntityKey;
  route: Route;
  title: string;
  singular: string;
  /** Título del formulario de creación. */
  newLabel: string;
  endpoint: string;
  scope: ScopeParam;
  /** Filtro adicional por padre (select) guardado en la URL. */
  parentFilter?: { param: "site" | "area"; label: string };
  dateFilter?: boolean;
  defaultOrdering: string;
  columns: Column<Master>[];
  fields: FieldSpec[];
  createPerms: string[];
  label: (row: Master) => string;
};

const country = new Intl.DisplayNames(["es"], { type: "region" });
export const countryName = (code: string) => {
  try {
    return country.of(code) ?? code;
  } catch {
    return code;
  }
};

const mono = (value: ReactNode) => <span className="font-technical text-[13px] font-semibold text-heading">{value}</span>;
const muted = (value: ReactNode) => <span className="text-muted">{value || "—"}</span>;
const number = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 4 });

const code: Column<Master> = { key: "code", label: "Código", sort: "code", render: (row) => mono(row.code) };
const status: Column<Master> = { key: "is_active", label: "Estado", sort: "is_active", render: (row) => <ActiveBadge active={row.is_active} /> };
const tz: Column<Master> = { key: "timezone", label: "Zona horaria", render: (row) => muted((row as Site).timezone) };

const codeField: FieldSpec = {
  name: "code",
  label: "Código",
  type: "text",
  required: true,
  span: 2,
  maxLength: 32,
  mono: true,
  hint: "Único en su ámbito; sin distinguir mayúsculas.",
};
const sortField: FieldSpec = { name: "sort_order", label: "Orden de visualización", type: "number", span: 2, hint: "Menor aparece primero." };

export const shiftHours = (shift: Shift) => (
  <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1 tabular-nums">
    {shift.start_time} → {shift.end_time}
    {shift.crosses_midnight && (
      <span className="inline-flex items-center gap-1 rounded-full bg-info-soft px-2 py-0.5 text-xs font-semibold text-info">
        <MoonStar size={12} aria-hidden="true" />Cruza medianoche
      </span>
    )}
  </span>
);

const dateFmt = new Intl.DateTimeFormat("es-CO", { dateStyle: "medium", timeZone: "UTC" });
export const formatDate = (value: string | null) => (value ? dateFmt.format(new Date(`${value}T00:00:00Z`)) : "Indefinida");

export const ENTITIES: Record<EntityKey, EntityConfig> = {
  companies: {
    key: "companies",
    route: "/maestros/organizacion/empresas",
    title: "Empresas",
    singular: "empresa",
    newLabel: "Nueva empresa",
    endpoint: "/companies/",
    scope: null,
    defaultOrdering: "trade_name",
    createPerms: [PERMS.addCompany],
    label: (row) => `${row.code} · ${(row as Company).trade_name}`,
    columns: [
      code,
      {
        key: "trade_name",
        label: "Nombre comercial",
        sort: "trade_name",
        render: (row) => (
          <span>
            <b className="block font-semibold text-heading">{(row as Company).trade_name}</b>
            <small className="text-muted">{(row as Company).legal_name}</small>
          </span>
        ),
      },
      { key: "tax_id", label: "Identificación tributaria", render: (row) => muted((row as Company).tax_id) },
      { key: "country", label: "País", sort: "country", render: (row) => countryName((row as Company).country) },
      tz,
      status,
    ],
    fields: [
      codeField,
      { name: "trade_name", label: "Nombre comercial", type: "text", required: true, span: 4, maxLength: 200 },
      { name: "legal_name", label: "Razón social", type: "text", required: true, span: 6, maxLength: 200 },
      { name: "tax_id", label: "Identificación tributaria", type: "text", required: true, span: 2, maxLength: 40 },
      { name: "country", label: "País", type: "country", required: true, span: 2 },
      { name: "timezone", label: "Zona horaria predeterminada", type: "timezone", required: true, span: 2, hint: "Valor inicial de sus sedes." },
    ],
  },
  sites: {
    key: "sites",
    route: "/maestros/organizacion/sedes",
    title: "Sedes",
    singular: "sede",
    newLabel: "Nueva sede",
    endpoint: "/sites/",
    scope: "company",
    defaultOrdering: "name",
    createPerms: [PERMS.manageCompany],
    label: (row) => `${row.code} · ${(row as Site).name}`,
    columns: [
      code,
      { key: "name", label: "Nombre", sort: "name", render: (row) => <b className="font-semibold text-heading">{(row as Site).name}</b> },
      { key: "city", label: "Ciudad", sort: "city", render: (row) => `${(row as Site).city} · ${countryName((row as Site).country)}` },
      tz,
      status,
    ],
    fields: [
      { name: "company", label: "Empresa", type: "company", required: true, span: 6, immutable: true },
      codeField,
      { name: "name", label: "Nombre", type: "text", required: true, span: 4, maxLength: 150 },
      { name: "address", label: "Dirección", type: "text", span: 6, maxLength: 250 },
      { name: "city", label: "Ciudad", type: "text", required: true, span: 2, maxLength: 120 },
      { name: "country", label: "País", type: "country", required: true, span: 2, hint: "Se propone el de la empresa." },
      { name: "timezone", label: "Zona horaria", type: "timezone", required: true, span: 2, hint: "Se propone la de la empresa." },
    ],
  },
  plants: {
    key: "plants",
    route: "/maestros/organizacion/plantas",
    title: "Plantas",
    singular: "planta",
    newLabel: "Nueva planta",
    endpoint: "/plants/",
    scope: "company",
    parentFilter: { param: "site", label: "Sede" },
    defaultOrdering: "name",
    createPerms: [PERMS.manageCompany],
    label: (row) => `${row.code} · ${(row as Plant).name}`,
    columns: [
      code,
      { key: "name", label: "Nombre", sort: "name", render: (row) => <b className="font-semibold text-heading">{(row as Plant).name}</b> },
      { key: "site", label: "Sede", sort: "site", render: (row) => (row as Plant).site_name },
      tz,
      status,
    ],
    fields: [
      { name: "site", label: "Sede", type: "site", required: true, span: 6, immutable: true },
      codeField,
      { name: "name", label: "Nombre", type: "text", required: true, span: 4, maxLength: 150 },
      { name: "timezone", label: "Zona horaria local", type: "timezone", required: true, span: 3, hint: "Se propone la de la sede; las horas de la planta se muestran en esta zona." },
      { name: "description", label: "Descripción", type: "textarea", span: 6, maxLength: 1000 },
    ],
  },
  areas: {
    key: "areas",
    route: "/maestros/organizacion/areas",
    title: "Áreas",
    singular: "área",
    newLabel: "Nueva área",
    endpoint: "/areas/",
    scope: "plant",
    defaultOrdering: "sort_order",
    createPerms: [PERMS.manageCompany, PERMS.managePlant],
    label: (row) => `${row.code} · ${(row as Area).name}`,
    columns: [
      code,
      { key: "name", label: "Nombre", sort: "name", render: (row) => <b className="font-semibold text-heading">{(row as Area).name}</b> },
      { key: "parent", label: "Área superior", render: (row) => muted((row as Area).parent_name) },
      { key: "sort_order", label: "Orden", sort: "sort_order", className: "tabular-nums", render: (row) => (row as Area).sort_order },
      status,
    ],
    fields: [
      { name: "plant", label: "Planta", type: "plant", required: true, span: 3, immutable: true },
      { name: "parent", label: "Área superior", type: "parentArea", span: 3, hint: "Vacío: área de primer nivel." },
      codeField,
      { name: "name", label: "Nombre", type: "text", required: true, span: 4, maxLength: 150 },
      sortField,
    ],
  },
  lines: {
    key: "lines",
    route: "/maestros/organizacion/lineas",
    title: "Líneas de producción",
    singular: "línea de producción",
    newLabel: "Nueva línea de producción",
    endpoint: "/lines/",
    scope: "plant",
    parentFilter: { param: "area", label: "Área" },
    defaultOrdering: "sort_order",
    createPerms: [PERMS.manageCompany, PERMS.managePlant],
    label: (row) => `${row.code} · ${(row as ProductionLine).name}`,
    columns: [
      code,
      { key: "name", label: "Nombre", sort: "name", render: (row) => <b className="font-semibold text-heading">{(row as ProductionLine).name}</b> },
      { key: "area", label: "Área", sort: "area", render: (row) => (row as ProductionLine).area_name },
      {
        key: "capacity",
        label: "Capacidad nominal",
        sort: "nominal_capacity",
        className: "tabular-nums",
        render: (row) => {
          const line = row as ProductionLine;
          return line.nominal_capacity ? `${number.format(Number(line.nominal_capacity))} ${line.capacity_unit}` : muted("");
        },
      },
      { key: "sort_order", label: "Orden", sort: "sort_order", className: "tabular-nums", render: (row) => (row as ProductionLine).sort_order },
      status,
    ],
    fields: [
      { name: "area", label: "Área", type: "area", required: true, span: 6, hint: "Solo áreas de la planta activa." },
      codeField,
      { name: "name", label: "Nombre", type: "text", required: true, span: 4, maxLength: 150 },
      { name: "nominal_capacity", label: "Capacidad nominal", type: "decimal", span: 2, hint: "Número mayor que cero." },
      { name: "capacity_unit", label: "Unidad de capacidad", type: "text", span: 2, maxLength: 20, hint: "Ej.: unid/h, kg/h." },
      sortField,
      { name: "description", label: "Descripción", type: "textarea", span: 6, maxLength: 1000 },
    ],
  },
  shifts: {
    key: "shifts",
    route: "/maestros/organizacion/turnos",
    title: "Turnos",
    singular: "turno",
    newLabel: "Nuevo turno",
    endpoint: "/shifts/",
    scope: "plant",
    dateFilter: true,
    defaultOrdering: "start_time",
    createPerms: [PERMS.manageCompany, PERMS.managePlant],
    label: (row) => `${row.code} · ${(row as Shift).name}`,
    columns: [
      code,
      { key: "name", label: "Nombre", sort: "name", render: (row) => <b className="font-semibold text-heading">{(row as Shift).name}</b> },
      { key: "hours", label: "Horario", sort: "start_time", render: (row) => shiftHours(row as Shift) },
      {
        key: "validity",
        label: "Vigencia",
        sort: "effective_from",
        render: (row) => `${formatDate((row as Shift).effective_from)} – ${formatDate((row as Shift).effective_to)}`,
      },
      status,
    ],
    fields: [
      { name: "plant", label: "Planta", type: "plant", required: true, span: 6, immutable: true },
      codeField,
      { name: "name", label: "Nombre", type: "text", required: true, span: 4, maxLength: 150 },
      { name: "start_time", label: "Hora de inicio", type: "time", required: true, span: 2 },
      { name: "end_time", label: "Hora de finalización", type: "time", required: true, span: 2, hint: "Si es menor o igual al inicio, termina al día siguiente." },
      { name: "effective_from", label: "Vigente desde", type: "date", required: true, span: 3 },
      { name: "effective_to", label: "Vigente hasta", type: "date", span: 3, hint: "Vacío: sin fecha final." },
      { name: "breaks", label: "Descansos", type: "breaks", span: 6 },
    ],
  },
};

export const ENTITY_ORDER: EntityKey[] = ["companies", "sites", "plants", "areas", "lines", "shifts"];
