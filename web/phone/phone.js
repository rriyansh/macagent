"use strict";
const by = id => document.getElementById(id);
let token = "", stream = null, provider = "", apps = [], paired = false;
let conversations = [], active = null;
let appCatalog = null, catalogGeneration = 0;
let activeBundle = "", appTimer = null, appPollVersion = 0;
let activity = [], activityVersion = 0, auditPage = 1, auditVersion = 0;
let shortcutsVersion = 0, shortcutRunning = false;
const status = text => { by(paired ? "status" : "pair-status").textContent = text; };
const log = by("messages");
let quickActions = [], quickReordering = false;
const QUICK_KEY = "macagent.quick-order.v1";
const OPTIONAL_SHORTCUTS = ["Study Mode", "Work Mode", "Sleep Mode", "Lock", "Screenshot"];

async function runQuickShortcut(action) {
  const response = await fetch("/api/phone/shortcuts/run", {
    method: "POST", cache: "no-store",
    headers: { Authorization: "Bearer " + token, "Content-Type": "application/json",
      "X-MacAgent-Intent": "run-shortcut" },
    body: JSON.stringify({id: action.shortcutId}),
  });
  if (!response.ok) throw new Error("Approved shortcut was unavailable.");
  const result = await response.json();
  return {message: result.ok ? "Shortcut completed." : "Shortcut did not complete."};
}

function saveQuickOrder() {
  try { localStorage.setItem(QUICK_KEY, JSON.stringify(quickActions.map(action => action.id))); }
  catch { /* layout works without browser storage */ }
}

function moveQuick(action, target) {
  const from = quickActions.indexOf(action);
  const to = typeof target === "number" ? target : quickActions.indexOf(target);
  if (from < 0 || to < 0 || to >= quickActions.length || from === to) return;
  quickActions.splice(from, 1);
  quickActions.splice(to, 0, action);
  saveQuickOrder();
  renderQuick();
  by("quick-grid").querySelectorAll(".quick-card")[to]?.querySelector("button")?.focus();
}

function renderQuick() {
  const grid = by("quick-grid");
  grid.replaceChildren();
  for (const [index, action] of quickActions.entries()) {
    const card = document.createElement("div");
    card.className = "quick-card";
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = action.label;
    if (quickReordering) {
      button.draggable = true;
      button.className = "quiet";
      button.addEventListener("dragstart", event => event.dataTransfer.setData("text/plain", action.id));
      card.addEventListener("dragover", event => event.preventDefault());
      card.addEventListener("drop", event => {
        event.preventDefault();
        const moved = quickActions.find(item => item.id === event.dataTransfer.getData("text/plain"));
        if (moved) moveQuick(moved, action);
      });
      const moves = document.createElement("div");
      for (const [label, delta] of [["Earlier", -1], ["Later", 1]]) {
        const move = document.createElement("button");
        move.type = "button"; move.className = "quiet"; move.textContent = label;
        move.setAttribute("aria-label", label + ": " + action.label);
        move.disabled = index + delta < 0 || index + delta >= quickActions.length;
        move.addEventListener("click", () => moveQuick(action, index + delta));
        moves.append(move);
      }
      card.append(button, moves);
    } else {
      button.addEventListener("click", async () => {
        if (!paired) return;
        const owner = token;
        if (action.clipboard) {
          document.getElementById(action.clipboard)?.click();
          return;
        }
        const prompt = action.shortcutId ? "Run the approved shortcut “" + action.label + "” on the Mac?"
          : "Put the Mac to sleep? This will disconnect your phone.";
        if (action.confirmation && !window.confirm(prompt)) return;
        button.disabled = true;
        try {
          const reply = action.shortcutId ? await runQuickShortcut(action)
            : await (await api("quick-actions", {action:action.id, confirmed:action.confirmation === true})).json();
          if (owner === token) by("quick-result").textContent = reply.message;
        } catch (error) {
          if (owner === token) by("quick-result").textContent = error.message;
        } finally { button.disabled = false; }
      });
      card.append(button);
    }
    grid.append(card);
  }
}

async function loadQuick() {
  const owner = token;
  const [result, shortcutResult] = await Promise.all([
    api("quick-actions").then(response => response.json()),
    api("shortcuts").then(response => response.json()).catch(() => ({})),
  ]);
  if (owner !== token || !paired) return;
  const extra = [];
  for (const [index, name] of OPTIONAL_SHORTCUTS.entries()) {
    const shortcut = shortcutResult.available === true && shortcutResult.shortcuts?.find(item => item.name === name);
    if (shortcut && /^[a-f0-9]{32}$/.test(shortcut.id))
      extra.push({id:"shortcut-" + index, label:name, confirmation:true, shortcutId:shortcut.id});
  }
  const clipboardPanel = document.getElementById("open-clipboard");
  if (clipboardPanel && !clipboardPanel.hidden)
    extra.push({id:"clipboard",label:"Clipboard Sync",clipboard:"open-clipboard"});
  let order = [];
  try {
    const saved = JSON.parse(localStorage.getItem(QUICK_KEY) || "[]");
    if (Array.isArray(saved)) order = saved;
  } catch { /* use default order */ }
  quickActions = [...result.actions, ...extra].sort((a, b) => {
    const rank = key => order.includes(key) ? order.indexOf(key) : order.length;
    return rank(a.id) - rank(b.id);
  });
  by("quick-panel").hidden = !quickActions.length;
  renderQuick();
}

by("quick-reorder").addEventListener("click", event => {
  quickReordering = !quickReordering;
  event.currentTarget.setAttribute("aria-pressed", String(quickReordering));
  event.currentTarget.textContent = quickReordering ? "Done" : "Reorder";
  renderQuick();
});

