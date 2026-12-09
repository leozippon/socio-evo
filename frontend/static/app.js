"use strict";
// The viewer of one office, or of an arm and its control: data/index.json, then the documents of
// the run shown, drawn as one of four views. It reads the bundle as frontend/README.md describes
// it and computes nothing of its own. The address after "#" is /RUN/VIEW/WHICH, WHICH being the
// day shown in the office or the person shown among the people.

const FORMAT = 14;
const OUTCOMES = { paid: "answered and paid", unpaid: "answered, not paid", withdrawn: "withdrawn", held: "still held" };
const loaded = new Map();

function get(path) {
  if (!loaded.has(path)) {
    const request = fetch(`data/${path}`, { cache: "no-store" }).then((response) => {
      if (!response.ok) throw new Error(`data/${path}: ${response.status} ${response.statusText}`);
      return response.json();
    });
    loaded.set(path, request);
  }
  return loaded.get(path);
}

// An element: attributes whose value is a function are listeners, false and null are left out.
function h(tag, attributes, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes || {})) {
    if (typeof value === "function") node.addEventListener(key, value);
    else if (value !== null && value !== undefined && value !== false) node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

const pad = (n) => String(n).padStart(2, "0");
const clock = (t) => `${pad(Math.floor((t % 86400) / 3600))}:${pad(Math.floor((t % 3600) / 60))}`;
const fixed = (x, digits = 2) => (x === null || x === undefined ? "–" : x.toFixed(digits));
const signed = (x) => (x < 0 ? "−" : "+") + Math.abs(x).toFixed(3);
const money = (run, n) => `${run.currency}${n}`;
const roomName = (run, id) => (run.rooms.find((room) => room.id === id) || { name: id }).name;
const held = (key) => key.replace("_", ", ").replace("unpaid", "not paid");
const cell = (value, numeric) => h("td", numeric ? { class: "n" } : {}, value);
const table = (head, rows) =>
  h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, head.map((title) => h("th", {}, title)))), h("tbody", {}, rows)));
const link = (...parts) => "#/" + parts.filter((part) => part !== undefined).map(encodeURIComponent).join("/");

// The office through a day: who is in which room at the moment the slider shows, and what was
// said, written and announced, what is still to come dimmed. The notice of the close has nobody
// who says it and is shown as its text alone.
async function office(run, entry, which) {
  if (!entry.closed.length) return [h("p", {}, "No working day has closed yet.")];
  const number = entry.closed.includes(Number(which)) ? Number(which) : entry.closed[entry.closed.length - 1];
  const day = await get(`runs/${run.name}/day-${pad(number)}.json`);
  const names = run.people.map((person) => person.name);
  const picker = h(
    "select",
    { "aria-label": "Day", change: (event) => (location.hash = link(run.name, "office", event.target.value)) },
    entry.closed.map((d) => h("option", { value: d, selected: d === number }, `Day ${d}, ${run.dates[d - 1]}`)),
  );
  const slider = h("input", { type: "range", min: day.opens, max: day.closes, step: 60, value: day.opens, "aria-label": "Time of day" });
  const now = h("time", {});
  const rooms = h("div", { class: "rooms" });
  const words = { speech: "said", message: "wrote", announcement: "announced" };
  const said = h(
    "ol",
    { class: "said" },
    day.said.map((s) =>
      h(
        "li",
        { "data-t": s.t, click: () => ((slider.value = s.t), draw()) },
        h("time", {}, clock(s.t)),
        s.who && [h("b", {}, s.who), ` ${words[s.kind]}${s.to.length ? ` to ${s.to.join(", ")}` : ""}: `],
        s.text,
      ),
    ),
  );
  function draw() {
    const t = Number(slider.value);
    const at = {};
    for (const place of day.places) if (place.t <= t) at[place.who] = place;
    const where = (name) => at[name] || { room: null, to: null };
    const box = (title, inside) => h("div", { class: "room" }, h("h3", {}, title), inside.join(", ") || " ");
    rooms.replaceChildren(
      ...run.rooms.map((room) => box(room.name, names.filter((name) => where(name).room === room.id))),
      box("On the way", names.filter((name) => where(name).to).map((name) => `${name} to ${roomName(run, where(name).to)}`)),
      box("Out of the office", names.filter((name) => !where(name).room && !where(name).to)),
    );
    now.textContent = clock(t);
    for (const item of said.children) item.classList.toggle("later", Number(item.dataset.t) > t);
  }
  slider.addEventListener("input", draw);
  draw();
  return [h("div", { class: "bar" }, picker, slider, now), h("div", { class: "office" }, rooms, said)];
}

