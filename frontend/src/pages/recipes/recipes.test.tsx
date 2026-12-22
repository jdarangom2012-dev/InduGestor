import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { Comparison, Page, Recipe, RecipePolicy, ScaleResult, VersionDetail } from "../../api/recipes";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({
    user: { id: "me", username: "form", display_name: "Form", initials: "FO", roles: [], capabilities: auth.caps },
    logout: vi.fn(),
    setUser: vi.fn(),
  }),
}));

const company = { id: "c1", code: "A", name: "Empresa A" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant: null, companies: [company], plants: [], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { Sidebar } from "../../components/Sidebar";
import { NO_CAPS } from "../security/common";
import { formatQty } from "./common";
import { rowsBody } from "./Components";
import { Compare } from "./Compare";
import { RecipeTypes } from "./RecipeTypes";
import { Recipes } from "./Recipes";
import { VersionPage } from "./Version";

const VIEW: Capabilities = { ...NO_CAPS, view_recipes: true, compare_recipes: true };
const FORMULATOR: Capabilities = { ...VIEW, create_recipes: true, edit_recipe_drafts: true, submit_recipes: true };

const page = <T,>(results: T[]): Page<T> => ({ count: results.length, page: 1, page_size: 25, total_pages: 1, results });
const ref = (id: string, name = id) => ({ id, code: id.toUpperCase(), name, is_active: true });
const kg = { id: "kg", code: "KG", symbol: "kg", name: "Kilogramo", is_active: true };
const audit = { created_at: "2027-01-01T00:00:00Z", updated_at: "2027-01-01T00:00:00Z", created_by: "form", updated_by: "form" };

const recipe = (extra: Partial<Recipe> = {}): Recipe => ({
  ...audit, id: "r1", company: "c1", company_detail: company, code: "REC-1", name: "Mezcla base", description: "", product: "p1", product_detail: ref("p1", "Alimento"),
  recipe_type: "t1", recipe_type_detail: ref("t1", "Mezcla"), is_active: true, versions_count: 1, approved_count: 0, latest_version: { id: "v1", version_no: 1, status: "draft" },
  capabilities: { change: true, create_version: true }, ...extra,
});

const version = (extra: Partial<VersionDetail> = {}): VersionDetail => ({
  id: "v1", recipe: { id: "r1", code: "REC-1", name: "Mezcla base", is_active: true, recipe_type: ref("t1", "Mezcla"), company }, product: ref("p1", "Alimento"),
  version_no: 1, status: "draft", status_label: "Borrador", base_quantity: "1000.000000", base_uom: kg, expected_yield_percent: null, min_scale_quantity: null, max_scale_quantity: null,
  effective_from: "2027-01-01", effective_to: null, change_summary: "", content_hash: "", hash_schema: null, cloned_from: null, created_at: audit.created_at, updated_at: audit.updated_at,
  created_by: "form", submitted_by: "", submitted_at: null, approved_by: "", approved_at: null, obsoleted_by: "", obsoleted_at: null,
  policy: { sum_rule: "equal_base", sum_tolerance_percent: "0.000000", allow_repeated_materials: false, require_dual_control: true, source: "current" },
  total: "1000.000000",
  components: [
    { id: "c1", line_no: 1, sequence: 1, phase: "", material: { ...ref("maiz", "Maíz"), base_uom: "KG" }, quantity: "600.000000", uom: kg, percent: "60.0000", tolerance_mode: "percentage", lower_tolerance: "1.000000", upper_tolerance: "1.000000", optional: false, is_balance: false },
    { id: "c2", line_no: 2, sequence: 2, phase: "", material: { ...ref("soya", "Soya"), base_uom: "KG" }, quantity: "400.000000", uom: kg, percent: "40.0000", tolerance_mode: "absolute", lower_tolerance: "0.500000", upper_tolerance: "0.500000", optional: false, is_balance: true },
  ],
  parameters: [], attachments: [], decisions: [], issues: [],
  capabilities: { edit: true, submit: true, approve: false, return: false, reject: false, obsolete: false, clone: true, compare: true },
  ...extra,
});

const params = (query = "") => new URLSearchParams(query);
const calls = (method: string) => api.fn.mock.calls.filter(([, options]) => (options as { method?: string } | undefined)?.method === method);

beforeEach(() => {
  api.fn.mockReset();
  api.fn.mockImplementation(() => Promise.resolve(page([])));
  auth.caps = { ...FORMULATOR };
  window.location.hash = "";
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

describe("Recetas", () => {
  it("el menú aparece solo con view_recipes", () => {
    auth.caps = { ...NO_CAPS };
    const { unmount } = render(<Sidebar open close={() => {}} route="/recetas" />);
    expect(screen.queryByRole("button", { name: "Recetas" })).toBeNull();
    unmount();
    auth.caps = { ...VIEW };
    render(<Sidebar open close={() => {}} route="/recetas/version" />);
    const list = document.getElementById("nav-recipes") as HTMLElement;
    expect(within(list).getByRole("link", { name: "Recetas" }).getAttribute("aria-current")).toBe("page");
    expect(within(list).getByRole("link", { name: "Versiones elegibles" })).toBeTruthy();
  });

  it("sin view_recipes no consulta la API", () => {
    auth.caps = { ...NO_CAPS };
    render(<Recipes params={params()} />);
    expect(screen.getByText("Sin permiso")).toBeTruthy();
    expect(api.fn).not.toHaveBeenCalled();
  });

  it("envía los filtros de la URL al servidor y enlaza la última versión", async () => {
    api.fn.mockImplementation((path: string) => Promise.resolve(path.startsWith("/recipes/?") ? page([recipe()]) : page([])));
    render(<Recipes params={params("buscar=mezcla&estado=true&tipo=t1&orden=-name&pagina=2")} />);
    expect(await screen.findByText("Mezcla base")).toBeTruthy();
    const list = api.fn.mock.calls.map(([path]) => path as string).find((path) => path.startsWith("/recipes/?")) as string;
    expect(Object.fromEntries(new URLSearchParams(list.split("?")[1]))).toMatchObject({ company: "c1", search: "mezcla", is_active: "true", recipe_type: "t1", ordering: "-name", page: "2" });
    expect(screen.getByRole("link", { name: /v1/ }).getAttribute("href")).toBe("#/recetas/version?id=v1");
  });

  it("solo consulta: sin botones de crear ni modificar", async () => {
    auth.caps = { ...VIEW };
    api.fn.mockImplementation((path: string) => Promise.resolve(path.startsWith("/recipes/?") ? page([recipe({ capabilities: { change: false, create_version: false } })]) : page([])));
    render(<Recipes params={params()} />);
    expect(await screen.findByRole("button", { name: "Ver REC-1" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^(Nueva receta|Modificar|Nueva versión|Desactivar)/ })).toBeNull();
  });
});

describe("Versión de receta", () => {
  const show = (detail: VersionDetail, reply?: (path: string, method?: string) => Promise<unknown> | undefined) => {
    api.fn.mockImplementation((path: string, options?: { method?: string }) =>
      reply?.(path, options?.method) ?? Promise.resolve(path === "/recipe-versions/v1/" ? detail : page([])));
    render(<VersionPage params={params("id=v1")} />);
  };

  it("borrador: muestra componentes, porcentaje informativo y acciones de edición", async () => {
    show(version());
    expect(await screen.findByText("Línea de balance")).toBeTruthy();
    expect(screen.getByText("60,0000")).toBeTruthy();
    for (const name of ["Enviar a revisión", "Clonar", "Comparar", "Editar componentes", "Modificar cabecera"]) expect(screen.getByRole("button", { name: new RegExp(name) })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Aprobar/ })).toBeNull();
    expect(screen.getByText("Se calcula al aprobar")).toBeTruthy();
  });

  it("aprobada: sin edición, con hash y aviso de inmutabilidad", async () => {
    const hash = "a".repeat(64);
    show(version({ status: "approved", status_label: "Aprobada", content_hash: hash, approved_at: "2027-01-02T00:00:00Z", approved_by: "aprob", capabilities: { edit: false, submit: false, approve: false, return: false, reject: false, obsolete: true, clone: true, compare: true } }));
    expect(await screen.findByText(/su contenido y su vigencia no cambian/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Editar componentes|Modificar cabecera|Enviar a revisión/ })).toBeNull();
    expect(screen.getAllByText(hash).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /Marcar obsoleta/ })).toBeTruthy();
  });

  it("rechazar exige motivo de al menos 10 caracteres", async () => {
    show(version({ status: "in_review", status_label: "En revisión", capabilities: { edit: false, submit: false, approve: true, return: true, reject: true, obsolete: false, clone: true, compare: true } }),
      (_path, method) => (method === "POST" ? Promise.resolve({}) : undefined));
    fireEvent.click(await screen.findByRole("button", { name: /Rechazar/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "corto" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Rechazar" }));
    expect(await within(dialog).findByText(/mínimo 10 caracteres/)).toBeTruthy();
    expect(calls("POST")).toHaveLength(0);
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "Falta ajustar la premezcla" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Rechazar" }));
    await waitFor(() => expect(calls("POST")).toEqual([["/recipe-versions/v1/reject/", { method: "POST", body: { reason: "Falta ajustar la premezcla" } }]]));
  });

  it("devolver a borrador exige motivo y llama a /return/", async () => {
    show(version({ status: "in_review", status_label: "En revisión", capabilities: { edit: false, submit: false, approve: true, return: true, reject: true, obsolete: false, clone: true, compare: true } }),
      (_path, method) => (method === "POST" ? Promise.resolve({}) : undefined));
    fireEvent.click(await screen.findByRole("button", { name: /Devolver a borrador/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/vuelve a borrador con el mismo número/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Devolver" }));
    expect(await within(dialog).findByText(/mínimo 10 caracteres|obligatorio/i)).toBeTruthy();
    expect(calls("POST")).toHaveLength(0);
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "Ajustar la tolerancia de la sal" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Devolver" }));
    await waitFor(() => expect(calls("POST")).toEqual([["/recipe-versions/v1/return/", { method: "POST", body: { reason: "Ajustar la tolerancia de la sal" } }]]));
  });

  it("sin capacidad no ofrece devolver", async () => {
    show(version({ status: "in_review", status_label: "En revisión", capabilities: { edit: false, submit: false, approve: false, return: false, reject: false, obsolete: false, clone: true, compare: true } }));
    expect(await screen.findByRole("button", { name: /Clonar/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Devolver a borrador/ })).toBeNull();
  });

  it("el envío a revisión muestra cada problema que lo bloquea", async () => {
    show(version(), (_path, method) => (method === "POST"
      ? Promise.reject(new ApiError(409, "La versión no cumple las reglas.", "invalid_content", { "components.2": ["La unidad no es convertible."], sum: ["La suma no coincide."] }))
      : undefined));
    fireEvent.click(await screen.findByRole("button", { name: /Enviar a revisión/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Enviar" }));
    expect(await within(dialog).findByText(/La unidad no es convertible\. La suma no coincide\./)).toBeTruthy();
  });

  it("el escalado consulta al servidor y muestra el bloqueo por residuo", async () => {
    show(version(), (path) => (path.includes("/scale/") ? Promise.reject(new ApiError(409, "El residuo de redondeo supera la tolerancia.", "rounding_residual_out_of_tolerance")) : undefined));
    const input = await screen.findByLabelText("Cantidad a producir");
    fireEvent.change(input, { target: { value: "4000" } });
    fireEvent.click(screen.getByRole("button", { name: "Escalar" }));
    expect(await screen.findByText(/El residuo de redondeo supera la tolerancia/)).toBeTruthy();
    const scale = api.fn.mock.calls.map(([path]) => path as string).find((path) => path.includes("/scale/")) as string;
    expect(Object.fromEntries(new URLSearchParams(scale.split("?")[1]))).toEqual({ quantity: "4000", uom: "kg" });
  });

  it("el escalado muestra cantidades y la línea de balance", async () => {
    const result: ScaleResult = {
      version: { id: "v1", version_no: 1, status: "draft", content_hash: "" }, requested_quantity: "4000.000000", requested_uom: kg, quantity: "4000.000000", base_quantity: "1000.000000",
      base_uom: kg, factor: "4.000000000000", exact_total: "4000.000000", total: "4000.000000", residual: "0.001000", residual_tolerance: "0.000000", balance_line: 2,
      lines: [{ line_no: 2, sequence: 2, phase: "", material: { id: "soya", code: "SOYA", name: "Soya" }, uom: kg, base_quantity: "400.000000", percent: "40.0000", exact_quantity: "1600.000000", quantity: "1600.001000", adjustment: "0.001000", tolerance_mode: "absolute", min_quantity: "1599.501000", max_quantity: "1600.501000", optional: false, is_balance: true }],
    };
    show(version(), (path) => (path.includes("/scale/") ? Promise.resolve(result) : undefined));
    fireEvent.change(await screen.findByLabelText("Cantidad a producir"), { target: { value: "4000" } });
    fireEvent.click(screen.getByRole("button", { name: "Escalar" }));
    expect(await screen.findByText(/La línea 2 \(balance\) absorbió el residuo/)).toBeTruthy();
    expect(screen.getByText("1.600,001000 kg")).toBeTruthy();
  });
});

describe("Política de la empresa", () => {
  const policy = (extra: Partial<RecipePolicy> = {}): RecipePolicy => ({ company: "c1", require_dual_control: true, is_default: true, updated_at: null, updated_by: "", capabilities: { edit: false }, ...extra });
  const reply = (p: RecipePolicy) => (path: string, options?: { method?: string }) =>
    Promise.resolve(path.startsWith("/recipe-policies/") ? (options?.method === "PATCH" ? { ...p, require_dual_control: false } : p) : page([]));

  it("se consulta sin poder cambiarla", async () => {
    api.fn.mockImplementation(reply(policy()));
    render(<RecipeTypes params={params()} />);
    expect(await screen.findByText(/Control dual de la empresa: exigido \(valor por defecto\)/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Cambiar política/ })).toBeNull();
  });

  it("el corporativo la cambia con motivo", async () => {
    auth.caps = { ...FORMULATOR, manage_recipe_policy: true };
    api.fn.mockImplementation(reply(policy({ capabilities: { edit: true } })));
    render(<RecipeTypes params={params()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Cambiar política/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("switch", { name: /Exigir control dual/ }));
    fireEvent.change(within(dialog).getByLabelText(/Motivo del cambio/), { target: { value: "Planta piloto con un solo formulador" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Guardar política" }));
    await waitFor(() => expect(calls("PATCH")).toEqual([["/recipe-policies/c1/", { method: "PATCH", body: { require_dual_control: false, reason: "Planta piloto con un solo formulador" } }]]));
  });
});

describe("Comparador", () => {
  it("muestra las diferencias de líneas", async () => {
    const base = version();
    const comparison: Comparison = {
      base, other: { ...base, id: "v2", version_no: 2 }, same_content: false,
      summary: { header: 0, lines: 1, materials: 1, parameters: 0, attachments: 0 }, header: [],
      lines: [{ line_no: 1, change: "changed", before: { material: "MAIZ", quantity: "600.000000" }, after: { material: "MAIZ", quantity: "550.000000" }, fields: ["quantity"] }],
      materials: [], parameters: [], attachments: [],
    };
    api.fn.mockImplementation(() => Promise.resolve(comparison));
    render(<Compare params={params("base=v1&otra=v2")} />);
    expect(await screen.findByText("Cantidad: 550,000000")).toBeTruthy();
    expect(screen.getByText(/líneas 1/)).toBeTruthy();
    expect(api.fn.mock.calls[0][0]).toBe("/recipe-versions/v1/compare/?other=v2");
  });
});

describe("Utilidades", () => {
  it("formatea decimales sin pasar por float", () => {
    expect(formatQty("1234567.000001")).toBe("1.234.567,000001");
    expect(formatQty("-0.5")).toBe("-0,5");
    expect(formatQty(null)).toBe("—");
  });

  it("el cuerpo de componentes envía cantidades como texto", () => {
    const body = rowsBody([{ key: 1, line_no: "1", sequence: "", phase: " A ", material: "m", material_label: "", quantity: " 10.5 ", uom: "kg", tolerance_mode: "percentage", lower_tolerance: "", upper_tolerance: "1", optional: false, is_balance: true }]);
    expect(body.components[0]).toEqual({ line_no: 1, sequence: 1, phase: "A", material: "m", quantity: "10.5", uom: "kg", tolerance_mode: "percentage", lower_tolerance: "0", upper_tolerance: "1", optional: false, is_balance: true });
  });
});
