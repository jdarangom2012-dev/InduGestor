/** Cliente HTTP de la API de Django: sesión por cookie + token CSRF en cabecera. */

const BASE = (import.meta.env.VITE_API_URL ?? "/api/v1").replace(/\/$/, "");

export const API_BASE = BASE;
const REQUEST_TIMEOUT_MS = 15_000;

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

/** Formato estándar de error de la API v1 (ver docs/openapi/openapi-v1.yaml). */
type ErrorBody = {
  code?: string;
  message?: string;
  fields?: Record<string, string[]>;
  correlation_id?: string;
  /** Formato anterior, aún usado por algunas respuestas de /auth/. */
  detail?: string;
} & Record<string, unknown>;

function readCookie(name: string) {
  return document.cookie.split("; ").find((row) => row.startsWith(`${name}=`))?.split("=")[1];
}

async function ensureCsrf() {
  if (!readCookie("csrftoken")) await fetch(`${BASE}/auth/csrf/`, { credentials: "include" });
  return readCookie("csrftoken") ?? "";
}

export async function api<T>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    headers["X-CSRFToken"] = await ensureCsrf();
  }
  let response: Response;
  // Sin respuesta en REQUEST_TIMEOUT_MS se trata como servidor no disponible (evita esperas infinitas).
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      headers,
      credentials: "include",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: controller.signal,
    });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor. Revisa la red e inténtalo de nuevo.", "network");
  } finally {
    window.clearTimeout(timer);
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const { detail, code, message: apiMessage, fields: apiFields, correlation_id, ...rest } = data as ErrorBody;
    const legacyFields = Object.fromEntries(Object.entries(rest).filter(([, v]) => Array.isArray(v))) as Record<string, string[]>;
    const fields = apiFields ?? legacyFields;
    const message =
      apiMessage ??
      detail ??
      (response.status === 403 ? "Tu sesión no es válida. Vuelve a iniciar sesión." : response.status >= 500 ? "El servidor tuvo un problema. Inténtalo más tarde." : "Revisa los datos e inténtalo de nuevo.");
    throw new ApiError(response.status, message, code, fields, correlation_id ?? response.headers.get("X-Request-ID") ?? undefined);
  }
  return data as T;
}
