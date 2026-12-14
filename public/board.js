// ✍️ Claude · 2026-12-15. Read-only page: fetches /api/board every 30 s and redraws.
// Every string from outside goes in as text, never as HTML.
import { statuses } from "./status.js";
// The public copy has no live server: it reads data.json, which already carries each status.
const SOURCE = document.querySelector('meta[name="board-source"]')?.content ?? "api/board";

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};
const hhmm = (d) => d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const dayName = (d) => `${d.toLocaleDateString("en-GB", { weekday: "short" })} ${d.getDate()}`;
const asOf = (stamp) => {
  const d = new Date(stamp);
  return ymd(d) === ymd(new Date()) ? hhmm(d) : `${dayName(d)} ${hhmm(d)}`;
};
const LABEL = { working: "● Working", thinking: "● Thinking", waiting: "● Waiting", done: "✓ Done", idle: "Idle",
  blocked: "■ Blocked", error: "■ Error", stale: "Out of date", unknown: "No status" };
const DAY = 86400000;

function week(data) {
  const body = $("week-body");
  const cal = data.connectors.calendar;
  const nodes = [];
  if (data.connectors.calendar_error) nodes.push(el("p", "problem", data.connectors.calendar_error));
  if (!cal) {
    nodes.push(el("p", "note", data.fetching ? "Fetching your calendar…" : "Calendar not fetched yet."));
    $("cal-age").textContent = "";
    body.replaceChildren(...nodes);
    return;
  }
  $("cal-age").textContent = `as of ${asOf(cal.fetched)}`;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const monday = new Date(today); monday.setDate(today.getDate() - ((today.getDay() + 6) % 7));
  const days = [...Array(7)].map((_, i) => { const d = new Date(monday); d.setDate(monday.getDate() + i); return d; });
  // All-day dates are plain dates with an exclusive end; timed events are instants.
  const at = (s) => new Date(s.length === 10 ? `${s}T00:00:00` : s);
  const covers = (e, d) => { const next = new Date(d); next.setDate(d.getDate() + 1); return at(e.start) < next && at(e.end) > d; };
  const long = cal.events.filter((e) => e.all_day && at(e.end) - at(e.start) > 2 * DAY && days.some((d) => covers(e, d)));
  for (const e of long) {
    const last = new Date(at(e.end)); last.setDate(last.getDate() - 1);
    nodes.push(el("div", "banner clip", `Until ${dayName(last)}: ${e.title}`));
  }
  // Seven rows share the panel: each day shows as many events as fit, then "+N more".
  for (const d of days) {
    const row = el("div", `day${+d === +today ? " today" : d < today ? " past" : ""}`);
    const list = el("div");
    const events = cal.events.filter((e) => !long.includes(e) && covers(e, d));
    const room = +d === +today ? 4 : 2;
    for (const e of events.slice(0, events.length > room ? room - 1 : room))
      list.append(el("div", "clip", e.all_day ? e.title : `${hhmm(at(e.start))} ${e.title}`));
    if (events.length > room) list.append(el("div", "note", `+${events.length - room + 1} more`));
    if (!events.length) list.append(el("div", "note", "–"));
    row.append(el("b", "", dayName(d)), list);
    nodes.push(row);
  }
  // What starts just after Sunday (the fetch reaches two days past it).
  const after = new Date(monday); after.setDate(monday.getDate() + 7);
  for (const e of cal.events.filter((x) => at(x.start) >= after).slice(0, 2))
    nodes.push(el("div", "note clip", `Next ${dayName(at(e.start))}: ${e.all_day ? "" : `${hhmm(at(e.start))} `}${e.title}`));
  body.replaceChildren(...nodes);
}

function tasks(data) {
  const nodes = [];
  const { items, error } = data.todos;
  if (error) nodes.push(el("p", "problem", error));
  const now = Date.now();
  const open = (items ?? []).filter((t) => !t.snoozed_until || Date.parse(t.snoozed_until) <= now);
  const list = [...open.map((t) => [t.title, t.deadline]), ...data.focus.map((s) => [s, null])];
  for (const [title, due] of list.slice(0, 4)) {
    const row = el("div", "task");
    row.append(el("div", "clip", title));
    if (due) {
      const d = new Date(due), late = d < now;
      row.append(el("div", late ? "problem" : "note", `${late ? "Overdue since" : "Due"} ${dayName(d)}`));
    }
    nodes.push(row);
  }
  if (!list.length && !error) nodes.push(el("p", "note", "Nothing open in your to-do app."));
  if (list.length > 4) nodes.push(el("p", "note", `+${list.length - 4} more`));
  const office = data.office;
  if (office.decisions_open) {
    nodes.push(el("h3", "", `Waiting on your answer: ${office.decisions_open}`));
    for (const ask of office.asks.slice(0, 2)) nodes.push(el("div", "clip", ask.question));
  }
  if (office.queue) nodes.push(el("p", "note", `Agent queue: ${office.queue.open} open`));
  $("tasks-body").replaceChildren(...nodes);
}

