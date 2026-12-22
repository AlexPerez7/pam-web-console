import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 py-24 text-center">
      <p className="text-sm font-medium text-muted-foreground">Error 404</p>
      <h1 className="text-2xl font-semibold">Página no encontrada</h1>
      <p className="text-sm text-muted-foreground">
        La dirección no existe o fue movida. Revise que esté bien escrita.
      </p>
      <Button asChild className="mt-2">
        <Link to="/">Volver al inicio</Link>
      </Button>
    </div>
  );
}
