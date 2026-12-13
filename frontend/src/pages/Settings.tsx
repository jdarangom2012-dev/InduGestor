import { useState, type FormEvent } from "react";
import { CheckCircle2, Monitor, Moon, Sun } from "lucide-react";
import { Button, Field, FormActions, FormSection, Select, Switch, TextInput } from "../components/form/Form";
import { useTheme } from "../theme/ThemeProvider";
import type { ThemePreference } from "../theme/theme";

const themeCards: { value: ThemePreference; label: string; description: string; icon: typeof Sun }[] = [
  { value: "light", label: "Claro", description: "Oficinas y ambientes iluminados.", icon: Sun },
  { value: "dark", label: "Oscuro", description: "Salas de control y poca luz.", icon: Moon },
  { value: "system", label: "Automático", description: "Sigue la configuración del equipo.", icon: Monitor },
];

export function Settings() {
  const { preference, resolved, setPreference } = useTheme();
  const [name, setName] = useState("Juan Administrador");
  const [email, setEmail] = useState("");
  const [density, setDensity] = useState("comoda");
  const [alerts, setAlerts] = useState(true);
  const [sound, setSound] = useState(false);
  const [saved, setSaved] = useState(false);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setSaved(true);
  };

  return (
    <>
      <h1 className="text-2xl font-bold tracking-tight text-heading sm:text-3xl">Configuración</h1>
      <p className="mt-2 text-sm text-muted">Preferencias personales de la interfaz y notificaciones.</p>

      <form onSubmit={submit} className="mt-6 overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
        <FormSection title="Apariencia" description={`Tema actual: ${resolved === "dark" ? "oscuro" : "claro"}. Se guarda en este equipo.`}>
          <fieldset className="col-span-1 sm:col-span-6">
            <legend className="mb-2 text-sm font-medium text-fg">Tema</legend>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              {themeCards.map(({ value, label, description, icon: Icon }) => (
                <label key={value} className={`ig-touch flex cursor-pointer items-start gap-3 rounded-xl border p-4 transition-colors has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-accent ${preference === value ? "border-accent bg-accent-soft" : "border-line-strong hover:bg-subtle"}`}>
                  <input type="radio" name="theme-setting" value={value} checked={preference === value} onChange={() => setPreference(value)} className="mt-1 h-4 w-4 accent-[var(--ig-accent)]" />
                  <span>
                    <span className="flex items-center gap-2 text-sm font-semibold text-heading"><Icon size={16} aria-hidden="true" />{label}</span>
                    <span className="mt-1 block text-xs text-muted">{description}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <Field label="Densidad de tablas" span={3} required>
            {({ id }) => (
              <Select id={id} value={density} onChange={(e) => setDensity(e.target.value)}>
                <option value="comoda">Cómoda</option><option value="compacta">Compacta</option>
              </Select>
            )}
          </Field>
        </FormSection>

        <FormSection title="Perfil" description="Datos visibles para tu equipo.">
          <Field label="Nombre completo" span={3} required>
            {({ id }) => <TextInput id={id} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} required />}
          </Field>
          <Field label="Correo" span={3} hint="Para alertas y recuperación de acceso.">
            {({ id, describedBy }) => <TextInput id={id} type="email" autoComplete="email" inputMode="email" value={email} onChange={(e) => setEmail(e.target.value)} aria-describedby={describedBy} placeholder="nombre@empresa.com" />}
          </Field>
        </FormSection>

        <FormSection title="Notificaciones" description="Cómo te avisamos de eventos de planta.">
          <Switch label="Alertas de paros y calidad" description="Muestra un aviso cuando una línea se detiene o un lote se rechaza." checked={alerts} onChange={setAlerts} />
          <Switch label="Sonido en alarmas prioritarias" description="Recomendado solo en terminales de planta." checked={sound} onChange={setSound} />
        </FormSection>

        <FormActions>
          {saved && <p className="flex items-center gap-2 text-sm font-medium text-success sm:mr-auto" role="status"><CheckCircle2 size={17} aria-hidden="true" />Preferencias guardadas.</p>}
          <Button type="submit">Guardar cambios</Button>
        </FormActions>
      </form>
    </>
  );
}
