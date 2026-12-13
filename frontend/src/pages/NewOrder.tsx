import { useState, type FormEvent } from "react";
import { ArrowLeft, CheckCircle2 } from "lucide-react";
import { Button, Field, FormActions, FormSection, Select, TextArea, TextInput } from "../components/form/Form";
import { productionLines, products } from "../data/mock";
import { href } from "../router";

type Values = { product: string; quantity: string; unit: string; line: string; start: string; end: string; priority: string; lot: string; notes: string };
type Errors = Partial<Record<keyof Values, string>>;
const empty: Values = { product: "", quantity: "", unit: "kg", line: "", start: "", end: "", priority: "normal", lot: "", notes: "" };

function validate(values: Values): Errors {
  const errors: Errors = {};
  if (!values.product) errors.product = "Selecciona el producto a fabricar.";
  const quantity = Number(values.quantity.replace(",", "."));
  if (!values.quantity) errors.quantity = "Indica la cantidad planificada.";
  else if (!Number.isFinite(quantity) || quantity <= 0) errors.quantity = "La cantidad debe ser un número mayor que cero.";
  if (!values.line) errors.line = "Selecciona la línea de producción.";
  if (!values.start) errors.start = "Indica cuándo inicia la orden.";
  if (values.start && values.end && values.end <= values.start) errors.end = "La fecha de fin debe ser posterior al inicio.";
  if (values.lot && !/^[A-Z0-9-]{3,20}$/.test(values.lot)) errors.lot = "Usa de 3 a 20 caracteres: mayúsculas, números o guiones.";
  return errors;
}

export function NewOrder() {
  const [values, setValues] = useState<Values>(empty);
  const [errors, setErrors] = useState<Errors>({});
  const [saved, setSaved] = useState(false);
  const set = (key: keyof Values) => (event: { target: { value: string } }) => {
    setValues((current) => ({ ...current, [key]: event.target.value }));
    if (errors[key]) setErrors((current) => ({ ...current, [key]: undefined }));
  };

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found = validate(values);
    setErrors(found);
    const first = Object.keys(found)[0];
    if (first) {
      setSaved(false);
      event.currentTarget.querySelector<HTMLElement>(`[name="${first}"]`)?.focus();
      return;
    }
    setSaved(true); // Pendiente: POST /api/v1/ordenes/ cuando exista el endpoint.
  };

  const errorCount = Object.values(errors).filter(Boolean).length;

  return (
    <>
      <a href={href("/")} className="inline-flex items-center gap-1.5 rounded text-sm font-medium text-accent-text hover:underline">
        <ArrowLeft size={16} aria-hidden="true" />Volver al resumen
      </a>
      <h1 className="mt-3 text-2xl font-bold tracking-tight text-heading sm:text-3xl">Nueva orden de producción</h1>
      <p className="mt-2 max-w-2xl text-sm text-muted">Los campos marcados con * son obligatorios. La orden queda en estado «Programada» hasta que se libere.</p>

      <div aria-live="polite" className="mt-5 empty:hidden">
        {errorCount > 0 && (
          <p className="rounded-xl border border-danger/40 bg-danger-soft px-4 py-3 text-sm font-medium text-danger">
            Revisa {errorCount === 1 ? "1 campo" : `${errorCount} campos`} antes de guardar.
          </p>
        )}
        {saved && (
          <p className="flex items-center gap-2 rounded-xl border border-success/40 bg-success-soft px-4 py-3 text-sm font-medium text-success">
            <CheckCircle2 size={18} aria-hidden="true" />Orden validada. Se guardará cuando el backend esté conectado.
          </p>
        )}
      </div>

      <form noValidate onSubmit={submit} className="mt-5 overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
        <FormSection title="Producto" description="Qué se va a fabricar y cuánto.">
          <Field label="Producto" span={6} required error={errors.product}>
            {({ id, describedBy, invalid }) => (
              <Select id={id} name="product" value={values.product} onChange={set("product")} aria-describedby={describedBy} invalid={invalid} required>
                <option value="">Selecciona un producto</option>
                {products.map((p) => <option key={p}>{p}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Cantidad planificada" span={4} required error={errors.quantity}>
            {({ id, describedBy, invalid }) => (
              <TextInput id={id} name="quantity" inputMode="decimal" autoComplete="off" value={values.quantity} onChange={set("quantity")} aria-describedby={describedBy} invalid={invalid} placeholder="0" required />
            )}
          </Field>
          <Field label="Unidad" span={2} required>
            {({ id, describedBy }) => (
              <Select id={id} name="unit" value={values.unit} onChange={set("unit")} aria-describedby={describedBy}>
                <option value="kg">kg</option><option value="t">t</option><option value="un">unidades</option><option value="L">L</option>
              </Select>
            )}
          </Field>
        </FormSection>

        <FormSection title="Programación" description="Dónde y cuándo se ejecuta. Horas en zona de Bogotá (UTC−5).">
          <Field label="Línea" span={3} required error={errors.line}>
            {({ id, describedBy, invalid }) => (
              <Select id={id} name="line" value={values.line} onChange={set("line")} aria-describedby={describedBy} invalid={invalid} required>
                <option value="">Selecciona una línea</option>
                {productionLines.map((l) => <option key={l}>{l}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Prioridad" span={3} required>
            {({ id, describedBy }) => (
              <Select id={id} name="priority" value={values.priority} onChange={set("priority")} aria-describedby={describedBy}>
                <option value="baja">Baja</option><option value="normal">Normal</option><option value="alta">Alta</option>
              </Select>
            )}
          </Field>
          <Field label="Inicio" span={3} required error={errors.start}>
            {({ id, describedBy, invalid }) => (
              <TextInput id={id} name="start" type="datetime-local" value={values.start} onChange={set("start")} aria-describedby={describedBy} invalid={invalid} required />
            )}
          </Field>
          <Field label="Fin estimado" span={3} error={errors.end}>
            {({ id, describedBy, invalid }) => (
              <TextInput id={id} name="end" type="datetime-local" value={values.end} onChange={set("end")} aria-describedby={describedBy} invalid={invalid} />
            )}
          </Field>
        </FormSection>

        <FormSection title="Trazabilidad" description="Datos para identificar el lote y dejar instrucciones.">
          <Field label="Lote" span={3} hint="Si lo dejas vacío, el sistema lo genera." error={errors.lot}>
            {({ id, describedBy, invalid }) => (
              <TextInput id={id} name="lot" className="font-technical uppercase" value={values.lot} onChange={(e) => set("lot")({ target: { value: e.target.value.toUpperCase() } })} aria-describedby={describedBy} invalid={invalid} placeholder="L-2027-0001" autoComplete="off" />
            )}
          </Field>
          <Field label="Observaciones" span={6}>
            {({ id, describedBy }) => <TextArea id={id} name="notes" value={values.notes} onChange={set("notes")} aria-describedby={describedBy} placeholder="Instrucciones para el operador" />}
          </Field>
        </FormSection>

        <FormActions>
          <Button type="button" variant="secondary" onClick={() => { setValues(empty); setErrors({}); setSaved(false); }}>Limpiar</Button>
          <Button type="submit">Guardar orden</Button>
        </FormActions>
      </form>
    </>
  );
}
