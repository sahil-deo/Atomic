// End-to-end UI checks in headless Chrome. Each suite in ui/ gets its own server, so one failure does not hide the rest.
// Usage: node scripts/verify_ui.mjs [suite ...]   (set CHROME to the browser binary if it is not found)

import { spawnSync } from "node:child_process";
import { readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

const dir = fileURLToPath(new URL("ui/", import.meta.url));
const all = readdirSync(dir).filter((f) => f.endsWith(".mjs") && !["harness.mjs", "stubs.mjs"].includes(f)).map((f) => f.slice(0, -4));
const asked = process.argv.slice(2);
const failed = (asked.length ? asked : all).filter((name) => spawnSync(process.execPath, [`${dir}${name}.mjs`], { stdio: "inherit" }).status !== 0);
console.log(failed.length ? `UI verification FAILED: ${failed.join(", ")}` : "UI verification passed");
process.exit(failed.length ? 1 : 0);
