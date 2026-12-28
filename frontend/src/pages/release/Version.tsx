import { useState, type ReactNode } from "react";
import { version } from "../../../package.json";
import { CheckCircle2, Download, PackageCheck, ShieldAlert, XCircle } from "lucide-react";
import { ApiError } from "../../api/client";
import { downloadDiagnostics, type Backups, type Compatibility, type Diagnostics, type LastVerified, type ReleaseInfo } from "../../api/release";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { useCaps } from "../catalog/common";
import { HealthBadge, Panel, bytes, formatDateTime } from "../reporting/common";
import { NoAccess } from "../security/common";

/** Versión de la interfaz compilada (de package.json, la misma del manifiesto de liberación). */
export const FRONTEND_VERSION: string = version;

const CONFIG_LABELS: Record<string, string> = {
  debug_off: "Modo depuración apagado", production: "Entorno de producción", secure_cookies: "Cookies seguras",
  hsts: "HSTS (solo HTTPS)", ssl_redirect: "Redirección a HTTPS", trusted_proxies: "Proxy de confianza declarado",
  allowed_hosts: "Nombres del servidor declarados", shared_cache: "Caché compartida (Redis)", email_smtp: "Correo SMTP configurado",
  import_files_key: "Clave de archivos cifrados", backup_dir: "Carpeta de respaldos", restore_server: "Servidor alterno para restaurar",
  persistent_connections: "Conexiones persistentes a la base",
};
const SOURCE_LABELS = { job: "Comando", report: "Reporte", integration: "Integración", import: "Importación" } as const;

function Warn({ children }: { children: ReactNode }) {
  return <div role="status" className="rounded-xl border border-warning/40 bg-warning-soft px-4 py-3 text-sm font-medium text-warning">{children}</div>;
}

function Check({ ok, children }: { ok: boolean; children: string }) {
  return (
    <li className="flex items-center gap-2 text-sm">
      {ok ? <CheckCircle2 size={16} className="text-success" aria-hidden="true" /> : <XCircle size={16} className="text-warning" aria-hidden="true" />}
      <span>{children}</span>
      <span className="sr-only">{ok ? "sí" : "no"}</span>
    </li>
  );
}

export function VerifiedBackup({ item, stale }: { item: LastVerified | null; stale: boolean }) {
  if (!item) return <Warn>Aún no hay un respaldo con restauración verificada. Un respaldo solo cuenta cuando se restauró en un servidor alterno.</Warn>;
  return (
    <div className="space-y-2 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        <b className="text-heading">{formatDateTime(item.backup.started_at)}</b>
        <StatusBadge tone={stale ? "warning" : "success"}>{stale ? "Más de 8 días" : "Verificado"}</StatusBadge>
      </p>
      <p className="text-muted">
        {item.backup.file_name} · {bytes(item.backup.size_bytes)} · versión {item.backup.app_version}. Restaurado en {item.target_label} el {formatDateTime(item.created_at)}
        {typeof item.checks.tables === "number" ? ` (${String(item.checks.tables)} tablas, ${String(item.checks.rows)} filas idénticas)` : ""}.
      </p>
    </div>
  );
}

