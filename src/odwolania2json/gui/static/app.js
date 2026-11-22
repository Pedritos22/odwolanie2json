// Frontend GUI (WP9): bez kroku budowania i bez zależności. API opisuje gui/app.py.
// Nazwy typów przychodzą z /api/info (rejestr configu i ustawienia GUI), tu ich nie wpisujemy (Z4).

const NONE_OPTION_ID = "__none__";
const NONE_LABEL = "Żaden z powyższych";
const POLL_BUSY_MS = 1000;
const POLL_IDLE_MS = 5000;
const UPLOAD_CONCURRENCY = 4;

const state = {
  labels: {},
  files: [],
  cards: new Map(), // id → {el, sig}
  json: new Map(),  // id → {version, data}
  open: new Set(),  // rozwinięte karty
  timer: null,
};

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (p) => (p == null ? "" : `${Math.round(p * 100)}%`);
const label = (id) => (id === NONE_OPTION_ID ? NONE_LABEL : state.labels[id] ?? id);

async function api(path, opts = {}) {
  const res = await fetch(`/api${path}`, opts);
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail ?? msg; } catch { /* nie JSON */ }
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

async function loadInfo() {
  const info = await api("/info");
  state.labels = info.labels ?? {};
  // bez LLM pola bez regexu zostają null: to nie jest wynik, który mierzymy (README 5)
  const warn = !info.use_api
    ? "Tryb bez API (--no-api): typ ze słów kluczowych, pola wyciągane przez LLM będą puste (null)."
    : !info.llm
      ? "LLM wyłączony (--no-llm): pola wyciągane przez LLM będą puste (null). Pełne wyniki: gui.bat bez flag."
      : "";
  $("#mode-warning").textContent = warn;
  $("#mode-warning").hidden = !warn;
}

// --- wgrywanie ------------------------------------------------------------------------

const newBatch = () => Math.random().toString(36).slice(2, 12);

async function isPdf(file) {
  if (/\.pdf$/i.test(file.name) || file.type === "application/pdf") return true;
  if (/\.[a-z0-9]{1,5}$/i.test(file.name)) return false;
  const head = new Uint8Array(await file.slice(0, 5).arrayBuffer()); // bez rozszerzenia (Q5)
  return String.fromCharCode(...head) === "%PDF-";
}

async function uploadFiles(items) { // items: [{file, path, batch}]
  const msg = $("#upload-msg");
  const pdfs = [];
  for (const it of items) if (await isPdf(it.file)) pdfs.push(it);
  const skipped = items.length - pdfs.length;
  if (!pdfs.length) {
    msg.textContent = skipped ? "Brak plików PDF." : "";
    return;
  }
  let sent = 0;
  const failed = [];
  const queue = [...pdfs];
  const worker = async () => {
    while (queue.length) {
      const { file, path, batch } = queue.shift();
      const q = `name=${encodeURIComponent(path)}${batch ? `&batch=${batch}` : ""}`;
      try {
        await api(`/files?${q}`, { method: "POST", body: file });
      } catch (err) {
        failed.push(`${path}: ${err.message}`);
      }
      sent += 1;
      msg.textContent = `Wysyłanie ${sent}/${pdfs.length}`;
      refresh();
    }
  };
  await Promise.all(Array.from({ length: Math.min(UPLOAD_CONCURRENCY, pdfs.length) }, worker));
  msg.textContent = [
    failed.length ? `Błąd wysyłania: ${failed.join("; ")}` : "",
    skipped ? `Pominięto ${skipped} plików innych niż PDF.` : "",
  ].filter(Boolean).join(" ");
}

function readEntry(entry, prefix = "") {
  return new Promise((resolve) => {
    if (entry.isFile) {
      entry.file((f) => resolve([{ file: f, path: prefix + f.name }]), () => resolve([]));
      return;
    }
    if (!entry.isDirectory) { resolve([]); return; }
    const reader = entry.createReader();
    const all = [];
    const next = () => reader.readEntries(async (batch) => {
      if (batch.length) { all.push(...batch); next(); return; }
      const nested = await Promise.all(all.map((e) => readEntry(e, `${prefix}${entry.name}/`)));
      resolve(nested.flat());
    }, () => resolve([]));
    next();
  });
}

