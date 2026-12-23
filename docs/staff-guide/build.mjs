// Puts the portal's own drawings, colours and font into guide.html and writes the page that is printed.
// scripts/staff-guide runs it twice: the second time with the page number of every chapter.
import { createRequire } from "node:module";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const frontend = join(here, "..", "..", "frontend");
const from = createRequire(join(frontend, "package.json"));
const typescript = from("typescript");

function component(file, known = {}) {
  const { outputText } = typescript.transpileModule(
    readFileSync(join(frontend, "components", file), "utf8"),
    {
      compilerOptions: {
        module: typescript.ModuleKind.CommonJS,
        jsx: typescript.JsxEmit.ReactJSX,
      },
    },
  );
  const module = { exports: {} };
  new Function("require", "module", "exports", outputText)(
    (name) => known[name] ?? from(name),
    module,
    module.exports,
  );
  return module.exports;
}
const { PostArt } = component("post-art.tsx", {
  "./drawing": component("drawing.tsx"),
});
const { renderToStaticMarkup } = from("react-dom/server");
const { createElement } = from("react");

const [output, pages = "{}"] = process.argv.slice(2);
const numbers = JSON.parse(pages);
const base = pathToFileURL(here + "/").href;
const font = pathToFileURL(
  join(
    frontend,
    "node_modules/@fontsource-variable/mona-sans/files/mona-sans-latin-wght-normal.woff2",
  ),
).href;

const html = readFileSync(join(here, "guide.html"), "utf8")
  .replace(
    "<head>",
    `<head><base href="${base}"><style>${readFileSync(join(frontend, "app", "grauity-tokens.css"), "utf8")}
@font-face { font-family: "Mona Sans"; src: url("${font}"); font-weight: 200 900; }</style>`,
  )
  .replace(/<drawing name="([a-z]+)"><\/drawing>/g, (_, name) =>
    renderToStaticMarkup(createElement(PostArt, { name })),
  )
  .replace(
    /<li><a href="#([a-z-]+)">([^<]+)<\/a><\/li>/g,
    (_, id, title) =>
      `<li><a href="#${id}"><span>${title}</span><span>${numbers[id] ?? ""}</span></a></li>`,
  );
writeFileSync(output, html);