export function ReleaseVersionPage() {
  const caps = useCaps();
  const release = useApi<ReleaseInfo>(caps.view_release ? "/meta/release/" : null);
  const compat = useApi<Compatibility>(caps.view_release ? "/meta/compatibility/" : null);
  const backups = useApi<Backups>(caps.view_release ? "/operations/backups/?page_size=10" : null);
  const diag = useApi<Diagnostics>(caps.view_system_diagnostics ? "/operations/diagnostics/" : null);
  const [message, setMessage] = useState<{ tone: "success" | "danger"; text: string } | null>(null);
  if (!caps.view_release && !caps.view_system_diagnostics) return <NoAccess />;
  const download = async () => {
    try {
      const name = await downloadDiagnostics();
      setMessage({ tone: "success", text: `Diagnóstico descargado: ${name}. No contiene contraseñas, claves ni direcciones.` });
    } catch (reason) {
      setMessage({ tone: "danger", text: reason instanceof ApiError ? reason.message : "No se pudo descargar." });
    }
  };
  const info = release.data;
  const frontendMismatch = info?.manifest?.frontend && info.manifest.frontend.version !== FRONTEND_VERSION;
  return (
    <>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-sm font-semibold text-accent-text">Administración</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-heading sm:text-3xl">Versión y diagnóstico</h1>
          <p className="mt-2 text-sm text-muted">Qué versión está instalada, con qué es compatible, el último respaldo verificado y un diagnóstico para soporte sin secretos.</p>
        </div>
        {caps.view_system_diagnostics && <Button type="button" variant="secondary" onClick={() => void download()}><Download size={16} aria-hidden="true" />Descargar diagnóstico</Button>}
      </div>
      {message && <div className="mb-4"><Alert tone={message.tone}>{message.text}</Alert></div>}
      <div className="grid gap-4 lg:grid-cols-2">
        {caps.view_release && (
          <Panel title="Versión instalada" actions={info && <StatusBadge tone={info.matches ? "success" : "warning"}>{info.matches ? "Manifiesto al día" : "Revisar manifiesto"}</StatusBadge>}>
            {release.error ? <ApiErrorView error={release.error} onRetry={release.reload} /> : !info ? <StateView state="loading" /> : (
              <div className="space-y-3 text-sm">
                <p className="flex items-center gap-2 text-lg font-bold text-heading"><PackageCheck size={20} aria-hidden="true" />InduGestor MES {info.running.version}</p>
                <dl className="grid grid-cols-2 gap-3">
                  <div><dt className="text-muted">Compilación</dt><dd className="font-technical text-heading">{info.running.build}</dd></div>
                  <div><dt className="text-muted">Interfaz</dt><dd className="font-technical text-heading">{FRONTEND_VERSION}</dd></div>
                  <div><dt className="text-muted">Migraciones pendientes</dt><dd className={info.pending_migrations ? "font-semibold text-warning" : "font-semibold text-heading"}>{info.pending_migrations}</dd></div>
                  <div><dt className="text-muted">Manifiesto</dt><dd className="font-technical text-heading">{info.manifest ? `${info.manifest.sha256.slice(0, 12)} · ${formatDateTime(info.manifest.created_at)}` : "Sin generar"}</dd></div>
                </dl>
                {!info.manifest && <Warn>Falta generar el manifiesto de esta instalación (paso «release_manifest» de la guía de instalación).</Warn>}
                {frontendMismatch && <Warn>La interfaz abierta ({FRONTEND_VERSION}) no es la del manifiesto ({info.manifest?.frontend?.version}). Recarga la página.</Warn>}
                {info.manifest && (
                  <p className="text-muted">Python {info.manifest.components.python} · Django {info.manifest.components.django} · PostgreSQL {info.manifest.components.postgresql} · {info.manifest.migrations.count} migraciones · interfaz {info.manifest.frontend ? `${info.manifest.frontend.files} archivos` : "sin huella"}</p>
                )}
              </div>
            )}
          </Panel>
        )}
        {caps.view_release && (
          <Panel title="Compatibilidad">
            {compat.error ? <ApiErrorView error={compat.error} onRetry={compat.reload} /> : !compat.data ? <StateView state="loading" /> : (
              <ul className="space-y-2">
                <Check ok>{`API ${compat.data.api_versions.join(", ")}`}</Check>
                <Check ok={compat.data.postgresql_ok}>{`PostgreSQL ${compat.data.postgresql.found} (se requiere ${compat.data.postgresql.required_major})`}</Check>
                <Check ok>{`HMI Lite ${compat.data.hmi_lite_min} o superior (se instala aparte)`}</Check>
                {(compat.data.edge_nodes ?? []).map((n) => (
                  <Check key={n.version ?? "none"} ok={n.supported}>{`${n.count} nodo(s) edge con HMI Lite ${n.version ?? "sin versión reportada"}`}</Check>
                ))}
              </ul>
            )}
          </Panel>
        )}
        {caps.view_release && (
          <Panel title="Último respaldo verificado">
            {backups.error ? <ApiErrorView error={backups.error} onRetry={backups.reload} /> : !backups.data ? <StateView state="loading" /> : (
              <>
                <VerifiedBackup item={backups.data.last_verified} stale={backups.data.stale} />
                {backups.data.results.length > 0 && (
                  <ul className="mt-4 divide-y divide-line rounded-xl border border-line text-sm">
                    {backups.data.results.map((b) => (
                      <li key={b.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                        <span>{formatDateTime(b.started_at)} · {b.kind_label} · {b.status === "succeeded" ? bytes(b.size_bytes) : b.error}</span>
                        <StatusBadge tone={b.status === "failed" ? "danger" : b.verified ? "success" : b.pruned_at ? "neutral" : "info"}>
                          {b.status === "failed" ? "Fallido" : b.verified ? "Verificado" : b.pruned_at ? "Retirado" : "Sin verificar"}
                        </StatusBadge>
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
          </Panel>
        )}
        {caps.view_system_diagnostics && (
          <Panel title="Diagnóstico" actions={diag.data && <HealthBadge status={diag.data.health.status} />}>
            {diag.error ? <ApiErrorView error={diag.error} onRetry={diag.reload} /> : !diag.data ? <StateView state="loading" /> : (
              <div className="space-y-4">
                <ul className="grid gap-1 sm:grid-cols-2">
                  {Object.entries(diag.data.config).map(([k, v]) => <Check key={k} ok={v}>{CONFIG_LABELS[k] ?? k}</Check>)}
                </ul>
                <div>
                  <h3 className="flex items-center gap-2 text-sm font-semibold text-heading"><ShieldAlert size={15} aria-hidden="true" />Últimos errores (7 días)</h3>
                  {diag.data.errors.length === 0 ? <p className="mt-1 text-sm text-muted">Sin errores registrados.</p> : (
                    <ul className="mt-2 space-y-1 text-sm">
                      {diag.data.errors.map((e, i) => (
                        <li key={`${e.code}-${i}`} className="flex flex-wrap justify-between gap-2">
                          <span><b className="text-heading">{SOURCE_LABELS[e.source]}</b> <span className="font-technical">{e.code}</span>{e.plant ? ` · ${e.plant}` : ""}</span>
                          <span className="text-xs text-muted">{formatDateTime(e.at)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <p className="text-xs text-muted">Generado {formatDateTime(diag.data.generated_at)} · Solo códigos y estados: nunca contraseñas, claves, direcciones ni contenido.</p>
              </div>
            )}
          </Panel>
        )}
      </div>
    </>
  );
}