function setupUpload() {
  const drop = $("#drop");
  $("#pick-file").addEventListener("change", (e) => {
    const items = [...e.target.files].map((f) => ({ file: f, path: f.name }));
    e.target.value = "";
    uploadFiles(items);
  });
  $("#pick-folder").addEventListener("change", (e) => {
    const batch = newBatch();
    const items = [...e.target.files].map((f) => ({ file: f, path: f.webkitRelativePath || f.name, batch }));
    e.target.value = "";
    uploadFiles(items);
  });
  drop.addEventListener("click", (e) => {
    if (!e.target.closest("label")) $("#pick-file").click();
  });
  for (const ev of ["dragenter", "dragover"]) {
    drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); });
  }
  for (const ev of ["dragleave", "drop"]) drop.addEventListener(ev, () => drop.classList.remove("over"));
  drop.addEventListener("drop", async (e) => {
    e.preventDefault();
    const entries = [...e.dataTransfer.items].map((it) => it.webkitGetAsEntry?.()).filter(Boolean);
    if (!entries.length) {
      uploadFiles([...e.dataTransfer.files].map((f) => ({ file: f, path: f.name })));
      return;
    }
    const groups = await Promise.all(entries.map(async (en) => {
      const batch = en.isDirectory ? newBatch() : null; // każdy folder to osobna paczka
      return (await readEntry(en)).map((it) => ({ ...it, batch }));
    }));
    uploadFiles(groups.flat());
  });
}

// --- karty plików -----------------------------------------------------------------------

const busy = (e) => e.state !== "done";
const failed = (e) => !busy(e) && e.summary.status === "error";
// Niepewny jest wybór TYPU pliku (np. czy to przelew): bliski negatyw albo inna decyzja z początku
// dokumentu. Gdy zamiast modelu decydowały słowa kluczowe (tryb bez API), klasyfikator podaje tylko
// ten powód: dotyczy metody, nie konkretnego wyboru, więc nie przenosi pliku na górę listy.
const KEYWORDS = "keywords";
const unsure = (e) => !busy(e) && e.summary.uncertain?.length > 0
  && e.classification?.method !== KEYWORDS;
const needsReview = (e) => failed(e) || (unsure(e) && !e.reviewed);

function headHtml(e) {
  const file = `<div class="file" title="${esc(e.display)}">${esc(e.display)}</div>`;
  if (busy(e)) {
    return `<div class="title"><span class="spin"></span>
      <span class="muted">${e.state === "queued" ? "w kolejce" : "przetwarzanie"}</span>${file}</div>`;
  }
  const s = e.summary;
  let main;
  if (s.status === "error") main = `<span class="type">Błąd przetwarzania</span>`;
  else if (s.status === "no_type_match") main = `<span class="type">Nie rozpoznano typu</span>`;
  else main = `<span class="type">${esc(label(s.type))}</span>`;
  const conf = s.status === "error" ? ""
    : ` <span class="conf" title="pewność wyboru typu pliku">${pct(s.confidence)}</span>`;
  const tag = unsure(e)
    ? ` <span class="tag" title="${esc(s.uncertain.join("\n"))}">${e.reviewed ? "typ sprawdzony" : "niepewny typ"}</span>`
    : "";
  return `<div class="title">${main}${conf}${tag}${file}</div>
    <button class="icon chev" data-act="toggle" aria-label="Pewność dla wszystkich typów" aria-expanded="${state.open.has(e.id)}"><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>`;
}

