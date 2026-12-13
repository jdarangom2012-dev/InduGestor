import type { ApiError } from "../../api/client";
import { StateView } from "../StateView";

/** Traduce un error de la API al estado visual correspondiente (sin conexión, sin permiso, no encontrado, error). */
export function ApiErrorView({ error, onRetry, compact }: { error: ApiError; onRetry?: () => void; compact?: boolean }) {
  if (error.status === 0) return <StateView state="offline" onRetry={onRetry} compact={compact} />;
  if (error.status === 401)
    return <StateView state="forbidden" title="Tu sesión terminó" description="Vuelve a iniciar sesión para continuar." compact={compact} />;
  if (error.status === 403) return <StateView state="forbidden" correlationId={error.correlationId} compact={compact} />;
  if (error.status === 404)
    return <StateView state="empty" title="No encontrado" description="El registro no existe o no pertenece a tu alcance organizacional." compact={compact} />;
  if (error.status === 400)
    return <StateView state="error" title="Consulta no válida" description={error.message} correlationId={error.correlationId} onRetry={onRetry} compact={compact} />;
  return <StateView state="error" correlationId={error.correlationId} onRetry={onRetry} compact={compact} />;
}
