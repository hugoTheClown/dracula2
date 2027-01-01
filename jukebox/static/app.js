"use strict";
const $ = (id) => document.getElementById(id);
const state = { admin: false, nowId: undefined, now: null, paused: false, shown: 0, query: "", editing: null, received: 0, queueKey: "" };
const SPEAKER = {
  offline: "Reproduktory jsou vypnuté nebo mimo síť",
  starting: "Reproduktory se připojily k wifi a nabíhají",
  switching: "Přepínám reproduktory na linkový vstup",
  ready: "Reproduktory hrají z linkového vstupu",
  other: "Na reproduktorech je vybraný jiný vstup",
  restarting: "Reproduktory se zasekly, restartuju je",
  stuck: "Reproduktory neodpovídají. Když to nepřejde, vytáhni je na 30 sekund ze zásuvky",
};
let messageTimer, searchTimer, volumeTimer, songRequest = 0;

// Nazvy pisni jdou vzdy pres textContent, tagy v MP3 muzou obsahovat cokoli.
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function time(seconds) {
  const s = Math.max(0, Math.floor(seconds || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function say(text, bad = false) {
  $("message").textContent = text;
  $("message").className = bad ? "bad" : "";
  $("message").hidden = false;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => { $("message").hidden = true; }, 4000);
}

async function api(path, method = "GET", data) {
  const options = { method, headers: { "X-Jukebox": "1" } };
  if (data instanceof FormData) options.body = data;
  else if (data) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data);
  }
  let response;
  try { response = await fetch(path, options); } catch { throw new Error("Jukebox neodpovídá."); }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || "Něco se nepovedlo.");
  return result;
}

async function act(work, success) {
  try {
    await work();
    if (success) say(success);
  } catch (error) { say(error.message, true); }
  await refresh(true);
}

function button(text, action, className, label) {
  const node = element("button", className, text);
  if (label) node.setAttribute("aria-label", label);
  node.addEventListener("click", async () => { node.disabled = true; await action(); node.disabled = false; });
  return node;
}

function row(song, detail) {
  const item = element("li");
  const name = element("div", "name", song.title);
  name.append(element("small", "", [song.artist, detail].filter(Boolean).join(" · ")));
  const actions = element("div", "actions");
  item.append(element("span", "number", song.number), name, actions);
  return [item, actions];
}

function showNow() {
  const now = state.now;
  $("now-label").textContent = state.paused ? "Pozastaveno" : now && now.source === "auto" ? "Právě hraje, vybral jukebox" : "Právě hraje";
  $("now-title").textContent = now ? now.title : "Ticho";
  $("now-artist").textContent = now ? now.artist : "";
  if (!now) { $("now-progress").value = 0; $("now-time").textContent = ""; return; }
  let elapsed = now.elapsed + (state.paused ? 0 : (performance.now() - state.received) / 1000);
  if (now.duration) elapsed = Math.min(elapsed, now.duration);
  $("now-progress").value = now.duration ? elapsed / now.duration : 0;
  $("now-time").textContent = now.duration ? `${time(elapsed)} / ${time(now.duration)}` : time(elapsed);
}

function showQueue(queue) {
  $("queue-count").textContent = queue.length || "";
  $("queue-empty").hidden = queue.length > 0;
  $("queue").replaceChildren(...queue.map((song) => {
    const [item, actions] = row(song, song.priority ? "přednostně" : "");
    if (state.admin) {
      if (!song.priority) actions.append(button("Přednost", () => add(song, true, song.song_id), "quiet", `Přednost: ${song.title}`));
      actions.append(button("Odebrat", () => act(() => api(`/api/queue/${song.id}`, "DELETE")), "quiet", `Odebrat: ${song.title}`));
    }
    return item;
  }));
}

const add = (song, priority, id = song.id) =>
  act(() => api("/api/queue", "POST", { song_id: id, priority }), `Zařazeno: ${song.title}`);

function songRow(song) {
  const plays = `${song.play_count}× hráno`;
  const [item, actions] = row(song, plays);
  const playing = state.now && state.now.id === song.id;
  const label = playing ? "Hraje" : song.queued ? "Ve frontě" : song.wait ? `Za ${Math.ceil(song.wait / 60)} min` : "Zařadit";
  const choose = button(label, () => add(song, false), "", `${label}: ${song.title}`);
  choose.disabled = Boolean(playing || song.queued || song.wait);
  actions.append(choose);
  if (state.admin) {
    if (!choose.disabled) actions.append(button("Přednost", () => add(song, true), "quiet", `Přednost: ${song.title}`));
    actions.append(button("Upravit", () => openEdit(song), "quiet", `Upravit: ${song.title}`));
  }
  return item;
}

