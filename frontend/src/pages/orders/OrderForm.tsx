import { useState } from "react";
import { api } from "../../api/client";
import type { Unit } from "../../api/catalog";
import type { Order, OrderDetail, Page, Ref } from "../../api/orders";
import type { Eligible } from "../../api/recipes";
import { isoToLocal, localToIso } from "../../api/security";
import { Field, FormSection, Select, TextArea, TextInput } from "../../components/form/Form";
import { useApi } from "../../hooks/useApi";
import { href } from "../../router";
import { NoAccess } from "../security/common";
import { PlantSelect, Picker, RecordForm, usePlant } from "../assets/common";
import { fieldError, useCaps } from "../catalog/common";
import { OrdersLayout } from "./common";

type Values = {
  product: string; recipe_version: string; planned_quantity: string; uom: string; line: string; priority: string;
  planned_start: string; planned_end: string; notes: string;
};

const fromOrder = (o: OrderDetail | null): Values => ({
  product: o?.product.id ?? "", recipe_version: o?.recipe_version?.id ?? "", planned_quantity: o?.planned_quantity ?? "", uom: o?.uom.id ?? "",
  line: o?.line?.id ?? "", priority: String(o?.priority ?? 5), planned_start: isoToLocal(o?.planned_start), planned_end: isoToLocal(o?.planned_end), notes: o?.notes ?? "",
});

const body = (v: Values) => ({
  product: v.product,
  recipe_version: v.recipe_version || null,
  planned_quantity: v.planned_quantity.trim().replace(",", "."),
  uom: v.uom,
  line: v.line || null,
  priority: Number(v.priority),
  planned_start: localToIso(v.planned_start),
  planned_end: localToIso(v.planned_end),
  notes: v.notes,
});

/** Campos de la orden. Producto, receta y cantidad solo en órdenes manuales; las importadas conservan su contenido. */
function OrderFields({ form, set, errors, company, plant, order }: {
  form: Values; set: (c: Partial<Values>) => void; errors: Record<string, string[]>; company: string; plant: string; order: OrderDetail | null;
}) {
  const imported = !!order && order.origin !== "manual";
  const day = form.planned_start ? form.planned_start.slice(0, 10) : "";
  const units = useApi<Page<Unit>>("/catalog/units/?page_size=100&is_active=true&ordering=code");
  const eligible = useApi<Eligible>(form.product ? `/catalog/products/${form.product}/eligible-recipe-versions/${day ? `?date=${day}` : ""}` : null);
  return (
    <>
      <FormSection title="Qué se fabrica" description={imported ? "Orden importada: producto, cantidad y componentes vienen del ERP y no se editan aquí." : "La receta aprobada y vigente define los materiales requeridos, escalados a la cantidad."}>
        <Field label="Producto" required error={fieldError(errors, "product")}>{({ id, invalid }) => (
          <Picker<Ref> id={id} path={imported ? null : `/catalog/products/?company=${company}&is_active=true&ordering=code`} value={form.product} onChange={(value) => set({ product: value, recipe_version: "" })} current={order ? `${order.product.code} · ${order.product.name}` : undefined} empty="Elige un producto" searchLabel="Buscar producto" invalid={invalid} disabled={imported} />
        )}</Field>
        <Field label="Versión de receta" hint={form.product ? "Aprobadas y vigentes en la fecha de inicio." : "Elige primero el producto."} error={fieldError(errors, "recipe_version")}>{({ id, invalid, describedBy }) => (
          <Select id={id} value={form.recipe_version} onChange={(e) => set({ recipe_version: e.target.value })} invalid={invalid} aria-describedby={describedBy} disabled={!form.product}>
            <option value="">Sin receta</option>
            {order?.recipe_version && !eligible.data?.results.some((v) => v.id === order.recipe_version?.id) && <option value={order.recipe_version.id}>{order.recipe_version.recipe_code} v{order.recipe_version.version_no}</option>}
            {eligible.data?.results.map((v) => <option key={v.id} value={v.id}>{v.recipe.code} v{v.version_no}</option>)}
          </Select>
        )}</Field>
        <Field label="Cantidad planeada" required error={fieldError(errors, "planned_quantity")}>{({ id, invalid, describedBy }) => <TextInput id={id} inputMode="decimal" value={form.planned_quantity} onChange={(e) => set({ planned_quantity: e.target.value })} invalid={invalid} aria-describedby={describedBy} disabled={imported} />}</Field>
        <Field label="Unidad" required error={fieldError(errors, "uom")}>{({ id, invalid, describedBy }) => (
          <Select id={id} value={form.uom} onChange={(e) => set({ uom: e.target.value })} invalid={invalid} aria-describedby={describedBy} disabled={imported}>
            <option value="">Elige una unidad</option>
            {order && !units.data?.results.some((u) => u.id === order.uom.id) && <option value={order.uom.id}>{order.uom.symbol}</option>}
            {units.data?.results.map((u) => <option key={u.id} value={u.id}>{u.symbol} · {u.name}</option>)}
          </Select>
        )}</Field>
      </FormSection>
      <FormSection title="Programación" description="Fechas en tu hora local. Liberar exige línea, fechas y receta vigente en el inicio.">
        <Field label="Línea" error={fieldError(errors, "line")}>{({ id, invalid }) => (
          <Picker<Ref> id={id} path={plant ? `/lines/?plant=${plant}&is_active=true&ordering=code` : null} value={form.line} onChange={(value) => set({ line: value })} current={order?.line ? `${order.line.code} · ${order.line.name}` : undefined} empty="Sin línea" searchLabel="Buscar línea" invalid={invalid} />
        )}</Field>
        <Field label="Prioridad" hint="1 es la más alta." error={fieldError(errors, "priority")}>{({ id, invalid, describedBy }) => (
          <Select id={id} value={form.priority} onChange={(e) => set({ priority: e.target.value })} invalid={invalid} aria-describedby={describedBy}>
            {[1, 2, 3, 4, 5, 6, 7, 8, 9].map((p) => <option key={p} value={p}>{p}</option>)}
          </Select>
        )}</Field>
        <Field label="Inicio planeado" error={fieldError(errors, "planned_start")}>{({ id, invalid, describedBy }) => <TextInput id={id} type="datetime-local" value={form.planned_start} onChange={(e) => set({ planned_start: e.target.value })} invalid={invalid} aria-describedby={describedBy} />}</Field>
        <Field label="Fin planeado" error={fieldError(errors, "planned_end")}>{({ id, invalid, describedBy }) => <TextInput id={id} type="datetime-local" value={form.planned_end} onChange={(e) => set({ planned_end: e.target.value })} invalid={invalid} aria-describedby={describedBy} />}</Field>
        <Field label="Notas" span={6} error={fieldError(errors, "notes")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.notes} onChange={(e) => set({ notes: e.target.value })} invalid={invalid} maxLength={2000} aria-describedby={describedBy} />}</Field>
      </FormSection>
    </>
  );
}

