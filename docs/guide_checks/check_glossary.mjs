// Loads the guide in jsdom with its scripts running, then drives the Jargon tab like a user.
import fs from "node:fs";
import { JSDOM, VirtualConsole } from "jsdom";

const html = fs.readFileSync(process.argv[2], "utf8");
const errors = [];
const virtualConsole = new VirtualConsole();
virtualConsole.on("jsdomError", (e) => { if (!/scrollTo|scrollIntoView/.test(String(e.message))) errors.push(String(e.message)); });
virtualConsole.on("error", (e) => errors.push(String(e)));
const dom = new JSDOM(html, { runScripts: "dangerously", url: "https://example.test/#jargon1", virtualConsole });
const { document } = dom.window;
dom.window.HTMLElement.prototype.scrollIntoView = () => {};

const visible = () => [...document.querySelectorAll("#jg-list .jg")].filter((e) => !e.hidden).length;
const total = document.querySelectorAll("#jg-list .jg").length;
const type = (value) => {
  const box = document.querySelector("#jg-q");
  box.value = value;
  box.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
};
const click = (el) => el.dispatchEvent(new dom.window.MouseEvent("click", { bubbles: true }));

const results = [];
const check = (name, ok, detail = "") => results.push(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  (" + detail + ")" : ""}`);

check("opens on the Jargon tab from the link", !document.querySelector("#panel-jargon1").hidden);
check("only the Jargon tab is shown in the tab bar", [...document.querySelectorAll(".tab")].filter((t) => !t.hidden).length === 1);
check("all terms visible at first", visible() === total, `${visible()} of ${total}`);

type("harness");
const names = [...document.querySelectorAll("#jg-list .jg:not([hidden]) h3")].map((h) => h.firstChild.textContent.trim());
check("search finds 'harness' by name", names.includes("Eval harness"), names.join(", "));

type("recall@k");
check("search finds a term by its alias", [...document.querySelectorAll("#jg-list .jg:not([hidden]) h3")].some((h) => h.textContent.includes("Hit rate @k")));

type("zzzz-nothing");
check("no match shows the empty message", visible() === 0 && !document.querySelector("#jg-none").hidden);

type("");
const evalChip = [...document.querySelectorAll(".chip")].find((c) => c.textContent === "Evaluation");
click(evalChip);
const cats = new Set([...document.querySelectorAll("#jg-list .jg:not([hidden])")].map((e) => e.dataset.cat));
check("area chip filters to one area", cats.size === 1 && visible() > 5, `${visible()} terms`);

click([...document.querySelectorAll(".chip")].find((c) => c.textContent === "All"));
const link = [...document.querySelectorAll(".seelink")].find((l) => l.dataset.term === "Eval set");
click(link);
const afterLink = [...document.querySelectorAll("#jg-list .jg:not([hidden]) h3")].map((h) => h.firstChild.textContent.trim());
check("a 'see also' link searches for that term", document.querySelector("#jg-q").value === "Eval set" && afterLink.includes("Eval set"), afterLink.join(", "));

const broken = [...document.querySelectorAll(".seelink")].filter((l) => {
  const t = l.dataset.term.toLowerCase();
  return ![...document.querySelectorAll("#jg-list .jg h3")].some((h) => h.firstChild.textContent.trim().toLowerCase() === t);
}).map((l) => l.dataset.term);
check("every 'see also' link names a real entry", broken.length === 0, [...new Set(broken)].join(", "));

check("no script errors", errors.length === 0, errors.slice(0, 2).join(" | "));
console.log(results.join("\n"));
process.exit(results.some((r) => r.startsWith("FAIL")) ? 1 : 0);
