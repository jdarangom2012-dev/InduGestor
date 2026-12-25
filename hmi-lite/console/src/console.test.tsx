import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

type Handler = (url: string, init?: RequestInit) => unknown;

function mockFetch(routes: Record<string, Handler | unknown>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const path = url.replace("/api/local/v1", "");
    const key = Object.keys(routes).find((route) => path.startsWith(route));
    if (!key) return new Response(JSON.stringify({ code: "not_found", message: "No existe." }), { status: 404 });
    const route = routes[key];
    const body = typeof route === "function" ? (route as Handler)(path, init) : route;
    if (body instanceof Response) return body;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  return calls;
}

const page = <T,>(results: T[]) => ({ count: results.length, page: 1, page_size: 50, results });
const viewer = { username: "consulta", role: "viewer", role_label: "Consulta", can_configure: false, csrf_token: "c" };
const engineer = { ...viewer, username: "ingenieria", role: "engineering", role_label: "Ingeniería", can_configure: true };
const device = {
  id: "d1", code: "SIM-01", name: "Mezcladora simulada", driver: "simulator", endpoint_profile: { scenario: "DEMO" },
  enabled: true, state: "backoff", last_error: "simulated_device_fault", tag_count: 100, row_version: 1, updated_at: "",
};

beforeEach(() => {
  window.history.pushState({}, "", "/");
  vi.stubGlobal("EventSource", class { addEventListener() {} close() {} });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("consola HMI Lite", () => {
  it("pide iniciar sesión y entra con el usuario local", async () => {
    let logged = false;
    const calls = mockFetch({
      "/auth/me": () => (logged ? engineer : new Response(JSON.stringify({ code: "not_authenticated", message: "Inicia sesión." }), { status: 401 })),
      "/auth/login": () => { logged = true; return engineer; },
      "/diagnostics": {
        running: true, ready: true, uptime_s: 5, config_version: 1, tags_total: 100, tags_active: 100,
        tags_by_quality: { good: 98, uncertain: 1, bad: 1, stale: 0, no_data: 0 }, outbox_pending: 3, totals: {},
        devices: [], groups: [], node: { name: "Nodo", version: "0.2.0", installation_id: "x", started_at: "", start_count: 2 },
      },
    });
    render(<App />);
    fireEvent.change(await screen.findByLabelText("Usuario"), { target: { value: "ingenieria" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "una-clave-de-prueba" } });
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    expect(await screen.findByText("Salud del nodo")).toBeTruthy();
    expect(await screen.findByText("Bueno: 98")).toBeTruthy();
    expect(screen.getByText("Listo")).toBeTruthy();
    const login = calls.find((c) => c.url.endsWith("/auth/login"));
    expect(login?.init?.method).toBe("POST");
  });

  it("Consulta ve los dispositivos pero no las acciones de configuración", async () => {
    window.history.pushState({}, "", "/dispositivos");
    mockFetch({ "/auth/me": viewer, "/devices": page([device]) });
    render(<App />);
    expect(await screen.findByText("Mezcladora simulada")).toBeTruthy();
    expect(screen.getByText("Reintentando")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Nuevo dispositivo/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Deshabilitar" })).toBeNull();
  });

  it("deshabilitar pide confirmación y envía el token CSRF", async () => {
    window.history.pushState({}, "", "/dispositivos");
    const calls = mockFetch({ "/auth/me": engineer, "/devices": page([device]), "/simulator/scenarios": page([]) });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Deshabilitar" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("dejará de leerse");
    fireEvent.click(screen.getAllByRole("button", { name: "Deshabilitar" }).at(-1)!);
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/devices/d1/disable"))).toBe(true));
    const call = calls.find((c) => c.url.endsWith("/devices/d1/disable"))!;
    expect((call.init?.headers as Record<string, string>)["X-CSRF-Token"]).toBe("c");
  });

  it("los filtros de valores viven en la URL y la calidad se muestra con texto", async () => {
    window.history.pushState({}, "", "/valores?quality=bad");
    const calls = mockFetch({
      "/auth/me": viewer,
      "/devices": page([device]),
      "/values/latest": page([{
        tag_id: "t1", tag_code: "TEMP-001", tag_name: "Temperatura 001", device_code: "SIM-01", unit: "°C", value: 71.5,
        quality: "bad", reason: "device_unreachable", source_ts: null, received_ts: null, age_ms: 1500, sequence: 4,
      }]),
    });
    render(<App />);
    expect(await screen.findByText("TEMP-001")).toBeTruthy();
    expect(within(screen.getByRole("table")).getByText("Malo")).toBeTruthy();
    expect(screen.getByText("Dispositivo sin respuesta")).toBeTruthy();
    expect(calls.some((c) => c.url.includes("/values/latest?") && c.url.includes("quality=bad"))).toBe(true);
    fireEvent.change(screen.getByLabelText("Filtrar por calidad"), { target: { value: "stale" } });
    expect(window.location.search).toContain("quality=stale");
  });

  it("sin conexión con el nodo lo dice en lugar de fallar en silencio", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("network"); }));
    render(<App />);
    expect(await screen.findByText("Sin conexión con el nodo HMI Lite.")).toBeTruthy();
  });

  it("la cola local muestra los eventos pendientes", async () => {
    window.history.pushState({}, "", "/cola");
    mockFetch({
      "/auth/me": viewer,
      "/events": { ...page([{ idempotency_id: "abcdef123456", type: "device.health_changed", payload: { device_code: "SIM-01" }, state: "pending", retries: 0, created_at: "2027-06-08T12:00:00.000000Z" }]), pending: 1 },
    });
    render(<App />);
    expect(await screen.findByText("1 eventos pendientes de sincronización")).toBeTruthy();
    expect(within(screen.getByRole("table")).getByText("Salud del dispositivo")).toBeTruthy();
    expect(screen.getByText("Pendiente")).toBeTruthy();
  });
});
