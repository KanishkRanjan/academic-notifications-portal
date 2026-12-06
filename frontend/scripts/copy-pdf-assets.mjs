import { cp, mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const source = path.join(root, "node_modules/pdfjs-dist");
const destination = path.join(root, "public/pdfjs");
await mkdir(destination, { recursive: true });
for (const item of [
  "build/pdf.worker.min.mjs",
  "cmaps",
  "standard_fonts",
  "wasm",
  "LICENSE",
]) {
  await cp(
    path.join(source, item),
    path.join(
      destination,
      item.startsWith("build/") ? "pdf.worker.min.mjs" : item,
    ),
    { recursive: true },
  );
}
