// After a build: takes the source maps out of the public files. They stay in the server image, unpublished, next to the
// script that reads them, so that a browser error of a release can be traced to the line it came from.
import { copyFileSync, existsSync, mkdirSync, readdirSync, renameSync } from "node:fs";
import { basename, join } from "node:path";

const from = ".next/static";
const to = ".next/standalone/maps";
if (existsSync(".next/standalone")) {
  mkdirSync(to, { recursive: true });
  let n = 0;
  for (const f of readdirSync(from, { recursive: true })) {
    if (!String(f).endsWith(".map")) continue;
    renameSync(join(from, String(f)), join(to, basename(String(f))));
    n += 1;
  }
  copyFileSync("scripts/read-stack.mjs", join(to, "read-stack.mjs"));
  console.log(`${n} source maps moved to ${to}`);
}