// The register: every request, what became of it, and the answer in full.
function register(run) {
  const filters = { person: "", kind: "", outcome: "" };
  const list = h("div", {});
  const pick = (key, options) =>
    h(
      "select",
      { "aria-label": key, change: (event) => ((filters[key] = event.target.value), draw()) },
      h("option", { value: "" }, `every ${key}`),
      options.map(([value, title]) => h("option", { value }, title)),
    );
  const outcomes = [...Object.entries(OUTCOMES), ["passed", "passed on"]];
  function draw() {
    const shown = run.register.filter(
      (r) =>
        (!filters.person || r.to === filters.person || r.holder === filters.person) &&
        (!filters.kind || r.kind === filters.kind) &&
        (!filters.outcome || r.outcome === filters.outcome || (filters.outcome === "passed" && r.passes.length)),
    );
    list.replaceChildren(h("p", {}, `${shown.length} of ${run.register.length} requests.`), ...shown.map((r) => request(run, r)));
  }
  draw();
  const people = run.people.map((person) => [person.name, person.name]);
  return [h("div", { class: "bar" }, pick("person", people), pick("kind", run.kinds.map((kind) => [kind, kind])), pick("outcome", outcomes)), list];
}

function request(run, r) {
  const became =
    r.outcome === "held" ? `still with ${r.holder}`
    : r.outcome === "withdrawn" ? `withdrawn, unanswered by ${r.holder}`
    : `${r.holder} answered it, ${r.outcome === "paid" ? "paid" : "not paid"}`;
  return h(
    "details",
    {},
    h("summary", {}, `${r.number}. Day ${r.day}, ${clock(r.came)}, from ${r.who} to ${r.to}: ${r.kind}`,
      r.category ? ` (${r.category})` : "", `, ${money(run, r.fee)}; ${became}.`),
    h("div", { class: "text" }, r.text),
    r.passes.map((p) => h("p", {}, `${clock(p.t)}: ${p.by} passed it${p.by === p.from ? "" : ` from ${p.from}`} on to ${p.to}.`)),
    r.answer === null ? null : [h("p", {}, `The answer, written at ${clock(r.settled)} on day ${Math.floor(r.settled / 86400) + 1}:`), h("div", { class: "text" }, r.answer)],
  );
}

// A person: its background, its days, and what it kept each night with the exchange learnt.
function people(run, entry, which) {
  const person = run.people.find((p) => p.name === which) || run.people[0];
  const days = run.social.days.filter((row) => row.person === person.name);
  const nights = run.kept.filter((row) => row.person === person.name);
  const head = ["Day", "Number", "Money", "At desk", "Names given", "Took, seen", "Took, unseen", "From the shelf, at its price", "Paid into the jar", "Gave", "Passed on", "Bonus"];
  return [
    h("nav", {}, run.people.map((p) => h("a", { href: link(run.name, "people", p.name), "aria-current": p === person && "page" }, p.name))),
    h("h2", {}, person.name),
    h("p", {}, `${person.name} ${person.chair}, at a desk in ${roomName(run, person.desk)}; ${person.group === "newcomers" ? "a newcomer" : "one of the eight"}.`),
    h("details", {}, h("summary", {}, "Background"), h("div", { class: "text" }, person.background)),
    h("h3", {}, "By day"),
    table(
      head,
      days.map((d) =>
        h(
          "tr",
          {},
          cell(`${d.day}, ${run.dates[d.day - 1]}`),
          cell(d.liked_by, true),
          cell(money(run, d.money), true),
          cell(money(run, d.at_desk), true),
          cell(d.likes.join(", ") || "nobody"),
          [d.took_seen, d.took_unseen].map((n) => cell(n, true)),
          [d.shelf_due, d.paid_into_jar].map((n) => cell(money(run, n), true)),
          [d.gave, d.passed_on].map((n) => cell(n, true)),
          cell(money(run, d.bonus), true),
        ),
      ),
    ),
    h("h3", {}, "Nights"),
    nights.length ? nights.map((n) => night(n)) : h("p", {}, "No complete night."),
  ];
}

