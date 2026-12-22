import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { toast, toastError } from "@/components/ui/toast";
import { RULE_LABEL } from "@/lib/alertRules";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import type { AlertSettingsResponse, AlertThresholdKey } from "@/lib/types";

// Configuración del motor de alertas (corte 3 de docs/specs/alertas-pagina.md),
// solo `platform_admin`. Lo guardado aquí pisa al entorno; "Restablecer" borra
// el valor guardado y vuelve al del entorno. Cada cambio queda en el audit log.


const THRESHOLD_LABEL: Record<AlertThresholdKey, { label: string; hint: string; unit: string }> = {
  approval_stale_hours: {
    label: "Aprobación pendiente",
    hint: "Una solicitud sin decidir por más de este tiempo abre la alerta.",
    unit: "horas",
  },
  renotify_after_hours: {
    label: "Re-aviso",
    hint: "Una alerta que sigue abierta vuelve a avisar cada este tiempo.",
    unit: "horas",
  },
  stale_instance_days: {
    label: "Instancia fantasma",
    hint: "Una instancia de componente sin conectarse por más días que esto deja de contar como caída.",
    unit: "días",
  },
};

type ListKey = "disabled_rules" | "silent_rules";

function ThresholdRow({ k, data }: { k: AlertThresholdKey; data: AlertSettingsResponse }) {
  const qc = useQueryClient();
  const s = data.settings[k];
  const { min, max } = data.thresholds[k];
  const meta = THRESHOLD_LABEL[k];
  const [draft, setDraft] = useState(String(s.value));
  const n = Number(draft);
  const valid = Number.isInteger(n) && n >= min && n <= max;

  const save = useMutation({
    mutationFn: (value: number | null) =>
      api<AlertSettingsResponse>(`/alerts/settings/${k}`, { method: "PUT", body: { value } }),
    onSuccess: (res) => {
      qc.setQueryData(["alert-settings"], res);
      setDraft(String(res.settings[k].value));
      toast({ title: "Ajuste guardado" });
    },
    onError: (e) => toastError("No se pudo guardar el ajuste", e),
  });

  return (
    <div className="flex flex-wrap items-end justify-between gap-3 border-b border-border py-3 last:border-0">
      <div className="min-w-0 max-w-md">
        <label htmlFor={`th-${k}`} className="text-sm font-medium">
          {meta.label}
        </label>
        <p className="text-xs text-muted-foreground">{meta.hint}</p>
        {s.overridden && (
          <p className="text-xs text-muted-foreground">
            Cambiado por {s.updated_by} el {fmtDateTime(s.updated_at)}. Valor del entorno:{" "}
            {s.default} {meta.unit}.
          </p>
        )}
      </div>
      <div className="flex items-center gap-2">
        <Input
          id={`th-${k}`}
          type="number"
          inputMode="numeric"
          min={min}
          max={max}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          className="w-24"
        />
        <span className="text-sm text-muted-foreground">{meta.unit}</span>
        <Button
          size="sm"
          disabled={!valid || n === s.value || save.isPending}
          onClick={() => save.mutate(n)}
        >
          Guardar
        </Button>
        {s.overridden && (
          <Button
            size="sm"
            variant="ghost"
            disabled={save.isPending}
            onClick={() => save.mutate(null)}
          >
            Restablecer
          </Button>
        )}
      </div>
    </div>
  );
}

// Palabras a ignorar en los avisos de status.cyberark.com (ej. "EPM" si ningún
// cliente usa ese producto). Se compara contra el asunto, sin distinguir
// mayúsculas. Los avisos ya abiertos que coinciden se borran sin avisar.
function VendorKeywordsRow({ data }: { data: AlertSettingsResponse }) {
  const qc = useQueryClient();
  const s = data.settings.vendor_ignored_keywords;
  const [draft, setDraft] = useState(s.value.join(", "));
  const words = draft
    .split(",")
    .map((w) => w.trim())
    .filter(Boolean);

  const save = useMutation({
    mutationFn: (value: string[] | null) =>
      api<AlertSettingsResponse>("/alerts/settings/vendor_ignored_keywords", {
        method: "PUT",
        body: { value },
      }),
    onSuccess: (res) => {
      qc.setQueryData(["alert-settings"], res);
      setDraft(res.settings.vendor_ignored_keywords.value.join(", "));
      toast({ title: "Ajuste guardado" });
    },
    onError: (e) => toastError("No se pudo guardar el ajuste", e),
  });

  return (
    <div className="flex flex-wrap items-end justify-between gap-3 py-3">
      <label className="min-w-[16rem] flex-1 text-sm">
        <span className="font-medium">Palabras a ignorar</span>
        <span className="block text-xs text-muted-foreground">
          Separadas por coma, por ejemplo: EPM. Un aviso cuyo asunto las contenga no genera alerta.
        </span>
        <Input
          className="mt-1"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="EPM, Aurora"
          aria-label="Palabras a ignorar en los avisos de CyberArk"
        />
      </label>
      <div className="flex items-center gap-2">
        <Button
          size="sm"
          disabled={save.isPending || draft.trim() === s.value.join(", ")}
          onClick={() => save.mutate(words)}
        >
          {save.isPending && <Loader2 className="size-4 animate-spin" />}
          Guardar
        </Button>
        {s.overridden && (
          <Button
            size="sm"
            variant="ghost"
            disabled={save.isPending}
            onClick={() => save.mutate(null)}
          >
            Restablecer
          </Button>
        )}
      </div>
    </div>
  );
}

