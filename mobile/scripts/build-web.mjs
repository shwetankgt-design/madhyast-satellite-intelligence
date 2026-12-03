// Bundles the field app into www/ so it runs offline on the phone: field.html -> index.html, scripts, styles and
// Leaflet copied locally (no CDN needed in the field). Google Fonts stay optional (system fonts when offline).
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const web = join(root, "..", "src", "madhyast_sat", "web");
const out = join(root, "www");
rmSync(out, { recursive: true, force: true });
mkdirSync(join(out, "assets"), { recursive: true });
mkdirSync(join(out, "vendor", "leaflet"), { recursive: true });
for (const f of ["api.js", "field.js", "app.css"]) cpSync(join(web, "assets", f), join(out, "assets", f));
cpSync(join(root, "node_modules", "leaflet", "dist"), join(out, "vendor", "leaflet"), { recursive: true });
let html = readFileSync(join(web, "field.html"), "utf8")
  .replace(/https:\/\/cdnjs\.cloudflare\.com\/ajax\/libs\/leaflet\/1\.9\.4\/leaflet\.min\.css/, "vendor/leaflet/leaflet.css")
  .replace(/https:\/\/cdnjs\.cloudflare\.com\/ajax\/libs\/leaflet\/1\.9\.4\/leaflet\.min\.js/, "vendor/leaflet/leaflet.js")
  .replaceAll('"/assets/', '"assets/');
if (html.includes("cdnjs.cloudflare.com")) throw new Error("a CDN reference is left in field.html");
writeFileSync(join(out, "index.html"), html);
console.log("www/ built from", web);
