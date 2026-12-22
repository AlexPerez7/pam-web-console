import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { toast } from "@/components/ui/toast";
import { RULE_LABEL } from "@/lib/alertRules";
import { api } from "@/lib/api";
import type { AlertItem } from "@/lib/types";

// Silencia una alerta (docs/specs/alertas-reconocer-silenciar.md): mientras dure
// no se manda nada a Teams, pero la alerta sigue visible en /alerts. Pide
// duración y motivo; `approver+` (el backend lo valida).

const MIN_REASON = 5;
const DURATIONS = [
  { hours: 1, label: "1 hora" },
  { hours: 4, label: "4 horas" },
  { hours: 24, label: "24 horas" },
  { hours: 72, label: "3 días" },
  { hours: 168, label: "7 días" },
  { hours: 720, label: "30 días" },
];

export function AlertSilenceDialog({
  alert,
  onClose,
}: {
  alert: AlertItem | null;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [hours, setHours] = useState(24);
  const [scope, setScope] = useState<"one" | "all">("one");
  const [reason, setReason] = useState("");

  const create = useMutation({
    mutationFn: () =>
      api("/alerts/silences", {
        method: "POST",
        body: {
          rule: alert!.rule,
          tenant_id: alert!.tenant_id,
          target: scope === "one" ? alert!.target : null,
          hours,
          reason: reason.trim(),
        },
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["alerts"] });
      qc.invalidateQueries({ queryKey: ["alert-silences"] });
      toast({ title: "Alerta silenciada", variant: "info" });
      setReason("");
      onClose();
    },
  });

  return (
    <Dialog open={!!alert} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogTitle>Silenciar alerta</DialogTitle>
        {alert && (
          <p className="text-sm text-muted-foreground">
            {alert.summary}
            <br />
            Mientras dure el silencio no se avisa por Teams (ni nueva, ni empeoró, ni resuelta). La
            alerta se sigue evaluando y se ve aquí.
          </p>
        )}
        <label className="text-xs font-medium text-muted-foreground">
          Duración
          <select
            value={hours}
            onChange={(e) => setHours(Number(e.target.value))}
            className="mt-1 w-full rounded-md border border-input bg-card px-2 py-1.5 text-sm"
          >
            {DURATIONS.map((d) => (
              <option key={d.hours} value={d.hours}>
                {d.label}
              </option>
            ))}
          </select>
        </label>
        {alert?.tenant_id && (
          <label className="text-xs font-medium text-muted-foreground">
            Alcance
            <select
              value={scope}
              onChange={(e) => setScope(e.target.value as "one" | "all")}
              className="mt-1 w-full rounded-md border border-input bg-card px-2 py-1.5 text-sm"
            >
              <option value="one">Solo esta alerta ({alert.target})</option>
              <option value="all">
                Todas las de «{RULE_LABEL[alert.rule] ?? alert.rule}» en este tenant
              </option>
            </select>
          </label>
        )}
        <label className="text-xs font-medium text-muted-foreground">
          Motivo (queda en el audit)
          <textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
            maxLength={300}
            className="mt-1 w-full rounded-md border border-input bg-card px-2 py-1.5 text-sm"
          />
        </label>
        {create.isError && <Alert variant="destructive">{(create.error as Error).message}</Alert>}
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Volver
          </Button>
          <Button
            onClick={() => create.mutate()}
            disabled={reason.trim().length < MIN_REASON || create.isPending}
          >
            {create.isPending && <Loader2 className="size-4 animate-spin" />}
            Silenciar
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