/** Nueva orden manual: el número lo asigna la secuencia activa al guardar. */
export function NewOrder({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const [form, setForm] = useState<Values>(fromOrder(null));
  const set = (changes: Partial<Values>) => setForm((current) => ({ ...current, ...changes }));
  const layout = { route: "/ordenes/nueva", title: "Nueva orden" } as const;
  if (!caps.create_orders) return <OrdersLayout {...layout} description="Orden manual."><NoAccess /></OrdersLayout>;
  return (
    <OrdersLayout {...layout} description="Se crea como borrador con el siguiente número de la secuencia activa de la planta o de la empresa.">
      <div className="mb-4 max-w-xs"><PlantSelect value={plant.id} plants={plant.plants} /></div>
      <RecordForm
        title={`Nueva orden${plant.label ? ` · ${plant.label}` : ""}`}
        submitLabel="Crear orden"
        onClose={() => { window.location.hash = href("/ordenes"); }}
        onSubmit={async () => {
          const saved = await api<Order>("/production-orders/", { method: "POST", body: { plant: plant.id, ...body(form) } });
          window.location.hash = href("/ordenes/detalle", { id: saved.id, nueva: "1" });
        }}
      >
        {(errors) => <OrderFields form={form} set={set} errors={errors} company={plant.company} plant={plant.id} order={null} />}
      </RecordForm>
    </OrdersLayout>
  );
}

/** Modificar una orden en borrador o planeada (solo los campos cambiados). */
export function EditOrder({ order, onClose, onSaved }: { order: OrderDetail; onClose: () => void; onSaved: () => void }) {
  const initial = fromOrder(order);
  const [form, setForm] = useState<Values>(initial);
  const set = (changes: Partial<Values>) => setForm((current) => ({ ...current, ...changes }));
  return (
    <RecordForm
      title={`Modificar ${order.order_no}`}
      onClose={onClose}
      onSubmit={async () => {
        const next = body(form);
        const before = body(initial);
        const changes = Object.fromEntries(Object.entries(next).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(before[key as keyof typeof before])));
        await api(`/production-orders/${order.id}/`, { method: "PATCH", body: changes });
        onSaved();
      }}
    >
      {(errors) => <OrderFields form={form} set={set} errors={errors} company={order.company.id} plant={order.plant.id} order={order} />}
    </RecordForm>
  );
}
