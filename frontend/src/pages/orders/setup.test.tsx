/** Configuración que necesita una empresa nueva: destinos de ejecución y causas de producción. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({ user: { id: "me", username: "adm", display_name: "Adm", initials: "AD", roles: [], capabilities: auth.caps }, logout: vi.fn(), setUser: vi.fn() }),
}));
vi.mock("../../system/BackendStatusProvider", () => ({ useBackendStatus: () => ({ state: "connected" }) }));

const company = { id: "c1", code: "A", name: "Empresa A" };
const plant = { id: "p1", code: "P1", name: "Planta 1", company: "c1" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant, companies: [company], plants: [plant], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { ExecutionReasonsPage } from "../execution/Reasons";
import { NO_CAPS } from "../security/common";
import { Targets } from "./Targets";

const page = <T,>(results: T[]) => ({ count: results.length, next: null, previous: null, results });
const lines = [{ id: "l1", code: "L1", name: "Línea 1" }, { id: "l2", code: "L2", name: "Línea 2" }];
const route = (id: string, line: (typeof lines)[number] | null, target: string) => ({ id, plant, line, target, updated_at: "" });
const writes = () => api.fn.mock.calls.filter(([, options]) => (options as { method?: string } | undefined)?.method);
const serve = (routes: unknown[]) => api.fn.mockImplementation((path: string) => Promise.resolve(path.startsWith("/lines/") ? page(lines) : page(routes)));
const row = async (name: RegExp) => within(await screen.findByRole("row", { name }));

beforeEach(() => {
  api.fn.mockReset();
  auth.caps = { ...NO_CAPS, view_orders: true, manage_planning: true, view_execution: true, manage_execution_reasons: true };
});
afterEach(cleanup);

describe("Destinos de ejecución", () => {
  it("distingue el destino propio, el heredado y la terminal manual", async () => {
    serve([route("r1", lines[0], "existing_scada"), route("r0", null, "hmi_lite")]);
    render(<Targets params={new URLSearchParams()} />);
    expect((await row(/Toda la planta/)).getByText("HMI Lite (PLC)")).toBeTruthy();
    expect((await row(/L1 · Línea 1/)).getByText("SCADA existente (PLC)")).toBeTruthy();
    expect((await row(/L2 · Línea 2/)).getByText("Heredado de la planta")).toBeTruthy();
  });

  it("crea, cambia y quita el destino de una línea", async () => {
    serve([]);
    render(<Targets params={new URLSearchParams()} />);
    const save = async (value: string) => {
      fireEvent.click(await screen.findByRole("button", { name: "Cambiar destino de L1" }));
      fireEvent.change(screen.getByLabelText(/Quién ejecuta/), { target: { value } });
      fireEvent.click(screen.getByRole("button", { name: "Guardar" }));
      await waitFor(() => expect(screen.queryByRole("button", { name: "Guardar" })).toBeNull());
    };
    await save("hmi_lite");
    expect(writes().at(-1)).toEqual(["/execution-routes/", { method: "POST", body: { plant: "p1", line: "l1", target: "hmi_lite" } }]);

    cleanup();
    serve([route("r1", lines[0], "hmi_lite")]);
    render(<Targets params={new URLSearchParams()} />);
    await screen.findByText("Propio");
    await save("existing_scada");
    expect(writes().at(-1)).toEqual(["/execution-routes/r1/", { method: "PATCH", body: { line: "l1", target: "existing_scada" } }]);
    await save("");
    expect(writes().at(-1)).toEqual(["/execution-routes/r1/", { method: "DELETE" }]);
  });

  it("sin permiso de planeación solo consulta", async () => {
    auth.caps = { ...NO_CAPS, view_orders: true };
    serve([]);
    render(<Targets params={new URLSearchParams()} />);
    await screen.findByText("L1 · Línea 1");
    expect(screen.queryByRole("button", { name: /Cambiar destino/ })).toBeNull();
  });
});

describe("Causas de producción", () => {
  const reason = { id: "x1", company: "c1", category: "pause", code: "PAU-01", name: "Cambio de turno", requires_comment: false, is_active: true };

  it("crea una causa y desactiva otra", async () => {
    api.fn.mockResolvedValue(page([reason]));
    render(<ExecutionReasonsPage params={new URLSearchParams()} />);
    await screen.findByText("Cambio de turno");
    fireEvent.click(screen.getByRole("button", { name: "Nueva causa" }));
    const form = within(screen.getByRole("dialog"));
    fireEvent.change(form.getByLabelText(/Categoría/), { target: { value: "abort" } });
    fireEvent.change(form.getByLabelText(/Código/), { target: { value: "ABO-01" } });
    fireEvent.change(form.getByLabelText(/Nombre/), { target: { value: "Falla mayor" } });
    fireEvent.change(form.getByLabelText(/Comentario/), { target: { value: "1" } });
    fireEvent.click(form.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]).toEqual(["/execution-reasons/", { method: "POST", body: { company: "c1", category: "abort", code: "ABO-01", name: "Falla mayor", requires_comment: true } }]);

    fireEvent.click(await screen.findByRole("button", { name: "Editar PAU-01" }));
    fireEvent.change(within(screen.getByRole("dialog")).getByLabelText(/Estado/), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1]).toEqual(["/execution-reasons/x1/", { method: "PATCH", body: { name: "Cambio de turno", requires_comment: false, is_active: false } }]);
  });

  it("sin permiso de administrar no ofrece cambios", async () => {
    auth.caps = { ...NO_CAPS, view_execution: true };
    api.fn.mockResolvedValue(page([reason]));
    render(<ExecutionReasonsPage params={new URLSearchParams()} />);
    await screen.findByText("Cambio de turno");
    expect(screen.queryByRole("button", { name: /Nueva causa|Editar/ })).toBeNull();
  });
});
