import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

type Handler = (url: string, init?: RequestInit) => unknown;

function mockFetch(routes: Record<string, Handler | unknown>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const path = url.replace("/api/local/v1", "");
    const key = Object.keys(routes).sort((a, b) => b.length - a.length).find((route) => path.startsWith(route));
    if (!key) return new Response(JSON.stringify({ code: "not_found", message: "No existe." }), { status: 404 });
    const route = routes[key];
    const body = typeof route === "function" ? (route as Handler)(path, init) : route;
    if (body instanceof Response) return body;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
  return calls;
}

/** EventSource de prueba: la prueba decide cuándo abre, cae o llega un evento. */
class FakeSource {
  static last: FakeSource | null = null;
  url: string;
  listeners: Record<string, ((event: MessageEvent | Event) => void)[]> = {};
  constructor(url: string) {
    this.url = url;
    FakeSource.last = this;
  }
  addEventListener(type: string, fn: (event: MessageEvent | Event) => void) {
    (this.listeners[type] ??= []).push(fn);
  }
  close() {}
  emit(type: string, data?: unknown) {
    act(() => {
      for (const fn of this.listeners[type] ?? []) fn(data === undefined ? new Event(type) : new MessageEvent(type, { data: JSON.stringify(data) }));
    });
  }
}

const base = { csrf_token: "c", can_configure: false, can_acknowledge: false, can_command: true, can_approve: false };
const operator = { ...base, username: "operador", role: "operator", role_label: "Operador" };
const supervisor = { ...base, username: "jefe", role: "supervisor", role_label: "Supervisor", can_acknowledge: true, can_approve: true };
const viewer = { ...base, username: "consulta", role: "viewer", role_label: "Consulta", can_command: false };

const policy = {
  id: "p1", tag_id: "sp", tag_code: "SP-101", number: 2, state: "published", allowed_roles: ["operator", "supervisor"],
  min_value: 0, max_value: 100, allowed_values: null, risk: "low", cooldown_s: 0, verify_tag_id: "sp", verify_timeout_s: 5,
  tolerance: 0, note: null, created_at: "", created_by: "ing", published_at: "", published_by: "ing", retired_at: null,
  tag_name: "Consigna nivel", data_type: "float", unit: "%", can_request: true, cooldown_left_s: 0, in_flight: null,
};
const command = (status: string, extra: Record<string, unknown> = {}) => ({
  id: "c1", idempotency_id: "x", tag_id: "sp", tag_code: "SP-101", policy_number: 2, risk: "low", value: 55, unit: "%", status,
  reason: null, requested_by: "operador", requested_role: "operator", requested_at: "2027-01-01T00:00:00Z", expires_at: null,
  approved_by: null, approved_at: null, sent_at: null, finished_at: null, read_back: null, can_approve: false, can_cancel: false, ...extra,
});
const layout = {
  schema: 1, columns: 24, rows: 4,
  widgets: [
    { id: "sp", type: "setpoint", x: 0, y: 0, w: 4, h: 2, props: { label: "Consigna" }, bindings: { tag: "sp" } },
    { id: "ro", type: "setpoint", x: 4, y: 0, w: 4, h: 2, props: { label: "Sin política" }, bindings: { tag: "otro" } },
    { id: "bt", type: "button", x: 8, y: 0, w: 4, h: 2, props: { text: "Arrancar", action: "on" }, bindings: { tag: "run" } },
  ],
};
const screens = {
  "/screens/s1/published": { id: "s1", code: "L1", name: "Línea 1", version: { number: 1, state: "published", layout } },
  "/screens": { count: 1, results: [{ id: "s1", code: "L1", name: "Línea 1", description: null, row_version: 1, updated_at: "", draft: null, published: { number: 1, state: "published", widgets: 3 } }] },
};
const empty = { count: 0, page: 1, page_size: 50, results: [] };
const body = (init?: RequestInit) => JSON.parse(String(init?.body ?? "{}"));

beforeEach(() => {
  FakeSource.last = null;
  vi.stubGlobal("EventSource", FakeSource);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.pushState({}, "", "/");
});

