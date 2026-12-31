// After a build: takes the source maps out of the public files. They stay in the server image, unpublished, next to the
// script that reads them, so that a browser error of a release can be traced to the line it came from.
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { basename, dirname, join } from "node:path";

const from = ".next/static";
const to = ".next/standalone/maps";
if (existsSync(".next/standalone")) {
  mkdirSync(to, { recursive: true });
  const files = readdirSync(from, { recursive: true }).map((f) => join(from, String(f)));
  let n = 0;
  for (const f of files.filter((x) => x.endsWith(".js"))) { // a map has another name than its file, so save it under that one
    const map = readFileSync(f, "utf8").match(/\/\/# sourceMappingURL=(\S+\.map)\s*$/)?.[1];
    if (!map || !existsSync(join(dirname(f), map))) continue;
    copyFileSync(join(dirname(f), map), join(to, `${basename(f)}.map`));
    n += 1;
  }
  for (const f of files.filter((x) => x.endsWith(".map"))) rmSync(f);
  copyFileSync("scripts/read-stack.mjs", join(to, "read-stack.mjs"));
  console.log(`${n} source maps moved to ${to}`);
}
