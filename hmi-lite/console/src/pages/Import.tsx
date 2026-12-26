import { FileUp, ShieldCheck, Upload } from "lucide-react";
import { useState } from "react";
import { useSession } from "../App";
import { ApiError, DRIVER_LABEL, api, type Device, type DriverInfo, type ImportResult, type Page } from "../api";
import { Button, Card, Field, PageHeader, StateView, Table, inputClass, useQuery } from "../ui";
import { ImportReport } from "./Devices";

const EXAMPLE: Record<string, string> = {
  modbus_tcp: "code;name;address;data_type;unit;poll_interval_ms\nHORNO-TEMP;Temperatura del horno;hr:4:float32;float;°C;1000\nMOTOR-1;Motor en marcha;co:0;bool;;1000",
  opcua: 'code;name;address;data_type;unit\nLINEA-TEMP;Temperatura;"ns=2;s=Linea1.Temperatura";float;°C',
  simulator: "code;name;address;data_type\nSIM-RAMPA;Rampa;ramp(min=0, max=100, period=60);float",
};

export function ImportPage() {
  const me = useSession();
  const devices = useQuery<Page<Device>>("/devices?page_size=200");
  const drivers = useQuery<{ results: DriverInfo[] }>("/drivers");
  const [deviceId, setDeviceId] = useState("");
  const [format, setFormat] = useState<"csv" | "json">("csv");
  const [content, setContent] = useState("");
  const [report, setReport] = useState<ImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const device = devices.data?.results.find((d) => d.id === deviceId);
  const driver = drivers.data?.results.find((d) => d.id === device?.driver);

  async function run(dryRun: boolean) {
    setBusy(true);
    setError(null);
    try {
      setReport(await api<ImportResult>("/tags/import", { method: "POST", body: { device_id: deviceId, format, content, dry_run: dryRun } }));
    } catch (exc) {
      setError((exc as ApiError).message);
      setReport(null);
    } finally {
      setBusy(false);
    }
  }

  async function readFile(file: File) {
    setContent(await file.text());
    setFormat(file.name.toLowerCase().endsWith(".json") ? "json" : "csv");
    setReport(null);
  }

  if (!me.can_configure) {
    return (
      <>
        <PageHeader title="Importar tags" />
        <StateView error={new ApiError(403, "permission_denied", "")} />
      </>
    );
  }

  return (
    <>
      <PageHeader title="Importar tags" subtitle="Primero se validan todas las filas sin guardar nada; luego se importan todas o ninguna. Hasta 1.000 por archivo." />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Archivo">
          <div className="flex flex-col gap-4">
            <Field label="Dispositivo">
              {(id) => (
                <select id={id} className={inputClass} value={deviceId} onChange={(e) => { setDeviceId(e.target.value); setReport(null); }}>
                  <option value="">Elige un dispositivo</option>
                  {devices.data?.results.map((d) => <option key={d.id} value={d.id}>{d.code} · {DRIVER_LABEL[d.driver] ?? d.driver}</option>)}
                </select>
              )}
            </Field>
            <Field label="Formato">
              {(id) => (
                <select id={id} className={inputClass} value={format} onChange={(e) => { setFormat(e.target.value as "csv" | "json"); setReport(null); }}>
                  <option value="csv">CSV (coma o punto y coma)</option>
                  <option value="json">JSON (lista de objetos)</option>
                </select>
              )}
            </Field>
            <label className="ig-touch flex cursor-pointer items-center gap-2 rounded-lg border border-dashed border-line-strong p-3 text-sm text-muted hover:bg-subtle">
              <FileUp size={18} aria-hidden="true" /> Cargar archivo CSV o JSON
              <input type="file" accept=".csv,.json,text/csv,application/json" className="sr-only"
                onChange={(e) => e.target.files?.[0] && readFile(e.target.files[0])} />
            </label>
            {device && (
              <Button onClick={() => { setContent(EXAMPLE[device.driver] ?? ""); setFormat("csv"); setReport(null); }}>Usar ejemplo de {DRIVER_LABEL[device.driver]}</Button>
            )}
          </div>
        </Card>
        <div className="lg:col-span-2">
          <Card title="Contenido" actions={
            <div className="flex gap-2">
              <Button icon={ShieldCheck} disabled={!deviceId || !content || busy} onClick={() => run(true)}>Validar</Button>
              <Button variant="primary" icon={Upload} disabled={!deviceId || !content || busy || !report?.valid || report.imported > 0} onClick={() => run(false)}>Importar</Button>
            </div>
          }>
            <label htmlFor="import-content" className="sr-only">Contenido del archivo</label>
            <textarea id="import-content" className={`${inputClass} h-56 font-technical text-xs`} value={content}
              onChange={(e) => { setContent(e.target.value); setReport(null); }}
              placeholder="code;name;address;data_type;unit;poll_interval_ms" />
            <p className="mt-2 text-xs text-muted">
              En CSV con punto y coma, las direcciones OPC UA van entre comillas. Columnas: code, name, address, data_type (bool, int, float o string), unit, poll_interval_ms, scale, offset, deadband, min_value, max_value y enabled.
              {driver && <> Direcciones de {driver.label}: {driver.address_help}</>}
            </p>
            {error && <p role="alert" className="mt-3 text-sm text-danger">{error}</p>}
            {report && <ImportReport report={report} />}
            {report && report.preview.length > 0 && (
              <div className="mt-3">
                <Table head={["Código", "Nombre", "Dirección", "Tipo"]}>
                  {report.preview.map((row) => (
                    <tr key={row.code}>
                      <td className="px-3 py-2 font-medium">{row.code}</td>
                      <td className="px-3 py-2">{row.name}</td>
                      <td className="px-3 py-2 font-technical text-xs">{row.address}</td>
                      <td className="px-3 py-2">{row.data_type}</td>
                    </tr>
                  ))}
                </Table>
              </div>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}
