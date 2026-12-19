// Korean News Trends front end. Plain JavaScript, no framework, no build step.
// Pages (hash routes): #/ stories · #/story?id=... · #/trends · #/search?kw=...
// Data comes from the JSON API in web/api.py. Everything from feeds (headlines,
// keywords, outlet names) is inserted as text, never as HTML, and article links are
// only made for http(s) URLs.
"use strict";

const REFRESH_MS = 60_000;
const KST = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
});
const KST_TIME = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false,
});
// One colour per outlet, in families so neighbours stay apart: greens (연합, 경향, 한겨레),
// purples (조선, 동아, 매경, 한경), blues (뉴시스, 국민, 서울, 세계), ambers (broadcasters)
const OUTLET_COLOURS = {
  yonhap: "#0f6e56", yonhap_tv: "#1d9e75", khan: "#5dcaa5", hankyoreh: "#9fe1cb",
  chosun: "#534ab7", donga: "#7f77dd", mk: "#afa9ec", hankyung: "#cecbf6",
  newsis: "#185fa5", kmib: "#378add", seoul: "#85b7eb", segye: "#b5d4f4",
  sbs: "#ba7517", nocut: "#ef9f27", google_news: "#878787",
};

const state = {
  window: localStorage.getItem("window") || "24h",
  // trend settings (Trends page); same defaults as process/trend.py
  minCount: Number(localStorage.getItem("minCount")) || 3,
  smoothing: Number(localStorage.getItem("smoothing")) || 1,
  searchRange: localStorage.getItem("searchRange") || "7d",
};

// ---------- helpers ----------

/** Create an element: h("a", {href, class}, child, "text", ...) — strings become text nodes. */
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

function svg(tag, attrs = {}, ...children) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  for (const c of children.flat()) el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return el;
}

async function api(path, params = {}) {
  const url = new URL(path, location.origin);
  for (const [k, v] of Object.entries(params)) url.searchParams.set(k, v);
  const res = await fetch(url);
  if (!res.ok) throw Object.assign(new Error(`${res.status} ${res.statusText}`), { status: res.status });
  return res.json();
}

/** Only web links: a feed must not be able to smuggle in a javascript: or data: URL. */
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : null);

/** A link to an article on the outlet's site (plain text if its URL is not a web link). */
function articleLink(a, text = a.title, attrs = {}) {
  const href = safeUrl(a.url);
  return href ? h("a", { href, target: "_blank", rel: "noopener noreferrer", ...attrs }, text) : h("span", attrs, text);
}

const fmt = (iso) => (iso ? KST.format(new Date(iso)) : "–");
const fmtTime = (iso) => (iso ? KST_TIME.format(new Date(iso)) : "–");
const keywordLink = (kw) => `#/search?kw=${encodeURIComponent(kw)}`;
// window: look the story up in that window's grouping (related stories come from 7 days)
const storyLink = (id, window) => `#/story?id=${encodeURIComponent(id)}${window ? `&window=${window}` : ""}`;
const colour = (source) => OUTLET_COLOURS[source] || "#878787";

const KST_DAY = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", dateStyle: "short" });
/** "12. 17. 10:05–21:01", or "12. 16. 10:42 – 12. 17. 21:01" when it runs over two days */
function timeSpan(first, latest) {
  const sameDay = KST_DAY.format(new Date(first)) === KST_DAY.format(new Date(latest));
  return sameDay ? `${fmt(first)}–${fmtTime(latest)}` : `${fmt(first)} – ${fmt(latest)}`;
}

function duration(ms) {
  const min = Math.round(ms / 60000);
  if (min < 60) return `${min} min`;
  const hrs = Math.floor(min / 60);
  if (hrs < 48) return min % 60 ? `${hrs} h ${min % 60} min` : `${hrs} h`;
  return `${Math.round(hrs / 24)} days`;
}

function ago(iso) {
  if (!iso) return "never";
  const min = Math.round((Date.now() - new Date(iso)) / 60000);
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  const hours = Math.round(min / 60);
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
}

function sparkline(values, width = 104, height = 30) {
  const max = Math.max(1, ...values);
  const step = values.length > 1 ? width / (values.length - 1) : width;
  const pts = values.map((v, i) => `${(i * step).toFixed(1)},${(height - 2 - (v / max) * (height - 4)).toFixed(1)}`);
  return svg("svg", { class: "spark", width, height, viewBox: `0 0 ${width} ${height}`, "aria-hidden": "true" },
    svg("polyline", { points: pts.join(" "), fill: "none", stroke: "var(--spark)", "stroke-width": "1.6", "stroke-linejoin": "round" }));
}