const controls = document.querySelectorAll("[data-panel]");
for (const button of controls) button.addEventListener("click", () => {
  for (const item of controls) {
    const selected = item === button;
    item.setAttribute("aria-pressed", String(selected));
    by(item.dataset.panel).hidden = !selected;
  }
  if (button.dataset.panel === "apps-panel") loadAppCatalog();
  if (button.dataset.panel === "shortcuts-panel") loadShortcuts();

  if (button.dataset.panel === "health-panel") void startHealth();
  else stopHealth();
});

const appIconURLs = new Map();
const iconJobs = new Map();
const iconQueue = [];
let iconObserver = null, iconController = new AbortController(), activeIcons = 0;

function paintAppIcon(bundle, url) {
  for (const item of by("app-catalog").querySelectorAll("[data-app-icon]")) {
    if (item.dataset.appIcon !== bundle) continue;
    const image = item.querySelector("img");
    image.onload = () => { image.hidden = false; };
    image.onerror = () => { image.hidden = true; };
    image.src = url;
  }
}

function clearAppIcons() {
  iconObserver?.disconnect();
  iconController.abort();
  iconController = new AbortController();
  iconQueue.length = 0;
  iconJobs.clear();
  for (const url of appIconURLs.values()) URL.revokeObjectURL(url);
  appIconURLs.clear();
}

function pumpAppIcons() {
  while (activeIcons < 2 && iconQueue.length) {
    const job = iconQueue.shift();
    const {bundle, controller} = job;
    const visible = Array.from(by("app-catalog").querySelectorAll("[data-app-icon]"))
      .some(item => item.dataset.appIcon === bundle);
    if (!visible || !paired || controller.signal.aborted) {
      if (iconJobs.get(bundle) === job) iconJobs.delete(bundle);
      continue;
    }
    ++activeIcons;
    (async () => {
      try {
        const response = await api("icon/" + encodeURIComponent(bundle), undefined, controller.signal);
        if (!/^image\/png(?:;|$)/i.test(response.headers.get("Content-Type") || "")) return;
        const blob = await response.blob();
        if (!paired || controller !== iconController || blob.size === 0 || blob.size > 131072) return;
        const url = URL.createObjectURL(blob);
        appIconURLs.set(bundle, url);
        while (appIconURLs.size > 96) {
          const oldest = appIconURLs.keys().next().value;
          URL.revokeObjectURL(appIconURLs.get(oldest));
          appIconURLs.delete(oldest);
        }
        paintAppIcon(bundle, url);
      } catch {
        // A missing or invalid icon keeps the local fallback visible.
      } finally {
        if (iconJobs.get(bundle) === job) iconJobs.delete(bundle);
        --activeIcons;
        pumpAppIcons();
      }
    })();
  }
}

function queueAppIcon(item) {
  const bundle = item.dataset.appIcon;
  if (!paired || !/^[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)+$/.test(bundle || "") || bundle.length > 140) return;
  if (appIconURLs.has(bundle)) {
    const url = appIconURLs.get(bundle);
    appIconURLs.delete(bundle);
    appIconURLs.set(bundle, url);
    paintAppIcon(bundle, url);
    return;
  }
  if (iconJobs.has(bundle)) return;
  const job = {bundle, controller:iconController};
  iconJobs.set(bundle, job);
  iconQueue.push(job);
  pumpAppIcons();
}

function observeAppIcons() {
  const items = by("app-catalog").querySelectorAll("[data-app-icon]");
  if (!window.IntersectionObserver) {
    for (const item of Array.from(items).slice(0, 12)) queueAppIcon(item);
    return;
  }
  if (!iconObserver) iconObserver = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      iconObserver.unobserve(entry.target);
      queueAppIcon(entry.target);
    }
  }, {rootMargin:"120px"});
  for (const item of items) iconObserver.observe(item);
}

function appIconElement(app) {
  const wrapper = document.createElement("span");
  const fallback = document.createElement("span");
  const image = document.createElement("img");
  wrapper.className = "catalog-icon";
  if (!app.unverified) wrapper.dataset.appIcon = app.bundle;
  wrapper.setAttribute("aria-hidden", "true");
  fallback.textContent = Array.from(app.name.trim())[0]?.toUpperCase() || "•";
  image.alt = "";
  image.hidden = true;
  image.width = image.height = 40;
  wrapper.append(fallback, image);
  return wrapper;
}

window.addEventListener("pagehide", clearAppIcons);
window.addEventListener("pageshow", event => {
  if (event.persisted && paired) showApps();
});

