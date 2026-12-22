import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Copy, Loader2, X } from "lucide-react";
import { useMemo, useState } from "react";
import { SafeMemberPicker } from "@/components/SafeMemberPicker";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/lib/api";
import { PERMISSION_LABELS } from "@/lib/permissions";
import type {
  SafeMemberCopyExecuteResponse,
  SafeMemberCopyPreviewResponse,
  SafeMemberCopyRow,
} from "@/lib/types";

const MIN_REASON = 8;

type Principal = { member_name: string; member_type: string; search_in: string };
type Obj = Record<string, unknown>;

const asPrincipal = (o: Obj | null): Principal | null =>
  o && typeof o.member_name === "string" && o.member_name
    ? {
        member_name: o.member_name,
        member_type: String(o.member_type ?? "User"),
        search_in: String(o.search_in ?? "Vault"),
      }
    : null;

const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

function StatusCell({ row }: { row: SafeMemberCopyRow }) {
  if (row.ok) return <Badge variant="success">se agrega</Badge>;
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-warning-ink">{row.message}</span>
      {row.status === "different" && row.diff.length > 0 && (
        <span className="text-muted-foreground">
          {row.diff
            .map((d) => `${d.field}: ${d.from ? "sí" : "no"} → ${d.to ? "sí" : "no"}`)
            .join(" · ")}
        </span>
      )}
    </div>
  );
}

/** "Copiar membresías" de la página Safes: da a uno o más destinos (usuarios,
 *  grupos o roles) los mismos permisos que un usuario origen tiene en las
 *  safes donde es miembro DIRECTO. Lo heredado por rol de Identity o grupo se
 *  informa y no se copia; un destino que ya es miembro no se toca. Preview
 *  por par safe-destino y ejecución par por par. Confirmación: escribir el
 *  nombre exacto del origen. Ver `docs/specs/safe-member-copy.md`. */