function windowLabel(w) {
  return { "1h": "last hour", "24h": "last 24 hours", "7d": "last 7 days", "30d": "last 30 days" }[w];
}

// ---------- health (top bar) ----------

async function loadHealth() {
  const dot = document.getElementById("health-dot");
  const label = document.getElementById("health-label");
  const panel = document.getElementById("health-panel");
  try {
    const hl = await api("/api/health");
    dot.className = `dot ${hl.level}`;
    label.textContent = hl.catching_up ? "Catching up" : hl.level === "ok" ? `Updated ${fmtTime(hl.last_batch)}` : hl.level === "error" ? "Pipeline down" : "Needs attention";
    panel.replaceChildren(h("div", { class: `box ${hl.level}` },
      h("div", {}, hl.message),
      h("dl", {},
        h("dt", {}, "Last batch"), h("dd", {}, `${fmt(hl.last_batch)} (${ago(hl.last_batch)})`),
        h("dt", {}, "Waiting in Kafka"), h("dd", {}, hl.lag ?? "–"),
        h("dt", {}, "Since consumer start"), h("dd", {}, hl.processed === null ? "–" : `${hl.processed.toLocaleString()} messages, ${hl.inserted.toLocaleString()} new articles`),
        h("dt", {}, "In the DLQ"), h("dd", {}, hl.dlq ?? "–"),
        h("dt", {}, "Last backup"), h("dd", {}, hl.last_backup ? `${fmt(hl.last_backup)} (${ago(hl.last_backup)})` : "none yet"),
        h("dt", {}, "Quietest outlets"), h("dd", {}, hl.quietest.map((q) => `${q.name} ${ago(q.last_new)}`).join(" · ")))));
  } catch (e) {
    dot.className = "dot error";
    label.textContent = "API unreachable";
    panel.replaceChildren(h("div", { class: "box error" }, `Could not load status: ${e.message}`));
  }
}

document.getElementById("health-btn").addEventListener("click", (e) => {
  const panel = document.getElementById("health-panel");
  panel.hidden = !panel.hidden;
  e.currentTarget.setAttribute("aria-expanded", String(!panel.hidden));
});

// ---------- window switch ----------

function syncWindowSwitch() {
  for (const b of document.querySelectorAll("#window-switch button")) {
    b.setAttribute("aria-checked", String(b.dataset.window === state.window));
  }
}
document.getElementById("window-switch").addEventListener("click", (e) => {
  const w = e.target.closest("button")?.dataset.window;
  if (!w || w === state.window) return;
  state.window = w;
  localStorage.setItem("window", w);
  syncWindowSwitch();
  render();
});

// ---------- stories page ----------

function coverageBar(s) {
  return h("div", { class: "coverage", role: "img", "aria-label": s.sources.map((o) => `${o.name} ${o.count}`).join(", ") },
    s.sources.map((o) => h("div", { title: `${o.name}: ${o.count}`, style: `flex:${o.count};background:${colour(o.source)}` })));
}

function legend(s) {
  return h("div", { class: "legend" }, s.sources.map((o) =>
    h("span", {}, h("span", { class: "swatch", style: `background:${colour(o.source)}` }), `${o.name} ${o.count}`)));
}

function storyCard(s, i) {
  return h("article", { class: "card" },
    h("div", { class: "chips" },
      i === 0 ? h("span", { class: "chip top" }, "Top story") : null,
      s.keywords.slice(0, 5).map((k) => h("a", { class: "chip", href: keywordLink(k) }, `#${k}`))),
    h("h3", { class: "story-title" }, h("a", { href: storyLink(s.id) }, s.title)),
    coverageBar(s),
    h("div", { class: "meta" },
      h("span", {}, h("b", {}, `${s.sources.length} outlets`)),
      h("span", { class: "muted" }, `${s.article_count} articles · ${timeSpan(s.first, s.latest)} KST`)),
    legend(s),
    h("div", { class: "others" }, h("ul", {}, s.articles.slice(1, 3).map((a) =>
      h("li", {},
        h("span", { class: "src" }, a.name),
        articleLink(a),
        h("span", { class: "time" }, fmtTime(a.published_at)))))),
    h("a", { class: "more", href: storyLink(s.id) }, `Full coverage · timeline and all ${s.article_count} articles →`));
}

