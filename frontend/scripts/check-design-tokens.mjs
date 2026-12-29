import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";

// Track existing hard-coded color literals and prevent additional occurrences.
// The CSS token definitions and imported third-party animation are excluded.
const roots = ["app", "components", "lib"];
const ignored = new Set(["components/marketing/blur-text-react-bits.tsx"]);
const counts = {};
async function visit(folder) {
  for (const entry of await readdir(folder, { withFileTypes: true })) {
    const name = path.join(folder, entry.name);
    if (entry.isDirectory()) { await visit(name); continue; }
    const file = name.replaceAll(path.sep, "/");
    if (!/\.(?:ts|tsx)$/.test(file) || ignored.has(file)) continue;
    const source = await readFile(name, "utf8");
    for (const match of source.matchAll(/#[0-9a-fA-F]{3,8}\b|(?:bg|text|border|ring)-\[(?:rgb|hsl|oklch|#)[^\]]+\]/g)) {
      const key = `${file}:${match[0].toLowerCase()}`;
      counts[key] = (counts[key] ?? 0) + 1;
    }
  }
}
for (const root of roots) await visit(root);
const baselinePath = "scripts/design-token-baseline.json";
if (process.argv.includes("--write-baseline")) {
  await writeFile(baselinePath, JSON.stringify(counts, null, 2) + "\n");
} else {
  const baseline = JSON.parse(await readFile(baselinePath, "utf8"));
  const additions = Object.entries(counts).filter(([key, count]) => count > (baseline[key] ?? 0));
  if (additions.length) {
    for (const [key, count] of additions) console.error(`New hard-coded color: ${key} (${count}; baseline ${baseline[key] ?? 0})`);
    process.exitCode = 1;
  }
}
