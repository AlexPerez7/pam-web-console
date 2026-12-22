import { DEFAULT_TENANT } from "@/lib/demo";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { ItrReportSection } from "@/components/ItrReportSection";
import {
  ItrScheduleAdmin,
  ItrScheduledRuns,
} from "@/components/ItrScheduledSection";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { roleAtLeast } from "@/lib/roles";
import type { OperatorRoleName, TenantSummary } from "@/lib/types";

/** Todo lo del reporte ITR en un solo lugar: generarlo a mano (con sus
 *  opciones y los archivos de infraestructura), los ya guardados y, para
 *  `platform_admin`, la programación mensual. Antes estaba mezclado con el
 *  backup de credenciales en Reportes > Exportaciones y Backups. Ver
 *  `docs/specs/done/itr-programado.md`. */
export default function Itr() {
  const { operator } = useAuth();
  const role = operator?.role as OperatorRoleName | undefined;
  const isPlatformAdmin = roleAtLeast(role, "platform_admin");
  const [params, setParams] = useSearchParams();
  const tenant = params.get("tenant") || DEFAULT_TENANT;
  // `?tab=saved` abre directo en Guardados (link del aviso de Teams)
  const tabParam = params.get("tab");
  const tab =
    tabParam === "saved" || (tabParam === "schedule" && isPlatformAdmin) ? tabParam : "generate";

  function setTab(value: string) {
    const next = new URLSearchParams(params);
    next.set("tab", value);
    setParams(next, { replace: true });
  }

  const tenants = useQuery({
    queryKey: ["tenants"],
    queryFn: () => api<TenantSummary[]>("/tenants"),
  });

  function setTenant(id: string) {
    const next = new URLSearchParams(params);
    next.set("tenant", id);
    setParams(next, { replace: true });
  }

  if (!roleAtLeast(role, "tenant_admin")) {
    return (
      <p className="text-sm text-muted-foreground">
        El reporte ITR requiere el rol de administrador de tenant o superior.
      </p>
    );
  }

  const needTenant = (
    <p className="text-sm text-muted-foreground">
      Elija un tenant arriba para continuar.
    </p>
  );

  return (
    <div className="flex flex-col gap-4">
      <div>
        <Link
          to="/reports"
          className="mb-1 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-3" /> Reportes
        </Link>
        <h1 className="text-[22px] font-bold text-navy-900">Reporte ITR</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Documento HTML con el estado completo de un tenant, listo para
          compartir con el cliente. PAM Web Console también lo genera solo los primeros
          días de cada mes y lo guarda aquí.
        </p>
      </div>

      <Tabs value={tab} onValueChange={setTab} className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <TabsList>
            <TabsTrigger value="generate">Generar</TabsTrigger>
            <TabsTrigger value="saved">Guardados</TabsTrigger>
            {isPlatformAdmin && (
              <TabsTrigger value="schedule">Programación</TabsTrigger>
            )}
          </TabsList>
          <Select value={tenant} onValueChange={setTenant}>
            <SelectTrigger className="w-64" aria-label="Tenant">
              <SelectValue placeholder="Elija un tenant" />
            </SelectTrigger>
            <SelectContent>
              {(tenants.data ?? []).map((t) => (
                <SelectItem key={t.id} value={t.id}>
                  {t.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <TabsContent value="generate" className="flex flex-col gap-4">
          {tenant ? <ItrReportSection tenant={tenant} /> : needTenant}
        </TabsContent>

        <TabsContent value="saved" className="flex flex-col gap-4">
          {tenant ? <ItrScheduledRuns tenant={tenant} /> : needTenant}
        </TabsContent>

        {isPlatformAdmin && (
          <TabsContent value="schedule" className="flex flex-col gap-4">
            <ItrScheduleAdmin />
          </TabsContent>
        )}
      </Tabs>
    </div>
  );
}
