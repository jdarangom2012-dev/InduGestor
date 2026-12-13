import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { API_BASE } from "../api/client";

/**
 * Estado de la conexión con Django, consultado solo a través de la API v1
 * (React nunca accede a PostgreSQL ni a un PLC).
 *
 * - checking: primera verificación en curso (cargando).
 * - connected: /health/ responde y PostgreSQL está disponible (o /ready/ no es accesible desde aquí).
 * - disconnected: Django no respondió (red caída, servidor detenido, proxy sin destino o tiempo agotado).
 * - error: el servidor respondió con error o informó que PostgreSQL no está disponible.
 */
export type ConnectionState = "checking" | "connected" | "disconnected" | "error";

export type BackendMeta = {
  service: string;
  version: string;
  api_version: string;
  environment: string;
  time_zone: string;
  build: string;
};

export type Readiness = "ready" | "unavailable" | "restricted" | "unknown";

type BackendStatus = {
  state: ConnectionState;
  readiness: Readiness;
  meta: BackendMeta | null;
  /** Última verificación terminada (éxito o fallo). */
  checkedAt: Date | null;
  /** Última vez que el servidor respondió correctamente. */
  lastOkAt: Date | null;
  correlationId: string | null;
  checking: boolean;
  check: () => Promise<void>;
};

const POLL_MS = 30_000;
const TIMEOUT_MS = 5_000;

const BackendStatusContext = createContext<BackendStatus | null>(null);

async function getJson(path: string): Promise<{ status: number; body: unknown; correlationId: string | null }> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const response = await fetch(`${API_BASE}${path}`, { headers: { Accept: "application/json" }, cache: "no-store", signal: controller.signal });
    const body: unknown = await response.json().catch(() => null);
    return { status: response.status, body, correlationId: response.headers.get("X-Request-ID") };
  } finally {
    window.clearTimeout(timer);
  }
}

export function BackendStatusProvider({ children, pollMs = POLL_MS }: { children: ReactNode; pollMs?: number }) {
  const [state, setState] = useState<ConnectionState>("checking");
  const [readiness, setReadiness] = useState<Readiness>("unknown");
  const [meta, setMeta] = useState<BackendMeta | null>(null);
  const [checkedAt, setCheckedAt] = useState<Date | null>(null);
  const [lastOkAt, setLastOkAt] = useState<Date | null>(null);
  const [correlationId, setCorrelationId] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const inFlight = useRef(false);

  const check = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    setChecking(true);
    try {
      const health = await getJson("/health/");
      setCorrelationId(health.correlationId);
      // Sin X-Request-ID la respuesta no viene de Django (p. ej. el proxy no lo alcanza).
      if (!health.correlationId) {
        setState("disconnected");
        setReadiness("unknown");
        return;
      }
      if (health.status !== 200) {
        setState("error");
        return;
      }
      const ready = await getJson("/ready/");
      const nextReadiness: Readiness = ready.status === 200 ? "ready" : ready.status === 503 ? "unavailable" : ready.status === 403 ? "restricted" : "unknown";
      setReadiness(nextReadiness);
      setState(nextReadiness === "unavailable" ? "error" : "connected");
      if (nextReadiness !== "unavailable") setLastOkAt(new Date());
      const metaResponse = await getJson("/meta/");
      setMeta(metaResponse.status === 200 ? (metaResponse.body as BackendMeta) : null);
    } catch {
      setState("disconnected");
      setReadiness("unknown");
    } finally {
      setCheckedAt(new Date());
      setChecking(false);
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    void check();
    const id = window.setInterval(() => void check(), pollMs);
    const onOnline = () => void check();
    const onVisible = () => document.visibilityState === "visible" && void check();
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOnline);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(id);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOnline);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [check, pollMs]);

  const value = useMemo(
    () => ({ state, readiness, meta, checkedAt, lastOkAt, correlationId, checking, check }),
    [state, readiness, meta, checkedAt, lastOkAt, correlationId, checking, check],
  );
  return <BackendStatusContext.Provider value={value}>{children}</BackendStatusContext.Provider>;
}

export function useBackendStatus() {
  const context = useContext(BackendStatusContext);
  if (!context) throw new Error("useBackendStatus debe usarse dentro de BackendStatusProvider");
  return context;
}
