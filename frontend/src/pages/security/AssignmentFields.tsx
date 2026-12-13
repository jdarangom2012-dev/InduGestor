import { Field, Select, TextInput } from "../../components/form/Form";
import type { Role } from "../../api/security";
import type { CompanyOption, PlantOption } from "../../api/organization";

/** Valor de formulario de una asignación: alcance codificado como `company:<id>` o `plant:<id>`. */
export type AssignmentDraft = { role: string; scope: string; valid_from: string; valid_until: string };
export const emptyDraft = (scope = ""): AssignmentDraft => ({ role: "", scope, valid_from: "", valid_until: "" });

export function draftToInput(draft: AssignmentDraft) {
  const [kind, id] = draft.scope.split(":");
  return {
    role: draft.role,
    company: kind === "company" ? id : null,
    plant: kind === "plant" ? id : null,
    valid_from: draft.valid_from ? new Date(draft.valid_from).toISOString() : null,
    valid_until: draft.valid_until ? new Date(draft.valid_until).toISOString() : null,
  };
}

/** Errores de cliente (el servidor valida de nuevo alcance, escalamiento y vigencia). */
export function validateDraft(draft: AssignmentDraft): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!draft.role) errors.role = "Elige un rol.";
  if (!draft.scope) errors.scope = "Elige el alcance.";
  if (draft.valid_from && draft.valid_until && new Date(draft.valid_until) <= new Date(draft.valid_from))
    errors.valid_until = "El fin debe ser posterior al inicio.";
  return errors;
}

type Props = {
  draft: AssignmentDraft;
  onChange: (draft: AssignmentDraft) => void;
  roles: Role[];
  companies: CompanyOption[];
  plants: PlantOption[];
  errors?: Record<string, string | undefined>;
};

/** Rol, alcance (empresa completa o una planta) y vigencia. */
export function AssignmentFields({ draft, onChange, roles, companies, plants, errors = {} }: Props) {
  const set = (key: keyof AssignmentDraft) => (value: string) => onChange({ ...draft, [key]: value });
  return (
    <>
      <Field label="Rol" span={3} required error={errors.role}>
        {({ id, describedBy, invalid }) => (
          <Select id={id} value={draft.role} onChange={(e) => set("role")(e.target.value)} invalid={invalid} aria-describedby={describedBy} aria-required>
            <option value="">Selecciona…</option>
            {roles.filter((role) => role.is_active).map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
          </Select>
        )}
      </Field>
      <Field label="Alcance" span={3} required error={errors.scope ?? errors.company ?? errors.plant} hint="Toda la empresa solo lo asigna un administrador corporativo.">
        {({ id, describedBy, invalid }) => (
          <Select id={id} value={draft.scope} onChange={(e) => set("scope")(e.target.value)} invalid={invalid} aria-describedby={describedBy} aria-required>
            <option value="">Selecciona…</option>
            {companies.map((company) => (
              <optgroup key={company.id} label={company.name}>
                <option value={`company:${company.id}`}>{company.name} (toda la empresa)</option>
                {plants.filter((plant) => plant.company === company.id).map((plant) => (
                  <option key={plant.id} value={`plant:${plant.id}`}>{plant.name}</option>
                ))}
              </optgroup>
            ))}
          </Select>
        )}
      </Field>
      <Field label="Vigente desde" span={3} error={errors.valid_from} hint="Vacío: desde ahora.">
        {({ id, describedBy, invalid }) => <TextInput id={id} type="datetime-local" value={draft.valid_from} onChange={(e) => set("valid_from")(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
      </Field>
      <Field label="Vigente hasta" span={3} error={errors.valid_until} hint="Vacío: sin vencimiento.">
        {({ id, describedBy, invalid }) => <TextInput id={id} type="datetime-local" value={draft.valid_until} onChange={(e) => set("valid_until")(e.target.value)} invalid={invalid} aria-describedby={describedBy} />}
      </Field>
    </>
  );
}
