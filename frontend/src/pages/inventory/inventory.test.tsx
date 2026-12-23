import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { Run } from "../../api/execution";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({ user: { id: "me", username: "sup", display_name: "Sup", initials: "SU", roles: [], capabilities: auth.caps }, logout: vi.fn(), setUser: vi.fn() }),
}));
vi.mock("../../system/BackendStatusProvider", () => ({ useBackendStatus: () => ({ state: "connected" }) }));

const company = { id: "c1", code: "A", name: "Empresa A" };
const plant = { id: "p1", code: "P1", name: "Planta 1", company: "c1" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant, companies: [company], plants: [plant], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { NO_CAPS } from "../security/common";
import { ConsumeDialog } from "./Consumption";
import { BalancesPage, TraceabilityPage } from "./Inventory";

const page = <T,>(results: T[]) => ({ count: results.length, next: null, previous: null, results });
const lot = (code: string, extra: Record<string, unknown> = {}) => ({
  id: `lot-${code}`, company: "c1", lot_code: code, material: { id: "m1", code: "MP-1", name: "Maíz" }, product: null, uom: "kg",
  owner: null, expiry_date: null, status: "available", source_batch: null, created_at: "2027-03-01T13:00:00Z", ...extra,
});
const run = {
  id: "r1", plant: "p1", status: "running", owner_mode: "manual_terminal", line_mode: "continuous", planned_cycles: null,
  snapshot: { requirements: [{ line_no: 1, material: { id: "m1", code: "MP-1", name: "Maíz" }, quantity: "600.000000", uom: "kg", planned_lot: "L-1" }] },
} as unknown as Run;

beforeEach(() => {
  api.fn.mockReset();
  auth.caps = { ...NO_CAPS, view_inventory: true, move_inventory: true, record_consumption: true, view_traceability: true };
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

describe("Inventario", () => {
  it("muestra saldos por ubicación y lote y marca el negativo", async () => {
    api.fn.mockImplementation((path: string) => path.startsWith("/inventory-balances/")
      ? Promise.resolve(page([
        { location: { id: "w", code: "BOD-1" }, lot: lot("L-1"), quantity: "250.000000", updated_at: "" },
        { location: { id: "l", code: "LIN-1" }, lot: lot("L-2", { status: "blocked" }), quantity: "-5.000000", updated_at: "" },
      ]))
      : Promise.resolve(page([])));
    render(<BalancesPage params={new URLSearchParams()} />);
    expect(await screen.findByText("BOD-1")).toBeTruthy();
    expect(screen.getByText("250 kg")).toBeTruthy();
    expect(screen.getByText("-5 kg").className).toContain("text-danger");
    expect(screen.getByText("Bloqueado")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Recibir/ })).toBeTruthy();
  });

  it("sin permiso de inventario no consulta nada", () => {
    auth.caps = { ...NO_CAPS };
    render(<BalancesPage params={new URLSearchParams()} />);
    expect(api.fn).not.toHaveBeenCalled();
  });

  it("muestra la genealogía de un lote producido", async () => {
    api.fn.mockImplementation((path: string) => path.startsWith("/traceability/backward/")
      ? Promise.resolve({
        root: "batch:b1", hidden: 0, truncated: false,
        nodes: [{ type: "batch", id: "b1", code: "LOT-00001", product: { id: "pt", code: "PT" } }, { type: "lot", id: "x", code: "MP-LOTE", item: { id: "m1", code: "MP-1" } }],
        edges: [{ from: "lot:x", to: "batch:b1", quantity: "50.000000", uom: "kg", depth: 1 }],
      })
      : Promise.resolve(page([])));
    render(<TraceabilityPage params={new URLSearchParams("lote_producido=b1")} />);
    expect(await screen.findByText("Lote MP-LOTE · MP-1")).toBeTruthy();
    expect(screen.getByText("50 kg")).toBeTruthy();
  });
});

describe("Consumo desde la terminal", () => {
  it("escanea el lote y envía el consumo con clave de idempotencia", async () => {
    api.fn.mockImplementation((path: string, options?: { method?: string }) => {
      if (path.startsWith("/inventory-lots/scan/")) return Promise.resolve({ results: [lot("L-9", { plant_balance: "100.000000", problems: ["lot_status"] })] });
      if (path.startsWith("/catalog/units/")) return Promise.resolve(page([{ id: "kg", code: "KG", name: "Kilogramo" }]));
      if (options?.method === "POST") return Promise.resolve({ id: "c1", lot: { id: "lot-L-9", lot_code: "L-9" }, quantity: "10.000000", uom: "kg" });
      return Promise.resolve(page([]));
    });
    const done = vi.fn();
    render(<ConsumeDialog run={run} onClose={vi.fn()} onDone={done} />);
    fireEvent.change(screen.getByLabelText(/^Lote \(escanea/), { target: { value: "L-9" } });
    fireEvent.click(screen.getByRole("button", { name: /Leer/ }));
    expect(await screen.findByText(/saldo en planta 100 kg/)).toBeTruthy();
    expect(screen.getByText(/Necesita una excepción autorizada/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/Cantidad/), { target: { value: "10,5" } });
    await screen.findByRole("option", { name: "KG · Kilogramo" });
    fireEvent.change(screen.getByLabelText(/^Unidad/), { target: { value: "kg" } });
    fireEvent.click(screen.getByRole("button", { name: "Registrar consumo" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
    const [path, options] = api.fn.mock.calls.find(([, o]) => (o as { method?: string } | undefined)?.method === "POST") as [string, { body: Record<string, unknown>; headers: Record<string, string> }];
    expect(path).toBe("/production-runs/r1/consumptions/");
    expect(options.body).toMatchObject({ requirement_line_no: 1, lot: "lot-L-9", quantity: "10.5", uom: "kg" });
    expect(options.headers["Idempotency-Key"]).toBeTruthy();
  });

  it("un lote desconocido muestra el mensaje neutral", async () => {
    api.fn.mockImplementation((path: string) => path.startsWith("/inventory-lots/scan/")
      ? Promise.reject(new ApiError(400, "Datos inválidos", "validation_error", { code: ["No existe o no tienes acceso."] }))
      : Promise.resolve(page([])));
    render(<ConsumeDialog run={run} onClose={vi.fn()} onDone={vi.fn()} />);
    fireEvent.change(screen.getByLabelText(/^Lote \(escanea/), { target: { value: "NADA" } });
    fireEvent.click(screen.getByRole("button", { name: /Leer/ }));
    expect(await screen.findByText("No existe o no tienes acceso.")).toBeTruthy();
  });
});