function trendCard(t, showScore = true) {
  const growth = t.score === null ? null : t.baseline < 0.05 ? "new" : `×${Math.round(t.score)}`;
  return h("a", { class: "card trend", href: keywordLink(t.keyword) },
    h("div", {},
      h("div", { class: "kw" }, t.keyword),
      h("div", { class: "muted" }, `${t.current} now · usual ${t.baseline.toFixed(1)}`)),
    h("div", { class: "right" },
      showScore && growth ? h("span", { class: "badge" }, `↑ ${growth}`) : h("span", { class: "badge flat" }, `${t.current}`),
      sparkline(t.spark)));
}

async function storiesPage() {
  const [stories, trends, overview] = await Promise.all([
    api("/api/stories", { window: state.window, limit: 15 }),
    api("/api/trends", { window: state.window, limit: 8 }),
    api("/api/overview"),
  ]);
  if (!overview.articles) return firstRunNotice();
  return h("div", { class: "split" },
    h("section", {},
      h("div", { class: "section-head" },
        h("h2", {}, "Top stories"),
        h("span", { class: "muted" }, `${stories.stories.length} stories from ${stories.headlines} headlines · ${windowLabel(state.window)}`)),
      stories.stories.length
        ? h("div", { class: "stack" }, stories.stories.map(storyCard))
        : h("div", { class: "empty" }, "No event covered by several outlets in this window yet.")),
    h("aside", {},
      h("div", { class: "section-head" }, h("h2", {}, "Rising keywords"), h("a", { class: "muted", href: "#/trends" }, "All trends")),
      historyNotice(trends),
      h("div", { class: "stack" }, trends.rising.map((t) => trendCard(t)))));
}

function firstRunNotice() {
  return h("div", { class: "empty" },
    "No articles yet. The first fetch runs at the next 10-minute mark (…:00, …:10, …); this page updates by itself a minute after that.");
}

function stat(label, value) {
  return h("div", { class: "stat" }, h("div", { class: "muted" }, label), h("div", { class: "stat-value" }, value));
}

function trendControls() {
  const minInput = h("input", { type: "range", min: "1", max: "20", step: "1", value: state.minCount, "aria-label": "Minimum mentions" });
  const minOut = h("b", {}, String(state.minCount));
  const smoothInput = h("input", { type: "number", min: "0.1", max: "20", step: "0.5", value: state.smoothing, "aria-label": "Smoothing" });
  let timer;
  const apply = () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const s = Number(smoothInput.value);
      if (!(s > 0)) return; // ignore empty or 0 while typing
      state.minCount = Number(minInput.value);
      state.smoothing = s;
      localStorage.setItem("minCount", state.minCount);
      localStorage.setItem("smoothing", state.smoothing);
      state.controlsOpen = true;
      render();
    }, 300);
  };
  minInput.addEventListener("input", () => { minOut.textContent = minInput.value; apply(); });
  smoothInput.addEventListener("input", apply);
  return h("details", { class: "controls", open: state.controlsOpen || false, ontoggle: (e) => { state.controlsOpen = e.currentTarget.open; } },
    h("summary", {}, `Trend settings · min. ${state.minCount} mentions · smoothing ${state.smoothing}`),
    h("div", { class: "controls-body" },
      h("label", {}, "Minimum mentions ", minInput, " ", minOut,
        h("span", { class: "muted" }, " Keywords with fewer articles in the window are ignored (noise).")),
      h("label", {}, "Smoothing ", smoothInput,
        h("span", { class: "muted" }, " Added to both sides of the ratio. Higher = small counts spike less.")),
      h("div", { class: "muted" },
        `Trend score = (articles in the ${windowLabel(state.window)} + smoothing) ÷ (average of the previous windows + smoothing). 1.0 = usual level, 3.0 = three times usual.`)));
}

function historyNotice(trends) {
  if (trends.windows_with_data >= trends.previous_windows / 2) return null;
  return h("div", { class: "notice" },
    `Only ${trends.windows_with_data} of ${trends.previous_windows} earlier windows were collected (this computer was off or asleep, or collecting had not started), so "usual" rests on little data.`);
}

