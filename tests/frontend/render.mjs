// Renders every view of every run of a published site in node, on as much of a DOM as the viewer
// uses, and moves the office's clock to noon: prints, as JSON, the text each route shows, and
// exits 1 naming the first that shows the viewer's error, or "undefined", "NaN" or "[object" for
// a field the bundle lacks or a value drawn as no text.
//
//   node tests/frontend/render.mjs SITE

import { readFileSync } from "node:fs";
import { join } from "node:path";
import vm from "node:vm";

const site = process.argv[2];

class Element {
  constructor(tag) {
    Object.assign(this, { tag, children: [], attributes: {}, listeners: {}, dataset: {}, classes: new Set() });
    this.classList = { toggle: (name, on) => (on ? this.classes.add(name) : this.classes.delete(name)) };
  }
  setAttribute(key, value) {
    this.attributes[key] = String(value);
    if (key.startsWith("data-")) this.dataset[key.slice(5)] = String(value);
    if (key === "value") this.value = String(value);
  }
  addEventListener(type, listener) {
    (this.listeners[type] ||= []).push(listener);
  }
  dispatch(type) {
    for (const listener of this.listeners[type] || []) listener({ target: this });
  }
  append(...items) {
    for (const item of items) this.children.push(item instanceof Element ? item : String(item));
  }
  replaceChildren(...items) {
    this.children = [];
    this.append(...items);
  }
  set textContent(text) {
    this.children = [String(text)];
  }
  get textContent() {
    return this.children.map((child) => (typeof child === "string" ? child : child.textContent)).join(this.tag === "tr" ? " | " : "");
  }
  find(tag) {
    if (this.tag === tag) return this;
    for (const child of this.children) if (child instanceof Element && child.find(tag)) return child.find(tag);
    return null;
  }
}

const nodes = { runs: new Element("nav"), views: new Element("nav"), main: new Element("main") };
const listeners = [];
const context = {
  document: { createElement: (tag) => new Element(tag), getElementById: (id) => nodes[id] },
  location: { hash: "" },
  window: { addEventListener: (type, listener) => listeners.push(listener) },
  fetch: async (url) => {
    const text = readFileSync(join(site, url));
    return { ok: true, json: async () => JSON.parse(text) };
  },
  console,
};
vm.createContext(context);
vm.runInContext(readFileSync(join(site, "app.js"), "utf8"), context);

const index = JSON.parse(readFileSync(join(site, "data", "index.json")));
const shown = {};
let failed = null;
for (const run of index.runs) {
  const data = JSON.parse(readFileSync(join(site, "data", "runs", run.name, "run.json")));
  const routes = ["office", "register", "people", "results", ...data.people.map((p) => `people/${p.name}`)];
  for (const route of routes) {
    context.location.hash = `#/${run.name}/${route}`;
    await listeners[0]();
    const slider = nodes.main.find("input");
    if (slider) {
      slider.value = String(Number(slider.attributes.min) + 4 * 3600 - 30 * 60);
      slider.dispatch("input");
    }
    const text = nodes.main.textContent;
    shown[`${run.name}/${route}`] = text;
    const wrong = nodes.main.find("p")?.attributes.class === "error" || /\bundefined\b|\bNaN\b|\[object /.test(text);
    if (wrong) failed ||= `${run.name}/${route}: ${text}`;
  }
}
console.log(JSON.stringify({ failed, shown }));
process.exit(failed ? 1 : 0);
