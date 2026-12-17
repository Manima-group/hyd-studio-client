// Fails when a translation is missing, has extra keys, changes placeholders,
// or when source code uses a literal key that the English dictionary lacks.
// Run: node scripts/check-i18n.mjs
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../src/", import.meta.url).pathname;
const dictDir = join(root, "lib/i18n");

function loadDict(file) {
  const src = readFileSync(join(dictDir, file), "utf8");
  const out = {};
  for (const m of src.matchAll(/^\s+("(?:[^"\\]|\\.)*"):\s+("(?:[^"\\]|\\.)*"),$/gm)) out[JSON.parse(m[1])] = JSON.parse(m[2]);
  return out;
}

const vars = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(",");
const en = loadDict("en.ts");
const problems = [];

for (const [name, file] of [["te", "te.ts"], ["hi", "hi.ts"]]) {
  const d = loadDict(file);
  for (const k of Object.keys(en)) {
    if (!(k in d)) problems.push(`${name}: missing ${k}`);
    else if (!d[k].trim()) problems.push(`${name}: empty ${k}`);
    else if (vars(d[k]) !== vars(en[k])) problems.push(`${name}: placeholders differ in ${k}`);
  }
  for (const k of Object.keys(d)) if (!(k in en)) problems.push(`${name}: extra ${k}`);
}

function* walk(dir) {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) yield* walk(p);
    else if (/\.(ts|tsx)$/.test(f) && !p.startsWith(dictDir)) yield p;
  }
}
const used = /\b(?:t\(|tOr\(\s*t\s*,)\s*"([a-zA-Z0-9_.-]+)"/g;
for (const file of walk(root)) {
  for (const m of readFileSync(file, "utf8").matchAll(used)) {
    if (!(m[1] in en)) problems.push(`${file.replace(root, "src/")}: unknown key ${m[1]}`);
  }
}

if (problems.length) {
  console.error(problems.join("\n"));
  console.error(`\n${problems.length} i18n problem(s).`);
  process.exit(1);
}
console.log(`i18n OK: ${Object.keys(en).length} keys in en, te and hi.`);