function appSearchText(value) {
  return value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

function showApps() {
  const terms = appSearchText(by("app-search").value).split(/\s+/).filter(Boolean);
  const matches = (...fields) => {
    const searchable = fields.map(appSearchText);
    return terms.every(term => searchable.some(field => field.includes(term)));
  };
  const match = apps.filter(id => matches(id));
  by("bundle").replaceChildren(...match.map(id => new Option(id, id)));
  by("apps").querySelector("button").disabled = match.length === 0;
  by("apps").hidden = appCatalog?.available === true;
  const list = by("app-catalog");
  iconObserver?.disconnect();
  list.hidden = !appCatalog?.available;
  list.replaceChildren();
  if (list.hidden) return;
  const found = new Set(appCatalog.apps.map(app => app.bundle));
  const visible = [...appCatalog.apps, ...apps.filter(bundle => !found.has(bundle))
    .map(bundle => ({bundle, name:bundle, launchable:true, unverified:true}))]
    .filter(app => matches(app.name, app.bundle));
  for (const app of visible) {
    const row = document.createElement("li");
    const info = document.createElement("div");
    const title = document.createElement("strong");
    const detail = document.createElement("small");
    title.textContent = app.name;
    detail.textContent = app.unverified ? "Installation unverified" : app.launchable ? "Ready to open" : "Launch not permitted";
    title.title = app.bundle;
    info.append(title, detail);
    const action = document.createElement(app.launchable ? "button" : "span");
    action.className = app.launchable ? "quiet" : "hint";
    if (app.launchable) {
      action.type = "button";
      action.textContent = "Open";
      action.setAttribute("aria-label", "Open " + app.name);
      action.addEventListener("click", () => openApp(app.bundle, action));
    } else {
      action.textContent = "Not allowed";
      detail.hidden = true;
    }
    row.append(appIconElement(app), info, action);
    list.append(row);
  }
  if (!visible.length) {
    const row = document.createElement("li");
    row.className = "catalog-empty";
    row.textContent = terms.length ? "No apps match your search." : "No apps found.";
    list.append(row);
  }
  observeAppIcons();
}

function showLaunchMode(result) {
  const help = by("app-launch-help");
  if (result.available !== true) {
    help.textContent = "Installed app discovery requires macOS.";
  } else if (result.launch_mode === "discovered") {
    help.textContent = "Discovered apps can open from this phone. Preview and quick actions still require separate permission.";
  } else {
    help.textContent = "Only allowlisted apps can open. On the Mac, add an app to PHONE_LAUNCH_APPS, or enable PHONE_LAUNCH_DISCOVERED for supported installed apps. Then restart the phone companion.";
  }
}

async function loadAppCatalog(refresh = false, background = false) {
  if (!paired || (appCatalog && !refresh && !background)) return;
  const owner = token;
  const button = by("refresh-apps");
  const label = by("app-catalog-status");
  if (button.disabled) return;
  const request = ++catalogGeneration;
  button.disabled = true;
  if (!background) label.textContent = "Checking installed apps…";
  try {
    const result = await (await api(refresh ? "app-catalog/refresh" : "app-catalog", refresh ? {} : undefined)).json();
    if (owner !== token || request !== catalogGeneration) return;
    const discovered = Array.isArray(result.apps) ? result.apps.filter(app => app &&
      typeof app.bundle === "string" && typeof app.name === "string") : [];
    const next = {available:result.available === true, apps:discovered};
    const changed = JSON.stringify(appCatalog) !== JSON.stringify(next);
    appCatalog = next;
    showLaunchMode(result);
    label.textContent = !appCatalog.available ? "App discovery requires macOS."
      : result.cached && refresh ? "Recently scanned; showing current results."
      : result.truncated ? "App scan reached its limit." : "Installed apps";
    if (changed) showApps();
  } catch (error) {
    if (!background && owner === token && request === catalogGeneration) label.textContent = error.message;
  } finally {
    if (request === catalogGeneration) button.disabled = false;
  }
}

async function openApp(bundle, button) {
  const owner = token;
  button.disabled = true;
  try {
    await api("open", {bundle});
    if (owner !== token) return;
    status("Launch request accepted by your Mac.");
    document.dispatchEvent(new CustomEvent("macagent:app-opened", {detail:{bundle}}));
  } catch(error) {
    if (owner === token) status(error.message);
  } finally {
    button.disabled = false;
  }
}

async function showModels(initial) {
  const owner = token;
  by("model").replaceChildren(new Option(initial || "Configured model", ""));
  by("model-field").hidden = provider !== "ollama";
  by("model-status").hidden = true;
  if (provider !== "ollama") return;
  try {
    const result = await (await api("models")).json();
    if (owner !== token) return;
    const items = Array.isArray(result.models) ? result.models.filter(x => typeof x === "string") : [];
    by("model").replaceChildren(new Option(result.default || initial || "Configured model", ""),
      ...items.filter(model => model !== result.default).map(model => new Option(model, model)));
    if (!items.length) {
      by("model-status").textContent = "No local Ollama models found.";
      by("model-status").hidden = false;
    }
  } catch {
    if (owner !== token) return;
    by("model-status").textContent = "Local model list could not load.";
    by("model-status").hidden = false;
  }
}

by("app-search").addEventListener("input", showApps);
by("refresh-apps").addEventListener("click", () => loadAppCatalog(true));
window.setInterval(() => {
  if (!document.hidden && !by("apps-panel").hidden) void loadAppCatalog(false, true);
}, 15000);

async function api(path, body, signal) {
  let response;
  try {
    response = await fetch("/api/phone/" + path, {
      method: body === undefined ? "GET" : "POST",
      headers: { Authorization: "Bearer " + token, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}), signal,
      cache:"no-store",
    });
  } catch (error) {
    if (paired && error.name !== "AbortError") setConnection(false);
    throw error;
  }
  if (paired) setConnection(response.status !== 401);
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "Request failed.");
  }
  return response;
}

function resetShortcuts() {
  const choice = by("shortcut-choice");
  choice.replaceChildren(new Option("Choose a shortcut", ""));
  choice.disabled = true;
  by("run-shortcut").disabled = true;
  by("shortcuts-status").textContent = "";
}

async function loadShortcuts() {
  if (!paired || shortcutRunning) return;
  const owner = token, request = ++shortcutsVersion;
  const label = by("shortcuts-status");
  resetShortcuts();
  label.textContent = "Loading approved shortcuts…";
  try {
    const result = await (await api("shortcuts")).json();
    if (!paired || token !== owner || request !== shortcutsVersion) return;
    if (!result.shortcuts?.length) {
      label.textContent = "No shortcuts are approved on this Mac.";
      return;
    }
    if (!result.available) {
      label.textContent = "Native Shortcuts is unavailable on this Mac.";
      return;
    }
    const choice = by("shortcut-choice");
    for (const item of result.shortcuts) choice.add(new Option(item.name, item.id));
    choice.disabled = false;
    label.textContent = "";
  } catch (error) {
    if (paired && token === owner && request === shortcutsVersion) label.textContent = error.message;
  }
}

by("shortcut-choice").addEventListener("change", () => {
  by("run-shortcut").disabled = !by("shortcut-choice").value || shortcutRunning;
});

