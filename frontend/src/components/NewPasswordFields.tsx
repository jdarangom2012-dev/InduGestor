import { Check, Circle } from "lucide-react";
import { TextInput } from "./form/Form";

export const passwordRules = [
  { label: "Al menos 12 caracteres", test: (p: string) => p.length >= 12 },
  { label: "No solo números", test: (p: string) => p.length > 0 && !/^\d+$/.test(p) },
  { label: "Las dos contraseñas coinciden", test: (p: string, c?: string) => p.length > 0 && p === c },
];
export const passwordValid = (p: string, c: string) => passwordRules.every((r) => r.test(p, c));

/** Contraseña nueva + confirmación, con la política visible mientras se escribe. */
export function NewPasswordFields({ value, confirm, onChange, onConfirm, serverErrors = [] }: {
  value: string; confirm: string; onChange: (v: string) => void; onConfirm: (v: string) => void; serverErrors?: string[];
}) {
  return (
    <div className="space-y-5">
      <div>
        <label htmlFor="new-password" className="mb-1.5 block text-sm font-medium text-fg">Contraseña nueva</label>
        <TextInput id="new-password" type="password" autoComplete="new-password" value={value} onChange={(e) => onChange(e.target.value)} aria-describedby="password-rules" invalid={serverErrors.length > 0} />
      </div>
      <div>
        <label htmlFor="confirm-password" className="mb-1.5 block text-sm font-medium text-fg">Repite la contraseña</label>
        <TextInput id="confirm-password" type="password" autoComplete="new-password" value={confirm} onChange={(e) => onConfirm(e.target.value)} aria-describedby="password-rules" />
      </div>
      <ul id="password-rules" className="space-y-1.5 text-xs">
        {passwordRules.map((rule) => {
          const ok = rule.test(value, confirm);
          return (
            <li key={rule.label} className={`flex items-center gap-2 ${ok ? "text-success" : "text-muted"}`}>
              {ok ? <Check size={14} aria-hidden="true" /> : <Circle size={14} aria-hidden="true" />}
              {rule.label}<span className="sr-only">{ok ? ": cumple" : ": pendiente"}</span>
            </li>
          );
        })}
        {serverErrors.map((e) => <li key={e} className="font-medium text-danger">{e}</li>)}
      </ul>
    </div>
  );
}
