/* Production controller. Build with scripts/build_archive_js.py; PR #766 is the private reference. */
(function () {
 "use strict";
 const $ = id => document.getElementById(id), root = $("browse");
 if (!root || !window.fetch || !window.URLSearchParams) return;
 const form = $("controls"), out = $("results"), range = $("result-range"), live = $("result-live"),
   wait = $("index-state"), fail = $("index-error"), none = $("no-results"), wider = $("wider-count"),
   prev = $("page-prev"), next = $("page-next"), chips = $("chips"), reset = $("f-reset"),
   list = $("research-list"), note = $("selection-note"), error = $("research-error"), E = ArchiveSearch,
   KEYS = "scope q desk source status sort institution language from to trail keywords record_type issuer".split(" "),
   FK = KEYS.filter(k => k !== "scope" && k !== "sort"), F = form.elements, PER = 50,
   DEFAULTS = {sort:"new", scope:"focus"}, storage = "ipr/1";
 let research, display, prepared, pending, own, view = [], page = 1, selected = new Set();
 const saved = () => JSON.parse(sessionStorage.getItem(storage) || "[]");
 function get(k) { return F[k].type === "checkbox" ? (F[k].checked ? "1" : "") : F[k].value.trim(); }
 function put(k, value) {
  const e = F[k], v = value || DEFAULTS[k] || "";
  if (e.type === "checkbox") e.checked = v === "1";
  else {
   e.value = v;
   if (e.selectedIndex === -1) {
    if (v && ["issuer", "source"].includes(k)) e.add(new Option(v, v, false, true));
    else e.selectedIndex = 0;
   }
  }
 }
 // A scope the reader or the address named is kept (`own`). Otherwise a search
 // or a filter covers all published material, and neither leaves the opening list.
 function scoped() { if (!own) F.scope.value = filtered() ? "published" : "focus"; }
 function readUrl() {
  const p = new URLSearchParams(location.search);
  KEYS.forEach(k => put(k, p.get(k))); page = Math.max(1, parseInt(p.get("page"), 10) || 1);
  own = p.has("scope"); scoped();
 }
 function writeUrl(push) {
  const p = new URLSearchParams();
  KEYS.forEach(k => { const v = get(k); if (k === "scope" ? own : v && v !== DEFAULTS[k]) p.set(k, v); });
  if (page > 1) p.set("page", page);
  history[push ? "pushState" : "replaceState"](null, "", location.pathname + (p.size ? "?" + p : ""));
  // The wider-search links under the list carry the search and filters.
  p.delete("page");
  document.querySelectorAll("[data-scope]").forEach(a => { p.set("scope", a.dataset.scope); a.search = p; });
 }
 function el(tag, cls, txt) {
  const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e;
 }
 const fmt = n => n.toLocaleString("en-US"), clone = id => $(id).content.firstElementChild.cloneNode(true);
 function card(r) {
  const li = clone("archive-row"), find = q => li.querySelector(q), meta = display[r.id],
    fields = {...r, hold:research.holds[r.id], ...(meta || {who:r.issuer || r.source, via:r.source, state:r.processing,
      title_note:/^Week/.test(r.date_kind) && r.date_kind}),
      title:r.title || r.original_title || r.id,
      // "m" is machine_explanation: its words are labelled, not read as the source's.
      summary:r.record_type[0] === "m" ? "Machine explanation: " + r.summary : r.summary,
      original:r.title && r.original_title && r.title.trim() !== r.original_title.trim() && r.original_title,
      date_info:[r.date_kind,r.date].filter(Boolean).join(" · ")};
  li.querySelectorAll("[data-text]").forEach(e => { const text = fields[e.dataset.text]; if (text) e.textContent = text; else e.remove(); });
  find("h3 a").href = meta ? "record/" + r.id.slice(7) + ".html" : r.ipr_url || r.source_url;
  if (meta) {
   if (meta.title_lang) find("h3").lang = meta.title_lang;
   const original = find(".original");
   if (original && meta.lang) original.lang = meta.lang;
   if (meta.desk_route) find(".row-side a").href = meta.desk_route;
   find("[data-state]").className = meta.state_class;
  }
  find(".row-tags:empty")?.remove();
  const citation = find(".archive-citation"), copy = find("details button"), check = find("input");
  check.checked = selected.has(r.id); check.ariaLabel = "Keep: " + fields.title;
  check.onchange = () => { check.checked ? selected.add(r.id) : selected.delete(r.id); updateList(); };
  copy.onclick = async () => {
   try { await navigator.clipboard.writeText(r.citation); copy.textContent = "Copied"; }
   catch (_) { citation.focus(); const rng = document.createRange(); rng.selectNodeContents(citation);
    const sel = getSelection(); sel.removeAllRanges(); sel.addRange(rng); copy.textContent = "Select text to copy"; }
  };
  return li;
 }
 function day(date) {
  const sec = clone("archive-day"), time = sec.querySelector("time");
  if (!date) time.textContent = "Date unrecorded";
  else { time.dateTime = date; sec.querySelectorAll("span").forEach((e,i) => { e.textContent = research.days[date][i]; }); }
  return sec;
 }
 // The box reads titles, source and issuer names and the summaries the rows
 // show, not desk names. A query with a dot or a slash can also be part of the official web address.
 // Publishers answer on http and https, so the scheme is left out of the match.
 // `s` is a scope: the empty state also asks whether the widest one has matches.
 function matches(r, s, words) {
  const m = display[r.id];
  const text = E.normalize([m && !m.english ? "" : r.title, r.original_title, r.summary, r.source, r.issuer].join(" "));
  return words.every(w => text.includes(w) || /[./]/.test(w) && E.normalize(r.source_url || m?.url).includes(w)) &&
   (s === "published" || m && (s === "all" || m.focus)) &&
   ["source","status","institution","language"].every(k => !get(k) || get(k) === (m || r)[k]) && (!get("trail") || m && m.trail);
 }
 function render() {
  const total = view.length, pages = Math.ceil(total / PER) || 1; page = Math.min(page, pages);
  const start = (page - 1) * PER, rows = view.slice(start, start + PER), wrap = el("div", "records-days");
  let last, ul; wrap.dataset.fromIndex = "";
  rows.forEach(r => { if (r.date !== last) { last = r.date; const sec = wrap.appendChild(day(last)); ul = sec.querySelector("ul"); } ul.appendChild(card(r)); });
  out.replaceChildren(wrap);
  const msg = total ? "Showing " + [start + 1, "–", start + rows.length, " of ", total].map(fmt).join("") +
   (get("scope") === "focus" ? " selected records" : get("scope") === "all" ? " preserved records" : " published items") +
   (filtered() ? " matching filters" : "") : "No records match.";
  range.textContent = total ? msg + (pages > 1 ? " · page " + page + " of " + pages : "") : "";
  live.textContent = msg; none.hidden = !!total;
  prev.hidden = next.hidden = pages < 2; prev.disabled = page <= 1; next.disabled = page >= pages;
 }
 function again() { go(true, true); F.q.focus(); }
 function filtered() { return FK.some(get); }
 function drawChips() {
  chips.replaceChildren(); reset.hidden = !filtered();
  FK.filter(get).forEach(k => {
   const e = F[k], label = e.labels[0].textContent.trim() + (e.type === "checkbox" ? "" : ": " + (e.tagName === "SELECT" ? e.selectedOptions[0].text : get(k))),
    b = chips.appendChild(el("li")).appendChild(el("button", "chip", label));
   b.type = "button"; b.ariaLabel = "Remove filter: " + label;
   b.onclick = () => { put(k, ""); again(); };
  });
 }
 function updateList() {
  const kept = E.selected(research.records, selected);
  $("selected-list").replaceChildren(...kept.map(card));
  $("selection-count").textContent = selected.size; $("export-cue").hidden = !selected.size;
  ["export-csv","export-json","selection-clear"].forEach(id => { $(id).disabled = !selected.size; });
  note.textContent = selected.size + note.dataset.kept;
  try { sessionStorage.setItem(storage, JSON.stringify(kept.map(r => r.ipr_url || r.id))); } catch (_) {}
 }
 function unavailable() { root.hidden = wait.hidden = prev.hidden = next.hidden = list.hidden = true; fail.hidden = false; }
 function load() {
  if (!pending) {
   wait.hidden = false;
   const fetchJson = async (path, expected) => {
    const response = await fetch(path + "?s=" + expected, {credentials:"omit"}), raw = await response.text();
    const actual = [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(raw)))].map(x => x.toString(16).padStart(2,"0")).join("");
    if (!response.ok || actual !== expected) throw Error("mismatch");
    return JSON.parse(raw);
   };
   pending = fetchJson("corpus-index.json", root.dataset.archiveDigest)
    .then(() => fetchJson("archive-research-index.json", root.dataset.researchDigest)).then(r => {
    research = r; display = r.display; prepared = E.prepare(r.records);
    // Enrichment can change the component ID. The canonical IPR URL stays
    // unique across the index. Also accept IDs saved by the previous bundle.
    try {
     const keys = new Set(saved());
     for (const row of r.records) {
      if (keys.has(row.id) || (row.ipr_url && keys.has(row.ipr_url))) selected.add(row.id);
     }
    } catch (_) {}
    wait.hidden = true; updateList();
   }); pending.catch(unavailable);
  } return pending;
 }
 function go(push, first) {
  if (first) page = 1;
  scoped();
  load().then(() => {
   try {
    error.hidden = true;
    const words = E.terms(get("q").replace(/^https?:\/\//i, "")), scope = get("scope"), hits = E.search(prepared, {q:get("keywords"), desk:get("desk"), issuer:get("issuer"), record_type:get("record_type"),
      from:get("from"), to:get("to"), sort:{relevance:"relevance", old:"oldest"}[get("sort")] || "newest"}).map(h => h.record),
     inScope = s => hits.filter(r => matches(r, s, words));
    view = inScope(scope);
    if (scope !== "published" && get("sort") !== "relevance") {
     view.sort((a,b) => display[a.id].order-display[b.id].order); if (get("sort") === "old") view.reverse();
    }
    drawChips(); render(); writeUrl(push);
    // Nothing in this scope: the scopes nest (focus within the preserved
    // record within all published material), so when the widest one has
    // matches the empty state offers it with their number and announces it;
    // a recovery never leads to another empty page. Otherwise it offers to
    // clear the search and filters.
    const n = !view.length && inScope("published").length;
    none.dataset.wide = !!n;
    if (n) { wider.textContent = fmt(n); live.textContent += " " + wider.parentNode.textContent + "."; }
   } catch (e) { error.textContent = e.message; error.hidden = false; }
  }, () => {});
 }
 for (const type of ["csv","json"]) $("export-" + type).onclick = () => {
  const content = type === "csv" ? E.csv(research.records, selected) : JSON.stringify({schema:E.SCHEMA, corpus_digest:research.digest, records:E.selected(research.records, selected)}),
    url = URL.createObjectURL(new Blob([content], {type:type === "csv" ? "text/csv;charset=utf-8" : "application/json"})), a = el("a");
  a.href = url; a.download = "ipr." + type; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
 };
 list.onchange = () => { render(); list.firstElementChild.focus(); };
 $("selection-clear").onclick = () => { selected.clear(); updateList(); out.querySelectorAll("input").forEach(e => { e.checked = false; }); };
 let timer;
 F.q.onfocus = load; F.q.oninput = F.keywords.oninput = () => { clearTimeout(timer); timer = setTimeout(go, 200, false, true); };
 KEYS.filter(k => F[k].type !== "search").forEach(k => { F[k].onchange = () => { own ||= k === "scope"; go(true, true); }; });
 form.onsubmit = e => { e.preventDefault(); go(true, true); };
 reset.onclick = () => { own = false; KEYS.forEach(k => put(k, "")); again(); };
 // The empty state offers one recovery that fits the search: all published
 // material when it has matches (see go), or clearing the search and filters.
 // Like the other filter controls, it returns focus to the search box.
 // Clearing goes back to the opening list.
 none.onclick = e => { const v = e.target.value; if (v === "clear") reset.onclick(); else if (v) { own = true; put("scope", v); again(); } };
 function turn(d) { page += d; go(true); range.focus(); }
 prev.onclick = () => turn(-1); next.onclick = () => turn(1);
 onpopstate = () => { readUrl(); go(false); };
 root.hidden = form.hidden = next.hidden = list.hidden = false;
 list.open = !matchMedia("(max-width:680px)").matches; readUrl();
 if (filtered() || page > 1 || get("scope") !== "focus" || get("sort") !== "new") go(false);
 else try { if (saved().length) load(); } catch (_) {}
})();