function moreHtml(e) {
  if (busy(e)) return "";
  const c = e.classification;
  const s = e.summary;
  const top = c?.type ?? NONE_OPTION_ID;
  const rows = Object.entries(c?.scores ?? {}).sort((a, b) => b[1] - a[1]).map(([id, p]) => `
    <div class="score${id === top ? " top" : ""}">
      <span class="name">${esc(label(id))}</span>
      <span class="bar"><i style="width:${(p * 100).toFixed(1)}%"></i></span>
      <span class="pct">${pct(p)}</span>
    </div>`).join("");
  const notes = [
    s.status === "error" && s.message ? `<p class="note warn">${esc(s.message)}</p>` : "",
    ...(unsure(e) ? s.uncertain : []).map((r) => `<p class="note warn">Niepewny typ: ${esc(r)}</p>`),
    c?.rationale ? `<p class="note">${esc(c.rationale)}</p>` : "",
    c?.method === KEYWORDS
      ? `<p class="note">Typ wybrany słowami kluczowymi (bez modelu decyzyjnego): procenty są przybliżone.</p>`
      : c?.method ? `<p class="note">model decyzyjny: ${esc(c.method)}</p>` : "",
  ].join("");
  return `${rows}${notes}
    <div class="acts">
      <a class="link" href="/api/files/${e.id}/source" target="_blank" rel="noopener">otwórz PDF</a>
      ${unsure(e) ? `<button class="link" data-act="review">${e.reviewed ? "cofnij „sprawdzone”" : "oznacz jako sprawdzone"}</button>` : ""}
      <button class="link" data-act="rerun">przetwórz ponownie</button>
      <button class="link danger" data-act="remove">usuń</button>
    </div>`;
}

function jsonHtml(v, ind = 0) {
  const p0 = "  ".repeat(ind);
  const p1 = "  ".repeat(ind + 1);
  if (v === null) return `<span class="z">null</span>`;
  if (typeof v === "string") return `<span class="s">${esc(JSON.stringify(v))}</span>`;
  if (typeof v !== "object") return `<span class="n">${v}</span>`;
  if (Array.isArray(v)) {
    return v.length ? `[\n${v.map((x) => p1 + jsonHtml(x, ind + 1)).join(",\n")}\n${p0}]` : "[]";
  }
  const keys = Object.keys(v);
  return keys.length
    ? `{\n${keys.map((k) => `${p1}<span class="k">${esc(JSON.stringify(k))}</span>: ${jsonHtml(v[k], ind + 1)}`).join(",\n")}\n${p0}}`
    : "{}";
}

async function fillJson(e, pre) {
  let cached = state.json.get(e.id);
  if (!cached || cached.version !== e.version) {
    try {
      cached = { version: e.version, data: await api(`/files/${e.id}/output`) };
      state.json.set(e.id, cached);
    } catch (err) {
      pre.textContent = err.message;
      return;
    }
  }
  pre.innerHTML = jsonHtml(cached.data);
}

function makeCard(id) {
  const el = document.createElement("article");
  el.innerHTML = `<div class="head"></div><div class="more"></div>
    <div class="json-box" hidden>
      <a class="icon dl" download title="Pobierz JSON" aria-label="Pobierz JSON">
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4v11"/><path d="m7.5 10.5 4.5 4.5 4.5-4.5"/><path d="M5 20h14"/></svg>
      </a>
      <pre class="json"></pre>
    </div>`;
  el.addEventListener("click", async (ev) => {
    const act = ev.target.closest("[data-act]")?.dataset.act
      ?? (ev.target.closest(".head") && !ev.target.closest("a") ? "toggle" : null);
    if (!act) return;
    const entry = state.files.find((f) => f.id === id);
    if (act === "toggle") {
      if (!entry || busy(entry)) return;
      state.open.has(id) ? state.open.delete(id) : state.open.add(id);
      el.classList.toggle("open", state.open.has(id));
      $(".chev", el)?.setAttribute("aria-expanded", state.open.has(id));
      return;
    }
    try {
      if (act === "rerun") await api(`/files/${id}/rerun`, { method: "POST" });
      if (act === "remove") { await api(`/files/${id}`, { method: "DELETE" }); state.json.delete(id); }
      if (act === "review") {
        await api(`/files/${id}/review`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reviewed: !entry?.reviewed }),
        });
      }
    } catch (err) {
      alert(err.message);
    }
    refresh();
  });
  return el;
}

function rank(e) {
  if (needsReview(e)) return 0;
  return busy(e) ? 1 : 2;
}

// ZIP-y wszystkich wyników: aktywne dopiero, gdy nic nie czeka w kolejce
function renderToolbar() {
  $("#toolbar").hidden = state.files.length === 0;
  const ready = !state.files.some(busy);
  for (const id of ["#dl-output", "#dl-jsons"]) $(id).setAttribute("aria-disabled", String(!ready));
}