async function loadSongs(more = false) {
  const request = ++songRequest;
  const target = more ? state.shown + 100 : Math.max(100, state.shown);
  const songs = [];
  let total = 0;
  try {
    for (let offset = 0; offset < target; offset += 100) {
      const page = await api(`/api/songs?q=${encodeURIComponent(state.query)}&offset=${offset}`);
      total = page.total;
      songs.push(...page.songs);
      if (songs.length >= total) break;
    }
  } catch (error) { say(error.message, true); return; }
  if (request !== songRequest) return; // mezitim prislo novejsi hledani
  state.shown = songs.length;
  $("song-count").textContent = total;
  $("songs").replaceChildren(...songs.map(songRow));
  $("songs-empty").hidden = total > 0;
  $("more").hidden = songs.length >= total;
}

async function refresh(force = false) {
  let data;
  try { data = await api("/api/state"); } catch (error) { if (!force) say(error.message, true); return; }
  const adminChanged = data.admin !== state.admin;
  Object.assign(state, { admin: data.admin, now: data.now, paused: data.paused, received: performance.now() });
  $("login-open").hidden = data.admin;
  for (const id of ["logout", "controls", "upload"]) $(id).hidden = !data.admin;
  $("pause").textContent = data.paused ? "Pokračovat" : "Pauza";
  if (document.activeElement !== $("volume")) $("volume").value = data.volume;
  const speaker = SPEAKER[data.speaker];
  $("speaker").hidden = !speaker;
  $("speaker").className = data.speaker;
  if (speaker && $("speaker").textContent !== speaker) $("speaker").textContent = speaker;
  showNow();
  const nowId = data.now ? data.now.id : null;
  const queueKey = JSON.stringify(data.queue);
  const changed = force || adminChanged || nowId !== state.nowId || queueKey !== state.queueKey;
  state.nowId = nowId;
  state.queueKey = queueKey;
  if (changed) { showQueue(data.queue); await loadSongs(); }
}

function openEdit(song) {
  state.editing = song.id;
  state.editingName = `${song.number} ${song.title}`;
  $("edit-number").value = song.number;
  $("edit-title").value = song.title;
  $("edit-artist").value = song.artist;
  $("edit-error").textContent = "";
  $("edit").showModal();
}

$("search").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { state.query = $("search").value.trim(); state.shown = 0; loadSongs(); }, 200);
});
$("more").addEventListener("click", () => loadSongs(true));
$("skip").addEventListener("click", () => act(() => api("/api/skip", "POST")));
$("pause").addEventListener("click", () => act(() => api("/api/pause", "POST", { paused: !state.paused })));
$("volume").addEventListener("input", () => {
  clearTimeout(volumeTimer);
  volumeTimer = setTimeout(() => api("/api/volume", "POST", { volume: Number($("volume").value) }).catch((e) => say(e.message, true)), 120);
});
$("volume").addEventListener("change", () => $("volume").blur());
$("files").addEventListener("change", async () => {
  const files = [...$("files").files];
  let done = 0;
  const errors = [];
  for (const file of files) {
    say(`Nahrávám ${done + errors.length + 1} z ${files.length}`);
    const form = new FormData();
    form.append("file", file);
    try { await api("/api/upload", "POST", form); done++; } catch (error) { errors.push(`${file.name}: ${error.message}`); }
  }
  $("files").value = "";
  await refresh(true);
  say([`Nahráno ${done} z ${files.length}.`, ...errors.slice(0, 3)].join(" "), errors.length > 0);
});

$("login-open").addEventListener("click", () => { $("login-error").textContent = ""; $("login").showModal(); });
$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await api("/api/login", "POST", { password: $("password").value });
    $("login").close();
    await refresh(true);
  } catch (error) { $("login-error").textContent = error.message; }
  $("password").value = "";
});
$("logout").addEventListener("click", () => act(() => api("/api/logout", "POST")));
$("edit-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await api(`/api/songs/${state.editing}`, "PATCH", { number: Number($("edit-number").value), title: $("edit-title").value, artist: $("edit-artist").value });
    $("edit").close();
    await refresh(true);
  } catch (error) { $("edit-error").textContent = error.message; }
});
$("delete").addEventListener("click", async () => {
  if (!confirm(`Opravdu smazat ${state.editingName}?`)) return;
  try {
    await api(`/api/songs/${state.editing}`, "DELETE");
    $("edit").close();
    say(`Smazáno: ${state.editingName}`);
    await refresh(true);
  } catch (error) { $("edit-error").textContent = error.message; }
});
for (const node of document.querySelectorAll("[data-close]")) node.addEventListener("click", () => node.closest("dialog").close());

setInterval(showNow, 1000);
setInterval(() => { if (!document.hidden) refresh(); }, 3000);
setInterval(() => { if (!document.hidden) loadSongs(); }, 60000); // odpocet cooldownu
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(true); });
refresh(true);
