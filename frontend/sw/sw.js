/* Service worker de PAM Web Console (docs/specs/pwa.md, tanda 2).
 *
 * Plantilla: el plugin `ipacServiceWorker` de vite.config.ts la copia a
 * dist/sw.js en cada build, con el id de versión y la lista de archivos.
 * Como el contenido cambia en cada deploy, el navegador detecta la versión
 * nueva.
 *
 * Sólo guarda la INTERFAZ (index.html, JS, CSS, íconos). Nunca intercepta
 * /api: ni lo guarda ni lo responde, así que ningún dato de un cliente
 * queda en el celular y la sesión, el RBAC y la auditoría no cambian.
 */
const BUILD_ID = "__BUILD_ID__";
/** JS y CSS que carga index.html al arrancar (los de cada página se
 *  guardan la primera vez que se visitan). */
const SHELL = __SHELL__;
const CACHE = `pam-shell-${BUILD_ID}`;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((c) => c.addAll(["/index.html", "/manifest.webmanifest", "/icon-192.png", ...SHELL])),
  );
  // sin skipWaiting(): la versión nueva espera a que el operador toque
  // "Actualizar" (src/lib/pwa.ts)
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys.filter((k) => k.startsWith("pam-shell-") && k !== CACHE).map((k) => caches.delete(k)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("message", (event) => {
  if (event.data === "skip-waiting") self.skipWaiting();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // la API y el healthcheck van siempre directo a la red, sin pasar por aquí
  if (url.pathname.startsWith("/api/") || url.pathname === "/healthz") return;

  if (req.mode === "navigate") {
    event.respondWith(navigate(req));
  } else if (url.pathname.startsWith("/assets/")) {
    event.respondWith(cacheFirst(req));
  } else {
    // manifest, íconos: red primero, la copia guardada si no hay conexión
    event.respondWith(fetch(req).catch(() => caches.match(req).then((r) => r || Response.error())));
  }
});

/** Red primero; sin conexión, el index.html de ESTA versión (que coincide
 *  con los archivos guardados). No se pisa con el de la red: podría ser de
 *  un deploy más nuevo y apuntar a archivos que no están guardados. */
async function navigate(req) {
  try {
    return await fetch(req);
  } catch {
    return (await caches.match("/index.html")) || Response.error();
  }
}

/** Los archivos de /assets/ llevan hash en el nombre: nunca cambian. */
async function cacheFirst(req) {
  const cached = await caches.match(req);
  if (cached) return cached;
  const res = await fetch(req);
  if (res.ok) {
    const cache = await caches.open(CACHE);
    await cache.put(req, res.clone());
  }
  return res;
}
