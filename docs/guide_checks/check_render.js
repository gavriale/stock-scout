// Runs the guide's inline script against a stub DOM and reports what it built.
const fs = require("fs");
const html = fs.readFileSync(process.argv[2], "utf8");
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
const code = scripts[scripts.length - 1];

const made = [];
function el(tag) {
  const e = {
    tag, children: [], dataset: {}, style: {}, attrs: {}, hidden: false, className: "", id: "", innerHTML: "",
    setAttribute(k, v) { this.attrs[k] = v; },
    getAttribute(k) { return this.attrs[k]; },
    appendChild(c) { this.children.push(c); return c; },
    addEventListener() {},
    querySelectorAll() { return []; },
    closest() { return null; },
    scrollIntoView() {},
    classList: { toggle() {} },
  };
  made.push(e);
  return e;
}
const byId = {};
const doc = {
  createElement: el,
  querySelector(sel) {
    if (!byId[sel]) { byId[sel] = el("sel:" + sel); }
    return byId[sel];
  },
  querySelectorAll() { return made.filter((m) => m.className === "tab" || m.className === "mode"); },
  addEventListener() {},
};
const ctx = {
  document: doc,
  window: { scrollTo() {}, addEventListener() {} },
  location: { hash: "#rag3" },
  history: { replaceState() {} },
  localStorage: { getItem() { return null; }, setItem() {} },
  console,
};
ctx.window.document = doc;
new Function("document", "window", "location", "history", "localStorage", "console", code)(
  ctx.document, ctx.window, ctx.location, ctx.history, ctx.localStorage, ctx.console
);
const panels = made.filter((m) => m.tag === "section");
const tabs = made.filter((m) => m.className === "tab");
console.log("tabs:", tabs.length, "panels:", panels.length);
for (const p of panels) {
  const len = p.innerHTML.length;
  const bad = /undefined|\[object/.test(p.innerHTML);
  console.log(p.id.padEnd(14), String(len).padStart(6), bad ? "CONTAINS undefined/[object]" : "ok");
}
const broken = panels.filter((p) => /undefined|\[object/.test(p.innerHTML)).map((p) => p.id);
if (broken.length) { console.log("BROKEN PANELS:", broken.join(", ")); process.exitCode = 1; }
console.log("groups:", tabs.map((t) => t.dataset.group).join(","));
console.log("hidden after load:", tabs.map((t) => (t.hidden ? "h" : "v")).join(""));
