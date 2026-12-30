import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const roots = ["app/dashboard", "components/dashboard"].map(root => path.join(frontend, root));
const patterns = [/font-(?:semibold|bold|\[6[0-9][0-9]\]|\[7[0-9][0-9]\])/g, /font-weight\s*:\s*[67]00/g, /#[0-9a-fA-F]{3,8}\b/g, /(?:text|bg|border|p|px|py|m|mx|my|w|h)-\[[^\]]+\]/g, /—/g, /rounded-full/g, /shadow-(?:sm|md|lg|xl|2xl)/g, /(?:ArrowLeft|ArrowRight|ArrowUp|ArrowDown|[→←↑↓])/g];
let failed = false;
async function scan(dir) { for (const entry of await readdir(dir, { withFileTypes: true })) { const file = path.join(dir, entry.name); if (entry.isDirectory()) await scan(file); else if (/\.[jt]sx?$/.test(file)) { const text = await readFile(file, "utf8"); for (const pattern of patterns) { for (const match of text.matchAll(pattern)) { console.log(`${file}:${text.slice(0, match.index).split("\n").length}: ${match[0]}`); failed = true; } } } } }
for (const root of roots) await scan(root);
if (failed) process.exitCode = 1;
else console.log("Dashboard token check passed.");
