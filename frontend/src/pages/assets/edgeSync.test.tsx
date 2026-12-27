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
    user: { id: "me", username: "ing", display_name: "Ing", initials: "IN", roles: [], capabilities: auth.caps },
    logout: vi.fn(),
    setUser: vi.fn(),
  }),
}));

const company = { id: "c1", code: "A", name: "Empresa A" };
const plant = { id: "p1", code: "P1", name: "Planta Norte", company: "c1", site_name: "Sede" };
const south = { ...plant, id: "p2", code: "P2", name: "Planta Sur" };
const org = vi.hoisted(() => ({ active: "p1", plants: 1, select: vi.fn() }));
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => {
    const plants = [plant, south].slice(0, org.plants);
    return { status: "ready", company, plant: plants.find((p) => p.id === org.active), companies: [company], plants, version: 1, can: () => false, select: org.select, saving: false };
  },
}));

import { NO_CAPS } from "../security/common";
import { EdgeSync } from "./EdgeSync";

const page = <T,>(results: T[]): Page<T> => ({ count: results.length, page: 1, page_size: 25, total_pages: 1, results });
const syncNode = {
  id: "n1", code: "EDGE-1", name: "Nodo mezclas", lifecycle_status: "active",
  token: { prefix: "ign_ab12", created_at: "2027-01-01T00:00:00Z", created_by: null, last_used_at: null },
  last_batch_at: "2027-01-01T00:00:00Z", seconds_since_last_batch: 900, acked_sequence: 41, max_sequence: 44, gap: 3,
  events_received: 44, duplicates_received: 2, node_version: "0.14.0", open_conflicts: 1,
  capabilities: { view: true, manage_tokens: true, resolve_conflicts: true },
};
const conflict = {
  id: "k1", node: { id: "n1", code: "EDGE-1" }, kind: "checksum_mismatch", kind_label: "Mismo evento con otro contenido", sequence: 7,
  idempotency_id: "u1", type: "alarm.event", payload: { value: 2 }, checksum: "b".repeat(64),
  existing: { id: "e7", node: { code: "EDGE-1" }, sequence: 7, type: "alarm.event", payload: { value: 1 }, checksum: "a".repeat(64), occurred_at: "2027-01-01T00:00:00Z", received_at: "2027-01-01T00:00:00Z" },
  status: "open", reason: "", resolved_at: null, created_at: "2027-01-01T00:00:00Z",
};
function respond(path: string, options?: { method?: string }): Promise<unknown> {
  if (options?.method === "POST" && path.endsWith("/token/")) return Promise.resolve({ token: "ign_ab12.secreto-de-prueba" });
  if (options?.method === "POST") return Promise.resolve(path.endsWith("/resolve/") ? { ...conflict, status: "discarded" } : null);
  if (path.startsWith("/edge/sync/")) return Promise.resolve(page([syncNode]));
  if (path.startsWith("/edge/conflicts/")) return Promise.resolve(page([conflict]));
  return Promise.resolve(page([]));
}
const posts = () => api.fn.mock.calls.filter(([, o]) => (o as { method?: string } | undefined)?.method === "POST");

beforeEach(() => {
  api.fn.mockReset();
  api.fn.mockImplementation((path: string, options?: { method?: string }) => respond(path, options));
  auth.caps = { ...NO_CAPS, view_resources: true, view_edge_sync: true, manage_edge_tokens: true, resolve_edge_conflicts: true };
  Object.assign(org, { active: "p1", plants: 1 });
  window.location.hash = "";
});
afterEach(cleanup);

describe("Sincronización edge", () => {
  it("sin permiso no consulta la API", () => {
    auth.caps = { ...NO_CAPS, view_resources: true };
    render(<EdgeSync params={new URLSearchParams()} />);
    expect(api.fn).not.toHaveBeenCalled();
    expect(screen.getByText(/sin permiso/i)).toBeTruthy();
  });

  it("muestra acuse, atraso, huecos y conflictos del nodo", async () => {
    render(<EdgeSync params={new URLSearchParams()} />);
    expect(await screen.findByText("Atrasado")).toBeTruthy();
    const paths = api.fn.mock.calls.map(([path]) => path as string);
    expect(paths).toEqual(expect.arrayContaining(["/edge/sync/?plant=p1&page=1", "/edge/conflicts/?plant=p1&status=open&page_size=50", "/edge/events/?plant=p1&page_size=20"]));
    expect(screen.getByText("3 por encima del acuse")).toBeTruthy();
    expect(screen.getByText("1 abierto")).toBeTruthy();
    expect(screen.getByText("ign_ab12…")).toBeTruthy();
  });

  it("el token nuevo se muestra una vez con la variable de entorno", async () => {
    render(<EdgeSync params={new URLSearchParams()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Rotar token de EDGE-1" }));
    expect((await screen.findByTestId("edge-token")).textContent).toBe("ign_ab12.secreto-de-prueba");
    expect(screen.getAllByText("HMI_MES_TOKEN").length).toBeGreaterThan(0);
    expect(posts()[0][0]).toBe("/edge/nodes/n1/token/");
    fireEvent.click(screen.getByRole("button", { name: "Listo" }));
    expect(screen.queryByTestId("edge-token")).toBeNull();
  });

  it("sin manage_edge_tokens no ofrece generar ni revocar", async () => {
    auth.caps = { ...auth.caps, manage_edge_tokens: false };
    api.fn.mockImplementation((path: string) => (path.startsWith("/edge/sync/") ? Promise.resolve(page([{ ...syncNode, capabilities: { view: true, manage_tokens: false, resolve_conflicts: false } }])) : respond(path)));
    render(<EdgeSync params={new URLSearchParams()} />);
    await screen.findByText("Atrasado");
    expect(screen.queryByRole("button", { name: /token de EDGE-1/ })).toBeNull();
  });

  it("resolver un conflicto compara ambas versiones y envía decisión y motivo", async () => {
    render(<EdgeSync params={new URLSearchParams()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Revisar y resolver/ }));
    expect(screen.getByText("Guardado en el MES")).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/Motivo/), { target: { value: "Nodo reinstalado" } });
    fireEvent.click(screen.getByRole("button", { name: "Resolver" }));
    await waitFor(() => expect(posts().length).toBe(1));
    expect(posts()[0]).toEqual(["/edge/conflicts/k1/resolve/", { method: "POST", body: { decision: "discard", reason: "Nodo reinstalado" } }]);
  });
});