// ---------- trends page ----------

async function trendsPage() {
  const [t, o] = await Promise.all([
    api("/api/trends", { window: state.window, limit: 24, min_count: state.minCount, smoothing: state.smoothing }),
    api("/api/overview"),
  ]);
  if (!o.articles) return firstRunNotice();
  const step = t.spark_step_seconds >= 86400 ? `${t.spark_step_seconds / 86400}-day` : t.spark_step_seconds >= 3600 ? `${t.spark_step_seconds / 3600}-hour` : `${t.spark_step_seconds / 60}-minute`;
  return h("div", {},
    h("div", { class: "stats" },
      stat("Articles stored", o.articles.toLocaleString()),
      stat("Published in last 24 h", o.last_24h.toLocaleString()),
      stat("Sources", o.sources),
      stat("Last fetch (KST)", fmt(o.last_fetch))),
    trendControls(),
    historyNotice(t),
    h("div", { class: "section-head" }, h("h2", {}, `Rising · ${windowLabel(state.window)} vs. usual`), h("span", { class: "muted" }, `Sparklines in ${step} steps`)),
    h("div", { class: "grid" }, t.rising.map((x) => trendCard(x))),
    h("div", { class: "section-head", style: "margin-top:28px" }, h("h2", {}, `Most mentioned · ${windowLabel(state.window)}`)),
    h("div", { class: "grid" }, t.top.map((x) => trendCard(x, false))));
}

// ---------- search page ----------

function barChart(hourly, windowName) {
  const hours = { "24h": 24, "7d": 168, "30d": 720 }[windowName];
  const now = new Date(); now.setMinutes(0, 0, 0);
  const counts = new Map(hourly.map((r) => [new Date(r.hour).getTime(), r.count]));
  const series = [];
  for (let i = hours - 1; i >= 0; i--) {
    const t = now.getTime() - i * 3600_000;
    series.push({ t, n: counts.get(t) || 0 });
  }
  const W = 1000, H = 180, pad = 22, max = Math.max(1, ...series.map((s) => s.n));
  const bw = (W - pad) / series.length;
  const g = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img", "aria-label": "Articles per hour" });
  g.append(svg("line", { x1: pad, x2: W, y1: H - 18, y2: H - 18 }));
  g.append(svg("text", { x: 0, y: 12 }, String(max)));
  series.forEach((s, i) => {
    const bh = (s.n / max) * (H - 34);
    const rect = svg("rect", { class: "bar", x: pad + i * bw + 1, y: H - 18 - bh, width: Math.max(1, bw - 2), height: bh, rx: 1.5 });
    rect.append(svg("title", {}, `${fmt(new Date(s.t).toISOString())}: ${s.n}`));
    g.append(rect);
  });
  const ticks = Math.min(6, series.length);
  for (let k = 0; k < ticks; k++) {
    const i = Math.round((k / Math.max(1, ticks - 1)) * (series.length - 1));
    const anchor = k === 0 ? "start" : k === ticks - 1 ? "end" : "middle";
    const x = k === ticks - 1 ? W : pad + i * bw + bw / 2;
    g.append(svg("text", { x, y: H - 4, "text-anchor": anchor }, fmt(new Date(series[i].t).toISOString())));
  }
  return g;
}

