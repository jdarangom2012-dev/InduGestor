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

/** La conexión se abre en un efecto: puede llegar justo después de que el texto ya se ve. */
const connected = () => vi.waitFor(() => {
  if (!FakeSource.last) throw new Error("La consola todavía no abre la conexión en vivo.");
  return FakeSource.last;
});

const base = { csrf_token: "c", can_configure: false, can_acknowledge: false };
const viewer = { ...base, username: "consulta", role: "viewer", role_label: "Consulta" };
const supervisor = { ...base, username: "jefe", role: "supervisor", role_label: "Supervisor", can_acknowledge: true };
const engineer = { ...base, username: "ingenieria", role: "engineering", role_label: "Ingeniería", can_configure: true, can_acknowledge: true };

const alarm = {
  rule_id: "r1", rule_code: "LAH-101", tag_id: "t1", tag_code: "LT-101", kind: "high", severity: "critical",
  message: "Nivel muy alto", state: "active_unack", evaluable: true, since: "2027-01-01T00:00:00.000Z", last_change: null, value: 91.5,
};
const snapshot = { summary: { active: 1, unacknowledged: 1, not_evaluable: 0 }, results: [alarm] };

const layout = {
  schema: 1, columns: 24, rows: 8,
  widgets: [
    { id: "tanque", type: "tank", x: 0, y: 0, w: 4, h: 6, props: { label: "Tanque 1" }, bindings: { level: "t1" } },
    { id: "motor", type: "motor", x: 4, y: 0, w: 4, h: 3, props: { label: "Motor 1" }, bindings: { running: "t2" } },
    { id: "oculto", type: "text", x: 8, y: 0, w: 4, h: 1, props: { text: "Solo en marcha" }, visibility: { tag: "t2", equals: true } },
  ],
};
const screenRow = {
  id: "s1", code: "TQ-01", name: "Tanques", description: null, row_version: 3, updated_at: "",
  draft: null, published: { number: 1, state: "published", widgets: 3 },
};
const value = (tag_id: string, v: unknown, quality = "good") => ({
  tag_id, tag_code: tag_id, tag_name: tag_id, device_code: "SIM", unit: tag_id === "t1" ? "%" : null, value: v, quality,
  reason: null, source_ts: null, received_ts: null, age_ms: 100, sequence: 1,
});

beforeEach(() => {
  FakeSource.last = null;
  vi.stubGlobal("EventSource", FakeSource);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.pushState({}, "", "/");
});