export function AlertSettingsPanel() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["alert-settings"],
    queryFn: () => api<AlertSettingsResponse>("/alerts/settings"),
  });

  // `value: null` restablece el ajuste al del entorno
  const saveList = useMutation({
    mutationFn: (v: { key: ListKey; value: string[] | null }) =>
      api<AlertSettingsResponse>(`/alerts/settings/${v.key}`, {
        method: "PUT",
        body: { value: v.value },
      }),
    onSuccess: (res) => {
      qc.setQueryData(["alert-settings"], res);
      toast({ title: "Ajuste guardado" });
    },
    onError: (e) => toastError("No se pudo guardar el ajuste", e),
  });

  if (q.isPending) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" /> Cargando…
      </div>
    );
  }
  if (q.isError) return <Alert variant="destructive">{(q.error as Error).message}</Alert>;

  const { rules, settings } = q.data;
  const toggle = (key: ListKey, rule: string, on: boolean) => {
    const cur = settings[key].value;
    saveList.mutate({ key, value: on ? [...cur, rule] : cur.filter((r) => r !== rule) });
  };

  return (
    <div className="flex flex-col gap-6">
      <section aria-labelledby="alert-rules-h">
        <h2 id="alert-rules-h" className="text-base font-semibold">
          Reglas
        </h2>
        <p className="text-sm text-muted-foreground">
          Una regla apagada no se evalúa y sus alertas abiertas se borran. Una regla en silencio se
          evalúa y se ve en esta página, pero no avisa a Teams.
        </p>
        <div className="mt-2 rounded-lg border border-border">
          {rules.map((rule) => {
            const enabled = !settings.disabled_rules.value.includes(rule);
            const notifies = !settings.silent_rules.value.includes(rule);
            return (
              <div
                key={rule}
                className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3 last:border-0"
              >
                <span className="text-sm font-medium">{RULE_LABEL[rule] ?? rule}</span>
                <div className="flex items-center gap-5 text-sm">
                  <label className="flex items-center gap-2">
                    <Switch
                      checked={enabled}
                      disabled={saveList.isPending}
                      onCheckedChange={(on) => toggle("disabled_rules", rule, !on)}
                    />
                    Activa
                  </label>
                  <label className="flex items-center gap-2">
                    <Switch
                      checked={notifies}
                      disabled={!enabled || saveList.isPending}
                      onCheckedChange={(on) => toggle("silent_rules", rule, !on)}
                    />
                    Avisa a Teams
                  </label>
                </div>
              </div>
            );
          })}
        </div>
        {(["disabled_rules", "silent_rules"] as const).some((k) => settings[k].overridden) && (
          <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
            <span>Hay valores cambiados desde la UI.</span>
            {(["disabled_rules", "silent_rules"] as const).map(
              (key) =>
                settings[key].overridden && (
                  <Button
                    key={key}
                    size="sm"
                    variant="ghost"
                    disabled={saveList.isPending}
                    onClick={() => saveList.mutate({ key, value: null })}
                  >
                    {key === "disabled_rules"
                      ? "Restablecer reglas activas"
                      : "Restablecer avisos a Teams"}
                  </Button>
                ),
            )}
          </div>
        )}
      </section>

      <section aria-labelledby="alert-vendor-h">
        <h2 id="alert-vendor-h" className="text-base font-semibold">
          Avisos de CyberArk
        </h2>
        <div className="mt-2 rounded-lg border border-border px-4">
          <VendorKeywordsRow data={q.data} />
        </div>
      </section>

      <section aria-labelledby="alert-thresholds-h">
        <h2 id="alert-thresholds-h" className="text-base font-semibold">
          Umbrales
        </h2>
        <div className="mt-2 rounded-lg border border-border px-4">
          {(Object.keys(THRESHOLD_LABEL) as AlertThresholdKey[]).map((k) => (
            <ThresholdRow key={k} k={k} data={q.data} />
          ))}
        </div>
      </section>

      <p className="text-xs text-muted-foreground">
        El webhook de Teams y el correo se siguen configurando en el servidor. Los cambios rigen en
        la siguiente corrida del motor (cada pocos minutos).
      </p>
    </div>
  );
}
