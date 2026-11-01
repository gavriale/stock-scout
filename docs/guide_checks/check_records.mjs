// Every Optimization record must carry all seven parts, non-empty. The tabs listed below must keep
// at least the stated number of records; adding records to other tabs is expected and allowed.
import fs from "node:fs";
import { JSDOM, VirtualConsole } from "jsdom";

const html = fs.readFileSync(process.argv[2], "utf8");
const errors = [];
const vc = new VirtualConsole();
vc.on("jsdomError", (e) => { if (!/scrollTo|scrollIntoView/.test(String(e.message))) errors.push(String(e.message)); });
const dom = new JSDOM(html, { runScripts: "dangerously", url: "https://example.test/", virtualConsole: vc });
const { document } = dom.window;

const expectedLabels = ["What was optimized", "Why", "How we chose the approach", "Why this way and not another", "Known issue it solves", "Result", "Trade-off accepted"];
const expectedTabs = { slice1: 1, slice4b: 1, slice6: 1, agent5: 1, rag8: 2 };
const out = [];
const check = (name, ok, detail = "") => out.push(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  (" + detail + ")" : ""}`);

for (const [id, count] of Object.entries(expectedTabs)) {
  const panel = document.querySelector("#panel-" + id);
  const blocks = [...panel.querySelectorAll(".opt")];
  check(`${id}: at least ${count} optimization record(s)`, blocks.length >= count, `found ${blocks.length}`);
  check(`${id}: has the section heading`, [...panel.querySelectorAll("h2")].some((h) => h.textContent === "Optimization record"));
  for (const [i, block] of blocks.entries()) {
    const labels = [...block.querySelectorAll("dt")].map((d) => d.textContent);
    const bodies = [...block.querySelectorAll("dd")].map((d) => d.textContent.trim());
    check(`${id} record ${i + 1}: all seven parts, in order`, JSON.stringify(labels) === JSON.stringify(expectedLabels));
    check(`${id} record ${i + 1}: no part empty`, bodies.length === 7 && bodies.every((b) => b.length > 20), bodies.map((b) => b.length).join("/"));
  }
}
for (const panel of document.querySelectorAll(".panel")) {
  const blocks = [...panel.querySelectorAll(".opt")];
  if (!blocks.length) continue;
  const ok = blocks.every((b) => JSON.stringify([...b.querySelectorAll("dt")].map((d) => d.textContent)) === JSON.stringify(expectedLabels));
  check(`${panel.id}: every record has the seven parts`, ok);
}

const terms = ["N+1 query", "TTL", "Prompt caching", "Tool-result compaction", "Optimization record"]; // introduced with the records
const names = [...document.querySelectorAll("#jg-list .jg h3")].map((h) => h.firstChild.textContent.trim());
check("new jargon terms are in the glossary", terms.every((t) => names.includes(t)));
const broken = [...document.querySelectorAll(".seelink")].filter((l) => !names.some((n) => n.toLowerCase() === l.dataset.term.toLowerCase())).map((l) => l.dataset.term);
check("every 'see also' names a real entry", broken.length === 0, [...new Set(broken)].join(", "));
check("no script errors", errors.length === 0, errors.slice(0, 2).join(" | "));
console.log(out.join("\n"));
process.exit(out.some((r) => r.startsWith("FAIL")) ? 1 : 0);
