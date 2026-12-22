import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { Run, TerminalState } from "../../api/execution";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({ user: { id: "me", username: "op", display_name: "Op", initials: "OP", roles: [], capabilities: auth.caps }, logout: vi.fn(), setUser: vi.fn() }),
}));

const backend = vi.hoisted(() => ({ state: "connected" }));
vi.mock("../../system/BackendStatusProvider", () => ({ useBackendStatus: () => ({ state: backend.state }) }));

const company = { id: "c1", code: "A", name: "Empresa A" };
const plant = { id: "p1", code: "P1", name: "Planta 1", company: "c1" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant, companies: [company], plants: [plant], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { NO_CAPS } from "../security/common";
import { TerminalPage } from "./Terminal";

const OPERATOR: Capabilities = { ...NO_CAPS, view_execution: true, operate_line: true };
const caps = { operate_line: true, supervise: false, correct_declaration: false, abort: false, assign_operators: false, view_timeline: true };
const summary = {
  assigned: "1000.000000", good: "0.000000", rejected: "0.000000", rework: "0.000000", uom: "KG", shortfall: "1000.000000", shortfall_percent: "100.0000",
  short_close_tolerance: "0.0000", overproduction_tolerance: "0.0000", max_good: "1000.000000", within_short_close_tolerance: false,
  declarations: 0, open_pause: false, cycles: null,
};
const run = (extra: Partial<Run> = {}): Run => ({
  id: "r1", run_no: 1, status: "running", owner_mode: "manual_terminal", line_mode: "continuous", planned_cycles: null,
  order: { id: "o1", order_no: "OPM-00001", status: "in_progress" }, batch: { id: "b1", code: "LOT-00001", quality_status: "pending" },
  line: { id: "l1", code: "L1", name: "Línea 1" }, plant: "p1", product: { id: "pt", code: "PT", name: "Alimento" },
  assigned_quantity: "1000.000000", uom: { id: "kg", code: "KG", symbol: "kg", name: "Kilogramo" },
  shift: { code: "T1", name: "Mañana", date: "2027-03-01" }, current_shift: { code: "T1", name: "Mañana", date: "2027-03-01" },
  handover_required: false, started_at: "2027-03-01T13:00:00Z", started_by: { id: "me", username: "op" }, ended_at: null,
  short_closed: false, deviation: false, end_reason: null, end_comment: "", open_pause: null,
  operators: [{ user: { id: "me", username: "op" }, assigned_from: "2027-03-01T13:00:00Z", assigned_to: null }], summary, ...extra,
});
const state = (extra: Partial<TerminalState> = {}): TerminalState => ({
  line: { id: "l1", code: "L1", name: "Línea 1", plant: { id: "p1", code: "P1", name: "Planta 1", timezone: "America/Bogota" }, area: { id: "a1", code: "PROD" } },
  owner_mode: "manual_terminal", manual: true, mode_label: "Terminal manual",
  line_config: { mode: "continuous", cycle_capacity: null, cycle_capacity_uom: null }, server_time: "2027-03-01T13:00:00Z",
  current_shift: { id: "s1", code: "T1", name: "Mañana", date: "2027-03-01" }, shifts: [{ id: "s1", code: "T1", name: "Mañana" }],
  active_run: null, assigned: false,
  queue: [{ id: "o1", order_no: "OPM-00001", status: "released", priority: 5, product: { id: "pt", code: "PT", name: "Alimento" }, planned_quantity: "1000.000000", produced_quantity: "0.000000", pending_quantity: "1000.000000", uom: { id: "kg", code: "KG" }, planned_start: null, recipe: null }],
  reasons: { pause: [{ id: "rp", company: "c1", category: "pause", code: "PAR", name: "Parada", requires_comment: false, is_active: true }] },
  policy: { short_close_tolerance: "0.0000", overproduction_tolerance: "0.0000", allow_external_batch_code: false },
  capabilities: caps, ...extra,
});

const params = (query = "") => new URLSearchParams(query);
const posts = () => api.fn.mock.calls.filter(([, options]) => (options as { method?: string } | undefined)?.method === "POST");

beforeEach(() => {
  api.fn.mockReset();
  auth.caps = { ...OPERATOR };
  backend.state = "connected";
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

describe("Terminal de línea", () => {
  it("sin permiso no consulta la API", () => {
    auth.caps = { ...NO_CAPS };
    render(<TerminalPage params={params("linea=l1")} />);
    expect(screen.getByText("Sin permiso")).toBeTruthy();
    expect(api.fn).not.toHaveBeenCalled();
  });

  it("inicia una orden con clave de idempotencia y la conserva al reintentar tras un error de red", async () => {
    let attempt = 0;
    api.fn.mockImplementation((path: string, options?: { method?: string }) => {
      if (options?.method === "POST") {
        attempt += 1;
        return attempt === 1 ? Promise.reject(new ApiError(0, "Sin red", "network")) : Promise.resolve(run());
      }
      return Promise.resolve(state());
    });
    render(<TerminalPage params={params("linea=l1")} />);
    fireEvent.click(await screen.findByRole("button", { name: /Iniciar/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Iniciar lote" }));
    expect(await within(dialog).findByText(/Reintentar es seguro/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(posts()).toHaveLength(2));
    const [first, second] = posts().map(([path, options]) => ({ path, options: options as { headers: Record<string, string>; body: Record<string, string> } }));
    expect(first.path).toBe("/production-orders/o1/start-run/");
    expect(first.options.body).toEqual({ line: "l1" });
    expect(first.options.headers["Idempotency-Key"]).toBeTruthy();
    expect(second.options.headers["Idempotency-Key"]).toBe(first.options.headers["Idempotency-Key"]);
  });

  it("declara cantidades como texto decimal", async () => {
    api.fn.mockImplementation((_path: string, options?: { method?: string }) =>
      Promise.resolve(options?.method === "POST" ? { declaration: {}, run: run() } : state({ active_run: run(), assigned: true })));
    render(<TerminalPage params={params("linea=l1")} />);
    fireEvent.click(await screen.findByRole("button", { name: /Declarar/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/^Buena/), { target: { value: "12,5" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Declarar" }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    const options = posts()[0][1] as { body: Record<string, unknown> };
    expect(options.body).toEqual({ good_qty: "12.5", rejected_qty: "0", rework_qty: "0" });
  });

  it("una línea con control externo es solo consulta", async () => {
    api.fn.mockImplementation(() => Promise.resolve(state({ manual: false, owner_mode: "existing_scada", mode_label: "Control externo; solo consulta." })));
    render(<TerminalPage params={params("linea=l1")} />);
    expect(await screen.findByText(/aquí no se inicia ni se declara/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Iniciar/ })).toBeNull();
  });

  it("con relevo pendiente bloquea declarar y avisa", async () => {
    api.fn.mockImplementation(() => Promise.resolve(state({ active_run: run({ handover_required: true }), assigned: true })));
    render(<TerminalPage params={params("linea=l1")} />);
    expect(await screen.findByText(/falta el relevo/)).toBeTruthy();
    expect((screen.getByRole("button", { name: /Declarar/ }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: /Pausar/ }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("sin conexión deshabilita las acciones", async () => {
    backend.state = "disconnected";
    api.fn.mockImplementation(() => Promise.resolve(state({ active_run: run(), assigned: true })));
    render(<TerminalPage params={params("linea=l1")} />);
    expect(await screen.findByText(/nada se guarda en este equipo/)).toBeTruthy();
    expect((screen.getByRole("button", { name: /Declarar/ }) as HTMLButtonElement).disabled).toBe(true);
  });
});
