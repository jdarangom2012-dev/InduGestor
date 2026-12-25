import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({ user: { id: "me", username: "cal", display_name: "Cal", initials: "CA", roles: [], capabilities: auth.caps }, logout: vi.fn(), setUser: vi.fn() }),
}));
vi.mock("../../system/BackendStatusProvider", () => ({ useBackendStatus: () => ({ state: "connected" }) }));

const company = { id: "c1", code: "A", name: "Empresa A" };
const plant = { id: "p1", code: "P1", name: "Planta 1", company: "c1" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant, companies: [company], plants: [plant], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { NO_CAPS } from "../security/common";
import { BatchQualityPage, InspectionPage, PendingPage } from "./Inspections";
import { PlanPage } from "./Plans";

const page = <T,>(results: T[]) => ({ count: results.length, next: null, previous: null, results });
const caps = { view: true, inspect: true, decide: true, override_block: false, manage_policy: false, record_cleaning: false };
const batch = { id: "b1", code: "LOT-1", quality_status: "pending", product: { id: "pt", code: "PT-1", name: "Concentrado" } };
const numeric = {
  position: 1, code: "HUM", name: "Humedad", method: "Estufa", data_type: "numeric", uom: { id: "pct", code: "PCT", symbol: "%" },
  target: null, min_value: "10.000000", max_value: "12.000000", min_inclusive: true, max_inclusive: false, expected_boolean: null, options: [],
  required: true, critical: true,
};
const inspection = (extra: Record<string, unknown> = {}) => ({
  id: "i1", plant: "p1", batch, run: "r1", stage: "finished", plan: { id: "pl", code: "PC-1", name: "Plan PT", stage: "finished" },
  version: { id: "v1", version_no: 1, content_hash: "abc" }, sample_code: "M-1", cycle_no: null, sampling_time: "2027-03-01T13:00:00Z",
  inspector: null, status: "open", conformity: "pending", comment: "", completed_at: null,
  parameters: [{ ...numeric, result: null }], evidences: [], capabilities: caps, ...extra,
});

beforeEach(() => {
  api.fn.mockReset();
  auth.caps = { ...NO_CAPS, view_quality: true, inspect_quality: true, decide_quality: true };
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

describe("Calidad", () => {
  it("la bandeja muestra muestras que tocan y lotes por decidir", async () => {
    api.fn.mockImplementation((path: string) => path.startsWith("/quality/pending/")
      ? Promise.resolve({
        capabilities: caps,
        results: [
          { kind: "sample", stage: "in_process", due: 2, plan: { id: "pl", code: "PC-1" }, batch, run: { id: "r1", status: "running", started_at: "" }, line: { id: "l1", code: "L1" }, order: { id: "o1", order_no: "OP-1" } },
          { kind: "decision", stage: null, due: 0, plan: null, batch: { ...batch, id: "b2", code: "LOT-2" }, run: { id: "r2", status: "completed", started_at: "" }, line: { id: "l1", code: "L1" }, order: { id: "o2", order_no: "OP-2" } },
        ],
      })
      : Promise.resolve(page([])));
    render(<PendingPage params={new URLSearchParams()} />);
    expect(await screen.findByText("2 muestra(s) de en proceso · plan PC-1")).toBeTruthy();
    expect(screen.getByText("Decidir liberación")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Tomar muestra/ })).toBeTruthy();
  });

  it("sin permiso de calidad no consulta nada", () => {
    auth.caps = { ...NO_CAPS };
    render(<PendingPage params={new URLSearchParams()} />);
    expect(api.fn).not.toHaveBeenCalled();
    expect(screen.getByText("Sin permiso")).toBeTruthy();
  });

  it("captura un resultado numérico y lo envía como texto decimal con idempotencia", async () => {
    api.fn.mockImplementation((path: string, options?: { method?: string }) => {
      if (options?.method === "POST") return Promise.resolve(inspection());
      return Promise.resolve(inspection());
    });
    render(<InspectionPage params={new URLSearchParams("id=i1")} />);
    expect(await screen.findByText("≥ 10 y < 12 %")).toBeTruthy();
    expect(screen.getByText("Crítico")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Resultado de HUM"), { target: { value: "11,5" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar resultados" }));
    fireEvent.click(await screen.findByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(api.fn.mock.calls.some(([, o]) => (o as { method?: string } | undefined)?.method === "POST")).toBe(true));
    const [path, options] = api.fn.mock.calls.find(([, o]) => (o as { method?: string } | undefined)?.method === "POST") as [string, { body: unknown; headers: Record<string, string> }];
    expect(path).toBe("/inspections/i1/results/");
    expect(options.body).toEqual({ results: [{ parameter: "HUM", value: "11.5" }] });
    expect(options.headers["Idempotency-Key"]).toBeTruthy();
  });

  it("una inspección completada no ofrece capturar", async () => {
    api.fn.mockResolvedValue(inspection({ status: "completed", conformity: "nonconform", parameters: [{ ...numeric, result: { parameter: "HUM", name: "Humedad", data_type: "numeric", value: "12.000000", uom: "%", conformity: "nonconform", recorded_by: null, recorded_at: "" } }] }));
    render(<InspectionPage params={new URLSearchParams("id=i1")} />);
    expect(await screen.findByText(/toma otra muestra/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Guardar resultados" })).toBeNull();
    expect(screen.getAllByText("No conforme").length).toBeGreaterThan(0);
  });

  it("el lote muestra lo que falta para liberar y exige motivo al bloquear", async () => {
    api.fn.mockImplementation((path: string, options?: { method?: string }) => {
      if (options?.method === "POST") return Promise.resolve({});
      return Promise.resolve({ batch, release_problems: ["Falta una inspección completada de producto terminado."], decisions: [], inspections: [], non_conformances: [], capabilities: caps });
    });
    render(<BatchQualityPage params={new URLSearchParams("id=b1")} />);
    expect(await screen.findByText(/Falta una inspección completada/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Liberar con condición/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Bloquear/ }));
    fireEvent.change(await screen.findByLabelText(/Motivo/), { target: { value: "Humedad fuera de rango" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirmar" }));
    await waitFor(() => expect(api.fn.mock.calls.some(([, o]) => (o as { method?: string } | undefined)?.method === "POST")).toBe(true));
    const [path, options] = api.fn.mock.calls.find(([, o]) => (o as { method?: string } | undefined)?.method === "POST") as [string, { body: unknown }];
    expect(path).toBe("/batches/b1/quality-decision/");
    expect(options.body).toEqual({ status: "blocked", expected_status: "pending", reason: "Humedad fuera de rango" });
  });

  it("una versión aprobada es de solo lectura", async () => {
    auth.caps = { ...auth.caps, design_quality_plan: true };
    const summary = { id: "v1", version_no: 1, status: "approved", frequency: "per_batch", frequency_value: null, effective_from: "2027-01-01", effective_to: null, approved_at: "2027-01-02T00:00:00Z" };
    api.fn.mockImplementation((path: string) => {
      if (path.startsWith("/quality-plans/")) return Promise.resolve({ id: "pl", company: "c1", product: { id: "pt", code: "PT-1", name: "Concentrado" }, stage: "finished", code: "PC-1", name: "Plan PT", is_active: true, approved_version: summary, open_version: null, versions: [summary], created_at: "", updated_at: "", capabilities: { design: true, approve: false } });
      return Promise.resolve({ ...summary, plan: { id: "pl", code: "PC-1", name: "Plan PT", stage: "finished" }, product: { id: "pt", code: "PT-1" }, change_summary: "", content_hash: "f".repeat(64), parameters: [numeric], created_by: null, submitted_by: null, submitted_at: null, approved_by: { id: "u", username: "jefe" }, obsoleted_at: null, capabilities: { design: true, approve: false } });
    });
    render(<PlanPage params={new URLSearchParams("id=pl")} />);
    expect(await screen.findByText(/es inmutable/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Nueva versión" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Guardar borrador" })).toBeNull();
  });
});
