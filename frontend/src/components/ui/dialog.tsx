import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import * as React from "react";
import { cn } from "@/lib/utils";

const Dialog = DialogPrimitive.Root;
const DialogTrigger = DialogPrimitive.Trigger;

const DialogContent = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Content>
>(({ className, children, ...props }, ref) => (
  <DialogPrimitive.Portal>
    <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-navy-900/40 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0" />
    <DialogPrimitive.Content
      ref={ref}
      // sin <Description> por defecto: se declara explícito para que Radix no
      // lo marque como error de accesibilidad; quien tenga una descripción
      // puede pasar su propio aria-describedby (va en {...props}, después).
      aria-describedby={undefined}
      className={cn(
        // en celular: 1rem de margen a cada lado y alto con dvh (la barra del
        // navegador móvil hace que 100vh mida de más)
        "fixed left-1/2 top-1/2 z-50 flex max-h-[85dvh] w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 flex-col gap-4 overflow-y-auto rounded-lg border border-border bg-card p-4 shadow-lg md:p-6 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0",
        className,
      )}
      {...props}
    >
      {children}
      {/* 44 × 44 px en celular (área de toque); compacta en escritorio */}
      <DialogPrimitive.Close className="absolute right-1 top-1 flex size-11 items-center justify-center rounded-sm opacity-70 transition-opacity hover:opacity-100 focus:outline-none md:right-4 md:top-4 md:size-auto">
        <X className="size-4" />
        <span className="sr-only">Cerrar</span>
      </DialogPrimitive.Close>
    </DialogPrimitive.Content>
  </DialogPrimitive.Portal>
));
DialogContent.displayName = "DialogContent";

function DialogTitle({
  className,
  ...props
}: React.ComponentPropsWithoutRef<typeof DialogPrimitive.Title>) {
  return (
    <DialogPrimitive.Title
      className={cn("text-base font-bold text-navy-900", className)}
      {...props}
    />
  );
}

/** En celular los botones van apilados y a todo el ancho, en el orden del
 *  markup: la acción principal (la última) queda abajo, al alcance del pulgar. */
function DialogFooter({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "flex flex-col gap-2 *:w-full md:flex-row md:justify-end md:*:w-auto",
        className,
      )}
      {...props}
    />
  );
}

export { Dialog, DialogContent, DialogFooter, DialogTitle, DialogTrigger };
