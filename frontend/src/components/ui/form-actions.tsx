import * as React from "react";
import { cn } from "@/lib/utils";

/** Fila de botones de un formulario inline ("Previsualizar" + "Cancelar").
 *  La acción principal va primero en el markup, como hasta ahora. En celular
 *  los botones se apilan a todo el ancho y con 44 px de alto, y la acción
 *  principal queda abajo, al alcance del pulgar (mismo criterio que
 *  `DialogFooter`). En escritorio, la fila de siempre. */
export function FormActions({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "flex flex-col-reverse gap-2 max-md:*:h-11 max-md:*:w-full md:flex-row",
        className,
      )}
      {...props}
    />
  );
}