async function searchPage(params) {
  const kw = (params.get("kw") || "").trim();
  const input = h("input", { type: "search", value: kw, placeholder: "헌법재판소", "aria-label": "Keyword", autocomplete: "off" });
  const list = h("div", { class: "suggest", hidden: true });
  let timer;
  const go = (k) => { if (k.trim()) location.hash = keywordLink(k.trim()); };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(input.value); });
  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (!q) { list.hidden = true; return; }
    timer = setTimeout(async () => {
      const found = await api("/api/suggest", { q });
      list.replaceChildren(...found.map((f) => h("button", { type: "button", onclick: () => go(f.keyword) },
        h("span", {}, f.keyword), h("span", { class: "muted" }, `${f.articles} articles`))));
      list.hidden = !found.length;
    }, 200);
  });
  const bar = h("div", { class: "searchbar" }, input, list);
  if (!kw) {
    return h("div", {}, bar, h("div", { class: "empty" }, "Type a keyword to see how often it appears over time and which articles mention it."));
  }
  const w = state.searchRange;
  const d = await api("/api/keyword", { kw, window: w });
  const range = h("div", { class: "segmented", role: "radiogroup", "aria-label": "Search range" },
    ["24h", "7d", "30d"].map((r) => h("button", {
      type: "button", role: "radio", "aria-checked": String(r === w),
      onclick: () => { state.searchRange = r; localStorage.setItem("searchRange", r); render(); },
    }, r)));
  const total = d.hourly.reduce((a, r) => a + r.count, 0);
  return h("div", {}, bar,
    h("div", { class: "card" },
      h("div", { class: "section-head" }, h("h2", {}, `${d.keyword} · articles per hour`),
        h("span", { class: "range-row" }, h("span", { class: "muted" }, `${total} in the ${windowLabel(w)}`), range)),
      total ? barChart(d.hourly, w) : h("div", { class: "empty" }, "No articles with this keyword in this window.")),
    d.articles.length ? h("div", { class: "card others", style: "margin-top:12px;border-top:1px solid var(--border)" },
      h("div", { class: "section-head" }, h("h2", {}, "Articles"), h("span", { class: "muted" }, "newest first, max 100")),
      h("ul", {}, d.articles.map((a) => h("li", {},
        h("span", { class: "src" }, a.name),
        articleLink(a),
        h("span", { class: "time" }, fmt(a.published_at)))))) : null);
}

// ---------- story page ----------

/** One lane per outlet (in the order they picked the story up), one dot per article. */
function timeline(s) {
  const arts = [...s.articles].sort((a, b) => a.published_at.localeCompare(b.published_at));
  const t0 = new Date(s.first).getTime();
  const span = Math.max(new Date(s.latest).getTime() - t0, 60_000);
  const x = (iso) => (4 + ((new Date(iso).getTime() - t0) / span) * 92).toFixed(2); // % of the track, 4% margins
  const lanes = [];
  for (const a of arts) {
    let lane = lanes.find((l) => l.source === a.source);
    if (!lane) lanes.push((lane = { source: a.source, name: a.name, articles: [] }));
    lane.articles.push(a);
  }
  const first = arts[0];
  const rows = lanes.map((l) => h("div", { class: "lane" },
    h("div", { class: "lane-name" }, h("span", { class: "swatch", style: `background:${colour(l.source)}` }), l.name),
    h("div", { class: "track" }, l.articles.map((a) => {
      const label = `${fmt(a.published_at)} · ${a.title}`;
      const dot = { class: `tdot${a === first ? " first" : ""}`, style: `left:${x(a.published_at)}%;background:${colour(a.source)}`, title: label, "aria-label": label };
      return articleLink(a, "", dot);
    }))));
  const ticks = [0, 0.5, 1].map((f) => new Date(t0 + f * span).toISOString());
  return h("div", { class: "timeline" }, rows,
    h("div", { class: "lane axis" }, h("div", {}),
      h("div", { class: "track" }, ticks.map((t, i) =>
        h("span", { class: `tick t${i}`, style: `left:${x(t)}%` }, span > 86400_000 ? fmt(t) : fmtTime(t))))));
}

function relatedCard(r) {
  return h("a", { class: "card related", href: storyLink(r.id, "7d") },
    h("div", { class: "related-title" }, r.title),
    coverageBar(r),
    h("div", { class: "muted small" }, `${r.article_count} articles · ${r.sources.length} outlets · ${timeSpan(r.first, r.latest)}`),
    h("div", { class: "chips" }, h("span", { class: "muted small" }, "shares"), r.shared.map((k) => h("span", { class: "chip" }, k))));
}