by("run-shortcut").addEventListener("click", async event => {
  const choice = by("shortcut-choice"), run = by("run-shortcut");
  const id = choice.value, owner = token, request = shortcutsVersion, label = by("shortcuts-status");
  if (!event.isTrusted || !paired || shortcutRunning || !/^[a-f0-9]{32}$/.test(id)) return;
  shortcutRunning = true;
  choice.disabled = run.disabled = true;
  label.textContent = "Running on the Mac…";
  try {
    const response = await fetch("/api/phone/shortcuts/run", {
      method: "POST", cache: "no-store",
      headers: {
        Authorization: "Bearer " + owner, "Content-Type": "application/json",
        "X-MacAgent-Intent": "run-shortcut",
      },
      body: JSON.stringify({id}),
    });
    const data = await response.json().catch(() => ({}));
    if (!paired || token !== owner || request !== shortcutsVersion) return;
    setConnection(response.status !== 401);
    label.textContent = response.ok && data.ok === true
      ? "Completed on the Mac."
      : typeof data.detail === "string" ? data.detail : "Shortcut could not complete.";
  } catch {
    if (paired && token === owner && request === shortcutsVersion) {
      label.textContent = "Connection lost. Check the Mac before retrying.";
      setConnection(false);
    }
  } finally {
    if (paired && token === owner && request === shortcutsVersion) {
      shortcutRunning = false;
      choice.disabled = false;
      run.disabled = !choice.value;
    }
  }
});

let healthStream = null;
let resumeHealth = false;
const healthFields = ["cpu", "memory", "disk", "battery", "network", "ollama"];
const mib = value => new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value / 1024);

function stopHealth(message = "Health stream stopped.", preserveValues = false) {
  const previous = healthStream;
  resumeHealth = false;
  healthStream = null;
  previous?.abort();
  by("restart-health").textContent = "Start stream";
  by("health-status").textContent = message;
  if (!preserveValues) {
    for (const field of healthFields) by("health-" + field).textContent = "Unavailable";
  }
}

function paintHealth(data) {
  const paint = (field, text) => { by("health-" + field).textContent = text || "Unavailable"; };
  const pair = (value, key) => value && Number.isFinite(value[key]) && Number.isFinite(value.total_mib)
    ? mib(value[key]) + " / " + mib(value.total_mib) + " GiB" : "";
  paint("cpu", Number.isFinite(data.cpu_percent) ? data.cpu_percent + "%" : "");
  paint("memory", pair(data.memory, "active_mib"));
  paint("disk", pair(data.disk, "used_mib"));
  paint("battery", Number.isFinite(data.battery?.percent)
    ? data.battery.percent + "% · " + data.battery.state : "");
  paint("network", Number.isFinite(data.network?.received_mib) && Number.isFinite(data.network?.sent_mib)
    ? mib(data.network.received_mib) + " GiB in · " + mib(data.network.sent_mib) + " GiB out" : "");
  const state = data.ollama?.state;
  const labels = { idle: "Reachable · no local model loaded", unknown: "State could not be verified",
    unreachable: "Could not reach local Ollama", not_selected: "Not selected for phone chat" };
  paint("ollama", state === "loaded" && Number.isInteger(data.ollama.local_models_loaded)
    ? data.ollama.local_models_loaded + " local model(s) loaded" : labels[state]);
  const label = by("health-status");
  const summary = data.platform === "macos"
    ? "Live on this session." : "Mac host metrics aren't available on this host.";
  if (label.textContent !== summary) label.textContent = summary;
}

async function startHealth() {
  if (healthStream || !paired || document.hidden || by("health-panel").hidden) return;
  const current = new AbortController();
  healthStream = current;
  by("restart-health").textContent = "Stop stream";
  by("health-status").textContent = "Connecting to health stream…";
  const read = new TextDecoder();
  let reader;
  try {
    const response = await api("health_stream", undefined, current.signal);
    if (!response.headers.get("Content-Type")?.startsWith("text/event-stream") || !response.body)
      throw new Error("Health stream is unavailable.");
    reader = response.body.getReader();
    let pending = "";
    while (healthStream === current) {
      const { done, value } = await reader.read();
      if (healthStream !== current) return;
      if (done) break;
      pending += read.decode(value, { stream: true });
      let split;
      while ((split = pending.indexOf("\n\n")) >= 0) {
        const frame = pending.slice(0, split);
        if (frame.length > 8192) throw new Error("Invalid health stream frame.");
        pending = pending.slice(split + 2);
        if (!frame.startsWith("data: ")) continue;
        const data = JSON.parse(frame.slice(6));
        if (data?.type === "health") paintHealth(data);
        if (data?.type === "ended") {
          stopHealth("Stream ended. Start again to refresh these values.", true);
          return;
        }
      }
      if (pending.length > 8192) throw new Error("Invalid health stream frame.");
    }
    if (healthStream === current) stopHealth("Stream closed. Start again to refresh these values.", true);
  } catch (error) {
    if (healthStream === current) stopHealth(error.name === "AbortError"
      ? "Health stream stopped." : "Health stream unavailable. Start again to retry.");
  } finally {
    reader?.releaseLock();
  }
}

by("restart-health").addEventListener("click", () => {
  if (healthStream) stopHealth();
  else void startHealth();
});
window.addEventListener("pagehide", () => stopHealth());
document.addEventListener("visibilitychange", () => {
  if (document.hidden && healthStream) {
    stopHealth("Health stream paused while this page is hidden.");
    resumeHealth = true;
  } else if (!document.hidden && resumeHealth) {
    resumeHealth = false;
    void startHealth();
  }
});

function setConnection(connected) {
  const node = by("connection");
  node.dataset.state = connected ? "connected" : "disconnected";
  node.textContent = connected ? "Connected" : "Connection lost";
}

