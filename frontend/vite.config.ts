import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

/** Genera dist/sw.js a partir de sw/sw.js (docs/specs/pwa.md, tanda 2):
 *  le inyecta la lista de JS/CSS que carga index.html al arrancar y un id
 *  de versión (hash de los nombres de todos los archivos, que llevan el
 *  hash de su contenido). Así sw.js cambia en cada deploy que cambia algo,
 *  y el navegador ofrece la versión nueva. Sin dependencias (sin Workbox). */
function pamServiceWorker(): Plugin {
  return {
    name: "pam-service-worker",
    apply: "build",
    generateBundle(_options, bundle) {
      const shell = new Set<string>();
      const visit = (fileName: string) => {
        const out = bundle[fileName];
        if (!out || shell.has(fileName)) return;
        shell.add(fileName);
        if (out.type === "chunk") {
          out.imports.forEach(visit);
          out.viteMetadata?.importedCss.forEach((css) => shell.add(css));
        }
      };
      for (const out of Object.values(bundle)) {
        if (out.type === "chunk" && out.isEntry) visit(out.fileName);
      }
      const buildId = createHash("sha256")
        .update(Object.keys(bundle).sort().join("\n"))
        .digest("hex")
        .slice(0, 16);
      const shellUrls = JSON.stringify([...shell].map((f) => `/${f}`));
      const source = readFileSync(new URL("./sw/sw.js", import.meta.url), "utf8")
        .replace(`const BUILD_ID = "__BUILD_ID__";`, `const BUILD_ID = "${buildId}";`)
        .replace("const SHELL = __SHELL__;", `const SHELL = ${shellUrls};`);
      this.emitFile({ type: "asset", fileName: "sw.js", source });
    },
  };
}

// Dev: `npm run dev` sirve en :5173 y proxea /api al backend. Por defecto
// asume un túnel SSH al server (ssh -L 8000:127.0.0.1:8000 ...); overridable
// con VITE_API_TARGET.
export default defineConfig({
  // ruta base: "/" en el despliegue real; "/pam-web-console/" para la demo
  // estática en GitHub Pages (ver .github/workflows/pages.yml)
  base: process.env.VITE_BASE || "/",
  plugins: [react(), tailwindcss(), pamServiceWorker()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  build: {
    // app interna para pocos operadores en LAN; el tamaño del bundle no es
    // crítico. Se sube el umbral del warning para no ensuciar el log de CI.
    chunkSizeWarningLimit: 700,
    target: "es2022",
    rollupOptions: {
      output: {
        // El framework en un archivo propio: no cambia entre deploys (salvo
        // que se actualicen estas dependencias), así que queda en la caché
        // del navegador y un deploy normal no obliga a bajarlo de nuevo
        // (docs/specs/pwa.md, tanda 1).
        manualChunks(id) {
          if (
            /[\\/]node_modules[\\/](react|react-dom|scheduler|react-router|react-router-dom|@tanstack[\\/](query-core|react-query))[\\/]/.test(
              id,
            )
          ) {
            return "vendor";
          }
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.VITE_API_TARGET || "http://127.0.0.1:8000",
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api/, ""),
      },
    },
  },
});
