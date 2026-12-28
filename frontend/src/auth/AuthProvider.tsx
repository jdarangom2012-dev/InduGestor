import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, SESSION_EXPIRED_EVENT, api } from "../api/client";

export type Capabilities = {
  manage_users: boolean;
  manage_roles: boolean;
  view_audit: boolean;
  export_audit: boolean;
  revoke_sessions: boolean;
  view_organization: boolean;
  // Catálogo (Sprint 03)
  view_catalog: boolean;
  manage_units: boolean;
  manage_categories: boolean;
  manage_materials: boolean;
  manage_products: boolean;
  import_catalog: boolean;
  export_catalog: boolean;
  view_catalog_history: boolean;
  // Recursos industriales (Sprint 04)
  view_resources: boolean;
  manage_equipment_types: boolean;
  manage_equipment: boolean;
  manage_devices: boolean;
  manage_signals: boolean;
  validate_configuration: boolean;
  publish_configuration: boolean;
  view_configuration_history: boolean;
  view_diagnostics: boolean;
  // Recetas (Sprint 05)
  view_recipes: boolean;
  create_recipes: boolean;
  edit_recipe_drafts: boolean;
  submit_recipes: boolean;
  approve_recipes: boolean;
  obsolete_recipes: boolean;
  compare_recipes: boolean;
  manage_recipe_types: boolean;
  manage_recipe_policy: boolean;
  // Órdenes e importación (Sprint 06)
  view_orders: boolean;
  create_orders: boolean;
  edit_orders: boolean;
  release_orders: boolean;
  hold_orders: boolean;
  cancel_orders: boolean;
  reschedule_orders: boolean;
  split_orders: boolean;
  manage_order_sequences: boolean;
  manage_planning: boolean;
  view_imports: boolean;
  upload_imports: boolean;
  confirm_imports: boolean;
  view_import_profiles: boolean;
  manage_import_profiles: boolean;
  approve_import_profiles: boolean;
  manage_code_mappings: boolean;
  manage_import_policy: boolean;
  // Ejecución manual y terminal (Sprint 07)
  view_execution: boolean;
  operate_line: boolean;
  supervise_execution: boolean;
  manage_execution_reasons: boolean;
  manage_execution_policy: boolean;
  // Terceros, inventario operativo y trazabilidad (Sprint 08)
  manage_third_parties: boolean;
  view_inventory: boolean;
  move_inventory: boolean;
  adjust_inventory: boolean;
  manage_inventory_locations: boolean;
  manage_station_types: boolean;
  record_consumption: boolean;
  approve_consumption: boolean;
  view_traceability: boolean;
  // Calidad en proceso y liberación (Sprint 09)
  view_quality: boolean;
  design_quality_plan: boolean;
  approve_quality_plan: boolean;
  inspect_quality: boolean;
  decide_quality: boolean;
  override_quality_block: boolean;
  manage_sequence_rules: boolean;
  record_cleaning: boolean;
  // Paros, calendario y OEE (Sprint 10)
  view_downtime: boolean;
  classify_downtime: boolean;
  correct_downtime: boolean;
  manage_downtime_reasons: boolean;
  manage_calendar: boolean;
  view_oee: boolean;
  recalculate_oee: boolean;
  manage_ideal_rates: boolean;
  // Sincronización edge (Sprint 14)
  view_edge_sync: boolean;
  manage_edge_tokens: boolean;
  resolve_edge_conflicts: boolean;
  // Integraciones ERP, SCADA y archivos (Sprint 15)
  view_integrations: boolean;
  manage_integrations: boolean;
  retry_integration_messages: boolean;
  view_integration_payload: boolean;
  // Tableros, reportes y operación (Sprint 16)
  view_dashboards: boolean;
  run_reports: boolean;
  export_reports: boolean;
  view_operations: boolean;
  manage_operations: boolean;
  // Liberación, diagnóstico y piloto (Sprint 17)
  view_release: boolean;
  manage_release: boolean;
  view_system_diagnostics: boolean;
  view_pilot: boolean;
  record_pilot: boolean;
  approve_pilot: boolean;
};

/** Usuario de la sesión. `id` es el identificador público (UUID); el PK interno no se expone. */
export type User = {
  id: string;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  preferred_language: "es" | "en";
  timezone: string;
  status: "invited" | "active" | "blocked";
  is_superuser: boolean;
  /** Solo para mostrar u ocultar menús; el servidor valida cada acción. */
  capabilities: Capabilities;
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

  // Una respuesta 401 de cualquier pantalla indica que la sesión terminó en el servidor.
  useEffect(() => {
    const onExpired = () => void refresh();
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired);
  }, [refresh]);

  const login = useCallback(
    async (username: string, password: string) => {
      setUser(await api<User>("/auth/login/", { method: "POST", body: { username, password } }));
      if (!window.location.hash || /^#\/(login|recuperar|restablecer|activar)/.test(window.location.hash)) window.location.hash = "#/";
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