let clipboardOperation = null;
const clipboardPanel = by("clipboard-sheet");
const clipboardText = by("clipboard-text");
const clipboardTrigger = by("open-clipboard");
const clipboardStatus = by("clipboard-status");
const clipboardPull = by("clipboard-pull");
const clipboardPush = by("clipboard-push");
const clipboardCopy = by("clipboard-copy");
const clipboardByteLimit = 10 * 1024;

function setClipboardBusy(busy) {
  clipboardPull.disabled = busy;
  clipboardPush.disabled = busy;
  clipboardCopy.disabled = busy;
  clipboardText.readOnly = busy;
}

function clearClipboardPanel() {
  clipboardOperation?.abort();
  clipboardOperation = null;
  clipboardText.value = "";
  clipboardStatus.textContent = "";
  setClipboardBusy(false);
}

function closeClipboardPanel() {
  if (clipboardPanel.open) clipboardPanel.close();
  clearClipboardPanel();
}

async function transferClipboard(pull) {
  if (!paired || clipboardTrigger.hidden || !clipboardPanel.open || clipboardOperation) return;
  const text = pull ? "" : clipboardText.value;
  if (!pull && !text) {
    clipboardStatus.textContent = "Paste or type text before replacing the Mac clipboard.";
    return;
  }
  if (!pull && new TextEncoder().encode(text).byteLength > clipboardByteLimit) {
    clipboardStatus.textContent = "This text exceeds 10 KiB.";
    return;
  }
  const owner = token;
  const controller = new AbortController();
  clipboardOperation = controller;
  setClipboardBusy(true);
  clipboardStatus.textContent = pull ? "Reading from Mac…" : "Sending to Mac…";
  try {
    const response = await api("clipboard", pull ? undefined : {text}, controller.signal);
    const result = await response.json();
    if (owner !== token || clipboardOperation !== controller || !clipboardPanel.open) return;
    if (pull) {
      if (typeof result.text !== "string" || new TextEncoder().encode(result.text).byteLength > clipboardByteLimit) {
        throw new Error("The Mac returned invalid clipboard text.");
      }
      clipboardText.value = result.text;
      clipboardStatus.textContent = result.text ? "Mac clipboard text is ready to copy." : "No text was returned.";
    } else {
      clipboardStatus.textContent = "Mac clipboard replaced.";
    }
  } catch (error) {
    if (clipboardOperation === controller && error.name !== "AbortError") clipboardStatus.textContent = error.message;
  } finally {
    if (clipboardOperation === controller) {
      clipboardOperation = null;
      setClipboardBusy(false);
    }
  }
}

clipboardTrigger.addEventListener("click", () => {
  if (paired && !clipboardTrigger.hidden && !clipboardPanel.open) clipboardPanel.showModal();
});
clipboardPanel.addEventListener("close", clearClipboardPanel);
clipboardPull.addEventListener("click", () => void transferClipboard(true));
clipboardPush.addEventListener("click", () => void transferClipboard(false));
clipboardCopy.addEventListener("click", async () => {
  if (!paired || !clipboardPanel.open || !clipboardText.value || clipboardOperation) return;
  try {
    await navigator.clipboard.writeText(clipboardText.value);
    if (clipboardPanel.open) clipboardStatus.textContent = "Copied on this device.";
  } catch {
    if (clipboardPanel.open) clipboardStatus.textContent = "Select and copy the text manually.";
  }
});
window.addEventListener("pagehide", closeClipboardPanel);

function disconnect() {
  window.dispatchEvent(new Event("macagent:native-disconnect"));
  closeClipboardPanel();
  clipboardTrigger.hidden = true;

  stopHealth();

  stopNotices();
  noticeDrawer.close();
  stream?.abort();
  stream = null;
  by("send").disabled = false;
  by("stop").hidden = true;
  conversations = [];
  activity = [];
  ++activityVersion;
  ++auditVersion;
  ++shortcutsVersion;
  shortcutRunning = false;
  resetShortcuts();
  auditPage = 1;
  by("activity-list").replaceChildren();
  by("activity-filter").value = "";
  active = null;
  token = "";
  provider = "";
  apps = [];
  paired = false;
  document.body.dataset.paired = "false";
  by("quick-panel").hidden = true;
  by("quick-result").textContent = "";
  quickActions = [];
  quickReordering = false;
  by("quick-reorder").setAttribute("aria-pressed", "false");
  by("quick-reorder").textContent = "Reorder";
  renderQuick();
  by("settings").close();
  by("history-drawer").close();
  by("disconnect-confirm").open = false;
  appCatalog = null;
  clearAppIcons();
  ++catalogGeneration;
  by("refresh-apps").disabled = false;
  by("app-catalog-status").textContent = "";
  by("app-launch-help").textContent = "Checking launch settings…";
  by("app-catalog").replaceChildren();
  stopAppStatus();
  by("app-search").value = "";
  by("bundle").replaceChildren();
  by("model").replaceChildren();
  log.replaceChildren();
  by("message").value = "";
  by("controls").hidden = true;
  by("pair-view").hidden = false;
  status("Disconnected from Mac.");
  by("token").focus();
}

const noticeDrawer = by("notification-drawer");
const noticeStatus = by("notifications-status");
const noticeRetry = by("notifications-retry");
const noticeList = by("notifications-list");
const noticeLabels = new Set(["Opened by MacAgent", "MacAgent action completed"]);
let noticeStream = null;
let notices = [];

function clearNotices() {
  notices = [];
  noticeList.replaceChildren();
}

function stopNotices() {
  const current = noticeStream;
  noticeStream = null;
  current?.abort();
  clearNotices();
}

