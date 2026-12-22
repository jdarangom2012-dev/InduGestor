import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { AlternateCode, CatalogItem, Page, Unit } from "../../api/catalog";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({
    user: { id: "me", username: "admin", display_name: "Admin", initials: "AD", roles: [], capabilities: auth.caps },
    logout: vi.fn(),
    setUser: vi.fn(),
  }),
}));

const company = { id: "c1", code: "A", name: "Empresa A", country: "CO", timezone: "America/Bogota" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant: null, companies: [company], plants: [], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { Sidebar } from "../../components/Sidebar";
import { NO_CAPS } from "../security/common";
import { Imports } from "./Imports";
import { Items } from "./Items";
import { Units } from "./Units";

const VIEW: Capabilities = { ...NO_CAPS, view_organization: true, view_catalog: true };
const page = <T,>(results: T[]): Page<T> => ({ count: results.length, page: 1, page_size: 25, total_pages: 1, results });
const ref = { id: "c1", code: "A", name: "Empresa A" };
const kg: Unit = {
  id: "u-kg", code: "kg", name: "kilogramo", symbol: "kg", dimension: "mass", dimension_name: "Masa", factor: "1", offset: "0",
  display_decimals: 3, is_base: true, is_active: true, created_at: "", updated_at: "", capabilities: { change: false, change_status: false, view_history: false },
};
const g: Unit = { ...kg, id: "u-g", code: "g", name: "gramo", symbol: "g", factor: "0.001", is_base: false };

function material(code: string, extra: Partial<CatalogItem> = {}): CatalogItem {
  return {
    id: `m-${code}`, company: "c1", company_detail: ref, code, name: `Material ${code}`, description: "", category: null, category_detail: null,
    base_uom: "u-kg", base_uom_detail: { id: "u-kg", code: "kg", symbol: "kg", name: "kilogramo", is_active: true }, lot_control: true,
    expiry_control: true, shelf_life_days: 180, is_active: true, created_at: "2027-01-01T00:00:00Z", updated_at: "2027-01-01T00:00:00Z",
    created_by: "admin", updated_by: "admin", material_type: "raw_material", material_type_label: "Materia prima",
    capabilities: { change: true, change_status: true, manage_alternate_codes: true, view_history: true }, ...extra,
  };
}

function respond(path: string) {
  if (path.startsWith("/catalog/units/")) return Promise.resolve(page([kg, g]));
  if (path.startsWith("/catalog/dimensions/")) return Promise.resolve([{ code: "mass", name: "Masa", minimum_base_value: null }]);
  if (path.includes("/tree/")) return Promise.resolve({ company: "c1", count: 0, results: [] });
  if (path.startsWith("/catalog/materials/")) return Promise.resolve(page([material("HAR-001")]));
  return Promise.resolve(page([]));
}

beforeEach(() => {
  api.fn.mockReset();
  api.fn.mockImplementation((path: string) => respond(path));
  auth.caps = { ...VIEW };
  window.location.hash = "";
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

describe("Catálogos", () => {
  it("el menú muestra Catálogos solo con view_catalog e Importaciones solo con import_catalog", () => {
    auth.caps = { ...NO_CAPS, view_organization: true };
    const { unmount } = render(<Sidebar open close={() => {}} route="/" />);
    expect(screen.queryByRole("button", { name: /Catálogos/ })).toBeNull();
    unmount();
    auth.caps = { ...VIEW };
    render(<Sidebar open close={() => {}} route="/catalogos/materiales" />);
    expect(screen.getAllByRole("link", { name: "Materiales" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("link", { name: "Importaciones" })).toBeNull();
  });

  it("consulta sin permisos de gestión: sin crear, editar, exportar ni desactivar", async () => {
    render(<Items kind="material" params={new URLSearchParams()} />);
    expect(await screen.findByText("HAR-001")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Nuevo material" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Exportar CSV" })).toBeNull();
    const lastList = api.fn.mock.calls.map(([p]) => p as string).filter((p) => p.startsWith("/catalog/materials/")).at(-1) ?? "";
    expect(lastList).toContain("company=c1");
  });

  it("administrador: crea y exporta; los filtros de la URL llegan a la API", async () => {
    auth.caps = { ...VIEW, manage_materials: true, export_catalog: true };
    render(<Items kind="material" params={new URLSearchParams("buscar=HAR&tipo=packaging&estado=true")} />);
    expect(await screen.findByRole("button", { name: "Nuevo material" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Exportar CSV" })).toBeTruthy();
    await waitFor(() => {
      const last = api.fn.mock.calls.map(([p]) => p as string).filter((p) => p.startsWith("/catalog/materials/")).at(-1) ?? "";
      expect(last).toMatch(/search=HAR/);
      expect(last).toMatch(/material_type=packaging/);
      expect(last).toMatch(/is_active=true/);
    });
  });

  it("el formulario exige vida útil al activar el control de vencimiento", async () => {
    auth.caps = { ...VIEW, manage_materials: true };
    render(<Items kind="material" params={new URLSearchParams()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Nuevo material" }));
    const dialog = screen.getByRole("dialog", { name: "Nuevo material" });
    expect(within(dialog).queryByLabelText(/Vida útil/)).toBeNull();
    fireEvent.click(within(dialog).getByRole("switch", { name: /Control de vencimiento/ }));
    expect(within(dialog).getByLabelText(/Vida útil/)).toBeTruthy();
  });

  it("el conversor muestra el resultado calculado por el servidor", async () => {
    api.fn.mockImplementation((path: string) => {
      if (path === "/catalog/units/convert/") return Promise.resolve({ value: "1000.000", input_value: "1", from_uom: "kg", to_uom: "g", display_decimals: 3, dimension: "mass" });
      return respond(path);
    });
    render(<Units params={new URLSearchParams()} />);
    const converter = await screen.findByRole("region", { name: "Conversor" });
    await waitFor(() => expect(within(converter).getAllByRole("option").length).toBeGreaterThan(0));
    fireEvent.change(within(converter).getByRole("textbox"), { target: { value: "1" } });
    fireEvent.change(within(converter).getAllByRole("combobox")[1], { target: { value: "g" } });
    fireEvent.click(within(converter).getByRole("button", { name: "Convertir" }));
    expect((await screen.findByTestId("conversion-result")).textContent).toContain("1000.000");
    const call = api.fn.mock.calls.find(([p]) => p === "/catalog/units/convert/");
    expect(call?.[1]).toMatchObject({ method: "POST" });
  });

  it("edita la vigencia de un código alterno con PATCH y muestra el solape que rechaza el servidor", async () => {
    auth.caps = { ...VIEW, manage_materials: true };
    const code: AlternateCode = {
      id: "a1", catalog_type: "material", owner: { id: "m-HAR-001", code: "HAR-001", name: "Harina", is_active: true }, system: "ERP", code: "E-1",
      valid_from: "2027-01-01T05:00:00Z", valid_until: null, is_active: true, is_current: true, created_at: "2027-01-01T05:00:00Z",
      updated_at: "2027-01-01T05:00:00Z", capabilities: { change: true, change_status: true },
    };
    const writes: [string, unknown][] = [];
    api.fn.mockImplementation((path: string, options?: { method?: string; body?: unknown }) => {
      if (options?.method === "PATCH") {
        writes.push([path, options.body]);
        if (writes.length === 1) return Promise.reject(new ApiError(409, "Ya existe un código igual vigente en ese periodo.", "alternate_code_overlap"));
        return Promise.resolve({ ...code, valid_until: "2027-06-30T05:00:00Z" });
      }
      if (path === "/catalog/materials/m-HAR-001/") return Promise.resolve(material("HAR-001"));
      if (path.startsWith("/catalog/materials/m-HAR-001/alternate-codes/")) return Promise.resolve(page([code]));
      if (path.includes("/history/")) return Promise.resolve(page([]));
      return respond(path);
    });
    render(<Items kind="material" params={new URLSearchParams("ver=m-HAR-001")} />);
    fireEvent.click(await screen.findByRole("button", { name: "Editar código ERP E-1" }));
    const form = screen.getByRole("form", { name: "Editar código ERP E-1" });
    expect((within(form).getByLabelText("Código") as HTMLInputElement).value).toBe("E-1");
    fireEvent.change(within(form).getByLabelText("Vigente hasta (opcional)"), { target: { value: "2027-06-30T00:00" } });
    fireEvent.click(within(form).getByRole("button", { name: "Guardar cambios" }));
    expect(await within(form).findByRole("alert")).toBeTruthy();
    fireEvent.click(within(form).getByRole("button", { name: "Guardar cambios" }));
    await waitFor(() => expect(writes).toHaveLength(2));
    const [path, body] = writes[1];
    expect(path).toBe("/catalog/alternate-codes/a1/");
    expect(body).toMatchObject({ system: "ERP", code: "E-1", valid_until: new Date("2027-06-30T00:00").toISOString() });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Guardar cambios" })).toBeNull());
  });

  it("importaciones sin import_catalog muestra Sin permiso", () => {
    render(<Imports params={new URLSearchParams()} />);
    expect(screen.getByText("Sin permiso")).toBeTruthy();
  });
});
