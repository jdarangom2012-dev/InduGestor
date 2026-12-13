import { useMemo, useRef, useState, type FormEvent } from "react";
import { Plus, Trash2 } from "lucide-react";
import { ApiError, api } from "../../api/client";
import type { Area, Catalogs, Master, Page, ShiftBreak, Site } from "../../api/organization";
import { Alert } from "../../components/Alert";
import { Button, Field, FormActions, FormSection, Select, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { countryName, type EntityConfig, type FieldSpec } from "./entities";

type Values = Record<string, unknown>;
type Errors = Record<string, string>;

const CODE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$/;
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

/** Validación en línea; el servidor valida de nuevo y sus mensajes reemplazan a estos. */
export function validate(fields: FieldSpec[], values: Values, catalogs: Catalogs | null): Errors {
  const errors: Errors = {};
  for (const field of fields) {
    const value = values[field.name];
    const text = typeof value === "string" ? value.trim() : value;
    if (field.required && (text === "" || text === null || text === undefined)) {
      errors[field.name] = "Este campo es obligatorio.";
      continue;
    }
    if (typeof text !== "string" || text === "") continue;
    if (field.maxLength && text.length > field.maxLength) errors[field.name] = `Máximo ${field.maxLength} caracteres.`;
    else if (field.name === "code" && !CODE.test(text))
      errors[field.name] = "Usa letras sin tildes, números, punto, guion o guion bajo; empieza por letra o número.";
    else if (field.type === "time" && !TIME.test(text)) errors[field.name] = "Usa el formato HH:MM (24 horas).";
    else if (field.type === "decimal" && !(Number(text) > 0)) errors[field.name] = "Debe ser un número mayor que cero.";
    else if (field.type === "number" && !/^\d+$/.test(text)) errors[field.name] = "Debe ser un número entero mayor o igual a cero.";
    else if (field.type === "timezone" && catalogs && !catalogs.timezones.includes(text))
      errors[field.name] = "Zona horaria desconocida. Elige una de la lista (p. ej. America/Bogota).";
  }
  if (values.nominal_capacity && !String(values.capacity_unit ?? "").trim())
    errors.capacity_unit = errors.capacity_unit ?? "Indica la unidad de la capacidad nominal.";
  if (values.start_time && values.start_time === values.end_time) errors.end_time = "Debe ser distinta de la hora de inicio.";
  if (values.effective_from && values.effective_to && String(values.effective_to) < String(values.effective_from))
    errors.effective_to = "No puede ser anterior a la vigencia inicial.";
  return errors;
}

function initialValues(config: EntityConfig, record: Master | null, defaults: Values): Values {
  const values: Values = {};
  for (const field of config.fields) {
    const raw = record ? (record as unknown as Values)[field.name] : defaults[field.name];
    if (field.type === "breaks") values[field.name] = (raw as ShiftBreak[] | undefined)?.map((item) => ({ ...item })) ?? [];
    else values[field.name] = raw === null || raw === undefined ? "" : String(raw);
  }
  return values;
}

/** Cuerpo de la solicitud: vacíos opcionales como null (fechas, números, padres) o "" (textos). */
function payload(config: EntityConfig, values: Values, editing: boolean): Values {
  const body: Values = {};
  for (const field of config.fields) {
    if (editing && field.immutable) continue;
    const value = values[field.name];
    if (field.type === "breaks") {
      body[field.name] = value;
      continue;
    }
    const text = typeof value === "string" ? value.trim() : value;
    const nullable = ["date", "decimal", "parentArea"].includes(field.type);
    if (text === "" && nullable) body[field.name] = null;
    else if (text === "" && field.type === "number") body[field.name] = 0;
    else body[field.name] = text;
  }
  return body;
}

type Props = {
  config: EntityConfig;
  record: Master | null;
  defaults: Values;
  onSaved: (record: Master) => void;
  onClose: () => void;
};

export function MasterForm({ config, record, defaults, onSaved, onClose }: Props) {
  const editing = record !== null;
  const ctx = useOrgContext();
  const [values, setValues] = useState<Values>(() => {
    const initial = initialValues(config, record, defaults);
    // Al crear, se proponen país y zona horaria de la empresa elegida (la del contexto activo).
    if (!editing && config.fields.some((field) => field.type === "company")) {
      const company = ctx.companies.find((item) => item.id === initial.company);
      if (company && "country" in initial && !initial.country) initial.country = company.country;
      if (company && "timezone" in initial && !initial.timezone) initial.timezone = company.timezone;
    }
    return initial;
  });
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<{ message: string; correlationId?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const types = new Set(config.fields.map((field) => field.type));

  const needsCatalogs = types.has("timezone") || types.has("country");
  const catalogs = useApi<Catalogs>(needsCatalogs ? "/organization/catalogs/" : null).data;
  const companyId = ctx.company?.id;
  const sites = useApi<Page<Site>>(types.has("site") && companyId ? `/sites/?company=${companyId}&is_active=true&page_size=100` : null).data;
  const plantForAreas = String(values.plant || (record as Area | null)?.plant || ctx.plant?.id || "");
  const areas = useApi<Page<Area>>(
    (types.has("area") || types.has("parentArea")) && plantForAreas ? `/areas/?plant=${plantForAreas}&is_active=true&page_size=100&ordering=sort_order` : null,
  ).data;
  const companyPlants = useMemo(() => ctx.plants.filter((plant) => plant.company === companyId), [ctx.plants, companyId]);

  const set = (name: string, value: unknown) => {
    setValues((current) => {
      const next = { ...current, [name]: value };
      // Valores iniciales heredados del padre (solo al crear y si el usuario no los ha escrito).
      if (!editing && name === "company") {
        const company = ctx.companies.find((item) => item.id === value);
        if (company && "country" in current) next.country = company.country;
        if (company && "timezone" in current) next.timezone = company.timezone;
      }
      if (!editing && name === "site") {
        const site = sites?.results.find((item) => item.id === value);
        if (site) next.timezone = site.timezone;
      }
      return next;
    });
    if (errors[name]) setErrors(({ [name]: _removed, ...rest }) => rest);
  };

  const focusFirstError = (names: string[]) => {
    window.requestAnimationFrame(() => {
      const target = config.fields.find((field) => names.includes(field.name));
      const element = target && form.current?.querySelector<HTMLElement>(`[name="${target.name}"]`);
      element?.focus();
    });
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const found = validate(config.fields, values, catalogs);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length) {
      focusFirstError(Object.keys(found));
      return;
    }
    setBusy(true);
    try {
      const saved = await api<Master>(editing ? `${config.endpoint}${record.id}/` : config.endpoint, {
        method: editing ? "PATCH" : "POST",
        body: payload(config, values, editing),
      });
      onSaved(saved);
    } catch (reason) {
      const error = reason instanceof ApiError ? reason : new ApiError(0, "No se pudo guardar.");
      const fieldErrors: Errors = {};
      const general: string[] = [];
      for (const [name, messages] of Object.entries(error.fields)) {
        if (config.fields.some((field) => field.name === name)) fieldErrors[name] = messages.join(" ");
        else general.push(...messages);
      }
      setErrors(fieldErrors);
      setFormError(
        Object.keys(fieldErrors).length && !general.length
          ? { message: "Revisa los campos marcados." }
          : { message: general.join(" ") || error.message, correlationId: error.correlationId },
      );
      focusFirstError(Object.keys(fieldErrors));
    } finally {
      setBusy(false);
    }
  };

  const control = (field: FieldSpec, ids: { id: string; describedBy?: string; invalid: boolean }) => {
    const common = {
      id: ids.id,
      name: field.name,
      "aria-describedby": ids.describedBy,
      "aria-required": field.required || undefined,
      invalid: ids.invalid,
      disabled: editing && field.immutable,
    };
    const value = String(values[field.name] ?? "");
    const onChange = (event: { target: { value: string } }) => set(field.name, event.target.value);
    switch (field.type) {
      case "textarea":
        return <TextArea {...common} value={value} onChange={onChange} maxLength={field.maxLength} />;
      case "country":
        return (
          <Select {...common} value={value} onChange={onChange}>
            <option value="">Selecciona…</option>
            {(catalogs?.countries ?? (value ? [value] : []))
              .map((code) => ({ code, name: countryName(code) }))
              .sort((a, b) => a.name.localeCompare(b.name, "es"))
              .map(({ code, name }) => <option key={code} value={code}>{name}</option>)}
          </Select>
        );
      case "timezone":
        return (
          <>
            <TextInput {...common} value={value} onChange={onChange} list={`${ids.id}-zones`} autoComplete="off" placeholder="America/Bogota" />
            <datalist id={`${ids.id}-zones`}>{catalogs?.timezones.map((zone) => <option key={zone} value={zone} />)}</datalist>
          </>
        );
      case "company":
        return (
          <Select {...common} value={value} onChange={onChange}>
            <option value="">Selecciona…</option>
            {ctx.companies.map((company) => <option key={company.id} value={company.id}>{company.code} · {company.name}</option>)}
            {record && !ctx.companies.some((c) => c.id === value) && <option value={value}>{(record as Site).company_name}</option>}
          </Select>
        );
      case "site":
        return (
          <Select {...common} value={value} onChange={onChange}>
            <option value="">Selecciona…</option>
            {sites?.results.map((site) => <option key={site.id} value={site.id}>{site.code} · {site.name}</option>)}
            {record && !sites?.results.some((s) => s.id === value) && <option value={value}>{(record as unknown as { site_name: string }).site_name}</option>}
          </Select>
        );
      case "plant":
        return (
          <Select {...common} value={value} onChange={onChange}>
            <option value="">Selecciona…</option>
            {companyPlants.map((plant) => <option key={plant.id} value={plant.id}>{plant.code} · {plant.name}</option>)}
            {record && !companyPlants.some((p) => p.id === value) && <option value={value}>{(record as Area).plant_name}</option>}
          </Select>
        );
      case "area":
      case "parentArea": {
        const options = (areas?.results ?? []).filter((area) => area.id !== record?.id);
        return (
          <Select {...common} value={value} onChange={onChange}>
            <option value="">{field.type === "parentArea" ? "Ninguna (primer nivel)" : "Selecciona…"}</option>
            {options.map((area) => <option key={area.id} value={area.id}>{area.parent_name ? `${area.parent_name} › ` : ""}{area.code} · {area.name}</option>)}
          </Select>
        );
      }
      case "time":
        return <TextInput {...common} type="time" value={value} onChange={onChange} />;
      case "date":
        return <TextInput {...common} type="date" value={value} onChange={onChange} />;
      case "number":
        return <TextInput {...common} inputMode="numeric" value={value} onChange={onChange} />;
      case "decimal":
        return <TextInput {...common} inputMode="decimal" value={value} onChange={onChange} />;
      default:
        return <TextInput {...common} value={value} onChange={onChange} maxLength={field.maxLength} className={field.mono ? "font-technical" : ""} />;
    }
  };

  const breaks = (values.breaks as ShiftBreak[] | undefined) ?? [];
  const setBreak = (index: number, key: keyof ShiftBreak, value: string) =>
    set("breaks", breaks.map((item, position) => (position === index ? { ...item, [key]: value } : item)));

  const title = editing ? `Editar ${config.singular}` : config.newLabel;
  return (
    <Modal title={title} description={editing ? config.label(record) : "Los campos con * son obligatorios."} onClose={onClose}>
      <form ref={form} onSubmit={(event) => void submit(event)} noValidate className="flex min-h-full flex-col">
        {formError && (
          <div className="px-5 pt-5 sm:px-6">
            <Alert tone="danger">
              {formError.message}
              {formError.correlationId && <small className="mt-1 block font-normal">Código de seguimiento: <code className="font-technical">{formError.correlationId}</code></small>}
            </Alert>
          </div>
        )}
        <FormSection title="Datos" description={editing ? "El elemento superior no cambia después de crear el registro." : undefined}>
          {config.fields.filter((field) => field.type !== "breaks").map((field) => (
            <Field key={field.name} label={field.label} span={field.span} hint={field.hint} error={errors[field.name]} required={field.required}>
              {(ids) => control(field, ids)}
            </Field>
          ))}
        </FormSection>
        {types.has("breaks") && (
          <FormSection title="Descansos" description="Dentro del horario del turno y sin cruzarse entre sí.">
            <div className="col-span-1 space-y-3 sm:col-span-6">
              {errors.breaks && <Alert tone="danger">{errors.breaks}</Alert>}
              {breaks.length === 0 && <p className="text-sm text-muted">Sin descansos configurados.</p>}
              {breaks.map((item, index) => (
                <fieldset key={index} className="grid grid-cols-1 gap-3 rounded-xl border border-line p-3 sm:grid-cols-[1fr_8rem_8rem_auto] sm:items-end">
                  <legend className="sr-only">Descanso {index + 1}</legend>
                  <label className="text-sm font-medium text-fg">Nombre (opcional)
                    <TextInput className="mt-1.5" value={item.name} maxLength={80} onChange={(event) => setBreak(index, "name", event.target.value)} />
                  </label>
                  <label className="text-sm font-medium text-fg">Inicio
                    <TextInput className="mt-1.5" type="time" value={item.start_time} onChange={(event) => setBreak(index, "start_time", event.target.value)} />
                  </label>
                  <label className="text-sm font-medium text-fg">Fin
                    <TextInput className="mt-1.5" type="time" value={item.end_time} onChange={(event) => setBreak(index, "end_time", event.target.value)} />
                  </label>
                  <Button type="button" variant="ghost" onClick={() => set("breaks", breaks.filter((_, position) => position !== index))} aria-label={`Quitar descanso ${index + 1}`}>
                    <Trash2 size={17} aria-hidden="true" />
                  </Button>
                </fieldset>
              ))}
              <Button type="button" variant="secondary" onClick={() => set("breaks", [...breaks, { name: "", start_time: "", end_time: "" }])}>
                <Plus size={17} aria-hidden="true" />Agregar descanso
              </Button>
            </div>
          </FormSection>
        )}
        <div className="mt-auto">
          <FormActions>
            <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
            <Button type="submit" disabled={busy}>{busy ? "Guardando…" : editing ? "Guardar cambios" : "Crear"}</Button>
          </FormActions>
        </div>
      </form>
    </Modal>
  );
}
