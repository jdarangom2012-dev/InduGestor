export type ThemePreference = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "indugestor.theme";
const media = () => window.matchMedia("(prefers-color-scheme: dark)");

export function readPreference(): ThemePreference {
  try {
    const value = localStorage.getItem(THEME_STORAGE_KEY);
    if (value === "light" || value === "dark" || value === "system") return value;
  } catch {
    /* almacenamiento bloqueado: se usa el modo automático */
  }
  return "system";
}

export function resolveTheme(preference: ThemePreference): ResolvedTheme {
  if (preference === "system") return media().matches ? "dark" : "light";
  return preference;
}

export function applyTheme(preference: ThemePreference): ResolvedTheme {
  const resolved = resolveTheme(preference);
  const root = document.documentElement;
  root.dataset.theme = resolved;
  root.dataset.themePreference = preference;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", resolved === "dark" ? "#04161a" : "#082f38");
  return resolved;
}

export function savePreference(preference: ThemePreference) {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, preference);
  } catch {
    /* sin persistencia disponible */
  }
}

export function watchSystemTheme(callback: () => void) {
  const query = media();
  query.addEventListener("change", callback);
  return () => query.removeEventListener("change", callback);
}
