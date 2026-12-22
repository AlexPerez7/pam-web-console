import { useQueryClient } from "@tanstack/react-query";
import { RefreshCw, WifiOff } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { useServerReachable } from "@/lib/connection";
import { applyUpdate, useUpdateReady } from "@/lib/pwa";

const VPN_HINT = "Verifique que FortiClient esté conectado.";

/** Avisos flotantes de la PWA (docs/specs/pwa.md, tanda 2), arriba al
 *  centro para no chocar con los toasts (abajo a la derecha) ni con la
 *  barra de selección de Plataformas (abajo al centro):
 *  - sin conexión con el servidor durante la sesión (se va sola con la
 *    siguiente respuesta). Sin sesión no se muestra: ahí está la pantalla
 *    completa `OfflineScreen`, o el error del propio login;
 *  - versión nueva disponible, que se aplica al tocar "Actualizar". */
export function PwaStatus() {
  const { operator } = useAuth();
  const reachable = useServerReachable() || !operator;
  const updateReady = useUpdateReady();
  const [updateDismissed, setUpdateDismissed] = useState(false);
  const qc = useQueryClient();

  const showUpdate = updateReady && !updateDismissed;
  if (reachable && !showUpdate) return null;

  return (
    <div className="pointer-events-none fixed inset-x-3 top-3 z-[60] flex flex-col items-center gap-2 print:hidden">
      {!reachable && (
        <div
          role="alert"
          className="pointer-events-auto flex w-full max-w-md flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-border bg-card px-3 py-2 text-sm shadow-lg animate-in fade-in-0 slide-in-from-top-2"
        >
          <WifiOff className="size-4 shrink-0 text-danger-ink" aria-hidden="true" />
          <span className="min-w-0 flex-1">
            <span className="font-semibold text-navy-900">Sin conexión con PAM Web Console.</span>{" "}
            <span className="text-muted-foreground">{VPN_HINT}</span>
          </span>
          <Button
            size="sm"
            variant="outline"
            className="max-md:h-11 max-md:w-full"
            onClick={() => void qc.refetchQueries({ type: "active" })}
          >
            Reintentar
          </Button>
        </div>
      )}
      {showUpdate && (
        <div
          role="status"
          className="pointer-events-auto flex w-full max-w-md flex-wrap items-center gap-x-3 gap-y-2 rounded-lg bg-navy-900 px-3 py-2 text-sm text-white shadow-lg animate-in fade-in-0 slide-in-from-top-2"
        >
          <RefreshCw className="size-4 shrink-0" aria-hidden="true" />
          <span className="min-w-0 flex-1 font-medium">Hay una versión nueva de PAM Web Console.</span>
          <div className="flex gap-2 max-md:w-full max-md:*:h-11 max-md:*:flex-1">
            <Button
              size="sm"
              variant="ghost"
              className="text-white hover:bg-white/10 hover:text-white"
              onClick={() => setUpdateDismissed(true)}
            >
              Más tarde
            </Button>
            <Button size="sm" variant="secondary" onClick={applyUpdate}>
              Actualizar
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

/** Pantalla completa cuando la app abre (desde la caché del service worker)
 *  y no llega al servidor: en vez del login o del error del navegador. */
export function OfflineScreen() {
  return (
    <div className="flex h-dvh items-center justify-center bg-background p-6">
      <div className="flex max-w-sm flex-col items-center gap-3 text-center">
        <span className="flex size-12 items-center justify-center rounded-full bg-muted">
          <WifiOff className="size-6 text-danger-ink" aria-hidden="true" />
        </span>
        <h1 className="text-lg font-bold text-navy-900">No hay conexión con PAM Web Console</h1>
        <p className="text-sm text-muted-foreground">
          {VPN_HINT} PAM Web Console sólo se alcanza desde la red o por la VPN.
        </p>
        <Button className="mt-2 max-md:h-11 max-md:w-full" onClick={() => location.reload()}>
          <RefreshCw className="size-4" />
          Reintentar
        </Button>
      </div>
    </div>
  );
}
