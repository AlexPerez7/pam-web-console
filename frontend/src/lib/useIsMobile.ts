import { useSyncExternalStore } from "react";

// "Celular" = por debajo de `md` de Tailwind (768 px), el mismo corte que usa
// AppShell para ocultar la barra lateral (docs/specs/done/vista-mobile.md). Usar
// sólo donde cambia la ESTRUCTURA (tabla ↔ tarjetas, menú); lo puramente
// visual va con clases `md:`.
const QUERY = "(max-width: 767px)";

function subscribe(onChange: () => void): () => void {
  const mql = window.matchMedia(QUERY);
  mql.addEventListener("change", onChange);
  return () => mql.removeEventListener("change", onChange);
}

export function useIsMobile(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(QUERY).matches,
    () => false,
  );
}