describe("HMI configurable", () => {
  it("el modo operador anima la pantalla publicada y avisa al desconectarse", async () => {
    window.history.pushState({}, "", "/operacion?pantalla=s1");
    mockFetch({
      "/auth/me": viewer,
      "/screens/s1/published": { id: "s1", code: "TQ-01", name: "Tanques", version: { number: 1, state: "published", layout } },
      "/screens": { count: 1, results: [screenRow] },
    });
    render(<App />);
    expect(await screen.findByText("Tanque 1")).toBeTruthy();
    expect((await connected()).url).toContain("/live?tags=t1%2Ct2");
    FakeSource.last!.emit("open");
    FakeSource.last!.emit("values", [value("t1", 72.25), value("t2", true)]);
    FakeSource.last!.emit("alarms", snapshot);
    expect(screen.getByText("72,3 %")).toBeTruthy();
    expect(screen.getByText("En marcha")).toBeTruthy();
    expect(screen.getByText("Solo en marcha")).toBeTruthy(); // visible: el tag sí/no está activo
    expect(screen.getByRole("button", { name: /1 activas · 1 sin reconocer/ })).toBeTruthy();
    expect(screen.queryByText(/Desconectado/)).toBeNull();
    FakeSource.last!.emit("values", [value("t2", false)]);
    expect(screen.queryByText("Solo en marcha")).toBeNull();
    FakeSource.last!.emit("error");
    expect(screen.getByRole("alert").textContent).toMatch(/Desconectado del nodo/);
    expect(screen.getAllByText("Viejo").length).toBeGreaterThan(0);
  });

  it("Supervisor reconoce con comentario obligatorio; Consulta no ve el botón", async () => {
    window.history.pushState({}, "", "/alarmas");
    const calls = mockFetch({ "/auth/me": supervisor, "/alarms/r1/acknowledge": { ...alarm, state: "active_ack" } });
    render(<App />);
    await screen.findByText("Alarmas del nodo. Reconocer deja constancia con tu comentario; la alarma sigue hasta que el proceso vuelve a normal.");
    (await connected()).emit("open");
    FakeSource.last!.emit("alarms", snapshot);
    expect(screen.getByText("Crítica")).toBeTruthy(); // severidad con texto, no solo color
    fireEvent.click(screen.getByRole("button", { name: "Reconocer" }));
    const dialog = screen.getByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Reconocer" }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(within(dialog).getByLabelText("Comentario"), { target: { value: "Revisado en campo" } });
    fireEvent.click(confirm);
    await vi.waitFor(() => expect(calls.some((c) => c.url.endsWith("/alarms/r1/acknowledge"))).toBe(true));
    const ack = calls.find((c) => c.url.endsWith("/alarms/r1/acknowledge"))!;
    expect(JSON.parse(String(ack.init?.body))).toEqual({ comment: "Revisado en campo" });
    cleanup();
    FakeSource.last = null;
    mockFetch({ "/auth/me": viewer });
    render(<App />);
    await screen.findByRole("tab", { name: "Activas" });
    (await connected()).emit("alarms", snapshot);
    expect(screen.getByText("Nivel muy alto")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Reconocer" })).toBeNull();
  });

  it("el editor marca el widget con error y no publica un layout inválido", async () => {
    window.history.pushState({}, "", "/pantallas?editar=s1");
    const draft = { number: 2, state: "draft", based_on: 1, created_at: "", created_by: "ingenieria", published_at: null, published_by: null, retired_at: null, layout };
    const full = { ...screenRow, draft, published: { ...draft, number: 1, state: "published", layout }, versions: [draft] };
    const catalog = {
      columns: 24, max_rows: 60, max_widgets: 200, tones: ["neutral", "success"], pictograms: ["silo"],
      results: [
        { type: "tank", label: "Tanque", min_size: { w: 3, h: 4 }, bindings: { level: { types: ["float", "int"], required: true, multiple: null } }, props: { label: { kind: "text", max: 60 } } },
        { type: "motor", label: "Motor", min_size: { w: 3, h: 3 }, bindings: { running: { types: ["bool"], required: true, multiple: null } }, props: { label: { kind: "text", max: 60 } } },
        { type: "text", label: "Texto", min_size: { w: 2, h: 1 }, bindings: {}, props: { text: { kind: "text", max: 200, required: true } } },
      ],
    };
    mockFetch({
      "/auth/me": engineer,
      "/widget-types": catalog,
      "/screens/validate": { valid: false, errors: { "widgets.1.bindings.running": ["El tag es float; este enlace acepta bool."] } },
      "/screens/s1": full,
      "/tags": { count: 0, page: 1, page_size: 50, results: [] },
    });
    render(<App />);
    const motor = await screen.findByRole("button", { name: /Motor motor, columna 5, fila 1/ });
    fireEvent.click(screen.getByRole("button", { name: "Validar" }));
    expect(await screen.findByText("Revisa los widgets marcados.")).toBeTruthy();
    expect(motor.className).toContain("ring-danger");
    // Mover con el teclado cambia la columna (y deja el borrador pendiente de guardar).
    fireEvent.keyDown(motor, { key: "ArrowRight" });
    expect(await screen.findByRole("button", { name: /Motor motor, columna 6, fila 1/ })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Guardar borrador" }) as HTMLButtonElement).disabled).toBe(false);
  });
});