function render() {
  const list = [...state.files].sort((a, b) => rank(a) - rank(b)
    || (rank(a) === 0 ? (a.summary.confidence ?? 0) - (b.summary.confidence ?? 0) : 0)
    || a.created - b.created);
  const box = $("#cards");
  const seen = new Set();
  for (const e of list) {
    seen.add(e.id);
    let card = state.cards.get(e.id);
    if (!card) {
      card = { el: makeCard(e.id), sig: null };
      state.cards.set(e.id, card);
    }
    const sig = `${e.state}|${e.version}|${e.reviewed}|${JSON.stringify(state.labels)}`;
    if (card.sig !== sig) {
      card.sig = sig;
      const el = card.el;
      el.className = `card${unsure(e) && !e.reviewed ? " unsure" : ""}${failed(e) ? " failed" : ""}`;
      el.classList.toggle("open", state.open.has(e.id) && !busy(e));
      $(".head", el).innerHTML = headHtml(e);
      $(".more", el).innerHTML = moreHtml(e);
      const pre = $(".json", el);
      const hasJson = !busy(e) && Boolean(e.summary.output);
      pre.textContent = "";
      $(".json-box", el).hidden = !hasJson;
      $(".dl", el).href = `/api/files/${e.id}/output`;
      if (hasJson) fillJson(e, pre);
    }
    box.appendChild(card.el);
  }
  for (const [id, card] of state.cards) {
    if (!seen.has(id)) { card.el.remove(); state.cards.delete(id); }
  }
  renderToolbar();
  return state.files.some(busy);
}

async function refresh() {
  clearTimeout(state.timer);
  let anyBusy = false;
  try {
    state.files = await api("/files");
    anyBusy = render();
  } catch (err) {
    $("#upload-msg").textContent = `Brak połączenia z serwerem: ${err.message}`;
  }
  state.timer = setTimeout(refresh, anyBusy ? POLL_BUSY_MS : POLL_IDLE_MS);
}

// --- ustawienia: typy do wykrywania i ich prompty ----------------------------------------------

let defaults = null;

function typeNode(t) {
  const node = $("#type-tpl").content.firstElementChild.cloneNode(true);
  const get = (k) => $(`[data-k="${k}"]`, node);
  node.dataset.id = t.id;
  get("enabled").checked = t.enabled;
  get("name").value = t.name;
  get("prompt").value = t.prompt;
  const sync = () => node.classList.toggle("off", !get("enabled").checked);
  get("enabled").addEventListener("change", sync);
  get("default").addEventListener("click", () => {
    get("name").value = t.default_name;
    get("prompt").value = t.default_prompt;
  });
  get("clear").addEventListener("click", () => { get("prompt").value = ""; get("prompt").focus(); });
  if (t.custom) { // typ utworzony w GUI: plik YAML można usunąć
    get("delete").hidden = false;
    get("delete").addEventListener("click", async () => {
      if (!confirm(`Usunąć typ „${t.name}” i jego plik ${t.source}?`)) return;
      try {
        refill(await api(`/types/${encodeURIComponent(t.id)}`, { method: "DELETE" }));
        await applied();
      } catch (err) {
        $("#s-error").textContent = err.message;
      }
    });
  }
  sync();
  return node;
}

// nowe dane z serwera bez utraty niezapisanych zmian w pozostałych typach
function refill(data) {
  const pending = new Map(collectSettings().types.map((t) => [t.id, t]));
  const none = $("#s-none").value;
  fillSettings(data);
  for (const n of $("#s-types").children) {
    const t = pending.get(n.dataset.id);
    if (!t) continue;
    $('[data-k="enabled"]', n).checked = t.enabled;
    $('[data-k="enabled"]', n).dispatchEvent(new Event("change"));
    $('[data-k="name"]', n).value = t.name;
    $('[data-k="prompt"]', n).value = t.prompt;
  }
  $("#s-none").value = none;
}

function fillSettings(data) {
  defaults = data;
  $("#s-types").replaceChildren(...data.types.map(typeNode));
  $("#s-none").value = data.none.prompt;
  $("#s-error").textContent = "";
}

