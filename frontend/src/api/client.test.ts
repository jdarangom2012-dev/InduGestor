import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, SESSION_EXPIRED_EVENT, api, toApiError } from "./client";

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("toApiError", () => {
  it("lee el formato estándar code/message/fields/correlation_id", () => {
    const error = toApiError(400, { code: "validation_error", message: "Revisa los datos enviados.", fields: { email: ["Obligatorio."] }, correlation_id: "abc12345" }, null);
    expect(error).toMatchObject({ status: 400, code: "validation_error", message: "Revisa los datos enviados.", fields: { email: ["Obligatorio."] }, correlationId: "abc12345" });
  });

  it("usa un mensaje por defecto y el X-Request-ID si el cuerpo no es del API (p. ej. un proxy)", () => {
    const error = toApiError(502, "<html>Bad gateway</html>", "req-0001");
    expect(error.message).toBe("El servidor tuvo un problema. Inténtalo más tarde.");
    expect(error.fields).toEqual({});
    expect(error.correlationId).toBe("req-0001");
  });
});

describe("api", () => {
  it("un 401 de la API avisa que la sesión terminó, pero no el de /auth/ (evita el bucle de /auth/me/)", async () => {
    const listener = vi.fn();
    window.addEventListener(SESSION_EXPIRED_EVENT, listener);
    vi.stubGlobal("fetch", vi.fn().mockImplementation(() => Promise.resolve(json(401, { code: "not_authenticated", message: "Sin sesión.", fields: {}, correlation_id: "x" }))));
    await expect(api("/auth/me/")).rejects.toMatchObject({ status: 401 });
    expect(listener).not.toHaveBeenCalled();
    await expect(api("/companies/")).rejects.toMatchObject({ status: 401 });
    expect(listener).toHaveBeenCalledTimes(1);
    window.removeEventListener(SESSION_EXPIRED_EVENT, listener);
  });

  it("devuelve el JSON en respuestas correctas", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(200, { ok: true })));
    await expect(api("/x/")).resolves.toEqual({ ok: true });
  });

  it("lanza ApiError con el formato estándar en errores del servidor", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(429, { code: "locked", message: "Demasiados intentos.", fields: {}, correlation_id: "c-1234567" })));
    const error = await api("/auth/login/").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 429, code: "locked", message: "Demasiados intentos.", correlationId: "c-1234567" });
  });

  it("convierte un fallo de red en status 0", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api("/x/")).rejects.toMatchObject({ status: 0, code: "network" });
  });

  it("aborta la solicitud cuando se agota el tiempo", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn((_url: string, init: RequestInit) => new Promise<Response>((_resolve, reject) => {
      init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    }));
    vi.stubGlobal("fetch", fetchMock);
    const pending = api("/lento/", { timeoutMs: 1000 }).catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(1000);
    expect(await pending).toMatchObject({ status: 0, code: "network" });
  });
});
