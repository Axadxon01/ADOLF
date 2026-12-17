// PDF.js fayllarini public/vendor ichiga ko'chiradi (CDN'ga bog'liq bo'lmaslik va CSP uchun).
// "legacy" yig'ma eski brauzerlarda ham ishlaydi; fayllar ES modul (.mjs).
import { cpSync, mkdirSync, rmSync } from "node:fs";
mkdirSync("public/vendor", { recursive: true });
for (const old of ["pdf.min.js", "pdf.worker.min.js"]) rmSync(`public/vendor/${old}`, { force: true });
for (const f of ["pdf.min.mjs", "pdf.worker.min.mjs"]) {
  cpSync(`node_modules/pdfjs-dist/legacy/build/${f}`, `public/vendor/${f}`);
}
console.log("vendor tayyor");
