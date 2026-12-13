/** Cliente HTTP de la API de Django: sesión por cookie + token CSRF en cabecera. */

const BASE = (import.meta.env.VITE_API_URL ?? "/api/v1").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
    public fields: Record<string, string[]> = {},
  ) {
    super(message);
  }
}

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
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      headers,
      credentials: "include",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor. Revisa la red e inténtalo de nuevo.", "network");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const { detail, code, ...rest } = data as { detail?: string; code?: string } & Record<string, unknown>;
    const fields = Object.fromEntries(Object.entries(rest).filter(([, v]) => Array.isArray(v))) as Record<string, string[]>;
    const message =
      detail ??
      (response.status === 403 ? "Tu sesión no es válida. Vuelve a iniciar sesión." : response.status >= 500 ? "El servidor tuvo un problema. Inténtalo más tarde." : "Revisa los datos e inténtalo de nuevo.");
    throw new ApiError(response.status, message, code, fields);
  }
  return data as T;
}
