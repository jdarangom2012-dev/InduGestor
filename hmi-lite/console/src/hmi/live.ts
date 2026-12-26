import { useEffect, useState } from "react";
import type { AlarmSnapshot, Value } from "../api";

export interface LiveState {
  connected: boolean;
  /** El canal se cortó al menos una vez: los valores mostrados pueden estar viejos. */
  stale: boolean;
  values: Record<string, Value>;
  alarms: AlarmSnapshot | null;
}

/**
 * Canal en vivo (Server-Sent Events) del nodo: valores de los tags pedidos y alarmas.
 *
 * El navegador reconecta solo (el servidor indica ``retry``). Mientras está desconectado los
 * valores se marcan viejos y la pantalla muestra «Desconectado»; al volver llega todo de nuevo.
 */
export function useLive(tagIds: string[], withAlarms = true): LiveState {
  const key = [...new Set(tagIds)].sort().join(",");
  const [state, setState] = useState<LiveState>({ connected: false, stale: false, values: {}, alarms: null });
  useEffect(() => {
    const query = new URLSearchParams();
    if (key) query.set("tags", key);
    if (!withAlarms) query.set("alarms", "false");
    const source = new EventSource(`/api/local/v1/live?${query}`);
    source.addEventListener("open", () => setState((prev) => ({ ...prev, connected: true, stale: false })));
    source.addEventListener("error", () => setState((prev) => ({ ...prev, connected: false, stale: true })));
    source.addEventListener("values", (event) => {
      const items = JSON.parse((event as MessageEvent).data) as Value[];
      setState((prev) => {
        const values = { ...prev.values };
        for (const item of items) values[item.tag_id] = item;
        return { ...prev, connected: true, stale: false, values };
      });
    });
    source.addEventListener("alarms", (event) => {
      const alarms = JSON.parse((event as MessageEvent).data) as AlarmSnapshot;
      setState((prev) => ({ ...prev, alarms }));
    });
    return () => source.close();
  }, [key, withAlarms]);
  return state;
}
