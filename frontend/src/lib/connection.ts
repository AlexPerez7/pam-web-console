import { useSyncExternalStore } from "react";

// ¿Se llega al servidor? (docs/specs/pwa.md, tanda 2). Lo marca `api.ts`:
// un `fetch` que falla sin respuesta (VPN caída, servidor apagado) lo pone
// en `false`; cualquier respuesta HTTP, aunque sea un error, lo vuelve a
// `true`. Desde el celular, "sin red" casi nunca es `navigator.onLine`
// (el teléfono tiene internet): es que FortiClient no está conectado.

let reachable = true;
const listeners = new Set<() => void>();

function set(value: boolean) {
  if (value === reachable) return;
  reachable = value;
  for (const l of listeners) l();
}

export const markReachable = () => set(true);
export const markUnreachable = () => set(false);

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useServerReachable(): boolean {
  return useSyncExternalStore(subscribe, () => reachable);
}
