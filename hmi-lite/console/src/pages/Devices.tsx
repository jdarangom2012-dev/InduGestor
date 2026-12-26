import { Pencil, Plug, Plus, Power, Trash2 } from "lucide-react";
import { useState } from "react";
import { useSession } from "../App";
import { ApiError, DEVICE_STATE, api, type Device, type Page, type Scenario } from "../api";
import { Badge, Button, Card, Confirm, Field, Modal, PageHeader, Pager, StateView, Table, inputClass, useParams, useQuery } from "../ui";

export function Devices() {
  const me = useSession();
  const [params, setParams] = useParams();
  const page = Number(params.get("page") ?? "1");
  const query = new URLSearchParams({ page: String(page), page_size: "25", ordering: params.get("ordering") ?? "code" });
  if (params.get("q")) query.set("q", params.get("q")!);
  if (params.get("enabled")) query.set("enabled", params.get("enabled")!);
  const { data, error, loading, reload } = useQuery<Page<Device>>(`/devices?${query}`, 5000);
  const [editing, setEditing] = useState<Device | "new" | null>(null);
  const [confirm, setConfirm] = useState<{ device: Device; action: "enable" | "disable" | "delete" } | null>(null);
  const [testResult, setTestResult] = useState<string | null>(null);

  async function test(device: Device) {
    setTestResult(`Probando ${device.code}…`);
    try {
      const result = await api<{ ok: boolean; detail: string; latency_ms: number }>(`/devices/${device.id}/test`, { method: "POST" });
      setTestResult(result.ok ? `${device.code}: conexión correcta (${result.latency_ms} ms).` : `${device.code}: sin conexión (${result.detail}).`);
    } catch (exc) {
      setTestResult((exc as ApiError).message);
    }
  }

  return (
    <>
      <PageHeader title="Dispositivos" subtitle="En este sprint solo hay dispositivos simulados; no se conecta ningún PLC."
        actions={me.can_configure && <Button variant="primary" icon={Plus} onClick={() => setEditing("new")}>Nuevo dispositivo</Button>} />
      <Card>
        <div className="mb-3 flex flex-wrap gap-2">
          <input aria-label="Buscar dispositivo" placeholder="Buscar por código o nombre" className={`${inputClass} max-w-xs`}
            defaultValue={params.get("q") ?? ""} onChange={(e) => setParams({ q: e.target.value })} />
          <select aria-label="Filtrar por estado" className={`${inputClass} max-w-48`} value={params.get("enabled") ?? ""}
            onChange={(e) => setParams({ enabled: e.target.value })}>
            <option value="">Todos</option>
            <option value="true">Habilitados</option>
            <option value="false">Deshabilitados</option>
          </select>
        </div>
        {testResult && <p role="status" className="mb-3 rounded-lg bg-info-soft p-3 text-sm text-info">{testResult}</p>}
        <StateView loading={loading} error={error} empty={!data || data.results.length === 0} emptyText="No hay dispositivos con estos filtros.">
          {data && (
            <>
              <Table head={["Código", "Nombre", "Escenario", "Tags", "Estado", "Acciones"]}>
                {data.results.map((d) => (
                  <tr key={d.id}>
                    <td className="px-3 py-2 font-medium">{d.code}</td>
                    <td className="px-3 py-2">{d.name}</td>
                    <td className="px-3 py-2 text-muted">{String(d.endpoint_profile.scenario ?? "—")}</td>
                    <td className="px-3 py-2">{d.tag_count}</td>
                    <td className="px-3 py-2">
                      {d.enabled ? <Badge tone={DEVICE_STATE[d.state]?.tone ?? "neutral"}>{DEVICE_STATE[d.state]?.label ?? d.state}</Badge>
                        : <Badge tone="neutral">Deshabilitado</Badge>}
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap gap-1">
                        {me.can_configure && <Button variant="ghost" icon={Plug} onClick={() => test(d)}>Probar</Button>}
                        {me.can_configure && <Button variant="ghost" icon={Pencil} onClick={() => setEditing(d)}>Editar</Button>}
                        {me.can_configure && <Button variant="ghost" icon={Power} onClick={() => setConfirm({ device: d, action: d.enabled ? "disable" : "enable" })}>{d.enabled ? "Deshabilitar" : "Habilitar"}</Button>}
                        {me.can_configure && <Button variant="ghost" icon={Trash2} onClick={() => setConfirm({ device: d, action: "delete" })}>Eliminar</Button>}
                      </div>
                    </td>
                  </tr>
                ))}
              </Table>
              <Pager count={data.count} page={page} size={25} onPage={(p) => setParams({ page: String(p) })} />
            </>
          )}
        </StateView>
      </Card>
      {editing && <DeviceDialog device={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={reload} />}
      {confirm && (
        <Confirm
          title={confirm.action === "delete" ? "Eliminar dispositivo" : confirm.action === "disable" ? "Deshabilitar dispositivo" : "Habilitar dispositivo"}
          text={confirm.action === "delete" ? `Se eliminará ${confirm.device.code}. Solo es posible si no tiene tags.`
            : confirm.action === "disable" ? `${confirm.device.code} dejará de leerse y sus tags quedarán como viejos.` : `${confirm.device.code} volverá a leerse.`}
          confirm={confirm.action === "delete" ? "Eliminar" : confirm.action === "disable" ? "Deshabilitar" : "Habilitar"}
          danger={confirm.action !== "enable"}
          onClose={() => setConfirm(null)}
          onConfirm={async () => {
            const { device, action } = confirm;
            if (action === "delete") await api(`/devices/${device.id}`, { method: "DELETE" });
            else await api(`/devices/${device.id}/${action}`, { method: "POST" });
            reload();
          }}
        />
      )}
    </>
  );
}

function DeviceDialog({ device, onClose, onSaved }: { device: Device | null; onClose: () => void; onSaved: () => void }) {
  const scenarios = useQuery<Page<Scenario>>("/simulator/scenarios?page_size=200");
  const [code, setCode] = useState(device?.code ?? "");
  const [name, setName] = useState(device?.name ?? "");
  const [scenario, setScenario] = useState(String(device?.endpoint_profile.scenario ?? ""));
  const [latency, setLatency] = useState(String(device?.endpoint_profile.latency_ms ?? "0"));
  const [fields, setFields] = useState<Record<string, string[]>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save() {
    setBusy(true);
    const profile: Record<string, unknown> = { latency_ms: Number(latency) || 0 };
    if (scenario) profile.scenario = scenario;
    try {
      if (device) {
        await api(`/devices/${device.id}`, { method: "PATCH", body: { row_version: device.row_version, name, endpoint_profile: profile } });
      } else {
        await api("/devices", { method: "POST", body: { code, name, driver: "simulator", endpoint_profile: profile } });
      }
      onSaved();
      onClose();
    } catch (exc) {
      const error = exc as ApiError;
      setFields(error.fields);
      setMessage(error.message);
      setBusy(false);
    }
  }

  return (
    <Modal title={device ? `Editar ${device.code}` : "Nuevo dispositivo simulado"} onClose={onClose}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" disabled={busy} onClick={save}>Guardar</Button></>}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Código" error={fields.code} hint={device ? "El código no cambia." : undefined}>
          {(id) => <input id={id} className={inputClass} value={code} disabled={!!device} onChange={(e) => setCode(e.target.value)} />}
        </Field>
        <Field label="Nombre" error={fields.name}>
          {(id) => <input id={id} className={inputClass} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label="Escenario del simulador" error={fields.endpoint_profile}>
          {(id) => (
            <select id={id} className={inputClass} value={scenario} onChange={(e) => setScenario(e.target.value)}>
              <option value="">Sin escenario (semilla 0, sin fallas)</option>
              {scenarios.data?.results.map((s) => <option key={s.id} value={s.code}>{s.code} · {s.name}</option>)}
            </select>
          )}
        </Field>
        <Field label="Latencia simulada (ms)" hint="De 0 a 5000 ms.">
          {(id) => <input id={id} type="number" min={0} max={5000} className={inputClass} value={latency} onChange={(e) => setLatency(e.target.value)} />}
        </Field>
      </div>
      {message && <p role="alert" className="mt-3 text-sm text-danger">{message}</p>}
    </Modal>
  );
}
