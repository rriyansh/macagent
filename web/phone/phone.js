"use strict";
const by = id => document.getElementById(id);
let token = "", current = null, history = [], stream = null;
let provider = "", apps = [], directory = "", fileRequest = 0, folderRequest = 0;
const status = text => { by("status").textContent = text; };
const controls = document.querySelectorAll("[data-panel]");
for (const button of controls) button.addEventListener("click", () => {
  for (const item of controls) {
    const selected = item === button;
    item.setAttribute("aria-pressed", String(selected));
    by(item.dataset.panel).hidden = !selected;
  }
  if (button.dataset.panel === "files-panel") showFolder(directory);
});

function showApps() {
  const query = by("app-search").value.trim().toLowerCase();
  const match = apps.filter(id => id.toLowerCase().includes(query));
  by("bundle").replaceChildren(...match.map(id => new Option(id, id)));
  by("apps").querySelector("button").disabled = match.length === 0;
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

async function showFolder(folder) {
  const request = ++folderRequest;
  const owner = token;
  const list = by("file-list");
  list.replaceChildren();
  try {
    const result = await (await api("files?directory=" + encodeURIComponent(folder))).json();
    if (owner !== token || request !== folderRequest) return;
    directory = result.directory || "";
    by("directory").textContent = directory ? "Files / " + directory : "Files";
    by("up").hidden = !directory;
    for (const entry of result.entries) {
      const row = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "quiet";
      button.textContent = entry.name + (entry.kind === "directory" ? " /" : "");
      const relative = [directory, entry.name].filter(Boolean).join("/");
      button.addEventListener("click", () => {
        if (entry.kind === "directory") { clearFile(); showFolder(relative); }
        else previewFile(relative);
      });
      row.append(button);
      list.append(row);
    }
    if (!list.childElementCount) {
      const empty = document.createElement("li");
      empty.textContent = "No permitted files in this folder.";
      list.append(empty);
    }
  } catch {
    if (owner !== token || request !== folderRequest) return;
    by("directory").textContent = "Folder list unavailable";
    by("manual-file").open = true;
  }
}

by("app-search").addEventListener("input", showApps);
by("up").addEventListener("click", () => { clearFile(); showFolder(directory.split("/").slice(0, -1).join("/")); });
by("refresh").addEventListener("click", () => { clearFile(); showFolder(directory); });

async function api(path, body, signal) {
  const response = await fetch("/api/phone/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: {Authorization:"Bearer " + token, ...(body !== undefined ? {"Content-Type":"application/json"} : {})},
    ...(body !== undefined ? {body:JSON.stringify(body)} : {}), signal,
    cache:"no-store",
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "Request failed.");
  }
  return response;
}

function clearFile() {
  ++fileRequest;
  current = null;
  by("write").hidden = true;
  by("filetext").value = "";
  by("agree").checked = false;
}

function disconnect() {
  stream?.abort();
  history = [];
  token = "";
  provider = "";
  apps = [];
  directory = "";
  ++folderRequest;
  clearFile();
  by("app-search").value = "";
  by("file-list").replaceChildren();
  by("bundle").replaceChildren();
  by("model").replaceChildren();
  by("disconnect").hidden = true;
  by("messages").replaceChildren();
  by("message").value = "";
  by("filename").value = "";
  by("controls").hidden = true;
  by("pair").hidden = false;
  status("Disconnected from Mac.");
}

by("disconnect").addEventListener("click", disconnect);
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
    showApps();
    by("token").value = "";
    by("pair").hidden = true;
    by("controls").hidden = false;
    by("disconnect").hidden = false;
    showModels(response.model);
    status(`Connected · ${response.provider === "nvidia" ? "NVIDIA cloud chat" : "Local Ollama chat"}`);
  } catch(error) { token = ""; status(error.message); }
  finally { button.disabled = false; }
});
by("apps").addEventListener("submit", async event => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try { await api("open", {bundle:by("bundle").value}); status("App opened on your Mac."); }
  catch(error) { status(error.message); }
  finally { button.disabled = false; }
});
async function previewFile(relative) {
  clearFile();
  const request = fileRequest;
  const owner = token;
  try {
    const file = await (await api("file?name=" + encodeURIComponent(relative))).json();
    if (owner !== token || request !== fileRequest) return;
    const editable = !relative.includes("/") && typeof file.revision === "string";
    current = editable ? file : null;
    by("editing").textContent = file.name;
    by("filetext").value = file.content;
    by("filetext").readOnly = !editable;
    by("approval").hidden = by("save").hidden = !editable;
    by("write").hidden = false;
    status(editable ? "Review before saving." : "Read-only preview.");
  } catch(error) {
    if (owner === token && request === fileRequest) status(error.message);
  }
}
by("read").addEventListener("submit", async event => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try { await previewFile(by("filename").value.trim()); }
  finally { button.disabled = false; }
});
by("filename").addEventListener("input", clearFile);
by("filetext").addEventListener("input", () => { by("agree").checked = false; });
by("write").addEventListener("submit", async event => {
  event.preventDefault();
  if (!current || !by("agree").checked) return;
  const button = event.submitter;
  const preview = current;
  const text = by("filetext").value;
  button.disabled = true;
  try {
    const saved = await (await api("file", {name:preview.name, content:text, revision:preview.revision, approved:true})).json();
    if (current !== preview) return;
    current = {...preview, revision:saved.revision};
    status("Saved to Mac.");
  } catch(error) { status(error.message); }
  finally { by("agree").checked = false; button.disabled = false; }
});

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
  if (!message || stream) return;
  const ownerToken = token;
  const abort = new AbortController();
  stream = abort;
  by("send").disabled = true;
  by("stop").hidden = false;
  by("message").value = "";
  addMessage("user", message);
  const {bubble, body:answer} = addMessage("assistant");
  const thinking = addThinking(bubble, answer);
  by("messages").scrollTop = by("messages").scrollHeight;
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
          text += event.text;
          thinking.remove();
          answer.textContent = text;
          by("messages").scrollTop = by("messages").scrollHeight;
        }
      }
    }
    if (!done) throw new Error("Chat ended before completion.");
    renderAnswer(answer, text);
    if (ownerToken === token && text) history = [
      ...history, {role:"user", content:message.slice(0,2000)}, {role:"assistant", content:text.slice(0,2000)}
    ].slice(-6);
  } catch(error) {
    if (ownerToken === token) status(error.name === "AbortError" ? "Response stopped." : error.message);
  } finally {
    thinking.remove();
    stream = null;
    by("send").disabled = false;
    by("stop").hidden = true;
  }
});
