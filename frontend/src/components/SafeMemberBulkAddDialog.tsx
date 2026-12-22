import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Loader2 } from "lucide-react";
import { useState } from "react";
import { SafeMemberPicker } from "@/components/SafeMemberPicker";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/lib/api";
import type { SafeMemberBulkExecuteResponse, SafeMemberBulkPreviewResponse } from "@/lib/types";

const MIN_REASON = 8;

type Obj = Record<string, unknown>;

/** Diálogo "Agregar miembro a N safe(s)" de la página Safes: el MISMO miembro
 *  (usuario, grupo o rol) con los mismos permisos en todas las safes elegidas.
 *  Preview por safe y ejecución una por una — una que falla no aborta el
 *  resto. Sin `Plan.confirm_phrase`: la confirmación es escribir el nombre
 *  exacto del miembro. `safes` mapea `safeUrlId` -> nombre, para listar por
 *  nombre incluso las safes elegidas en búsquedas anteriores. Ver
 *  `docs/specs/safe-member-bulk-add.md`. */
export function SafeMemberBulkAddDialog({
  tenant,
  safes,
  onClose,
  onDone,
}: {
  tenant: string;
  safes: Map<string, string>;
  onClose: () => void;
  onDone: () => void;
}) {
  const qc = useQueryClient();
  const [changes, setChanges] = useState<Obj | null>(null);
  const [reason, setReason] = useState("");
  const [confirmText, setConfirmText] = useState("");
  const [preview, setPreview] = useState<SafeMemberBulkPreviewResponse | null>(null);
  const [done, setDone] = useState<SafeMemberBulkExecuteResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const safeIds = [...safes.keys()];
  const open = safeIds.length > 0;
  const memberName = String(changes?.member_name ?? "");
  const nameOf = (id: string) => safes.get(id) ?? id;

  function reset() {
    setChanges(null);
    setReason("");
    setConfirmText("");
    setPreview(null);
    setDone(null);
    setError(null);
    onClose();
  }

  async function doPreview() {
    if (!changes) return;
    setLoading(true);
    setError(null);
    try {
      setPreview(
        await api<SafeMemberBulkPreviewResponse>(
          `/tenants/${tenant}/safes/members/bulk-add/preview`,
          { method: "POST", body: { safe_ids: safeIds, changes } },
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  async function execute() {
    setLoading(true);
    setError(null);
    try {
      const result = await api<SafeMemberBulkExecuteResponse>(
        `/tenants/${tenant}/safes/members/bulk-add`,
        {
          method: "POST",
          body: { safe_ids: safeIds, changes, reason, confirm: confirmText },
        },
      );
      setDone(result);
      qc.invalidateQueries({ queryKey: ["safe-members", tenant] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  const warnings = [...new Set(preview?.rows.flatMap((r) => r.warnings ?? []) ?? [])];

  return (
    <Dialog open={open} onOpenChange={(o) => !o && reset()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogTitle>Agregar miembro a {safeIds.length} safe(s)</DialogTitle>

        {done ? (
          <div className="flex flex-col gap-3">
            <Alert variant={done.failed.length === 0 ? "success" : "warning"}>
              <div className="flex items-start gap-2">
                <CheckCircle2 className="mt-0.5 size-4 shrink-0" />
                <span>
                  {memberName} agregado a {done.added.length} de {done.total} safes
                  {done.failed.length > 0 ? `, ${done.failed.length} fallaron` : ""}.
                </span>
              </div>
            </Alert>
            {done.failed.length > 0 && (
              <div className="max-h-64 overflow-y-auto rounded-lg border border-border">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-border text-left text-muted-foreground">
                      <th className="px-3 py-1.5 font-medium">Safe</th>
                      <th className="px-3 py-1.5 font-medium">Error</th>
                    </tr>
                  </thead>
                  <tbody>
                    {done.failed.map((f) => (
                      <tr key={f.safe_id} className="border-t border-border">
                        <td className="px-3 py-1.5 font-medium">{nameOf(f.safe_id)}</td>
                        <td className="px-3 py-1.5 text-destructive">{f.error}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            <details className="rounded-md border border-border bg-muted/30 px-3 py-2 text-xs">
              <summary className="cursor-pointer font-medium text-muted-foreground">
                Safes seleccionadas ({safeIds.length})
              </summary>
              <ul className="mt-2 flex max-h-28 flex-wrap gap-1.5 overflow-y-auto">
                {safeIds.map((id) => (
                  <li key={id} className="rounded-full border border-border bg-card px-2 py-0.5">
                    {nameOf(id)}
                  </li>
                ))}
              </ul>
            </details>

            {/* siempre montado (oculto al previsualizar): "cambiar miembro o
                permisos" vuelve con lo que el operador ya había elegido */}
            <div className={preview ? "hidden" : "flex flex-col gap-3"}>
              <SafeMemberPicker tenant={tenant} onChange={setChanges} />
              <Button
                size="sm"
                className="self-start"
                disabled={!changes || loading}
                onClick={doPreview}
              >
                {loading && <Loader2 className="size-3.5 animate-spin" />}
                Previsualizar
              </Button>
            </div>

            {preview && (
              <>
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <span>
                    Miembro: <span className="font-medium">{memberName}</span>
                  </span>
                  <Badge variant={preview.invalid === 0 ? "success" : "warning"}>
                    {preview.valid} de {preview.total} válidas
                  </Badge>
                  <button
                    onClick={() => setPreview(null)}
                    className="text-xs text-sky-600 hover:underline"
                  >
                    cambiar miembro o permisos
                  </button>
                </div>
                {warnings.map((w) => (
                  <Alert key={w} variant="warning">
                    {w}
                  </Alert>
                ))}
                <div className="max-h-64 overflow-y-auto rounded-lg border border-border">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-border text-left text-muted-foreground">
                        <th className="px-3 py-1.5 font-medium">Safe</th>
                        <th className="px-3 py-1.5 font-medium">Estado</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.rows.map((r) => (
                        <tr key={r.safe_id} className="border-t border-border">
                          <td className="px-3 py-1.5 font-medium">{nameOf(r.safe_id)}</td>
                          <td className="px-3 py-1.5">
                            {r.ok ? (
                              <Badge variant="success">se agrega</Badge>
                            ) : (
                              <span className="text-warning-ink">{r.error}</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {preview.valid > 0 && (
                  <>
                    <label className="text-xs font-medium text-muted-foreground">
                      Razón (queda en el audit, mínimo {MIN_REASON} caracteres)
                      <textarea
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        rows={2}
                        className="mt-1 w-full rounded-md border border-input bg-card px-2 py-1.5 text-sm"
                        placeholder="ej. onboarding del grupo de auditoría; ticket OPS-1234"
                      />
                    </label>
                    <label className="text-xs font-medium text-muted-foreground">
                      Para confirmar, escriba el nombre exacto del miembro (
                      <span className="font-mono">{memberName}</span>)
                      <input
                        value={confirmText}
                        onChange={(e) => setConfirmText(e.target.value)}
                        className="mt-1 h-9 w-full rounded-md border border-input bg-card px-2 text-sm"
                      />
                    </label>
                    <Button
                      size="sm"
                      className="self-start"
                      disabled={
                        reason.trim().length < MIN_REASON || confirmText !== memberName || loading
                      }
                      onClick={execute}
                    >
                      {loading && <Loader2 className="size-3.5 animate-spin" />}
                      Agregar a {preview.valid} safe(s)
                    </Button>
                  </>
                )}
              </>
            )}

            {error && <Alert variant="destructive">{error}</Alert>}
          </div>
        )}

        <DialogFooter>
          <Button
            variant="ghost"
            onClick={() => {
              if (done) onDone();
              reset();
            }}
          >
            {done ? "Cerrar" : "Cancelar"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