function renderNotice(data) {
  if (!data || typeof data.app !== "string" || !/^[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)+$/.test(data.app)
      || data.app.length > 140 || !noticeLabels.has(data.label)
      || typeof data.timestamp !== "string" || data.timestamp.length > 36) return;
  const stamp = Date.parse(data.timestamp);
  if (!Number.isFinite(stamp)) return;
  const received = Date.now();
  notices = notices.filter(item => received - item.received < 300_000);
  if (!notices.some(item => item.app === data.app && item.timestamp === data.timestamp && item.label === data.label)) {
    notices = [{ ...data, stamp, received }, ...notices].slice(0, 24);
  }
  noticeList.replaceChildren(...notices.map(item => {
    const row = document.createElement("li");
    const app = document.createElement("strong");
    app.textContent = item.app;
    const label = document.createElement("span");
    label.textContent = item.label;
    const time = document.createElement("time");
    time.dateTime = new Date(item.stamp).toISOString();
    time.textContent = new Date(item.stamp).toLocaleString();
    row.append(app, label, time);
    return row;
  }));
  noticeStatus.textContent = notices.length ? "Recent MacAgent actions" : "No recent actions.";
}

async function connectNotices() {
  if (!paired || !noticeDrawer.open) return;
  stopNotices();
  const controller = new AbortController();
  noticeStream = controller;
  const owner = token;
  const current = () => noticeStream === controller && paired && token === owner && noticeDrawer.open;
  noticeRetry.hidden = true;
  noticeStatus.textContent = "Connecting…";
  try {
    while (current()) {
      let enabled = false;
      const result = await fetch("/api/phone/notifications/stream", {
        headers: { Authorization: "Bearer " + owner, Accept: "text/event-stream" },
        signal: controller.signal, cache: "no-store", credentials: "omit", redirect: "error", mode: "same-origin",
      });
      if (!result.ok || !result.body || !result.headers.get("content-type")?.includes("text/event-stream")) {
        clearNotices();
        throw new Error(result.status === 401 ? "Pair again to read notifications." : "Notifications could not connect.");
      }
      const reader = result.body.getReader();
      const decoder = new TextDecoder();
      let pending = "";
      try {
        while (current()) {
          const next = await reader.read();
          if (next.done || !current()) break;
          pending += decoder.decode(next.value, { stream: true });
          let end;
          while ((end = pending.indexOf("\n\n")) !== -1) {
            const frame = pending.slice(0, end);
            pending = pending.slice(end + 2);
            if (frame.length > 2048) throw new Error("Unexpected notification data.");
            if (frame.startsWith(":")) continue;
            const parts = frame.split("\n");
            if (!parts[1]?.startsWith("data: ")) continue;
            const data = JSON.parse(parts[1].slice(6));
            if (parts[0] === "event: state") {
              enabled = data?.enabled === true;
              if (!enabled) {
                clearNotices();
                noticeStatus.textContent = "Notifications are off. Enable approved apps on your Mac.";
              } else if (!notices.length) noticeStatus.textContent = "No recent actions.";
            } else if (enabled && parts[0] === "event: notification") renderNotice(data);
          }
          if (pending.length > 2048) throw new Error("Unexpected notification data.");
        }
      } finally {
        await reader.cancel().catch(() => {});
      }
      if (!enabled) return;
      // A successful lease closes on the server to release its connection slot.
      // Avoid rapid reconnections if a proxy closes it immediately.
      await new Promise(resolve => setTimeout(resolve, 1_000));
    }
  } catch (error) {
    if (!current() || controller.signal.aborted) return;
    clearNotices();
    noticeStatus.textContent = error instanceof Error ? error.message : "Notifications unavailable.";
    noticeRetry.hidden = false;
  } finally {
    if (noticeStream === controller) noticeStream = null;
  }
}

by("open-notifications").addEventListener("click", () => {
  noticeDrawer.showModal();
  void connectNotices();
});
noticeDrawer.addEventListener("close", stopNotices);
noticeRetry.addEventListener("click", () => void connectNotices());
window.addEventListener("pagehide", stopNotices);
window.addEventListener("pageshow", event => {
  if (event.persisted && paired && noticeDrawer.open) void connectNotices();
});

by("disconnect").addEventListener("click", disconnect);
by("open-settings").addEventListener("click", () => by("settings").showModal());
by("open-history").addEventListener("click", () => {
  renderConversations();
  by("history-drawer").showModal();
  renderActivity();
  if (by("history-view").value === "tools") void loadAudit(1);
  else void refreshActivity();
});
by("font-size").addEventListener("change", event => {
  document.body.dataset.font = event.target.value;
});
by("pair").addEventListener("submit", async event => {
  event.preventDefault();
  if (!window.isSecureContext) {status("Open the private HTTPS URL shared by your Mac."); return;}
  const button = event.submitter;
  button.disabled = true;
  token = by("token").value.trim();
  try {
    const response = await (await api("status")).json();
    const registered = await (await api("apps")).json();
    apps = Array.isArray(registered.apps) ? registered.apps : [];
    provider = response.provider;
    window.dispatchEvent(new CustomEvent("macagent:native-pair", {detail:response.native_preview_apps}));
    showApps();
    by("token").value = "";
    paired = true;
    clipboardTrigger.hidden = response.clipboard_enabled !== true;
    setConnection(true);
    document.body.dataset.paired = "true";
    by("pair-view").hidden = true;
    by("controls").hidden = false;
    by("provider-label").textContent = provider === "nvidia" ? "NVIDIA cloud provider" : "Local Ollama provider";
    document.querySelector('[data-panel="chat-panel"]').click();
    showModels(response.model);
    void loadQuick().catch(() => {});
    newConversation();
    status("");
  } catch(error) { token = ""; status(error.message); }
  finally { button.disabled = false; }
});
by("apps").addEventListener("submit", event => {
  event.preventDefault();
  openApp(by("bundle").value, event.submitter);
});
function stopAppStatus() {
  clearTimeout(appTimer);
  ++appPollVersion;
  activeBundle = "";
  by("active-app").hidden = true;
  by("active-actions").replaceChildren();
  by("action-result").textContent = "";
}

