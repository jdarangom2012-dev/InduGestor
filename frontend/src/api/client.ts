/** Cliente HTTP de la API de Django: sesión por cookie + token CSRF en cabecera. */

const BASE = (import.meta.env.VITE_API_URL ?? "/api/v1").replace(/\/$/, "");

export const API_BASE = BASE;
/** Sin respuesta en este tiempo, la solicitud se trata como servidor no disponible. */
export const REQUEST_TIMEOUT_MS = 15_000;

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
    public fields: Record<string, string[]> = {},
    public correlationId?: string,
  ) {
    super(message);
  }
}

/** Formato único de error de la API v1 (ver docs/openapi/openapi-v1.yaml). */
export type ErrorBody = {
  code: string;
  message: string;
  fields: Record<string, string[]>;
  correlation_id: string;
};

const fallbackMessage = (status: number) =>
  status === 401
    ? "Tu sesión terminó. Vuelve a iniciar sesión."
    : status === 403
    ? "No tienes permiso para realizar esta acción."
    : status >= 500
      ? "El servidor tuvo un problema. Inténtalo más tarde."
      : "Revisa los datos e inténtalo de nuevo.";

/** Convierte una respuesta de error en ApiError. Tolera cuerpos vacíos o no JSON (p. ej. de un proxy). */
export function toApiError(status: number, body: unknown, requestId: string | null): ApiError {
  const data = (body && typeof body === "object" ? body : {}) as Partial<ErrorBody>;
  const fields = data.fields && typeof data.fields === "object" ? data.fields : {};
  return new ApiError(status, data.message ?? fallbackMessage(status), data.code, fields, data.correlation_id ?? requestId ?? undefined);
}

/** Se emite cuando la API responde 401 (sin sesión): la interfaz vuelve a verificar la sesión. */
export const SESSION_EXPIRED_EVENT = "indugestor:session-expired";

export const NETWORK_ERROR_MESSAGE = "No se pudo conectar con el servidor. Revisa la red e inténtalo de nuevo.";

function readCookie(name: string) {
  return document.cookie.split("; ").find((row) => row.startsWith(`${name}=`))?.split("=")[1];
}

async function ensureCsrf() {
  if (!readCookie("csrftoken")) await fetch(`${BASE}/auth/csrf/`, { credentials: "include" });
  return readCookie("csrftoken") ?? "";
}

export async function api<T>(
  path: string,
  options: { method?: string; body?: unknown; timeoutMs?: number; signal?: AbortSignal; headers?: Record<string, string> } = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    headers["X-CSRFToken"] = await ensureCsrf();
  }
  let response: Response;
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), options.timeoutMs ?? REQUEST_TIMEOUT_MS);
  const cancel = () => controller.abort();
  options.signal?.addEventListener("abort", cancel);
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      headers,
      credentials: "include",
      // Datos operativos: sin caché HTTP del navegador (evita esperas entre consultas idénticas simultáneas).
      cache: "no-store",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: controller.signal,
    });
  } catch {
    if (options.signal?.aborted) throw new ApiError(0, "Consulta cancelada.", "aborted");
    throw new ApiError(0, NETWORK_ERROR_MESSAGE, "network");
  } finally {
    window.clearTimeout(timer);
    options.signal?.removeEventListener("abort", cancel);
  }
  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => ({}));
  // Las rutas de acceso (/auth/) responden 401 sin sesión por diseño: no se avisa, o la verificación
  // de la sesión (GET /auth/me/) se volvería a pedir en bucle.
  if (response.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  if (!response.ok) throw toApiError(response.status, data, response.headers.get("X-Request-ID"));
  return data as T;
}
