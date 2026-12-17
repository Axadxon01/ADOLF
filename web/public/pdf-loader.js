// PDF.js (ES modul) ni yuklab, app.js uchun window.pdfjsLib sifatida beradi.
import * as pdfjsLib from "/vendor/pdf.min.mjs";

pdfjsLib.GlobalWorkerOptions.workerSrc = "/vendor/pdf.worker.min.mjs";
window.pdfjsLib = pdfjsLib;