async function renderAppActions(bundle, version) {
  const result = await (await api("actions?bundle=" + encodeURIComponent(bundle))).json();
  if (version !== appPollVersion || !paired) return;
  const row = by("active-actions");
  row.replaceChildren();
  for (const action of result.actions || []) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "quiet";
    button.textContent = action.label;
    button.addEventListener("click", async () => {
      if (version !== appPollVersion || !paired) return;
      if (action.id === "clear" && !window.confirm("Clear Terminal scrollback on the Mac?")) return;
      button.disabled = true;
      try {
        const response = await (await api("menu_action", {bundle, action_id:action.id})).json();
        if (version === appPollVersion) by("action-result").textContent = response.ok ? "Action accepted by macOS." : response.stderr;
      } catch (error) {
        if (version === appPollVersion) by("action-result").textContent = error.message;
      } finally { button.disabled = false; }
    });
    row.append(button);
  }
}

document.addEventListener("macagent:app-opened", event => {
  const bundle = event.detail?.bundle;
  if (!paired || typeof bundle !== "string") return;
  stopAppStatus();
  activeBundle = bundle;
  const version = appPollVersion;
  by("active-app").hidden = false;
  by("active-bundle").textContent = bundle;
  by("active-state").textContent = "Checking…";
  void renderAppActions(bundle, version).catch(() => {});
  const poll = async () => {
    if (version !== appPollVersion || !paired || !activeBundle) return;
    if (document.visibilityState === "visible" && !by("apps-panel").hidden) {
      try {
        const result = await (await api("app-status?bundle=" + encodeURIComponent(bundle))).json();
        if (version !== appPollVersion) return;
        const next = result.running === true ? "Running" : result.running === false ? "Not running" : "Status unavailable";
        if (by("active-state").textContent !== next) by("active-state").textContent = next;
      } catch {
        if (version !== appPollVersion) return;
        by("active-state").textContent = "Status unavailable";
      }
    }
    if (version === appPollVersion) appTimer = setTimeout(poll, 5000);
  };
  void poll();
});

function jumpToLatest() {
  log.scrollTop = log.scrollHeight;
  by("scroll-latest").hidden = true;
}
function nearLatest() { return log.scrollHeight - log.scrollTop - log.clientHeight < 48; }
function syncJump() { by("scroll-latest").hidden = nearLatest(); }
log.addEventListener("scroll", syncJump);
by("scroll-latest").addEventListener("click", jumpToLatest);

function renderConversation() {
  log.replaceChildren();
  if (!active?.messages.length) {
    const empty = document.createElement("p");
    empty.className = "empty-chat";
    empty.textContent = "What can I help you with?";
    log.append(empty);
  }
  for (const message of active?.messages ?? []) {
    const {body} = addMessage(message.role, message.content);
    if (message.role === "assistant") renderAnswer(body, message.content);
  }
  jumpToLatest();
}

function newConversation() {
  if (stream) return;
  active = {messages: [], date: new Date()};
  document.querySelector('[data-panel="chat-panel"]').click();
  renderConversation();
  if (by("history-drawer").open) by("history-drawer").close();
  by("message").focus();
}

async function refreshActivity() {
  const version = ++activityVersion;
  by("activity-status").textContent = "Loading app activity…";
  try {
    const result = await (await api("activity")).json();
    if (version !== activityVersion) return;
    activity = Array.isArray(result.events) ? result.events : [];
    if (by("history-view").value !== "tools") by("activity-status").textContent = "";
    renderActivity();
  } catch {
    if (version !== activityVersion) return;
    by("activity-status").textContent = "App activity unavailable.";
  }
}

function renderActivity() {
  const view = by("history-view").value;
  const showChats = view === "all" || view === "chats";
  for (const id of ["chat-history-hint", "new-chat", "conversations"]) by(id).hidden = !showChats;
  by("activity-section").hidden = view === "chats";
  by("audit-pages").hidden = view !== "tools";
  by("activity-filter").closest("label").hidden = view === "tools";
  if (view === "tools") return;
  const query = by("activity-filter").value.trim().toLowerCase();
  const shown = activity.filter(item => ((item.args?.bundle || "").toLowerCase().includes(query))
    && (view !== "errors" || item.result !== "opened"));
  const list = by("activity-list");
  list.replaceChildren();
  for (const item of shown) {
    const li = document.createElement("li");
    const details = document.createElement("details");
    const title = document.createElement("summary");
    const information = document.createElement("p");
    title.textContent = (item.args?.bundle || "App launch") + " · " + item.result;
    information.textContent = new Date(item.ts).toLocaleString() + " · " + item.duration_ms + " ms";
    details.append(title, information);
    li.append(details);
    list.append(li);
  }
  if (!shown.length) {
    const item = document.createElement("li");
    item.textContent = "No matching app activity.";
    list.append(item);
  }
}
async function loadAudit(page) {
  const version = ++auditVersion;
  const list = by("activity-list");
  list.replaceChildren();
  by("activity-status").textContent = "Loading tool calls…";
  by("audit-prev").disabled = by("audit-next").disabled = true;
  try {
    const result = await (await api("audit?page=" + page)).json();
    if (version !== auditVersion || by("history-view").value !== "tools") return;
    auditPage = result.page;
    by("audit-page").textContent = "Page " + auditPage;
    by("audit-prev").disabled = auditPage <= 1;
    by("audit-next").disabled = !result.has_more;
    by("activity-status").textContent = result.events.length ? "" : "No tool calls on this page.";
    for (const entry of result.events) {
      const li = document.createElement("li");
      const details = document.createElement("details");
      const heading = document.createElement("summary");
      heading.textContent = entry.tool + " · " + (entry.result_ok ? "OK" : "Failed");
      const info = document.createElement("p");
      info.textContent = [entry.source, entry.risk_level, entry.duration_ms + " ms",
        new Date(entry.ts).toLocaleString(), ...(entry.args_hash ? ["Args SHA-256: " + entry.args_hash] : [])].join(" · ");
      details.append(heading, info);
      li.append(details);
      list.append(li);
    }
  } catch {
    if (version === auditVersion) by("activity-status").textContent = "Tool-call history unavailable.";
  }
}