function collectSettings() {
  return {
    types: [...$("#s-types").children].map((n) => ({
      id: n.dataset.id,
      enabled: $('[data-k="enabled"]', n).checked,
      name: $('[data-k="name"]', n).value,
      prompt: $('[data-k="prompt"]', n).value,
    })),
    none_prompt: $("#s-none").value,
  };
}

async function applied() {
  await loadInfo();
  if (state.files.length) await api("/rerun", { method: "POST" }); // nowe ustawienia: od nowa
  refresh();
}

function setupSettings() {
  const dlg = $("#settings");
  $("#open-settings").addEventListener("click", async () => {
    try {
      fillSettings(await api("/settings"));
      dlg.showModal();
    } catch (err) {
      alert(err.message);
    }
  });
  for (const b of dlg.querySelectorAll("[data-close]")) b.addEventListener("click", () => dlg.close());
  $("#s-none-default").addEventListener("click", () => { $("#s-none").value = defaults.none.default_prompt; });
  $("#s-none-clear").addEventListener("click", () => { $("#s-none").value = ""; $("#s-none").focus(); });
  $("#s-reset").addEventListener("click", async () => {
    if (!confirm("Przywrócić typy i prompty z configu?")) return;
    try {
      fillSettings(await api("/settings", { method: "DELETE" }));
      await applied();
    } catch (err) {
      $("#s-error").textContent = err.message;
    }
  });
  $("#settings-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api("/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(collectSettings()),
      });
      dlg.close();
      await applied();
    } catch (err) {
      $("#s-error").textContent = err.message;
    }
  });
}

// --- nowy typ dokumentu: formularz → config/document_types/<id>.yaml ---------------------------

function slug(text) {
  const s = text.replace(/ł/g, "l").replace(/Ł/g, "L").normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
    .toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  return s && !/^[a-z]/.test(s) ? `typ_${s}` : s;
}

function fieldNode() {
  const node = $("#field-tpl").content.firstElementChild.cloneNode(true);
  const select = $('[data-k="type"]', node);
  for (const ft of defaults?.field_types ?? [{ id: "string", label: "tekst" }]) {
    select.add(new Option(ft.label, ft.id));
  }
  $('[data-k="remove"]', node).addEventListener("click", () => {
    const box = $("#nt-fields");
    if (box.children.length > 1) node.remove();
    else for (const i of node.querySelectorAll("input")) i.value = "";
  });
  return node;
}

function setupNewType() {
  const dlg = $("#newtype");
  const form = $("#nt-form");
  const name = $("#nt-name");
  const id = $("#nt-id");
  let idTouched = false;
  name.addEventListener("input", () => { if (!idTouched) id.value = slug(name.value); });
  id.addEventListener("input", () => { idTouched = id.value !== ""; });
  $("#nt-add-field").addEventListener("click", () => {
    const node = fieldNode();
    $("#nt-fields").appendChild(node);
    $('[data-k="path"]', node).focus();
  });
  $("#s-add-type").addEventListener("click", () => {
    form.reset();
    idTouched = false;
    $("#nt-fields").replaceChildren(fieldNode());
    $("#nt-error").textContent = "";
    dlg.showModal();
    name.focus();
  });
  for (const b of dlg.querySelectorAll("[data-close]")) b.addEventListener("click", () => dlg.close());
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const body = {
      name: name.value,
      id: id.value,
      description: $("#nt-desc").value,
      not_this: $("#nt-not").value,
      keywords: $("#nt-kw").value,
      page_from: $("#nt-from").value,
      page_to: $("#nt-to").value,
      fields: [...$("#nt-fields").children].map((n) => ({
        path: $('[data-k="path"]', n).value,
        type: $('[data-k="type"]', n).value,
        description: $('[data-k="description"]', n).value,
      })),
    };
    try {
      refill(await api("/types", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }));
      dlg.close();
      await applied();
    } catch (err) {
      $("#nt-error").textContent = err.message;
    }
  });
}

setupUpload();
setupSettings();
setupNewType();
// etykiety typów przed pierwszym rysowaniem, żeby karty nie pokazywały surowych identyfikatorów
loadInfo().catch(() => {}).finally(refresh);
