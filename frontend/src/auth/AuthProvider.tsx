import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, api } from "../api/client";

export type User = {
  id: number;
  username: string;
  email: string;
  display_name: string;
  initials: string;
  roles: string[];
  is_staff: boolean;
  must_change_password: boolean;
  last_login: string | null;
};

type Status = "loading" | "anonymous" | "authenticated" | "offline";

type AuthContextValue = {
  status: Status;
  user: User | null;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
  setUser: (user: User) => void;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [user, setUserState] = useState<User | null>(null);

  const setUser = useCallback((value: User) => {
    setUserState(value);
    setStatus("authenticated");
  }, []);

  const refresh = useCallback(async () => {
    try {
      setUser(await api<User>("/auth/me/"));
    } catch (error) {
      setUserState(null);
      // Sin respuesta o error del servidor (5xx): no se sabe si hay sesión; se ofrece reintentar.
      setStatus(error instanceof ApiError && (error.status === 0 || error.status >= 500) ? "offline" : "anonymous");
    }
  }, [setUser]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const login = useCallback(
    async (username: string, password: string) => {
      setUser(await api<User>("/auth/login/", { method: "POST", body: { username, password } }));
      if (!window.location.hash || /^#\/(login|recuperar|restablecer)/.test(window.location.hash)) window.location.hash = "#/";
    },
    [setUser],
  );

  const logout = useCallback(async () => {
    try {
      await api("/auth/logout/", { method: "POST" });
    } finally {
      setUserState(null);
      setStatus("anonymous");
      window.location.hash = "#/login";
    }
  }, []);

  const value = useMemo(() => ({ status, user, login, logout, refresh, setUser }), [status, user, login, logout, refresh, setUser]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth debe usarse dentro de AuthProvider");
  return context;
}
