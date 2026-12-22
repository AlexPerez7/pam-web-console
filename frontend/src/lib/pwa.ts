import { useSyncExternalStore } from "react";

// Registro del service worker y aviso de versión nueva (docs/specs/pwa.md,
// tanda 2). El SW (`sw/sw.js`, generado en el build por el plugin de
// vite.config.ts) sólo guarda la interfaz; nunca toca /api.
//
// Cada deploy genera un sw.js distinto: el navegador lo detecta, instala
// la versión nueva y la deja esperando. Aquí se avisa ("Hay una versión
// nueva") y recién al tocar "Actualizar" se activa y se recarga: no se
// recarga sola porque puede haber un formulario a medio llenar.

let waiting: ServiceWorker | null = null;
const listeners = new Set<() => void>();

function setWaiting(w: ServiceWorker) {
  waiting = w;
  for (const l of listeners) l();
}

export function registerServiceWorker() {
  // la demo estática vive en una subruta y no usa service worker
  if (import.meta.env.VITE_DEMO === "true") return;
  if (!import.meta.env.PROD || !("serviceWorker" in navigator)) return;
  window.addEventListener("load", async () => {
    try {
      const reg = await navigator.serviceWorker.register("/sw.js");
      // sin `controller` es la primera instalación: no hay nada que actualizar
      const offer = (w: ServiceWorker | null) => {
        if (w && navigator.serviceWorker.controller) setWaiting(w);
      };
      offer(reg.waiting);
      reg.addEventListener("updatefound", () => {
        const w = reg.installing;
        w?.addEventListener("statechange", () => {
          if (w.state === "installed") offer(w);
        });
      });
      // buscar versión nueva al volver a la app (celular) y cada 30 min con
      // la pestaña abierta (PC)
      const check = () => void reg.update().catch(() => {});
      document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") check();
      });
      setInterval(check, 30 * 60 * 1000);
    } catch {
      /* sin service worker la app funciona igual que antes */
    }
  });
}

/** Activa la versión que espera y recarga cuando toma el control. */
export function applyUpdate() {
  const w = waiting;
  if (!w) {
    location.reload();
    return;
  }
  navigator.serviceWorker.addEventListener("controllerchange", () => location.reload(), {
    once: true,
  });
  w.postMessage("skip-waiting");
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useUpdateReady(): boolean {
  return useSyncExternalStore(subscribe, () => waiting !== null);
}
