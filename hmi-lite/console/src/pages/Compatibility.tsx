import { Check, X } from "lucide-react";
import { type DriverInfo } from "../api";
import { Badge, Card, PageHeader, StateView, Table, useQuery } from "../ui";

const CAPABILITIES: [string, string][] = [
  ["batch_read", "Lectura en lote"],
  ["block_planning", "Agrupa direcciones en bloques"],
  ["byte_order", "Orden de bytes configurable"],
  ["word_order", "Orden de palabras configurable"],
  ["subscription", "Suscripción a cambios"],
  ["polling", "Lectura periódica"],
  ["browse", "Exploración de nodos"],
  ["security_sign_encrypt", "Firma y cifrado"],
  ["username_auth", "Usuario y contraseña"],
  ["namespace_uri", "Dirección por URI del espacio de nombres"],
  ["scenarios", "Escenarios y fallas"],
];

export function Compatibility() {
  const { data, error, loading } = useQuery<{ results: DriverInfo[] }>("/drivers");
  const drivers = data?.results ?? [];
  return (
    <>
      <PageHeader title="Compatibilidad" subtitle="Solo se declara lo probado. Ningún modelo físico de PLC está certificado todavía." />
      <StateView loading={loading} error={error} empty={!data}>
        <div className="grid gap-4">
          <Card title="Capacidades por protocolo">
            <Table head={["Capacidad", ...drivers.map((d) => d.label)]}>
              {CAPABILITIES.map(([key, label]) => (
                <tr key={key}>
                  <td className="px-3 py-2">{label}</td>
                  {drivers.map((d) => (
                    <td key={d.id} className="px-3 py-2">
                      {d.capabilities.includes(key)
                        ? <span className="inline-flex items-center gap-1 text-success"><Check size={16} aria-hidden="true" /> Sí</span>
                        : <span className="inline-flex items-center gap-1 text-muted"><X size={16} aria-hidden="true" /> No</span>}
                    </td>
                  ))}
                </tr>
              ))}
              <tr>
                <td className="px-3 py-2">Escritura en el equipo</td>
                {drivers.map((d) => <td key={d.id} className="px-3 py-2"><Badge tone="neutral">Deshabilitada</Badge></td>)}
              </tr>
            </Table>
          </Card>
          {drivers.map((d) => (
            <Card key={d.id} title={`${d.label} · versión ${d.version}`}>
              <dl className="grid gap-3 text-sm sm:grid-cols-2">
                <div><dt className="text-muted">Librería</dt><dd>{d.library}</dd></div>
                <div><dt className="text-muted">Tipos de dato</dt><dd>{d.data_types.join(", ")}</dd></div>
                <div className="sm:col-span-2"><dt className="text-muted">Probado contra</dt><dd>{d.tested_against.join(" · ")}</dd></div>
                <div className="sm:col-span-2"><dt className="text-muted">Direcciones</dt><dd>{d.address_help}</dd></div>
                <div className="sm:col-span-2"><dt className="text-muted">Límites</dt>
                  <dd className="font-technical text-xs">{Object.entries(d.limits).map(([k, v]) => `${k}: ${v}`).join(" · ")}</dd></div>
              </dl>
            </Card>
          ))}
        </div>
      </StateView>
    </>
  );
}
