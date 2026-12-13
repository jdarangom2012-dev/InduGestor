import { Monitor, Moon, Sun } from "lucide-react";
import { useTheme } from "../theme/ThemeProvider";
import type { ThemePreference } from "../theme/theme";

const options: { value: ThemePreference; label: string; icon: typeof Sun }[] = [
  { value: "light", label: "Claro", icon: Sun },
  { value: "dark", label: "Oscuro", icon: Moon },
  { value: "system", label: "Automático", icon: Monitor },
];

/** Selector segmentado de tema. `compact` oculta las etiquetas (se conservan para lectores de pantalla). */
export function ThemeSwitcher({ compact = false }: { compact?: boolean }) {
  const { preference, setPreference } = useTheme();
  return (
    <fieldset className="min-w-0">
      <legend className="sr-only">Tema de la interfaz</legend>
      <div className={`inline-flex rounded-xl border border-line bg-subtle p-1 ${compact ? "" : "w-full sm:w-auto"}`}>
        {options.map(({ value, label, icon: Icon }) => {
          const active = preference === value;
          return (
            <label
              key={value}
              title={label}
              className={`ig-touch flex min-h-9 flex-1 cursor-pointer items-center justify-center gap-2 rounded-lg px-3 text-sm font-medium transition-colors has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-accent ${
                active ? "bg-card text-heading shadow-sm" : "text-muted hover:text-fg"
              }`}
            >
              <input type="radio" name="theme" value={value} checked={active} onChange={() => setPreference(value)} className="sr-only" />
              <Icon size={17} aria-hidden="true" />
              <span className={compact ? "sr-only" : ""}>{label}</span>
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}
