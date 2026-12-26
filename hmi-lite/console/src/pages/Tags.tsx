import { Layers, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useSession } from "../App";
import { ApiError, api, type Device, type Page, type Tag } from "../api";
import { Button, Card, Confirm, Field, Modal, PageHeader, Pager, StateView, Table, inputClass, useParams, useQuery } from "../ui";

const ADDRESS_HINT: Record<string, string> = {
  simulator: "Patrón del simulador: const(value=5), ramp(min=0, max=100, period=60), sine(offset=50, amplitude=10, period=30), pulse(low=0, high=1, period=10, width=2), random(min=0, max=10, step=1) o fault(every=60, duration=10, value=0).",
  modbus_tcp: "Modbus: área:posición[:tipo[:registros]][:orden]. Ejemplos: hr:100:float32, hr:6:float32:CDAB, co:5, hr:200:string:8.",
  opcua: "OPC UA: NodeId como ns=2;s=Linea1.Temperatura, ns=2;i=1001 o nsu=urn:planta;s=Temp.",
};

export function TagsPage() {
  const me = useSession();
  const [params, setParams] = useParams();
  const page = Number(params.get("page") ?? "1");
  const devices = useQuery<Page<Device>>("/devices?page_size=200");
  const query = new URLSearchParams({ page: String(page), page_size: "50", ordering: params.get("ordering") ?? "code" });
  for (const key of ["q", "device", "data_type"]) if (params.get(key)) query.set(key, params.get(key)!);
  const { data, error, loading, reload } = useQuery<Page<Tag>>(`/tags?${query}`);
  const [editing, setEditing] = useState<Tag | "new" | null>(null);
  const [bulk, setBulk] = useState(false);
  const [removing, setRemoving] = useState<Tag | null>(null);

  return (
    <>
      <PageHeader title="Tags" subtitle="Agregar un tag es configuración: no requiere código nuevo."
        actions={me.can_configure && (
          <>
            <Button icon={Layers} onClick={() => setBulk(true)}>Alta masiva</Button>
            <Button variant="primary" icon={Plus} onClick={() => setEditing("new")}>Nuevo tag</Button>
          </>
        )} />
      <Card>
        <div className="mb-3 flex flex-wrap gap-2">
          <input aria-label="Buscar tag" placeholder="Buscar por código, nombre o dirección" className={`${inputClass} max-w-xs`}
            defaultValue={params.get("q") ?? ""} onChange={(e) => setParams({ q: e.target.value })} />
          <select aria-label="Filtrar por dispositivo" className={`${inputClass} max-w-56`} value={params.get("device") ?? ""}
            onChange={(e) => setParams({ device: e.target.value })}>
            <option value="">Todos los dispositivos</option>
            {devices.data?.results.map((d) => <option key={d.id} value={d.id}>{d.code}</option>)}
          </select>
          <select aria-label="Ordenar" className={`${inputClass} max-w-48`} value={params.get("ordering") ?? "code"}
            onChange={(e) => setParams({ ordering: e.target.value })}>
            <option value="code">Código</option>
            <option value="name">Nombre</option>
            <option value="poll_interval_ms">Intervalo</option>
            <option value="-updated_at">Últimos cambios</option>
          </select>
        </div>
        <StateView loading={loading} error={error} empty={!data || data.results.length === 0} emptyText="No hay tags con estos filtros.">
          {data && (
            <>
              <Table head={["Código", "Nombre", "Dispositivo", "Dirección", "Tipo", "Intervalo", "Acceso", "Acciones"]}>
                {data.results.map((t) => (
                  <tr key={t.id} className={t.enabled ? "" : "opacity-60"}>
                    <td className="px-3 py-2 font-medium">{t.code}</td>
                    <td className="px-3 py-2">{t.name}</td>
                    <td className="px-3 py-2">{t.device_code}</td>
                    <td className="px-3 py-2 font-technical text-xs">{t.address}</td>
                    <td className="px-3 py-2">{t.data_type}{t.unit ? ` · ${t.unit}` : ""}</td>
                    <td className="px-3 py-2">{t.poll_interval_ms} ms</td>
                    <td className="px-3 py-2">{t.access === "read_only" ? "Solo lectura" : "Lectura y escritura"}</td>
                    <td className="px-3 py-2">
                      {me.can_configure && (
                        <div className="flex gap-1">
                          <Button variant="ghost" icon={Pencil} onClick={() => setEditing(t)}>Editar</Button>
                          <Button variant="ghost" icon={Trash2} onClick={() => setRemoving(t)}>Eliminar</Button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </Table>
              <Pager count={data.count} page={page} size={50} onPage={(p) => setParams({ page: String(p) })} />
            </>
          )}
        </StateView>
      </Card>
      {editing && <TagDialog tag={editing === "new" ? null : editing} devices={devices.data?.results ?? []} onClose={() => setEditing(null)} onSaved={reload} />}
      {bulk && <BulkDialog devices={devices.data?.results ?? []} onClose={() => setBulk(false)} onSaved={reload} />}
      {removing && (
        <Confirm title="Eliminar tag" text={`Se eliminará ${removing.code}. Sus muestras guardadas se conservan hasta que venza la retención.`}
          confirm="Eliminar" danger onClose={() => setRemoving(null)}
          onConfirm={async () => { await api(`/tags/${removing.id}`, { method: "DELETE" }); reload(); }} />
      )}
    </>
  );
}

type Form = Record<string, string | boolean>;

function TagDialog({ tag, devices, onClose, onSaved }: { tag: Tag | null; devices: Device[]; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState<Form>({
    device_id: tag?.device_id ?? devices[0]?.id ?? "", code: tag?.code ?? "", name: tag?.name ?? "",
    address: tag?.address ?? "sine(offset=50, amplitude=10, period=30)", data_type: tag?.data_type ?? "float",
    unit: tag?.unit ?? "", poll_interval_ms: String(tag?.poll_interval_ms ?? 1000), scale: tag?.scale ?? "1",
    offset: tag?.offset ?? "0", deadband: tag?.deadband ?? "0", min_value: tag?.min_value ?? "", max_value: tag?.max_value ?? "",
    enabled: tag?.enabled ?? true,
  });
  const [fields, setFields] = useState<Record<string, string[]>>({});
  const [message, setMessage] = useState<string | null>(null);
  const set = (key: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [key]: e.target.value });

  async function save() {
    const body: Record<string, unknown> = {
      name: form.name, address: form.address, data_type: form.data_type, unit: form.unit || null,
      poll_interval_ms: Number(form.poll_interval_ms), scale: form.scale, offset: form.offset, deadband: form.deadband,
      min_value: form.min_value || null, max_value: form.max_value || null, enabled: form.enabled,
    };
    try {
      if (tag) await api(`/tags/${tag.id}`, { method: "PATCH", body: { ...body, row_version: tag.row_version } });
      else await api("/tags", { method: "POST", body: { ...body, device_id: form.device_id, code: form.code } });
      onSaved();
      onClose();
    } catch (exc) {
      setFields((exc as ApiError).fields);
      setMessage((exc as ApiError).message);
    }
  }

  const text = (key: string, label: string, hint?: string, type = "text") => (
    <Field label={label} error={fields[key]} hint={hint}>
      {(id) => <input id={id} type={type} className={inputClass} value={String(form[key])} onChange={set(key)} disabled={!!tag && (key === "code")} />}
    </Field>
  );

  return (
    <Modal title={tag ? `Editar ${tag.code}` : "Nuevo tag"} onClose={onClose}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Guardar</Button></>}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Dispositivo" error={fields.device_id}>
          {(id) => (
            <select id={id} className={inputClass} value={String(form.device_id)} onChange={set("device_id")} disabled={!!tag}>
              {devices.map((d) => <option key={d.id} value={d.id}>{d.code}</option>)}
            </select>
          )}
        </Field>
        {text("code", "Código")}
        {text("name", "Nombre")}
        <Field label="Tipo de dato" error={fields.data_type}>
          {(id) => (
            <select id={id} className={inputClass} value={String(form.data_type)} onChange={set("data_type")}>
              <option value="float">Decimal</option><option value="int">Entero</option>
              <option value="bool">Sí o no</option><option value="string">Texto</option>
            </select>
          )}
        </Field>
        <div className="sm:col-span-2">{text("address", "Dirección", ADDRESS_HINT[devices.find((d) => d.id === form.device_id)?.driver ?? "simulator"])}</div>
        {text("poll_interval_ms", "Intervalo de lectura (ms)", "De 100 ms a 1 hora.", "number")}
        {text("unit", "Unidad")}
        {text("scale", "Escala")}
        {text("offset", "Desplazamiento")}
        {text("deadband", "Banda muerta", "Se guarda una muestra solo si el valor cambia más que esto.")}
        {text("min_value", "Mínimo del rango")}
        {text("max_value", "Máximo del rango", "Fuera del rango, el valor queda como incierto.")}
      </div>
      <p className="mt-3 text-xs text-muted">Todos los tags son de solo lectura: este sprint no escribe en ningún equipo.</p>
      {message && <p role="alert" className="mt-3 text-sm text-danger">{message}</p>}
    </Modal>
  );
}

function BulkDialog({ devices, onClose, onSaved }: { devices: Device[]; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({ device_id: devices[0]?.id ?? "", code_prefix: "TAG-", count: "100", address_template: "sine(offset=50, amplitude=10, period=30, phase={n})", unit: "", poll_interval_ms: "1000" });
  const [error, setError] = useState<ApiError | null>(null);
  const set = (key: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [key]: e.target.value });
  async function save() {
    try {
      await api("/tags/bulk", { method: "POST", body: { ...form, count: Number(form.count), poll_interval_ms: Number(form.poll_interval_ms), unit: form.unit || null } });
      onSaved();
      onClose();
    } catch (exc) {
      setError(exc as ApiError);
    }
  }
  return (
    <Modal title="Alta masiva de tags" onClose={onClose}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Crear</Button></>}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Dispositivo">
          {(id) => <select id={id} className={inputClass} value={form.device_id} onChange={set("device_id")}>{devices.map((d) => <option key={d.id} value={d.id}>{d.code}</option>)}</select>}
        </Field>
        <Field label="Prefijo del código" hint="Se numera: TAG-001, TAG-002…">{(id) => <input id={id} className={inputClass} value={form.code_prefix} onChange={set("code_prefix")} />}</Field>
        <Field label="Cantidad" hint="Hasta 1000 por alta.">{(id) => <input id={id} type="number" className={inputClass} value={form.count} onChange={set("count")} />}</Field>
        <Field label="Intervalo (ms)">{(id) => <input id={id} type="number" className={inputClass} value={form.poll_interval_ms} onChange={set("poll_interval_ms")} />}</Field>
        <div className="sm:col-span-2">
          <Field label="Plantilla de dirección" hint={`{n} se reemplaza por el número del tag. ${ADDRESS_HINT[devices.find((d) => d.id === form.device_id)?.driver ?? "simulator"]}`}>{(id) => <input id={id} className={inputClass} value={form.address_template} onChange={set("address_template")} />}</Field>
        </div>
        <Field label="Unidad">{(id) => <input id={id} className={inputClass} value={form.unit} onChange={set("unit")} />}</Field>
      </div>
      <p className="mt-3 text-xs text-muted">Se crean todos o ninguno.</p>
      {error && (
        <div role="alert" className="mt-3 text-sm text-danger">
          {error.message}
          {Object.entries(error.fields).map(([k, v]) => <p key={k}>{k}: {v.join(" ")}</p>)}
        </div>
      )}
    </Modal>
  );
}
