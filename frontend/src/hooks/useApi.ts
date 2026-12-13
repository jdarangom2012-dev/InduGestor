import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api/client";

export type ApiState<T> = {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
};

/**
 * Consulta GET a la API v1. `path` null no consulta. Cambiar `path` o `version` vuelve a consultar
 * (el contexto organizacional incrementa `version` al cambiar empresa o planta).
 * Una consulta anterior se cancela y su respuesta tardía se descarta.
 */
export function useApi<T>(path: string | null, version = 0): ApiState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(Boolean(path));
  const [tick, setTick] = useState(0);
  const request = useRef(0);

  useEffect(() => {
    if (!path) {
      setLoading(false);
      return;
    }
    const id = ++request.current;
    setLoading(true);
    setError(null);
    const controller = new AbortController();
    api<T>(path, { signal: controller.signal })
      .then((value) => {
        if (id !== request.current) return;
        setData(value);
      })
      .catch((reason: unknown) => {
        if (id !== request.current || controller.signal.aborted) return;
        setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
      })
      .finally(() => {
        if (id === request.current && !controller.signal.aborted) setLoading(false);
      });
    // Una consulta reemplazada (o del componente desmontado) se cancela.
    return () => controller.abort();
  }, [path, version, tick]);

  const reload = useCallback(() => setTick((value) => value + 1), []);
  return { data, error, loading, reload };
}