async function storyPage(params) {
  const back = h("a", { class: "back", href: "#/" }, "← Top stories");
  let d;
  try {
    d = await api("/api/story", { id: params.get("id"), window: params.get("window") || state.window });
  } catch (e) {
    if (e.status !== 404 && e.status !== 422) throw e;
    return h("div", {}, back, h("div", { class: "empty" },
      "This story is no longer among the last 7 days' stories (stories are regrouped as news comes in)."));
  }
  const s = d.story;
  // over more than one day, times alone would read out of order (19:24, then 10:53)
  const multiDay = KST_DAY.format(new Date(s.first)) !== KST_DAY.format(new Date(s.latest));
  const when = (iso) => (multiDay ? fmt(iso) : fmtTime(iso));
  const arts = [...s.articles].sort((a, b) => a.published_at.localeCompare(b.published_at));
  const first = arts[0];
  const outlets = s.sources.length;
  const lastOutlet = s.sources.map((o) => arts.find((a) => a.source === o.source).published_at).sort().at(-1);
  const bySource = [];
  for (const a of arts) {
    let g = bySource.find((x) => x.source === a.source);
    if (!g) bySource.push((g = { source: a.source, name: a.name, articles: [] }));
    g.articles.push(a);
  }
  return h("div", { class: "story-page" },
    back,
    !params.get("window") && d.window !== state.window ? h("div", { class: "notice" }, `This story is no longer in the ${windowLabel(state.window)}; shown from the ${windowLabel(d.window)}.`) : null,
    h("div", { class: "card" },
      h("div", { class: "chips" }, s.keywords.map((k) => h("a", { class: "chip", href: keywordLink(k) }, `#${k}`))),
      h("h1", { class: "story-h1" }, articleLink(s, s.title)),
      coverageBar(s),
      h("div", { class: "meta" },
        h("span", {}, h("b", {}, `${outlets} outlets`), ` · ${s.article_count} articles · ${timeSpan(s.first, s.latest)} KST`)),
      legend(s),
      h("p", { class: "summary" },
        "First reported by ", h("b", {}, first.name), ` at ${when(first.published_at)}. `,
        outlets > 1 ? `All ${outlets} outlets had it within ${duration(new Date(lastOutlet) - new Date(first.published_at))}.` : "")),
    h("div", { class: "section-head", style: "margin-top:22px" }, h("h2", {}, "Timeline"),
      h("span", { class: "muted" }, "each dot is an article · ringed: the first report · click to open")),
    h("div", { class: "card" }, timeline(s)),
    h("div", { class: "section-head", style: "margin-top:22px" }, h("h2", {}, "Headlines by outlet"),
      h("span", { class: "muted" }, "in the order the outlets picked it up; oldest first")),
    h("div", { class: "outlets" }, bySource.map((g) => h("div", { class: "card others outlet" },
      h("div", { class: "outlet-head" }, h("span", { class: "swatch", style: `background:${colour(g.source)}` }), h("b", {}, g.name),
        h("span", { class: "muted" }, ` ${g.articles.length}`)),
      h("ul", {}, g.articles.map((a) => h("li", {},
        h("span", { class: `time lead${multiDay ? " wide" : ""}` }, when(a.published_at)),
        articleLink(a),
        a === first ? h("span", { class: "chip top" }, "first") : null)))))),
    h("div", { class: "section-head", style: "margin-top:22px" }, h("h2", {}, "Related stories · last 7 days"),
      h("span", { class: "muted" }, "share at least two story keywords")),
    d.related.length
      ? h("div", { class: "grid related-grid" }, d.related.map(relatedCard))
      : h("div", { class: "empty" }, "No other story of the last 7 days shares two keywords with this one."));
}

// ---------- router ----------

const ROUTES = { stories: storiesPage, story: storyPage, trends: trendsPage, search: searchPage };

function currentRoute() {
  const [path, query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  return { name: ROUTES[path] ? path : "stories", params: new URLSearchParams(query) };
}

let renderId = 0;
async function render() {
  const id = ++renderId;
  const { name, params } = currentRoute();
  const tab = name === "story" ? "stories" : name;
  for (const a of document.querySelectorAll(".tabs a")) a.classList.toggle("on", a.dataset.route === tab);
  const view = document.getElementById("view");
  if (!view.firstChild) view.replaceChildren(h("div", { class: "empty" }, "Loading…"));
  try {
    const page = await ROUTES[name](params);
    if (id === renderId) view.replaceChildren(page); // ignore results of an older, slower render
  } catch (e) {
    if (id === renderId) view.replaceChildren(h("div", { class: "empty" }, `Could not load data: ${e.message}`));
  }
}

window.addEventListener("hashchange", () => {
  document.getElementById("health-panel").hidden = true;
  document.getElementById("health-btn").setAttribute("aria-expanded", "false");
  render();
  window.scrollTo(0, 0);
});
syncWindowSwitch();
render();
loadHealth();
setInterval(() => { if (!document.hidden && currentRoute().name !== "search") render(); loadHealth(); }, REFRESH_MS);
