import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Page } from "../../api/assets";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({
    user: { id: "me", username: "int", display_name: "Int", initials: "IN", roles: [], capabilities: auth.caps },
    logout: vi.fn(),
    setUser: vi.fn(),
  }),
}));

const company = { id: "c1", code: "A", name: "Empresa A" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant: null, companies: [company], plants: [], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { NO_CAPS } from "../security/common";
import { IntegrationsPage } from "./Integrations";

const page = <T,>(results: T[]): Page<T> => ({ count: results.length, page: 1, page_size: 25, total_pages: 1, results });
const integration = {
  id: "i1", company: { id: "c1", name: "Empresa A" }, plant: null, code: "ERP-DEMO", name: "ERP ficticio", type: "erp", direction: "both",
  contract_version: "v1", system: "ERPDEMO", endpoint_url: "", auth_ref: "env:IG_ERP_SECRET", secret_available: true,
  outbound_types: ["production_result"], is_active: true, notes: "",
  key: { prefix: "igk_ab12cd", created_at: "2027-01-01T00:00:00Z", created_by: null, last_used_at: null },
  last_24h: { processed: 4, rejected: 1 }, open_dead_letters: 2,
  capabilities: { manage: true, test: true, retry: true, view_payload: true },
  created_at: "2027-01-01T00:00:00Z", updated_at: "2027-01-01T00:00:00Z",
};
const message = {
  id: "m1", seq: 7, integration: { id: "i1", code: "ERP-DEMO" }, plant: null, direction: "outbound", message_type: "production_result",
  source: "mes", system: "ERPDEMO", external_id: "DEC-1", revision: null, status: "dead_letter", summary: { order_no: "OPM-1" },
  errors: [{ field: "http", code: "http_400", message: "El ERP respondió 400." }], mapping_version: null, entity: null, duplicate_of: null,
  correlation_id: "corr-1", attempts: 1, next_attempt_at: null, received_at: "2027-01-01T00:00:00Z", processed_at: null,
  confirmed_at: null, cancelled_at: null, cancel_reason: "", payload_available: true,
};
const detail = { ...message, attempts_detail: [{ number: 1, outcome: "failed", http_status: 400, error_code: "http_400", error_message: "Respondió 400", duration_ms: 5, mapping_version: null, actor: null, started_at: "2027-01-01T00:00:00Z" }], dead_letters: [] };

function respond(path: string, options?: { method?: string }): Promise<unknown> {
  if (options?.method === "POST" && path.endsWith("/key/")) return Promise.resolve({ key: "igk_ab12cd.llave-de-prueba" });
  if (options?.method === "POST" && path.endsWith("/retry/")) return Promise.resolve({ ...message, status: "pending" });
  if (options?.method === "POST" && path.endsWith("/payload/")) return Promise.resolve({ id: "m1", payload: { order_no: "OPM-1", good_qty: "500" } });
  if (options?.method === "POST") return Promise.resolve(integration);
  if (path.startsWith("/integrations/?")) return Promise.resolve(page([integration]));
  if (path === "/integrations/i1/") return Promise.resolve(integration);
  if (path.startsWith("/integration-messages/m1/")) return Promise.resolve(detail);
  if (path.startsWith("/integration-messages/")) return Promise.resolve(page([message]));
  if (path.startsWith("/integration-trace/")) {
    return Promise.resolve({
      correlation_id: "corr-1",
      orders: [{ id: "o1", order_no: "OPM-1", external_no: "OF-1001", status: "released", plant: "P1", product: "PT-1" }],
      steps: [
        { at: "2027-01-01T00:00:00Z", kind: "message", label: "Entrada · Orden de producción", status: "processed", message: { ...message, direction: "inbound", status: "processed", external_id: "OF-1001" } },
        { at: "2027-01-01T01:00:00Z", kind: "order", label: "Orden OPM-1: released", status: "released", order: { id: "o1", order_no: "OPM-1" } },
      ],
    });
  }
  return Promise.resolve(page([]));
}
const posts = () => api.fn.mock.calls.filter(([, o]) => (o as { method?: string } | undefined)?.method === "POST");

beforeEach(() => {
  api.fn.mockReset();
  api.fn.mockImplementation((path: string, options?: { method?: string }) => respond(path, options));
  auth.caps = { ...NO_CAPS, view_integrations: true, manage_integrations: true, retry_integration_messages: true, view_integration_payload: true };
  window.location.hash = "";
});
afterEach(cleanup);

describe("Integraciones", () => {
  it("sin permiso no consulta la API", () => {
    auth.caps = { ...NO_CAPS };
    render(<IntegrationsPage params={new URLSearchParams()} />);
    expect(api.fn).not.toHaveBeenCalled();
    expect(screen.getByText(/sin permiso/i)).toBeTruthy();
  });

  it("el catálogo muestra estado, últimas 24 h y dead-letter", async () => {
    render(<IntegrationsPage params={new URLSearchParams()} />);
    expect(await screen.findByText("ERP-DEMO")).toBeTruthy();
    expect(api.fn.mock.calls[0][0]).toBe("/integrations/?company=c1&page=1&page_size=25");
    expect(screen.getByText("Activa")).toBeTruthy();
    expect(screen.getByText("4 procesado")).toBeTruthy();
    expect(screen.getByText("2 abiertos")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Nueva integración/ })).toBeTruthy();
  });

  it("sin manage_integrations no ofrece crear", async () => {
    auth.caps = { ...auth.caps, manage_integrations: false };
    render(<IntegrationsPage params={new URLSearchParams()} />);
    await screen.findByText("ERP-DEMO");
    expect(screen.queryByRole("button", { name: /Nueva integración/ })).toBeNull();
  });

  it("la llave nueva se muestra una sola vez", async () => {
    render(<IntegrationsPage params={new URLSearchParams("id=i1")} />);
    fireEvent.click(await screen.findByRole("button", { name: /Rotar llave/ }));
    expect((await screen.findByTestId("integration-key")).textContent).toBe("igk_ab12cd.llave-de-prueba");
    expect(posts()[0][0]).toBe("/integrations/i1/key/");
    fireEvent.click(screen.getByRole("button", { name: "Listo" }));
    expect(screen.queryByTestId("integration-key")).toBeNull();
    expect(screen.getByText(/env:IG_ERP_SECRET/)).toBeTruthy();
  });

  it("SQL Server: muestra sus lecturas y no ofrece llave, mapeo ni archivos", async () => {
    const sql = { ...integration, type: "sqlserver", direction: "inbound", auth_ref: "", secret_available: false, key: null, outbound_types: [],
      sql_reads: { interval_minutes: 5, last_run_at: "2027-01-01T00:00:00Z", last_status: "partial", last_error: "", next_run_at: null } };
    api.fn.mockImplementation(() => Promise.resolve(sql));
    render(<IntegrationsPage params={new URLSearchParams("id=i1")} />);
    expect(await screen.findByText(/Con observaciones/)).toBeTruthy();
    expect(screen.getByText(/Conexiones SQL Server/)).toBeTruthy();
    expect(screen.getByText("Activa")).toBeTruthy();
    for (const name of ["Llave de acceso", "Mapeos", "Importar archivo"]) expect(screen.queryByRole("region", { name })).toBeNull();
    expect(screen.queryByRole("button", { name: "Editar" })).toBeNull();
  });

  it("dead-letter: reintentar pide motivo y el contenido completo también", async () => {
    render(<IntegrationsPage params={new URLSearchParams("vista=dead-letter")} />);
    expect(await screen.findByText("DEC-1")).toBeTruthy();
    expect(api.fn.mock.calls[0][0]).toBe("/integration-messages/?status=dead_letter&page=1&page_size=25");
    fireEvent.click(screen.getByRole("button", { name: "Ver mensaje DEC-1" }));
    expect(await screen.findByText(/HTTP 400/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Ver contenido completo/ }));
    fireEvent.change(screen.getByLabelText(/Motivo/), { target: { value: "Soporte revisa el envío" } });
    fireEvent.click(screen.getByRole("button", { name: "Ver contenido" }));
    expect(await screen.findByText(/"good_qty": "500"/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    fireEvent.change(screen.getByLabelText(/Motivo/), { target: { value: "El ERP ya responde" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Reintentar" }).at(-1)!);
    await waitFor(() => expect(posts().length).toBe(2));
    expect(posts()[1]).toEqual(["/integration-messages/m1/retry/", { method: "POST", body: { reason: "El ERP ya responde" } }]);
  });

  it("sin permiso de contenido no ofrece verlo", async () => {
    auth.caps = { ...auth.caps, view_integration_payload: false, retry_integration_messages: false };
    render(<IntegrationsPage params={new URLSearchParams("vista=monitor")} />);
    fireEvent.click(await screen.findByRole("button", { name: "Ver mensaje DEC-1" }));
    await screen.findByText(/HTTP 400/);
    expect(screen.queryByRole("button", { name: /Ver contenido completo/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Reintentar/ })).toBeNull();
  });

  it("la traza une entrada, orden y pasos por correlation_id", async () => {
    render(<IntegrationsPage params={new URLSearchParams("vista=traza&correlacion=corr-1")} />);
    expect(await screen.findByText(/Orden OPM-1 · ERP OF-1001/)).toBeTruthy();
    expect(api.fn.mock.calls[0][0]).toBe("/integration-trace/?correlation_id=corr-1");
    expect(screen.getByText("Entrada · Orden de producción")).toBeTruthy();
    expect(screen.getByText("Orden OPM-1: released")).toBeTruthy();
  });
});
