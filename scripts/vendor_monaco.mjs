// Rebuilds atomic/web/vendor/monaco from npm: the Code app's editor, as one module, one stylesheet and its workers.
// Usage: node scripts/vendor_monaco.mjs   (needs npm and the network; the result is committed, so only for updates)

import { execFileSync } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const MONACO = "0.58.0";
const ESBUILD = "0.28.2";
const out = fileURLToPath(new URL("../atomic/web/vendor/monaco/", import.meta.url));
const dir = mkdtempSync(join(tmpdir(), "monaco-"));
writeFileSync(join(dir, "package.json"), JSON.stringify({ private: true }));
execFileSync("npm", ["install", "--ignore-scripts", "--no-audit", "--no-fund", `monaco-editor@${MONACO}`, `esbuild@${ESBUILD}`], { cwd: dir, stdio: "inherit", shell: process.platform === "win32" });
const { build } = await import(pathToFileURL(join(dir, "node_modules/esbuild/lib/main.js")).href);
const vs = join(dir, "node_modules/monaco-editor/esm/vs");
writeFileSync(join(dir, "monaco.js"), 'export * from "monaco-editor";\n');
rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });
const common = { bundle: true, minify: true, outdir: out, logLevel: "warning", legalComments: "none", target: "es2022", absWorkingDir: dir };
await build({ ...common, entryPoints: { monaco: join(dir, "monaco.js") }, format: "esm", loader: { ".ttf": "file" }, assetNames: "[name]" });
await build({ ...common, format: "iife", entryPoints: {
  "editor.worker": join(vs, "editor/editor.worker.js"), "ts.worker": join(vs, "language/typescript/ts.worker.js"),
  "json.worker": join(vs, "language/json/json.worker.js"), "css.worker": join(vs, "language/css/css.worker.js"),
  "html.worker": join(vs, "language/html/html.worker.js"),
} });
for (const f of ["LICENSE", "ThirdPartyNotices.txt"]) copyFileSync(join(dir, "node_modules/monaco-editor", f), join(out, f));
rmSync(dir, { recursive: true, force: true });
for (const f of readdirSync(out)) console.log(`${(statSync(join(out, f)).size / 1024).toFixed(0).padStart(6)} KB  ${f}`);