by("history-view").addEventListener("change", () => {
  ++auditVersion;
  renderActivity();
  if (by("history-view").value === "tools") void loadAudit(1);
  else void refreshActivity();
});
by("audit-prev").addEventListener("click", () => void loadAudit(auditPage - 1));
by("audit-next").addEventListener("click", () => void loadAudit(auditPage + 1));
by("activity-filter").addEventListener("input", renderActivity);

function renderConversations() {
  const list = by("conversations");
  list.replaceChildren();
  if (!conversations.length) {
    const empty = document.createElement("li");
    empty.textContent = "No conversations in this session.";
    list.append(empty);
  }
  for (const conversation of conversations) {
    const row = document.createElement("li");
    const title = (conversation.messages.find(message => message.role === "user")?.content || "New chat").slice(0, 72);
    const open = document.createElement("button");
    open.type = "button";
    open.className = "quiet";
    open.textContent = title;
    open.title = conversation.date.toLocaleString();
    open.disabled = Boolean(stream);
    open.addEventListener("click", () => {
      if (stream) return;
      active = conversation;
      document.querySelector('[data-panel="chat-panel"]').click();
      renderConversation();
      by("history-drawer").close();
      by("message").focus();
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "quiet";
    remove.textContent = "Delete";
    remove.setAttribute("aria-label", "Delete chat: " + title);
    remove.disabled = Boolean(stream);
    remove.addEventListener("click", () => {
      if (stream) return;
      conversations = conversations.filter(item => item !== conversation);
      if (active === conversation) { active = {messages: [], date: new Date()}; renderConversation(); }
      renderConversations();
    });
    row.append(open, remove);
    list.append(row);
  }
  by("new-chat").disabled = Boolean(stream);
}
by("new-chat").addEventListener("click", newConversation);

function addMessage(role, text = "") {
  const bubble = document.createElement("article");
  const label = document.createElement("header");
  const body = document.createElement("div");
  bubble.className = "bubble " + role;
  label.textContent = role === "user" ? "You" : "MacAgent";
  body.className = "bubble-body";
  body.textContent = text;
  bubble.append(label, body);
  by("messages").append(bubble);
  return {bubble, body};
}

function renderAnswer(body, text) {
  const parts = text.split(/^```[^\n]*\n?/m);
  const nodes = parts.map((part, index) => {
    if (index % 2) {
      const pre = document.createElement("pre");
      const code = document.createElement("code");
      code.textContent = part.trimEnd();
      pre.append(code);
      return pre;
    }
    const p = document.createElement("p");
    for (const item of part.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/g)) {
      const type = item.startsWith("**") && item.endsWith("**") ? "strong"
        : item.startsWith("`") && item.endsWith("`") ? "code" : null;
      if (type) {
        const node = document.createElement(type);
        node.textContent = item.slice(type === "strong" ? 2 : 1, type === "strong" ? -2 : -1);
        p.append(node);
      } else p.append(document.createTextNode(item));
    }
    return p;
  });
  body.replaceChildren(...nodes);
}

function addThinking(bubble, body) {
  const details = document.createElement("details");
  const label = document.createElement("summary");
  const note = document.createElement("p");
  details.className = "thinking";
  label.textContent = "Thinking…";
  note.textContent = "Waiting for the selected model to respond.";
  details.append(label, note);
  bubble.insertBefore(details, body);
  return details;
}

by("stop").addEventListener("click", () => stream?.abort());
by("chat").addEventListener("submit", async event => {
  event.preventDefault();
  const message = by("message").value.trim();
  if (!message || stream || !paired || !active) return;
  const ownerConversation = active;
  const history = ownerConversation.messages.slice(-6).map(turn => ({role:turn.role, content:turn.content.slice(0,2000)}));
  log.querySelector(".empty-chat")?.remove();
  ownerConversation.messages.push({role:"user", content:message});
  if (ownerConversation.messages.length > 40) ownerConversation.messages.splice(0, ownerConversation.messages.length - 40);
  conversations = [ownerConversation, ...conversations.filter(item => item !== ownerConversation)].slice(0,50);
  const abort = new AbortController();
  stream = abort;
  by("send").disabled = true;
  by("stop").hidden = false;
  by("message").value = "";
  addMessage("user", message);
  const {bubble, body:answer} = addMessage("assistant");
  const thinking = addThinking(bubble, answer);
  jumpToLatest();
  let text = "";
  try {
    const model = provider === "ollama" && by("model").value;
    const res = await api("chat", {message, history, ...(model ? {model} : {})}, abort.signal);
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "", done = false;
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += chunk.value;
      let split;
      while ((split = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, split);
        buffer = buffer.slice(split+2);
        if (!frame.startsWith("data: ")) continue;
        const event = JSON.parse(frame.slice(6));
        if (event.type === "error") throw new Error(event.text);
        if (event.type === "done") done = true;
        if (event.type === "text") {
          const follow = nearLatest();
          text += event.text;
          thinking.remove();
          answer.textContent = text;
          bubble.classList.add("streaming");
          if (follow) jumpToLatest();
          else syncJump();
        }
      }
    }
    if (!done) throw new Error("Chat ended before completion.");
    renderAnswer(answer, text);
    if (stream === abort && text) ownerConversation.messages.push({role:"assistant", content:text});
  } catch(error) {
    if (stream === abort) status(error.name === "AbortError" ? "Response stopped." : error.message);
  } finally {
    thinking.remove();
    bubble.classList.remove("streaming");
    if (stream === abort) {
      stream = null;
      if (by("history-drawer").open) renderConversations();
      by("send").disabled = false;
      by("stop").hidden = true;
    }
  }
});
