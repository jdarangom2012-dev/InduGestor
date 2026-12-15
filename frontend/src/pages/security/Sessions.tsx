import { useState } from "react";
import { LogOut } from "lucide-react";
import { api } from "../../api/client";
import type { AdminUser, Page, Session } from "../../api/security";
import { describeAgent, formatDateTime } from "../../api/security";
import { useAuth } from "../../auth/AuthProvider";
import { Alert } from "../../components/Alert";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import type { Column } from "../../components/data/DataTable";
import { Button } from "../../components/form/Form";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { updateParams } from "../../router";
import { buildQuery, dangerRowButton, FilterBar, FilterSelect, ListSection, listParams, NO_CAPS, NoAccess, rowButton, SearchField, SecurityLayout } from "./common";

export function SessionState({ row }: { row: Session }) {
  if (row.current) return <StatusBadge tone="accent">Esta sesión</StatusBadge>;
  if (row.active) return <StatusBadge tone="success">Activa</StatusBadge>;
  return <StatusBadge tone="neutral">{row.revoked_at ? "Cerrada" : "Vencida"}</StatusBadge>;
}

export const sessionColumns = (withUser: boolean): Column<Session>[] => [
  ...(withUser ? [{ key: "user", label: "Usuario", render: (s: Session) => <span><b className="font-technical">{s.user.username}</b><small className="block text-muted">{s.user.display_name}</small></span> }] : []),
  { key: "device", label: "Equipo", render: (s) => <span>{describeAgent(s.user_agent)}<small className="block text-muted">{s.ip_address ?? "IP desconocida"}</small></span> },
  { key: "created", label: "Inicio", render: (s) => formatDateTime(s.created_at) },
  { key: "seen", label: "Última actividad", render: (s) => formatDateTime(s.last_seen_at) },
  { key: "state", label: "Estado", render: (s) => <span><SessionState row={s} />{s.revoked_at && <small className="mt-1 block text-muted">{formatDateTime(s.revoked_at)}{s.revoked_by ? ` · ${s.revoked_by.username}` : ""}{s.revoke_reason ? ` · ${s.revoke_reason}` : ""}</small>}</span> },
];

/** Sesiones de los usuarios del alcance; revocación con motivo (se rechazan en la siguiente solicitud). */
export function Sessions({ params }: { params: URLSearchParams }) {
  const caps = useAuth().user?.capabilities ?? NO_CAPS;
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<Session | "all" | null>(null);
  const search = params.get("buscar") ?? "";
  const user = params.get("usuario") ?? "";
  const active = params.get("estado") ?? "true";
  const paging = listParams(params, "");
  const list = useApi<Page<Session>>(caps.revoke_sessions ? buildQuery("/security/sessions/", { search, user, active: active === "todas" ? "" : active }, { page: paging.page, pageSize: paging.pageSize }) : null, version);
  const target = useApi<AdminUser>(caps.revoke_sessions && user ? `/security/users/${user}/` : null);

  if (!caps.revoke_sessions) return <SecurityLayout route="/seguridad/sesiones" title="Sesiones" description="Sesiones abiertas."><NoAccess /></SecurityLayout>;

  return (
    <SecurityLayout
      route="/seguridad/sesiones"
      title="Sesiones"
      description="Sesiones de los usuarios de tu alcance. Revocar una sesión la cierra en su siguiente solicitud."
      actions={user && target.data?.capabilities.revoke_sessions && <Button type="button" variant="secondary" onClick={() => setRevoking("all")}><LogOut size={17} aria-hidden="true" />Cerrar todas sus sesiones</Button>}
    >
      {notice && <div className="mb-4"><Alert tone="success">{notice}</Alert></div>}
      {user && (
        <p className="mb-3 text-sm text-muted">
          Usuario: <b className="text-fg">{target.data ? `${target.data.username} · ${target.data.display_name}` : user}</b>{" "}
          <button type="button" className={rowButton} onClick={() => updateParams({ usuario: null, pagina: null })}>Ver todos</button>
        </p>
      )}
      <FilterBar label="Filtrar sesiones">
        {!user && <SearchField value={search} placeholder="Usuario o nombre" />}
        <FilterSelect label="Estado" param="estado" value={active === "true" ? "" : active} options={[["false", "Cerradas o vencidas"], ["todas", "Todas"]]} all="Activas" />
      </FilterBar>
      <ListSection
        label="Listado de sesiones"
        state={list}
        columns={sessionColumns(!user)}
        rowKey={(s) => s.id}
        filtered={Boolean(search || user || active !== "true")}
        emptyText="No hay sesiones activas."
        actions={(s) => s.active && !s.current && (
          <button type="button" className={dangerRowButton} onClick={() => setRevoking(s)} aria-label={`Revocar sesión de ${s.user.username}`}><LogOut size={16} aria-hidden="true" />Revocar</button>
        )}
      />
      {revoking && (
        <ConfirmDialog
          title={revoking === "all" ? "Cerrar todas las sesiones" : "Revocar sesión"}
          message={revoking === "all" ? `Se cerrarán todas las sesiones de ${target.data?.username ?? "este usuario"}.` : `Se cerrará la sesión de ${revoking.user.username} en ${describeAgent(revoking.user_agent)}.`}
          confirmLabel="Revocar"
          requireReason
          destructive
          onConfirm={async (reason) => {
            const result = revoking === "all"
              ? await api<{ revoked: number }>(`/security/users/${user}/sessions/`, { method: "POST", body: { reason } })
              : await api<{ revoked: number }>(`/security/sessions/${revoking.id}/revoke/`, { method: "POST", body: { reason } });
            setRevoking(null);
            setNotice(result.revoked === 1 ? "Se revocó 1 sesión." : `Se revocaron ${result.revoked} sesiones.`);
            setVersion((v) => v + 1);
          }}
          onClose={() => setRevoking(null)}
        />
      )}
    </SecurityLayout>
  );
}