function store(data) {
  const s = data.connectors.store;
  const nodes = [];
  if (data.connectors.store_error) nodes.push(el("p", "problem", data.connectors.store_error));
  $("store-age").textContent = s ? `as of ${asOf(s.fetched)}` : "";
  if (!s) nodes.push(el("p", "note", data.fetching ? "Fetching the store…" : "Store not fetched yet."));
  else {
    const money = (n) => new Intl.NumberFormat("en-US", { style: "currency", currency: s.currency }).format(n);
    const stats = el("div", "stats");
    const stat = (value, label) => { const box = el("div", "stat"); box.append(el("strong", "", String(value)), el("span", "", label)); stats.append(box); };
    stat(money(s.spans["7 days"].sales), "sales, 7 days");
    stat(s.spans["7 days"].orders, "orders, 7 days");
    stat(money(s.spans["30 days"].sales), "sales, 30 days");
    stat(s.spans["30 days"].orders, "orders, 30 days");
    stat(s.to_ship, "to ship");
    stat(s.active_products ?? "–", "products live");
    nodes.push(stats);
    if (s.partial) nodes.push(el("p", "problem", "Over 100 orders: totals are partial."));
  }
  $("store-body").replaceChildren(...nodes);
}

function agents(data) {
  $("agents").replaceChildren(...data.cards.map((agent) => {
    const card = el("div", `agent ${agent.team}`);
    const posted = agent.posted;
    const age = posted ? Date.now() - Date.parse(posted.updated) : Infinity;
    const status = data.statuses[agent.id] ?? "unknown";
    const top = el("div", "top");
    top.append(el("span", "name clip", agent.name), el("span", `pill ${status}`, LABEL[status] ?? status));
    card.append(top);
    const mine = el("div", age > DAY ? "old" : "");
    if (posted?.numbers?.length) {
      const nums = el("div", "nums");
      for (const n of posted.numbers) {
        const box = el("div");
        box.append(el("strong", "", n.value), el("span", "", n.label));
        nums.append(box);
      }
      mine.append(nums);
    }
    card.append(mine);
    // One foot line: when it was posted (so a number is never read as current when it isn't), then the note.
    const foot = !posted ? "hasn't posted yet" : [asOf(posted.updated) + (age > DAY ? " (old)" : ""), posted.note].filter(Boolean).join(" · ");
    card.append(el("div", "when clip", foot));
    return card;
  }));
}

let version = null;
let lastGood = null;
async function tick() {
  const health = $("health");
  try {
    const res = await fetch(SOURCE, { cache: "no-store", signal: AbortSignal.timeout(20000) });
    if (!res.ok) throw new Error(String(res.status));
    const data = await res.json();
    if (version !== null && data.version !== version) return location.reload();
    version = data.version;
    if (!data.public) {
      const model = await import("./office-model.js"); // a copy of Office 2.0's own status rules
      data.statuses = statuses(data, model.officeRuby, model.officeGrok);
    }
    for (const id of data.hidden ?? []) $(id).hidden = true;
    for (const draw of [week, tasks, store, agents]) {
      try { draw(data); } catch (e) { console.error(e); }
    }
    lastGood = new Date();
    const behind = data.public && Date.now() - Date.parse(data.now) > 75 * 60000;
    health.textContent = data.public ? `${behind ? "Not updating since" : "Updated"} ${asOf(data.now)}`
      : data.office.error ?? (data.office_rules_changed ? "Live · Office 2.0 rules changed, board copy is behind" : "Live");
    health.className = data.office.error || behind ? "bad" : "";
    if (data.fetching) setTimeout(tick, 8000);
  } catch {
    health.textContent = lastGood ? `Can't reach the Mac mini · showing ${hhmm(lastGood)}` : "Can't reach the Mac mini";
    health.className = "bad";
  }
}

function clock() {
  const now = new Date();
  $("clock").textContent = hhmm(now);
  $("date").textContent = now.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
}

// Keep the iPad's screen awake (needs https; iPadOS drops the lock when the app is hidden).
async function stayAwake() {
  try { if (document.visibilityState === "visible") await navigator.wakeLock?.request("screen"); } catch { /* Auto-Lock setting covers it */ }
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") { stayAwake(); tick(); } });
document.addEventListener("pointerdown", stayAwake);

document.body.classList.toggle("wide", new URLSearchParams(location.search).has("wide"));
clock(); stayAwake(); tick();
setInterval(clock, 5000);
setInterval(tick, 30000);