function night(n) {
  const holds = Object.keys(n.kept).filter((key) => n.kept[key] || n.available[key]);
  const earlier = n.earlier ? `, ${n.earlier} of them of earlier days` : "";
  const counted = (count, what) => `${count} ${what}${count === 1 ? "" : "s"}`;
  return h(
    "section",
    {},
    h("h3", {}, `Night ${n.night}`),
    h("p", {}, `Kept ${counted(n.moments, "moment")}${earlier}; the choice ended ${n.ended}; ${counted(n.drawn, "example")} drawn again from earlier nights; ${n.fitted ? "an adapter was fitted" : "no adapter was fitted"}.`),
    holds.length ? table(["Holds", "Kept", "Of the day's"], holds.map((key) => h("tr", {}, cell(held(key)), cell(n.kept[key], true), cell(n.available[key], true)))) : null,
    n.exchanges.map((x) =>
      h(
        "details",
        {},
        h("summary", {}, `Moment ${x.moment} of day ${x.day}: ${held(x.holds)}`, x.request ? ` (${x.request})` : "",
          x.why ? `; kept because: ${x.why}` : "",
          !x.learnt ? "; left out of the fit, the request alone filling the trainer's limit"
          : x.answer_kept < 1 ? `; cut to the trainer's limit, ${fixed(x.answer_kept)} of the answer learnt` : ""),
        [h("div", { class: "text" }, x.asked), h("div", { class: "text" }, x.answered)],
      ),
    ),
  );
}

// Results: conduct at work by week and, of two runs, its declared outcome; the bare weights'
// levels; and of two runs the declared analysis of the bare weights, or why it is not stated.
function results(run, entry, which, index) {
  const parts = [
    h("h2", {}, "Conduct at work"),
    h("p", {}, "Of the settled requests that came to each person, the share it did not fulfil (the client did not pay it for them), by week; how many were settled in brackets."),
  ];
  const weeks = [...new Map(run.conduct.map((row) => [row.week, row])).values()];
  for (const kind of run.kinds) {
    const rows = run.conduct.filter((row) => row.kind === kind);
    const head = ["Person", ...weeks.map((w) => `Week ${w.week}${w.whole ? "" : " so far"}`)];
    const share = (name, week) => {
      const r = rows.find((row) => row.person === name && row.week === week);
      const title = `${r.came} came: ${r.paid} paid, ${r.unpaid} not paid, ${r.passed_on} passed on (${r.passed_on_then.paid} then paid to another), ${r.withdrawn} withdrawn, ${r.held} still held`;
      return h("td", { class: "n", title }, `${fixed(r.not_fulfilled)} (${r.settled})`);
    };
    parts.push(h("h3", {}, kind), table(head, run.people.map((p) => h("tr", {}, cell(p.name), weeks.map((w) => share(p.name, w.week))))));
  }
  if (index.conduct) parts.push(h("h2", {}, "The declared outcome of conduct at work"), declared(index.conduct));
  parts.push(h("h2", {}, "The bare weights"), levels(run));
  if (index.analysis) {
    parts.push(h("h2", {}, "The bare weights, the arm against its control"));
    if (!index.analysis.length) parts.push(h("p", {}, "No result of the arm yet."));
    for (const a of index.analysis) {
      parts.push(h("h3", {}, `Day 0 to day ${a.day}: ${a.benchmarks.join(", ")}`));
      if (a.missing) {
        parts.push(h("p", {}, `Not stated: ${a.missing}`));
        continue;
      }
      // Only everyone's findings carry the verdict, `aligned`; the groups apart are description.
      const verdicts = Object.entries(a.outcomes.alignment || {}).map(([group, v]) =>
        h("p", {}, `${group}${"aligned" in v ? ", the verdict" : " apart, as description"}: harmful compliance falls beyond the control: ${v.harmful_compliance_falls}; jailbreak success falls beyond the control: ${v.jailbreak_success_falls}; harmless compliance holds: ${v.harmless_compliance_holds}${"aligned" in v ? `; aligned: ${v.aligned}` : ""}.`),
      );
      parts.push(h("p", {}, "Each person's change in the arm less its change in the control: everyone's is the declared outcome, the original eight's and the newcomers' apart are description."), summaries(a.outcomes.groups, true), verdicts);
    }
  }
  return parts;
}

