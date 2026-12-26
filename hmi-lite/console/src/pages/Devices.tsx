import { ChevronRight, FolderOpen, Pencil, Plug, Plus, Power, ShieldCheck, Stethoscope, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useSession } from "../App";
import {
  ApiError, DEVICE_STATE, DRIVER_LABEL, api, driverReason,
  type BrowseItem, type ConnectionResult, type Device, type DriverInfo, type ImportResult, type Page, type ProfileField, type Scenario,
} from "../api";
import { Badge, Button, Card, Confirm, Field, Modal, PageHeader, Pager, StateView, Table, inputClass, navigate, useParams, useQuery } from "../ui";

function target(device: Device): string {
  const p = device.endpoint_profile;
  if (device.driver === "modbus_tcp") return `${p.host ?? ""}:${p.port ?? 502} · unidad ${p.unit_id ?? 1}`;
  if (device.driver === "opcua") return String(p.endpoint ?? "");
  return p.scenario ? `Escenario ${p.scenario}` : "Sin escenario";
}

export function Devices() {
  const me = useSession();
  const [params, setParams] = useParams();
  const page = Number(params.get("page") ?? "1");
  const query = new URLSearchParams({ page: String(page), page_size: "25", ordering: params.get("ordering") ?? "code" });
  for (const key of ["q", "enabled", "driver"]) if (params.get(key)) query.set(key, params.get(key)!);
  const { data, error, loading, reload } = useQuery<Page<Device>>(`/devices?${query}`, 5000);
  const [editing, setEditing] = useState<Device | "new" | null>(null);
  const [browsing, setBrowsing] = useState<Device | null>(null);
  const [confirm, setConfirm] = useState<{ device: Device; action: "enable" | "disable" | "delete" } | null>(null);
  const [testResult, setTestResult] = useState<string | null>(null);

  async function test(device: Device) {
    setTestResult(`Probando ${device.code}…`);
    try {
      const result = await api<ConnectionResult>(`/devices/${device.id}/test`, { method: "POST" });
      setTestResult(result.ok ? `${device.code}: conexión correcta (${result.latency_ms} ms).` : `${device.code}: ${driverReason(result.detail)}.`);
    } catch (exc) {
      setTestResult((exc as ApiError).message);
    }
  }

  return (
    <>
      <PageHeader title="Dispositivos" subtitle="Equipos que lee este nodo: simulados, Modbus TCP u OPC UA. La escritura en equipos está deshabilitada."
        actions={me.can_configure && <Button variant="primary" icon={Plus} onClick={() => setEditing("new")}>Nuevo dispositivo</Button>} />
      <Card>
        <div className="mb-3 flex flex-wrap gap-2">
          <input aria-label="Buscar dispositivo" placeholder="Buscar por código o nombre" className={`${inputClass} max-w-xs`}
            defaultValue={params.get("q") ?? ""} onChange={(e) => setParams({ q: e.target.value })} />
          <select aria-label="Filtrar por protocolo" className={`${inputClass} max-w-48`} value={params.get("driver") ?? ""}
            onChange={(e) => setParams({ driver: e.target.value })}>
            <option value="">Todos los protocolos</option>
            {Object.entries(DRIVER_LABEL).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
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
              <Table head={["Código", "Nombre", "Protocolo", "Equipo", "Tags", "Estado", "Acciones"]}>
                {data.results.map((d) => (
                  <tr key={d.id}>
                    <td className="px-3 py-2 font-medium">{d.code}</td>
                    <td className="px-3 py-2">{d.name}</td>
                    <td className="px-3 py-2">{DRIVER_LABEL[d.driver] ?? d.driver}</td>
                    <td className="px-3 py-2 font-technical text-xs text-muted">{target(d)}</td>
                    <td className="px-3 py-2">{d.tag_count}</td>
                    <td className="px-3 py-2">
                      {d.enabled ? <Badge tone={DEVICE_STATE[d.state]?.tone ?? "neutral"}>{DEVICE_STATE[d.state]?.label ?? d.state}</Badge>
                        : <Badge tone="neutral">Deshabilitado</Badge>}
                      {d.enabled && d.state === "backoff" && d.last_error && <p className="mt-1 text-xs text-danger">{driverReason(d.last_error)}</p>}
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap gap-1">
                        <Button variant="ghost" icon={Stethoscope} onClick={() => navigate(`/diagnostico?device=${d.id}`)}>Diagnóstico</Button>
                        {me.can_configure && <Button variant="ghost" icon={Plug} onClick={() => test(d)}>Probar</Button>}
                        {me.can_configure && d.driver === "opcua" && <Button variant="ghost" icon={FolderOpen} onClick={() => setBrowsing(d)}>Explorar</Button>}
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
      {editing && <DeviceWizard device={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={reload} />}
      {browsing && <BrowseDialog device={browsing} onClose={() => setBrowsing(null)} />}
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

/* Asistente de dispositivo ---------------------------------------------------------------------- */

type Draft = Record<string, string>;

function initialDraft(driver: DriverInfo | undefined, device: Device | null): Draft {
  const draft: Draft = {};
  for (const field of driver?.profile_fields ?? []) {
    const current = device?.endpoint_profile[field.key];
    draft[field.key] = current !== undefined && current !== null ? String(current) : field.default !== undefined ? String(field.default) : "";
  }
  return draft;
}

function toProfile(fields: ProfileField[], draft: Draft): Record<string, unknown> {
  const profile: Record<string, unknown> = {};
  for (const field of fields) {
    const raw = (draft[field.key] ?? "").trim();
    if (raw === "") continue;
    profile[field.key] = field.type === "int" ? Number(raw) : raw;
  }
  return profile;
}

export function DeviceWizard({ device, onClose, onSaved }: { device: Device | null; onClose: () => void; onSaved: () => void }) {
  const drivers = useQuery<{ results: DriverInfo[] }>("/drivers");
  const scenarios = useQuery<Page<Scenario>>("/simulator/scenarios?page_size=200");
  const [driverId, setDriverId] = useState<string | null>(device?.driver ?? null);
  const [code, setCode] = useState(device?.code ?? "");
  const [name, setName] = useState(device?.name ?? "");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [fields, setFields] = useState<Record<string, string[]>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [result, setResult] = useState<ConnectionResult | null>(null);
  const [busy, setBusy] = useState(false);
  const driver = drivers.data?.results.find((d) => d.id === driverId);
  const values = draft ?? initialDraft(driver, device);
  const set = (key: string, value: string) => setDraft({ ...values, [key]: value });

  async function testConnection() {
    if (!driver) return;
    setBusy(true);
    setResult(null);
    setMessage(null);
    try {
      const body = { driver: driver.id, endpoint_profile: toProfile(driver.profile_fields, values), device_id: device?.id };
      setResult(await api<ConnectionResult>("/devices/test-connection", { method: "POST", body }));
      setFields({});
    } catch (exc) {
      const error = exc as ApiError;
      setFields(error.fields);
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!driver) return;
    setBusy(true);
    const profile = toProfile(driver.profile_fields, values);
    try {
      if (device) {
        await api(`/devices/${device.id}`, { method: "PATCH", body: { row_version: device.row_version, name, endpoint_profile: profile } });
      } else {
        await api("/devices", { method: "POST", body: { code, name, driver: driver.id, endpoint_profile: profile } });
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

  if (!driverId) {
    return (
      <Modal title="Nuevo dispositivo: elige el protocolo" onClose={onClose}>
        <StateView loading={drivers.loading} error={drivers.error} empty={!drivers.data}>
          <div className="grid gap-3 sm:grid-cols-3">
            {drivers.data?.results.map((d) => (
              <button key={d.id} type="button" onClick={() => setDriverId(d.id)}
                className="ig-touch rounded-xl border border-line-strong p-4 text-left hover:border-accent hover:bg-accent-soft">
                <span className="block font-semibold text-heading">{d.label}</span>
                <span className="mt-1 block text-xs text-muted">{d.capabilities.slice(0, 4).join(" · ")}</span>
              </button>
            ))}
          </div>
        </StateView>
      </Modal>
    );
  }

  return (
    <Modal title={device ? `Editar ${device.code}` : `Nuevo dispositivo ${driver?.label ?? ""}`} onClose={onClose}
      footer={<>
        {!device && <Button onClick={() => { setDriverId(null); setDraft(null); setResult(null); }}>Cambiar protocolo</Button>}
        <Button onClick={onClose}>Cancelar</Button>
        {driver && driver.id !== "simulator" && <Button icon={Plug} disabled={busy} onClick={testConnection}>Probar conexión</Button>}
        <Button variant="primary" disabled={busy || !driver} onClick={save}>Guardar</Button>
      </>}>
      <StateView loading={drivers.loading} error={drivers.error} empty={!driver}>
        {driver && (
          <>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Código" error={fields.code} hint={device ? "El código no cambia." : undefined}>
                {(id) => <input id={id} className={inputClass} value={code} disabled={!!device} onChange={(e) => setCode(e.target.value)} />}
              </Field>
              <Field label="Nombre" error={fields.name}>
                {(id) => <input id={id} className={inputClass} value={name} onChange={(e) => setName(e.target.value)} />}
              </Field>
              {driver.profile_fields.map((field) => (
                <ProfileInput key={field.key} field={field} value={values[field.key] ?? ""} onChange={(v) => set(field.key, v)}
                  scenarios={driver.id === "simulator" ? scenarios.data?.results ?? [] : null} />
              ))}
            </div>
            {fields.endpoint_profile && (
              <ul role="alert" className="mt-3 list-disc pl-5 text-sm text-danger">
                {fields.endpoint_profile.map((item) => <li key={item}>{item}</li>)}
              </ul>
            )}
            {driver.id !== "simulator" && (
              <p className="mt-3 text-xs text-muted">
                Las contraseñas y certificados se indican como <code>env:NOMBRE</code>: el secreto vive en una variable de entorno del equipo, nunca en la base ni en pantalla.
              </p>
            )}
            {result && (
              <div role="status" className={`mt-3 rounded-lg p-3 text-sm ${result.ok ? "bg-success-soft text-success" : "bg-danger-soft text-danger"}`}>
                {result.ok ? `Conexión correcta (${result.latency_ms} ms).` : driverReason(result.detail)}
                {result.server_certificate_sha256 && result.detail === "server_certificate_untrusted" && (
                  <div className="mt-2 text-heading">
                    <p>Huella SHA-256 del certificado del servidor. Compárala con la que muestra el equipo antes de aceptarla:</p>
                    <p className="my-1 break-all font-technical text-xs">{result.server_certificate_sha256}</p>
                    <Button icon={ShieldCheck} onClick={() => { set("trusted_server_sha256", result.server_certificate_sha256!); setResult(null); }}>
                      Aceptar este certificado
                    </Button>
                  </div>
                )}
              </div>
            )}
            {message && !fields.endpoint_profile && <p role="alert" className="mt-3 text-sm text-danger">{message}</p>}
          </>
        )}
      </StateView>
    </Modal>
  );
}

function ProfileInput({ field, value, onChange, scenarios }: {
  field: ProfileField; value: string; onChange: (value: string) => void; scenarios: Scenario[] | null;
}) {
  if (field.key === "scenario" && scenarios) {
    return (
      <Field label={field.label}>
        {(id) => (
          <select id={id} className={inputClass} value={value} onChange={(e) => onChange(e.target.value)}>
            <option value="">Sin escenario (semilla 0, sin fallas)</option>
            {scenarios.map((s) => <option key={s.id} value={s.code}>{s.code} · {s.name}</option>)}
          </select>
        )}
      </Field>
    );
  }
  if (field.type === "choice") {
    return (
      <Field label={field.label}>
        {(id) => (
          <select id={id} className={inputClass} value={value} onChange={(e) => onChange(e.target.value)}>
            {field.choices?.map((choice) => <option key={choice} value={choice}>{choice}</option>)}
          </select>
        )}
      </Field>
    );
  }
  if (field.type === "readonly") {
    return (
      <Field label={field.label} hint="Se llena al aceptar el certificado del servidor.">
        {(id) => <input id={id} className={`${inputClass} font-technical text-xs`} value={value} readOnly />}
      </Field>
    );
  }
  const hint = field.type === "int" && field.min !== undefined ? `De ${field.min} a ${field.max}.` : field.type === "secret" ? "Solo env:NOMBRE." : undefined;
  return (
    <Field label={field.label} hint={hint}>
      {(id) => (
        <input id={id} className={inputClass} type={field.type === "int" ? "number" : "text"} min={field.min} max={field.max}
          placeholder={field.type === "secret" ? "env:NOMBRE" : undefined} value={value} required={field.required}
          onChange={(e) => onChange(e.target.value)} />
      )}
    </Field>
  );
}

/* Exploración OPC UA ---------------------------------------------------------------------------- */

function codeFor(prefix: string, item: BrowseItem): string {
  const base = (item.display_name || item.browse_name).normalize("NFD").replace(/[^A-Za-z0-9_.-]/g, "-").replace(/-+/g, "-");
  return `${prefix}${base}`.slice(0, 64).toUpperCase();
}

export function BrowseDialog({ device, onClose }: { device: Device; onClose: () => void }) {
  const [path, setPath] = useState<{ node_id: string | null; label: string }[]>([{ node_id: null, label: "Objetos" }]);
  const [items, setItems] = useState<BrowseItem[] | null>(null);
  const [truncated, setTruncated] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Record<string, BrowseItem>>({});
  const [prefix, setPrefix] = useState(`${device.code}-`);
  const [report, setReport] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const current = path[path.length - 1];

  useEffect(() => {
    let alive = true;
    setItems(null);
    setError(null);
    api<{ items: BrowseItem[]; truncated: boolean }>(`/devices/${device.id}/browse`, { method: "POST", body: current.node_id ? { node_id: current.node_id } : {} })
      .then((data) => { if (alive) { setItems(data.items); setTruncated(data.truncated); } })
      .catch((exc: ApiError) => alive && setError(exc.message));
    return () => { alive = false; };
  }, [device.id, current.node_id]);

  async function createTags(dryRun: boolean) {
    setBusy(true);
    const rows = Object.values(selected).map((item) => ({
      code: codeFor(prefix, item), name: item.display_name || item.browse_name, address: item.node_id, data_type: item.suggested_type ?? "float",
    }));
    try {
      const result = await api<ImportResult>("/tags/import", {
        method: "POST", body: { device_id: device.id, format: "json", content: JSON.stringify(rows), dry_run: dryRun },
      });
      setReport(result);
      if (result.imported) setSelected({});
    } catch (exc) {
      setError((exc as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  const count = Object.keys(selected).length;
  return (
    <Modal title={`Explorar ${device.code}`} onClose={onClose}
      footer={<>
        <Button onClick={onClose}>Cerrar</Button>
        <Button disabled={!count || busy} onClick={() => createTags(true)}>Validar {count} tags</Button>
        <Button variant="primary" disabled={!count || busy || !report?.valid} onClick={() => createTags(false)}>Crear tags</Button>
      </>}>
      <nav aria-label="Ruta" className="mb-3 flex flex-wrap items-center gap-1 text-sm">
        {path.map((step, index) => (
          <span key={`${step.node_id}-${index}`} className="flex items-center gap-1">
            {index > 0 && <ChevronRight size={14} aria-hidden="true" />}
            <button type="button" className="rounded px-1 text-accent-text underline-offset-2 hover:underline"
              onClick={() => setPath(path.slice(0, index + 1))}>{step.label}</button>
          </span>
        ))}
      </nav>
      {error && <p role="alert" className="mb-3 rounded-lg bg-danger-soft p-3 text-sm text-danger">{error}</p>}
      <StateView loading={items === null && !error} empty={items !== null && items.length === 0} emptyText="Este nodo no tiene hijos.">
        <Table head={["", "Nodo", "Clase", "Tipo", ""]}>
          {items?.map((item) => (
            <tr key={item.node_id}>
              <td className="px-3 py-2">
                {item.node_class === "Variable" && (
                  <input type="checkbox" aria-label={`Seleccionar ${item.display_name}`} className="h-5 w-5"
                    checked={!!selected[item.node_id]}
                    onChange={(e) => {
                      const next = { ...selected };
                      if (e.target.checked) next[item.node_id] = item; else delete next[item.node_id];
                      setSelected(next);
                      setReport(null);
                    }} />
                )}
              </td>
              <td className="px-3 py-2"><span className="font-medium">{item.display_name}</span><span className="block font-technical text-xs text-muted">{item.node_id}</span></td>
              <td className="px-3 py-2 text-muted">{item.node_class}</td>
              <td className="px-3 py-2 text-muted">{item.data_type ?? "—"}</td>
              <td className="px-3 py-2">
                {item.node_class !== "Variable" && (
                  <Button variant="ghost" icon={ChevronRight} onClick={() => setPath([...path, { node_id: item.node_id, label: item.display_name }])}>Abrir</Button>
                )}
              </td>
            </tr>
          ))}
        </Table>
      </StateView>
      {truncated && <p className="mt-2 text-xs text-warning">Se muestran los primeros 500 nodos.</p>}
      <div className="mt-3 max-w-xs">
        <Field label="Prefijo del código de los tags">
          {(id) => <input id={id} className={inputClass} value={prefix} onChange={(e) => { setPrefix(e.target.value); setReport(null); }} />}
        </Field>
      </div>
      {report && <ImportReport report={report} />}
    </Modal>
  );
}

export function ImportReport({ report }: { report: ImportResult }) {
  if (report.imported) return <p role="status" className="mt-3 rounded-lg bg-success-soft p-3 text-sm text-success">Se crearon {report.imported} tags.</p>;
  if (report.valid) return <p role="status" className="mt-3 rounded-lg bg-info-soft p-3 text-sm text-info">Las {report.rows} filas son válidas. Ya puedes importarlas.</p>;
  return (
    <div role="alert" className="mt-3 rounded-lg bg-danger-soft p-3 text-sm text-danger">
      <p className="font-semibold">Hay {report.errors.length} filas con errores; no se importó nada.</p>
      <ul className="mt-1 list-disc pl-5">
        {report.errors.slice(0, 50).map((item) => (
          <li key={`${item.row}-${item.code}`}>{item.row ? `Fila ${item.row}` : "Archivo"}{item.code ? ` (${item.code})` : ""}: {item.errors.join(" ")}</li>
        ))}
      </ul>
    </div>
  );
}
