// Parses every ```mermaid block in a markdown file with the real Mermaid parser.
import fs from "node:fs";
import { JSDOM } from "jsdom";

const dom = new JSDOM("<!doctype html><html><body></body></html>");
globalThis.window = dom.window;
globalThis.document = dom.window.document;
Object.defineProperty(globalThis, "navigator", { value: dom.window.navigator, configurable: true });

const mermaid = (await import("mermaid")).default;
mermaid.initialize({ startOnLoad: false });

const md = fs.readFileSync(process.argv[2], "utf8").split("\r\n").join("\n");
const blocks = [...md.matchAll(/```mermaid\n([\s\S]*?)```/g)].map((m) => m[1]);
let failed = 0;
for (const [i, code] of blocks.entries()) {
  const first = code.trim().split("\n")[0];
  try {
    await mermaid.parse(code);
    console.log(`block ${i + 1} (${first}): OK`);
  } catch (e) {
    failed++;
    console.log(`block ${i + 1} (${first}): ERROR ${String(e.message || e).split("\n").slice(0, 4).join(" | ")}`);
  }
}
console.log(`${blocks.length} diagrams, ${failed} failed`);
process.exit(failed ? 1 : 0);
