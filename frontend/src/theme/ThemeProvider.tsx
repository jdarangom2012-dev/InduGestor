import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { applyTheme, readPreference, savePreference, watchSystemTheme, type ResolvedTheme, type ThemePreference } from "./theme";

type ThemeContextValue = {
  preference: ThemePreference;
  resolved: ResolvedTheme;
  setPreference: (value: ThemePreference) => void;
};

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [preference, setPreferenceState] = useState<ThemePreference>(readPreference);
  const [resolved, setResolved] = useState<ResolvedTheme>(() => applyTheme(readPreference()));

  useEffect(() => {
    setResolved(applyTheme(preference));
    if (preference !== "system") return;
    return watchSystemTheme(() => setResolved(applyTheme("system")));
  }, [preference]);

  const setPreference = useCallback((value: ThemePreference) => {
    savePreference(value);
    setPreferenceState(value);
  }, []);

  const value = useMemo(() => ({ preference, resolved, setPreference }), [preference, resolved, setPreference]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  const context = useContext(ThemeContext);
  if (!context) throw new Error("useTheme debe usarse dentro de ThemeProvider");
  return context;
}
