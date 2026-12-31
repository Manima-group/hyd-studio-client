// Turns the minified lines of a browser error into file names and lines of our own code. Paste the trace from /errors:
//   docker compose exec -T web node maps/read-stack.mjs < trace.txt
import { existsSync, readFileSync } from "node:fs";
import { SourceMap } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const dirs = [here, join(here, "../.next/standalone/maps")];
const maps = new Map();
function mapOf(file) {
  if (!maps.has(file)) {
    const at = dirs.map((d) => join(d, `${file}.map`)).find(existsSync);
    maps.set(file, at ? new SourceMap(JSON.parse(readFileSync(at, "utf8"))) : null);
  }
  return maps.get(file);
}

for (const line of readFileSync(0, "utf8").split("\n")) {
  const m = line.match(/([\w.~-]+\.js)(?:\?[^:\s]*)?:(\d+):(\d+)/);
  const e = m && mapOf(m[1])?.findEntry(Number(m[2]) - 1, Number(m[3]) - 1);
  console.log(e?.originalSource ? `${line.trim()}\n    -> ${e.originalSource.replace(/^.*\/src\//, "src/")}:${e.originalLine + 1}:${e.originalColumn + 1}` : line);
}
