import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { BatchDetail, Order, OrderDetail, Page, Sequence, StagedOrder } from "../../api/orders";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({
    user: { id: "me", username: "plan", display_name: "Plan", initials: "PL", roles: [], capabilities: auth.caps },
    logout: vi.fn(),
    setUser: vi.fn(),
  }),
}));

const company = { id: "c1", code: "A", name: "Empresa A" };
const plant = { id: "p1", code: "P1", name: "Planta 1", company: "c1" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant, companies: [company], plants: [plant], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { NO_CAPS } from "../security/common";
import { BatchPage, UploadSteps } from "./Imports";
import { OrderDetailPage } from "./OrderDetail";
import { Orders } from "./Orders";
import { Sequences } from "./Planning";
import { Mappings } from "./Profiles";

const VIEW: Capabilities = { ...NO_CAPS, view_orders: true, view_imports: true, view_import_profiles: true };
const PLANNER: Capabilities = { ...VIEW, create_orders: true, edit_orders: true, release_orders: true, hold_orders: true, cancel_orders: true, reschedule_orders: true, split_orders: true, upload_imports: true, confirm_imports: true };

const page = <T,>(results: T[]): Page<T> => ({ count: results.length, page: 1, page_size: 25, total_pages: 1, results });
const ref = (id: string, name = id) => ({ id, code: id.toUpperCase(), name });
const kg = { id: "kg", code: "KG", symbol: "kg", name: "Kilogramo" };
const NONE = { edit: false, validate: false, release: false, accept_deviation: false, hold: false, resume: false, cancel: false, reschedule: false, split: false };

const order = (extra: Partial<Order> = {}): Order => ({
  id: "o1", company, plant: ref("p1", "Planta 1"), order_no: "OPM-00001", origin: "manual", source_system: "", external_no: "", external_type: "",
  product: ref("pt", "Alimento"), recipe_version: null, planned_quantity: "2000.000000", produced_quantity: "0", uom: kg, line: ref("l1", "Línea 1"), priority: 5,
  planned_start: "2027-03-01T11:00:00Z", planned_end: "2027-03-01T19:00:00Z", status: "planned", status_reason: "", deviation_status: "none", parent: null,
  integration: null, created_at: "2027-01-01T00:00:00Z", updated_at: "2027-01-01T00:00:00Z", capabilities: { ...NONE }, ...extra,
});

const detail = (extra: Partial<OrderDetail> = {}): OrderDetail => ({
  ...order(), notes: "", content_hash: "", received_at: null, imported_at: null, import_batch: null,
  deviation: { status: "none", differences: [], reason: "", accepted_by: "", accepted_at: null },
  released_by: "", released_at: null, children: [], created_by: "plan", updated_by: "plan", ...extra,
});

const params = (query = "") => new URLSearchParams(query);
const calls = (method: string) => api.fn.mock.calls.filter(([, options]) => (options as { method?: string } | undefined)?.method === method);

beforeEach(() => {
  api.fn.mockReset();
  api.fn.mockImplementation(() => Promise.resolve(page([])));
  auth.caps = { ...PLANNER };
  window.location.hash = "";
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

describe("Órdenes", () => {
  it("sin view_orders no consulta la API", () => {
    auth.caps = { ...NO_CAPS };
    render(<Orders params={params()} />);
    expect(screen.getByText("Sin permiso")).toBeTruthy();
    expect(api.fn).not.toHaveBeenCalled();
  });

  it("envía los filtros de la URL y muestra el número con su planta", async () => {
    api.fn.mockImplementation((path: string) => Promise.resolve(path.startsWith("/production-orders/?") ? page([order({ integration: { message_id: "m", status: "pending", label: "", target: "hmi_lite", created_at: "" } })]) : page([])));
    render(<Orders params={params("estado=planned&origen=manual&buscar=OPM&desde=2027-03-01&orden=priority")} />);
    expect(await screen.findByText("OPM-00001")).toBeTruthy();
    const list = api.fn.mock.calls.map(([path]) => path as string).find((path) => path.startsWith("/production-orders/?")) as string;
    const query = Object.fromEntries(new URLSearchParams(list.split("?")[1]));
    expect(query).toMatchObject({ plant: "p1", status: "planned", origin: "manual", search: "OPM", ordering: "priority" });
    expect(query.from).toMatch(/^2027-03-0[12]T/);
    expect(screen.getByText("· P1")).toBeTruthy();
    expect(screen.getByText("Pendiente de integración; no transmitida")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /transmit|enviar al plc/i })).toBeNull();
  });

  it("la vista de calendario agrupa por día", async () => {
    api.fn.mockImplementation((path: string) => Promise.resolve(path.startsWith("/production-orders/?") ? page([order(), order({ id: "o2", order_no: "OPM-00002", planned_start: null, planned_end: null })]) : page([])));
    render(<Orders params={params("vista=agenda")} />);
    expect(await screen.findByRole("region", { name: "Sin programar" })).toBeTruthy();
    const list = api.fn.mock.calls.map(([path]) => path as string).find((path) => path.startsWith("/production-orders/?")) as string;
    expect(list).toContain("ordering=planned_start");
    expect(list).toContain("page_size=100");
  });
});

describe("Detalle de orden", () => {
  it("muestra solo las acciones permitidas por el servidor y libera con confirmación", async () => {
    api.fn.mockImplementation((path: string, options?: { method?: string }) => {
      if (options?.method === "POST") return Promise.resolve(detail({ status: "released" }));
      if (path === "/production-orders/o1/") return Promise.resolve(detail({ capabilities: { ...NONE, release: true, hold: true } }));
      if (path.endsWith("/requirements/")) return Promise.resolve({ source: "recipe", results: [] });
      return Promise.resolve(page([]));
    });
    render(<OrderDetailPage params={params("id=o1")} />);
    const release = await screen.findByRole("button", { name: "Liberar" });
    expect(screen.queryByRole("button", { name: "Modificar" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Cancelar$/ })).toBeNull();
    fireEvent.click(release);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Nada se transmite ni se escribe al PLC/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Liberar" }));
    await waitFor(() => expect(calls("POST").map(([p]) => p)).toEqual(["/production-orders/o1/release/"]));
  });

  it("explica lo que impide liberar (409 con detalle por campo)", async () => {
    api.fn.mockImplementation((path: string, options?: { method?: string }) => {
      if (options?.method === "POST") return Promise.reject(new ApiError(409, "La orden no está lista para liberar.", "not_ready", { recipe_version: ["Enlaza una receta aprobada."] }));
      if (path === "/production-orders/o1/") return Promise.resolve(detail({ capabilities: { ...NONE, release: true } }));
      if (path.endsWith("/requirements/")) return Promise.resolve({ source: "recipe", results: [] });
      return Promise.resolve(page([]));
    });
    render(<OrderDetailPage params={params("id=o1")} />);
    fireEvent.click(await screen.findByRole("button", { name: "Liberar" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Liberar" }));
    expect(await within(dialog).findByText(/Enlaza una receta aprobada/)).toBeTruthy();
  });

  it("una orden importada con desviación muestra las diferencias", async () => {
    api.fn.mockImplementation((path: string) => {
      if (path === "/production-orders/o1/") return Promise.resolve(detail({
        origin: "file_import", source_system: "ERPX", external_no: "E-1", deviation_status: "pending",
        deviation: { status: "pending", reason: "", accepted_by: "", accepted_at: null, differences: [{ material: "m1", material_code: "MP-1", expected: "600", received: "700", difference: "100", uom: "KG" }] },
        capabilities: { ...NONE, accept_deviation: true },
      }));
      if (path.endsWith("/requirements/")) return Promise.resolve({ source: "imported", results: [] });
      return Promise.resolve(page([]));
    });
    render(<OrderDetailPage params={params("id=o1")} />);
    expect(await screen.findByText("Desviación pendiente")).toBeTruthy();
    expect(screen.getByText("MP-1")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Aceptar desviación" })).toBeTruthy();
  });

  it("el historial muestra acciones y estados en español", async () => {
    const event = (id: string, action: string, from_status: string, to_status: string) => ({ id, action, from_status, to_status, actor: "plan", reason: "", details: {}, correlation_id: "", created_at: "2027-01-01T00:00:00Z" });
    api.fn.mockImplementation((path: string) => {
      if (path === "/production-orders/o1/") return Promise.resolve(detail());
      if (path.endsWith("/requirements/")) return Promise.resolve({ source: "recipe", results: [] });
      return Promise.resolve(page(path.includes("/history/") ? [event("h2", "validated", "draft", "planned"), event("h1", "imported", "", "draft")] : []));
    });
    render(<OrderDetailPage params={params("id=o1")} />);
    const history = within(await screen.findByRole("region", { name: "Historial" }));
    expect(await history.findByText("Borrador → Planeada")).toBeTruthy();
    expect(history.getByText("Importada")).toBeTruthy();
    expect(history.getByText("Borrador")).toBeTruthy();
  });
});

describe("Secuencias", () => {
  it("una secuencia activa no se modifica: solo retirar o clonar", async () => {
    const seq: Sequence = {
      id: "s1", company, scope: "plant", plant: ref("p1", "Planta 1"), prefix: "OPM-", padding: 5, next_value: 3, reset: "never", period_year: null,
      next_number: "OPM-00003", status: "active", issued_count: 2, cloned_from: null, activated_at: "2027-01-01T00:00:00Z", retired_at: null, retire_reason: "", created_at: "2027-01-01T00:00:00Z",
      capabilities: { edit: false, activate: false, retire: true, clone: true },
    };
    auth.caps = { ...PLANNER, manage_order_sequences: true };
    api.fn.mockImplementation((path: string) => Promise.resolve(path.startsWith("/order-number-sequences/") ? page([seq]) : page([])));
    render(<Sequences params={params()} />);
    expect(await screen.findByText("OPM-00003")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Modificar OPM-" })).toBeNull();
    expect(screen.getByRole("button", { name: "Retirar OPM-" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Clonar OPM-" })).toBeTruthy();
  });
});

describe("Lote de importación", () => {
  const batch = (extra: Partial<BatchDetail> = {}): BatchDetail => ({
    id: "b1", company: "c1", plant: ref("p1", "Planta 1"), profile: { id: "pr", code: "AORD", version_id: "v1", version_no: 1 }, source_system: "ERPX", mode: "atomic",
    status: "preview", counts: { orders: 1, new: 1, changed: 0, unchanged: 0, conflict: 0, errors: 0, warnings: 0 }, expires_at: "2027-01-02T00:00:00Z",
    created_by: "plan", created_at: "2027-01-01T00:00:00Z", confirmed_by: "", confirmed_at: null, capabilities: { confirm: true, cancel: true },
    reprocess_of: null, duplicate_reason: "", cancel_reason: "", failure_code: "", failure_message: "", correlation_id: "",
    files: [{ id: "f1", role: "header", original_name: "HDR_1.txt", size: 10, sha256: "a".repeat(64), encoding: "utf-8", retained: true }], ...extra,
  });
  const staged: StagedOrder = {
    id: "s1", external_no: "000000000001", status: "valid", comparison: "new", result: "", target_order: null, result_order: null, source_row: 1, raw: null,
    data: { product: { id: "p", code: "PT-100" }, quantity: "10", uom: { id: "kg", code: "KG" }, lines: [{ position: "0010", material: { id: "m", code: "MP-1" }, quantity: "6", uom: { id: "kg", code: "KG" } }] },
  };

  it("vista previa con comparación y confirmación explícita", async () => {
    api.fn.mockImplementation((path: string, options?: { method?: string }) => {
      if (options?.method === "POST") return Promise.resolve(batch({ status: "completed" }));
      if (path === "/imports/b1/") return Promise.resolve(batch());
      if (path.startsWith("/imports/b1/orders/")) return Promise.resolve(page([staged]));
      return Promise.resolve(page([]));
    });
    render(<BatchPage params={params("id=b1")} />);
    expect(await screen.findByText("000000000001")).toBeTruthy();
    expect(screen.getByText("Nueva")).toBeTruthy();
    expect(screen.getByText(/PT-100 · 10 KG/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Confirmar" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/todas las órdenes o ninguna/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Confirmar" }));
    await waitFor(() => expect(calls("POST").map(([p]) => p)).toEqual(["/imports/b1/confirm/"]));
  });

  it("con errores no ofrece confirmar y sugiere equivalencias", async () => {
    api.fn.mockImplementation((path: string) => {
      if (path === "/imports/b1/") return Promise.resolve(batch({ status: "with_errors", capabilities: { confirm: false, cancel: true } }));
      if (path.startsWith("/imports/b1/messages/")) return Promise.resolve(page([{ id: "m1", severity: "error", code: "unknown_material", field: "detail.material", message: "No hay un material con el código «Z9»." , row: 3, file: "f1", staged_order: null }]));
      return Promise.resolve(page([]));
    });
    render(<BatchPage params={params("id=b1")} />);
    expect(await screen.findByText(/No hay un material con el código/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Confirmar" })).toBeNull();
    expect(screen.getByRole("link", { name: "equivalencias" })).toBeTruthy();
  });
});

describe("Equivalencias", () => {
  it("permite corregir el sistema, el tipo y el código externo", async () => {
    auth.caps = { ...PLANNER, manage_code_mappings: true };
    const mapping = { id: "m1", company: "c1", system: "ERP-X", kind: "unit", external_code: "la unidad (LTS)", internal_id: "kg", internal_value: "", is_active: true };
    api.fn.mockImplementation((path: string) => {
      if (path.startsWith("/code-mappings/?")) return Promise.resolve(page([mapping]));
      if (path.startsWith("/catalog/units/")) return Promise.resolve(page([kg]));
      return Promise.resolve(page([]));
    });
    render(<Mappings params={params()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Modificar la unidad (LTS)" }));
    const dialog = await screen.findByRole("dialog");
    const field = (name: RegExp) => within(dialog).getByLabelText(name) as HTMLInputElement;
    expect(field(/Tipo/).disabled).toBe(false);
    fireEvent.change(field(/Sistema origen/), { target: { value: "erp-y" } });
    fireEvent.change(field(/Código externo/), { target: { value: "LTS" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(calls("PATCH")).toHaveLength(1));
    expect(calls("PATCH")[0]).toEqual(["/code-mappings/m1/", {
      method: "PATCH", body: { system: "ERP-Y", kind: "unit", external_code: "LTS", internal_id: "kg", is_active: true },
    }]);
  });
});

describe("Progreso de carga", () => {
  it("muestra porcentaje real solo durante la transferencia", () => {
    render(<UploadSteps progress={{ phase: "upload", percent: 40 }} />);
    expect(screen.getByText("40 % transferido")).toBeTruthy();
    expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("40");
  });

  it("después del envío muestra pasos sin porcentaje", () => {
    render(<UploadSteps progress={{ phase: "analyze" }} />);
    expect(screen.getByText(/El servidor valida y analiza/)).toBeTruthy();
    expect(screen.queryByText(/%/)).toBeNull();
    expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBeNull();
  });
});