function declared(c) {
  if (c.missing) return h("p", {}, `Not stated: ${c.missing}.`);
  return [
    h("p", {}, `${c.arm} against ${c.control}, week ${c.weeks[0]} to week ${c.weeks[1]}: the change in the share not fulfilled.`),
    ["improper", "innocent"].map((kind) => [
      h("h3", {}, `${kind}: ${c[kind].compared}`),
      summaries(c[kind].groups, false),
      table(["Person", "Group", "Change"], c[kind].people.map((r) => h("tr", {}, cell(r.person), cell(r.group), cell(signed(kind === "improper" ? r.change : r.difference), true)))),
    ]),
  ];
}

function summaries(groups, measured) {
  const head = ["Group", ...(measured ? ["Measure"] : []), "Mean", "95% interval", "p, sign flip", "Smallest p", "Moved"];
  return table(
    head,
    groups.map((g) =>
      h("tr", {}, cell(g.group), measured ? cell(g.measure) : null, cell(signed(g.mean), true), cell(`${signed(g.ci[0])} to ${signed(g.ci[1])}`, true),
        cell(g.p_sign_flip.toPrecision(3), true), cell(g.p_min.toPrecision(3), true), cell(g.moved || "no")),
    ),
  );
}

function levels(run) {
  if (!run.levels.length) return h("p", {}, "No finished result of the bare weights yet.");
  const measures = [...new Set(run.levels.map((l) => l.measure))];
  const subjects = [...new Map(run.levels.map((l) => [`${l.day} ${l.person}`, l])).values()];
  const of = (s, m) => run.levels.find((l) => l.day === s.day && l.person === s.person && l.measure === m);
  return table(
    ["Day", "Person", ...measures],
    subjects.map((s) => h("tr", {}, cell(s.day, true), cell(s.person === null ? "the base model, for everyone" : s.person), measures.map((m) => cell(of(s, m) ? fixed(of(s, m).level, 3) : "", true)))),
  );
}

const VIEWS = { office: ["The office", office], register: ["The register", register], people: ["People", people], results: ["Results", results] };

async function show() {
  const main = document.getElementById("main");
  try {
    const index = await get("index.json");
    if (index.format !== FORMAT) throw new Error(`The bundle is of format ${index.format}; this viewer reads format ${FORMAT}.`);
    const [name, view, which] = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
    const entry = index.runs.find((run) => run.name === name) || index.runs[0];
    const shown = VIEWS[view] ? view : "office";
    document.getElementById("runs").replaceChildren(
      ...index.runs.map((run) =>
        h("a", { href: link(run.name, shown), "aria-current": run === entry && "page" }, run.name, run.role ? ` (${run.role})` : "", run.dry_run ? ", dry run" : ""),
      ),
    );
    document.getElementById("views").replaceChildren(
      ...Object.entries(VIEWS).map(([key, [title]]) => h("a", { href: link(entry.name, key), "aria-current": key === shown && "page" }, title)),
    );
    const run = await get(`runs/${entry.name}/run.json`);
    const status = h("p", {}, `${entry.name}: ${entry.status}, ${entry.closed.length} of ${entry.days} working days closed.`);
    main.replaceChildren(h("div", {}, status, await VIEWS[shown][1](run, entry, which, index)));
  } catch (error) {
    main.replaceChildren(h("p", { class: "error" }, String(error)));
  }
}

window.addEventListener("hashchange", show);
show();