export function SafeMemberCopyDialog({ tenant }: { tenant: string }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState<Principal | null>(null);
  const [targets, setTargets] = useState<Principal[]>([]);
  const [pending, setPending] = useState<Principal | null>(null);
  const [pickerKey, setPickerKey] = useState(0);
  const [copyExpiration, setCopyExpiration] = useState(false);
  const [preview, setPreview] = useState<SafeMemberCopyPreviewResponse | null>(null);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [reason, setReason] = useState("");
  const [confirmText, setConfirmText] = useState("");
  const [done, setDone] = useState<SafeMemberCopyExecuteResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function reset() {
    setOpen(false);
    setSource(null);
    setTargets([]);
    setPending(null);
    setPickerKey((k) => k + 1);
    setCopyExpiration(false);
    setPreview(null);
    setChecked(new Set());
    setReason("");
    setConfirmText("");
    setDone(null);
    setError(null);
  }

  const pendingError =
    pending && source && same(pending.member_name, source.member_name)
      ? "el destino no puede ser el mismo usuario origen"
      : pending && targets.some((t) => same(t.member_name, pending.member_name))
        ? "ya está en la lista de destinos"
        : null;

  function addTarget() {
    if (!pending || pendingError) return;
    setTargets((cur) => [...cur, pending]);
    setPending(null);
    setPickerKey((k) => k + 1); // limpia el buscador para el siguiente
  }

  // el destino elegido en el buscador cuenta aunque no se haya apretado
  // "Agregar a los destinos": con un solo destino ese paso sobra
  const effectiveTargets = pending && !pendingError ? [...targets, pending] : targets;

  async function doPreview() {
    if (!source || effectiveTargets.length === 0) return;
    const finalTargets = effectiveTargets;
    if (finalTargets !== targets) {
      setTargets(finalTargets);
      setPending(null);
      setPickerKey((k) => k + 1);
    }
    setLoading(true);
    setError(null);
    try {
      const res = await api<SafeMemberCopyPreviewResponse>(
        `/tenants/${tenant}/safes/members/copy/preview`,
        {
          method: "POST",
          body: {
            source_member: source.member_name,
            targets: finalTargets,
            copy_expiration: copyExpiration,
          },
        },
      );
      setPreview(res);
      setChecked(new Set(res.direct.map((d) => d.safe_id)));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  const rows = useMemo(
    () => (preview?.rows ?? []).filter((r) => checked.has(r.safe_id)),
    [preview, checked],
  );
  const validRows = rows.filter((r) => r.ok);
  // a ejecutar sólo van las safes tildadas con al menos un par que se agrega;
  // el tope del backend cuenta safes enviadas por destinos
  const execSafeIds = [...new Set(validRows.map((r) => r.safe_id))];
  const pairs = execSafeIds.length * targets.length;
  const overCap = preview ? pairs > preview.cap : false;

  async function execute() {
    if (!source) return;
    setLoading(true);
    setError(null);
    try {
      const result = await api<SafeMemberCopyExecuteResponse>(
        `/tenants/${tenant}/safes/members/copy`,
        {
          method: "POST",
          body: {
            source_member: source.member_name,
            targets,
            copy_expiration: copyExpiration,
            safe_ids: execSafeIds,
            reason,
            confirm: confirmText,
          },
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

  function toggle(id: string) {
    setChecked((cur) => {
      const next = new Set(cur);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const totalSafes = preview?.direct.length ?? 0;
  const allChecked = totalSafes > 0 && checked.size === totalSafes;
  const someChecked = checked.size > 0 && !allChecked;

  function toggleAll() {
    setChecked(allChecked ? new Set() : new Set(preview?.direct.map((d) => d.safe_id) ?? []));
  }

  const sourceName = source?.member_name ?? "";
  const nameOf = (id: string) => preview?.direct.find((d) => d.safe_id === id)?.safe_name ?? id;

  return (
    <>
      <Button variant="outline" size="sm" onClick={() => setOpen(true)}>
        <Copy className="size-3.5" />
        Copiar membresías
      </Button>
      <Dialog open={open} onOpenChange={(o) => !o && reset()}>
        <DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto">
          <DialogTitle>Copiar membresías de safes</DialogTitle>

          {done ? (
            <div className="flex flex-col gap-3">
              <Alert variant={done.failed.length === 0 ? "success" : "warning"}>
                <div className="flex items-start gap-2">
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0" />
                  <span>
                    {done.added.length} membresía(s) agregada(s)
                    {done.skipped.length > 0 ? `, ${done.skipped.length} salteada(s)` : ""}
                    {done.failed.length > 0 ? `, ${done.failed.length} fallaron` : ""}.
                  </span>
                </div>
              </Alert>
              {done.failed.length + done.skipped.length > 0 && (
                <div className="max-h-64 overflow-y-auto rounded-lg border border-border">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-border text-left text-muted-foreground">
                        <th className="px-3 py-1.5 font-medium">Safe</th>
                        <th className="px-3 py-1.5 font-medium">Destino</th>
                        <th className="px-3 py-1.5 font-medium">Resultado</th>
                      </tr>
                    </thead>
                    <tbody>
                      {done.failed.map((f) => (
                        <tr key={`f:${f.safe_id}:${f.target}`} className="border-t border-border">
                          <td className="px-3 py-1.5 font-medium">{nameOf(f.safe_id)}</td>
                          <td className="px-3 py-1.5">{f.target}</td>
                          <td className="px-3 py-1.5 text-danger-ink">{f.error}</td>
                        </tr>
                      ))}
                      {done.skipped.map((s) => (
                        <tr key={`s:${s.safe_id}:${s.target}`} className="border-t border-border">
                          <td className="px-3 py-1.5 font-medium">{nameOf(s.safe_id)}</td>
                          <td className="px-3 py-1.5">{s.target}</td>
                          <td className="px-3 py-1.5 text-warning-ink">{s.reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ) : (
            <div className="flex flex-col gap-4">
              {/* siempre montado (oculto al previsualizar): "cambiar origen o
                  destinos" vuelve con lo que el operador ya había elegido */}
              <div className={preview ? "hidden" : "flex flex-col gap-4"}>
                <section>
                  <p className="mb-1.5 text-sm font-medium">1. Usuario origen</p>
                  <p className="mb-2 text-xs text-muted-foreground">
                    Se copian sus permisos en las safes donde es miembro directo.
                  </p>
                  <SafeMemberPicker
                    tenant={tenant}
                    principalOnly
                    onChange={(o) => setSource(asPrincipal(o))}
                  />
                </section>

                <section>
                  <p className="mb-1.5 text-sm font-medium">2. Destinos</p>
                  {targets.length > 0 && (
                    <ul className="mb-2 flex flex-wrap gap-1.5">
                      {targets.map((t) => (
                        <li
                          key={t.member_name}
                          className="flex items-center gap-1 rounded-full border border-border bg-card py-0.5 pl-2.5 pr-1 text-xs"
                        >
                          {t.member_name}
                          <button
                            onClick={() =>
                              setTargets((cur) => cur.filter((x) => x.member_name !== t.member_name))
                            }
                            aria-label={`Quitar ${t.member_name} de los destinos`}
                            className="rounded-full p-0.5 hover:bg-muted"
                          >
                            <X className="size-3" />
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                  <SafeMemberPicker
                    key={pickerKey}
                    tenant={tenant}
                    principalOnly
                    onChange={(o) => setPending(asPrincipal(o))}
                  />
                  {pendingError && <p className="mt-1 text-xs text-danger-ink">{pendingError}</p>}
                  <p className="mt-1 text-xs text-muted-foreground">
                    Para copiar a más de un destino, agregue cada uno con el botón.
                  </p>
                  <Button
                    size="sm"
                    variant="outline"
                    className="mt-2"
                    disabled={!pending || !!pendingError}
                    onClick={addTarget}
                  >
                    Agregar a los destinos
                  </Button>
                </section>

                <label className="flex items-center gap-2 text-xs">
                  <input
                    type="checkbox"
                    className="size-3.5 accent-primary"
                    checked={copyExpiration}
                    onChange={(e) => setCopyExpiration(e.target.checked)}
                  />
                  Copiar también la fecha de vencimiento de la membresía (si el origen la tiene)
                </label>

                <Button
                  size="sm"
                  className="self-start"
                  disabled={!source || effectiveTargets.length === 0 || loading}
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
                      Origen: <span className="font-medium">{preview.source_member}</span> →{" "}
                      {preview.targets.join(", ")}
                    </span>
                    <Badge variant={overCap ? "warning" : "success"}>
                      {validRows.length} de {rows.length} pares se agregan
                    </Badge>
                    <button
                      onClick={() => setPreview(null)}
                      className="text-xs text-sky-600 hover:underline"
                    >
                      cambiar origen o destinos
                    </button>
                  </div>

                  {preview.warnings.map((w) => (
                    <Alert key={w} variant="warning">
                      {w}
                    </Alert>
                  ))}

                  {preview.direct.length === 0 ? (
                    <Alert variant="warning">
                      {preview.source_member} no es miembro directo de ninguna safe: no hay nada
                      que copiar.
                    </Alert>
                  ) : (
                    <div className="max-h-72 overflow-y-auto rounded-lg border border-border">
                      <table className="w-full text-xs">
                        <thead>
                          <tr className="border-b border-border text-left text-muted-foreground">
                            <th className="w-8 px-3 py-1.5">
                              <input
                                type="checkbox"
                                className="size-3.5 accent-primary"
                                aria-label={allChecked ? "Destildar todas las safes" : "Tildar todas las safes"}
                                title={allChecked ? "Destildar todas" : "Tildar todas"}
                                checked={allChecked}
                                ref={(el) => {
                                  if (el) el.indeterminate = someChecked;
                                }}
                                onChange={toggleAll}
                              />
                            </th>
                            <th className="px-3 py-1.5 font-medium">Safe y permisos del origen</th>
                            <th className="px-3 py-1.5 font-medium">Destino</th>
                            <th className="px-3 py-1.5 font-medium">Estado</th>
                          </tr>
                        </thead>
                        <tbody>
                          {preview.direct.map((d) => {
                            const safeRows = preview.rows.filter((r) => r.safe_id === d.safe_id);
                            return safeRows.map((r, i) => (
                              <tr
                                key={`${r.safe_id}:${r.target}`}
                                className={
                                  "border-t border-border align-top" +
                                  (checked.has(d.safe_id) ? "" : " opacity-50")
                                }
                              >
                                {i === 0 && (
                                  <>
                                    <td className="px-3 py-1.5" rowSpan={safeRows.length}>
                                      <input
                                        type="checkbox"
                                        className="size-3.5 accent-primary"
                                        aria-label={`Copiar la safe ${d.safe_name}`}
                                        checked={checked.has(d.safe_id)}
                                        onChange={() => toggle(d.safe_id)}
                                      />
                                    </td>
                                    <td className="px-3 py-1.5" rowSpan={safeRows.length}>
                                      <span className="font-medium">{d.safe_name}</span>
                                      {d.admin && (
                                        <Badge variant="warning" className="ml-1.5">
                                          administra
                                        </Badge>
                                      )}
                                      <div className="text-muted-foreground">
                                        {d.permissions
                                          .map((k) => PERMISSION_LABELS[k] ?? k)
                                          .join(", ") || "—"}
                                      </div>
                                    </td>
                                  </>
                                )}
                                <td className="px-3 py-1.5">{r.target}</td>
                                <td className="px-3 py-1.5">
                                  <StatusCell row={r} />
                                </td>
                              </tr>
                            ));
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {preview.inherited.length > 0 && (
                    <details className="rounded-md border border-border bg-muted/30 px-3 py-2 text-xs">
                      <summary className="cursor-pointer font-medium text-muted-foreground">
                        Acceso heredado, no se copia ({preview.inherited.length})
                      </summary>
                      <p className="mt-2 text-muted-foreground">
                        El origen llega a estas safes por un rol de Identity o un grupo. Si los
                        destinos necesitan el mismo acceso, agréguelos a ese rol o grupo.
                      </p>
                      <ul className="mt-2 flex flex-col gap-1">
                        {preview.inherited.map((h) => (
                          <li key={h.safe_id}>
                            <span className="font-medium">{h.safe_name}</span>{" "}
                            <span className="text-muted-foreground">— {h.via.join("; ")}</span>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}

                  {overCap && (
                    <Alert variant="warning">
                      Son {pairs} pares safe-destino y el máximo por lote es {preview.cap}.
                      Destilde safes o quite destinos y copie el resto en otro lote.
                    </Alert>
                  )}

                  {validRows.length > 0 && (
                    <>
                      <label className="text-xs font-medium text-muted-foreground">
                        Razón (queda en el audit, mínimo {MIN_REASON} caracteres)
                        <textarea
                          value={reason}
                          onChange={(e) => setReason(e.target.value)}
                          rows={2}
                          className="mt-1 w-full rounded-md border border-input bg-card px-2 py-1.5 text-sm"
                          placeholder="ej. pedido del cliente: mismos permisos que el origen; ticket OPS-1234"
                        />
                      </label>
                      <label className="text-xs font-medium text-muted-foreground">
                        Para confirmar, escriba el nombre exacto del usuario origen (
                        <span className="font-mono">{sourceName}</span>)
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
                          reason.trim().length < MIN_REASON ||
                          confirmText.trim() !== sourceName.trim() ||
                          overCap ||
                          loading
                        }
                        onClick={execute}
                      >
                        {loading && <Loader2 className="size-3.5 animate-spin" />}
                        Copiar {validRows.length} membresía(s)
                      </Button>
                    </>
                  )}
                </>
              )}

              {error && <Alert variant="destructive">{error}</Alert>}
            </div>
          )}

          <DialogFooter>
            <Button variant="ghost" onClick={reset}>
              {done ? "Cerrar" : "Cancelar"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
