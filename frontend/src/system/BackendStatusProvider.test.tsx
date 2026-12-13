import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BackendStatusProvider, useBackendStatus } from "./BackendStatusProvider";

type Reply = { status: number; body?: unknown; requestId?: string | null } | "network" | "hang";

const META = { service: "indugestor-mes", version: "0.1.0", api_version: "v1", environment: "test", time_zone: "America/Bogota", build: "abc1234" };

/** Simula la API: una respuesta por ruta (health, ready, meta). */
function mockApi(replies: Record<"health" | "ready" | "meta", Reply>) {
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    const key = (Object.keys(replies) as (keyof typeof replies)[]).find((name) => url.includes(`/${name}/`))!;
    const reply = replies[key];
    if (reply === "network") return Promise.reject(new TypeError("Failed to fetch"));
    if (reply === "hang") {
      return new Promise<Response>((_resolve, reject) => init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))));
    }
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (reply.requestId !== null) headers["X-Request-ID"] = reply.requestId ?? "req-12345678";
    return Promise.resolve(new Response(JSON.stringify(reply.body ?? {}), { status: reply.status, headers }));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function Probe() {
  const { state, readiness, meta, check } = useBackendStatus();
  return (
    <div>
      <span data-testid="state">{state}</span>
      <span data-testid="readiness">{readiness}</span>
      <span data-testid="build">{meta?.build ?? "sin-meta"}</span>
      <button onClick={() => void check()}>verificar</button>
    </div>
  );
}

const renderProbe = () => render(<BackendStatusProvider pollMs={60_000}><Probe /></BackendStatusProvider>);
const text = (id: string) => screen.getByTestId(id).textContent;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("BackendStatusProvider", () => {
  it("empieza verificando y pasa a conectado con PostgreSQL disponible", async () => {
    mockApi({ health: { status: 200 }, ready: { status: 200 }, meta: { status: 200, body: META } });
    renderProbe();
    expect(text("state")).toBe("checking");
    await waitFor(() => expect(text("state")).toBe("connected"));
    expect(text("readiness")).toBe("ready");
    await waitFor(() => expect(text("build")).toBe("abc1234"));
  });

  it("con ready y meta restringidos (403) sigue conectado y sin metadatos", async () => {
    mockApi({ health: { status: 200 }, ready: { status: 403 }, meta: { status: 403 } });
    renderProbe();
    await waitFor(() => expect(text("readiness")).toBe("restricted"));
    expect(text("state")).toBe("connected");
    expect(text("build")).toBe("sin-meta");
  });

  it("si PostgreSQL no está disponible (503) el estado es error", async () => {
    mockApi({ health: { status: 200 }, ready: { status: 503 }, meta: { status: 200, body: META } });
    renderProbe();
    await waitFor(() => expect(text("state")).toBe("error"));
    expect(text("readiness")).toBe("unavailable");
  });

  it("sin respuesta de red el estado es desconectado", async () => {
    mockApi({ health: "network", ready: "network", meta: "network" });
    renderProbe();
    await waitFor(() => expect(text("state")).toBe("disconnected"));
  });

  it("una respuesta sin X-Request-ID (proxy sin backend) cuenta como desconectado", async () => {
    mockApi({ health: { status: 500, requestId: null }, ready: { status: 500 }, meta: { status: 500 } });
    renderProbe();
    await waitFor(() => expect(text("state")).toBe("disconnected"));
  });

  it("si el servidor no responde a tiempo queda desconectado", async () => {
    vi.useFakeTimers();
    mockApi({ health: "hang", ready: "hang", meta: "hang" });
    renderProbe();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });
    expect(text("state")).toBe("disconnected");
  });

  it("se recupera al verificar de nuevo cuando el servidor vuelve", async () => {
    mockApi({ health: "network", ready: "network", meta: "network" });
    renderProbe();
    await waitFor(() => expect(text("state")).toBe("disconnected"));
    mockApi({ health: { status: 200 }, ready: { status: 200 }, meta: { status: 200, body: META } });
    act(() => screen.getByText("verificar").click());
    await waitFor(() => expect(text("state")).toBe("connected"));
  });
});