describe("Comandos y escritura segura", () => {
  it("la consigna con política abre el diálogo y sigue el comando hasta verificado", async () => {
    window.history.pushState({}, "", "/operacion?pantalla=s1");
    let polls = 0;
    const calls = mockFetch({
      "/auth/me": operator,
      ...screens,
      "/writable-tags": { count: 1, results: [policy] },
      "/commands/c1": () => (++polls > 0 ? command("verified", { read_back: 55 }) : command("sent")),
      "/commands": (_: string, init?: RequestInit) => (init?.method === "POST" ? command("queued") : empty),
    });
    render(<App />);
    // Sin canal en vivo no se escribe: el widget lo dice.
    expect(await screen.findByRole("button", { name: "Cambiar consigna SP-101 (Sin conexión con el nodo)" })).toBeTruthy();
    FakeSource.last!.emit("open");
    const change = screen.getByRole("button", { name: "Cambiar consigna SP-101" });
    expect((screen.getByRole("button", { name: /Cambiar consigna otro \(Solo lectura/ }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(change);
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("Riesgo bajo")).toBeTruthy();
    expect(within(dialog).getByText("Rango permitido: mínimo 0, máximo 100 %")).toBeTruthy();
    fireEvent.change(within(dialog).getByLabelText("Valor (%)"), { target: { value: "55" } });
    const send = within(dialog).getByRole("button", { name: "Enviar al equipo" }) as HTMLButtonElement;
    expect(send.disabled).toBe(true); // sin confirmar no se envía
    fireEvent.click(within(dialog).getByRole("checkbox"));
    fireEvent.click(send);
    expect(await within(dialog).findByText("Verificado", undefined, { timeout: 3000 })).toBeTruthy();
    expect(within(dialog).getByText("Leído de vuelta: 55 %")).toBeTruthy();
    const post = calls.find((c) => c.url.endsWith("/commands") && c.init?.method === "POST")!;
    const sent = body(post.init);
    expect(sent).toMatchObject({ tag_id: "sp", value: 55, confirm: true });
    expect(sent.idempotency_id).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("riesgo medio pide escribir otra vez el valor y muestra el error del nodo", async () => {
    window.history.pushState({}, "", "/comandos");
    mockFetch({
      "/auth/me": operator,
      "/writable-tags": { count: 1, results: [{ ...policy, risk: "medium" }] },
      "/commands": (_: string, init?: RequestInit) => (init?.method === "POST"
        ? new Response(JSON.stringify({ code: "invalid", message: "Revisa los datos.", fields: { value: ["Fuera del rango permitido (0 a 100)."] } }), { status: 400 })
        : empty),
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Escribir SP-101" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Valor (%)"), { target: { value: "150" } });
    fireEvent.change(within(dialog).getByLabelText("Escribe otra vez el valor"), { target: { value: "150" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Enviar al equipo" }));
    expect(await within(dialog).findByText("Fuera del rango permitido (0 a 100).")).toBeTruthy();
  });

  it("el aprobador ve el comando de riesgo alto pendiente y lo aprueba", async () => {
    window.history.pushState({}, "", "/comandos");
    const calls = mockFetch({
      "/auth/me": supervisor,
      "/writable-tags": { count: 0, results: [] },
      "/commands/c1/approve": command("queued", { risk: "high" }),
      "/commands?status=pending_approval": { ...empty, count: 1, results: [command("pending_approval", { risk: "high", can_approve: true, can_cancel: true })] },
      "/commands": empty,
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Aprobar SP-101" }));
    await screen.findByRole("button", { name: "Aprobar SP-101" });
    expect(calls.some((c) => c.url.endsWith("/commands/c1/approve") && c.init?.method === "POST")).toBe(true);
    expect(screen.getByRole("button", { name: "Rechazar SP-101" })).toBeTruthy();
  });

  it("Consulta no puede escribir: sin botón y sin pedir los tags escribibles en operación", async () => {
    window.history.pushState({}, "", "/operacion?pantalla=s1");
    const calls = mockFetch({ "/auth/me": viewer, ...screens });
    render(<App />);
    const button = await screen.findByRole("button", { name: /Arrancar/ });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    expect(calls.some((c) => c.url.includes("/writable-tags"))).toBe(false);
  });
});
