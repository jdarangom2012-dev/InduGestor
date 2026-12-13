import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, api } from "../api/client";
import type { OrgContextData } from "../api/organization";

type OrgContextValue = OrgContextData & {
  status: "loading" | "ready" | "error";
  error: ApiError | null;
  /** Aumenta con cada cambio de contexto: las consultas que dependen de él se repiten. */
  version: number;
  saving: boolean;
  select: (company: string, plant: string | null) => Promise<void>;
  can: (permission: string) => boolean;
  refresh: () => Promise<void>;
};

const empty: OrgContextData = { company: null, plant: null, companies: [], plants: [], permissions: [] };
const OrgContext = createContext<OrgContextValue | null>(null);

/** Empresa y planta activas del usuario (GET/PUT /api/v1/me/context/). */
export function OrgContextProvider({ children }: { children: ReactNode }) {
  const [data, setData] = useState<OrgContextData>(empty);
  const [status, setStatus] = useState<OrgContextValue["status"]>("loading");
  const [error, setError] = useState<ApiError | null>(null);
  const [version, setVersion] = useState(0);
  const [saving, setSaving] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setData(await api<OrgContextData>("/me/context/"));
      setStatus("ready");
      setError(null);
      setVersion((value) => value + 1);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason : null);
      setStatus("error");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const select = useCallback(async (company: string, plant: string | null) => {
    setSaving(true);
    try {
      setData(await api<OrgContextData>("/me/context/", { method: "PUT", body: { company, plant } }));
      setVersion((value) => value + 1);
    } finally {
      setSaving(false);
    }
  }, []);

  const can = useCallback((permission: string) => data.permissions.includes(permission), [data.permissions]);

  const value = useMemo(
    () => ({ ...data, status, error, version, saving, select, can, refresh }),
    [data, status, error, version, saving, select, can, refresh],
  );
  return <OrgContext.Provider value={value}>{children}</OrgContext.Provider>;
}

export function useOrgContext() {
  const context = useContext(OrgContext);
  if (!context) throw new Error("useOrgContext debe usarse dentro de OrgContextProvider");
  return context;
}
