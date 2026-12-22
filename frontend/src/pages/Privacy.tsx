import { ArrowLeft } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "@/lib/auth";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-base font-semibold text-navy-900">{title}</h2>
      {children}
    </section>
  );
}

// Página pública (sin sesión): se enlaza desde el login. Los datos y plazos
// salen de `models/audit.py` y de `config.py` (session_idle_minutes,
// session_max_hours); si cambian, actualizar este texto.
export default function Privacy() {
  const { operator } = useAuth();
  return (
    <main className="mx-auto flex min-h-dvh max-w-2xl flex-col gap-6 px-5 py-10 text-sm leading-relaxed">
      <Link
        to={operator ? "/" : "/login"}
        className="flex items-center gap-1.5 self-start rounded-sm text-navy-700 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ArrowLeft className="size-3.5" aria-hidden="true" />
        {operator ? "Volver a PAM Web Console" : "Volver al ingreso"}
      </Link>

      <h1 className="text-[22px] font-bold text-navy-900">Privacidad y registro de actividad</h1>
      <p className="text-muted-foreground">
        PAM Web Console es una consola interna para operadores autorizados. Esta página explica
        qué se registra de quien la usa.
      </p>

      <Section title="Qué se registra">
        <p>
          Cada acción en PAM Web Console, incluidas las lecturas, queda en un registro de auditoría con: fecha
          y hora, su usuario y rol, el cliente (tenant) afectado, la acción y su objetivo, el
          resultado, el detalle de lo que cambió (antes y después) y la dirección IP desde la que
          se hizo. También se registran los ingresos, los intentos fallidos y los bloqueos.
        </p>
        <p>
          CyberArk sólo ve la cuenta de servicio de PAM Web Console; este registro es lo que permite saber qué
          operador hizo cada cosa.
        </p>
      </Section>

      <Section title="Para qué se usa">
        <p>
          Seguridad, trazabilidad y cumplimiento: investigar incidentes, revisar cambios sobre
          cuentas privilegiadas y responder a auditorías.
        </p>
      </Section>

      <Section title="Quién lo ve y cuánto se conserva">
        <p>
          Lo consultan los administradores de PAM Web Console y, para los clientes que administran, sus
          administradores de tenant. El registro no se puede modificar ni borrar: cada entrada
          queda encadenada con la anterior para detectar alteraciones. Hoy no hay un plazo de
          eliminación definido.
        </p>
      </Section>

      <Section title="Cookies y sesión">
        <p>
          PAM Web Console usa una sola cookie, técnica y no accesible desde scripts, para mantener la sesión.
          La sesión se cierra tras 60 minutos de inactividad y, en todo caso, a las 12 horas. No hay
          analítica, publicidad ni servicios de terceros.
        </p>
      </Section>

      <Section title="Consultas">
        <p>
          Para preguntas sobre sus datos o el registro, contacte a un administrador de PAM Web Console.
        </p>
      </Section>
    </main>
  );
}
