"use strict";
const by = id => document.getElementById(id);
let token = "", stream = null, provider = "", apps = [], paired = false;
let conversations = [], active = null;
const status = text => { by(paired ? "status" : "pair-status").textContent = text; };
const log = by("messages");
const controls = document.querySelectorAll("[data-panel]");
for (const button of controls) button.addEventListener("click", () => {
  for (const item of controls) {
    const selected = item === button;
    item.setAttribute("aria-pressed", String(selected));
    by(item.dataset.panel).hidden = !selected;
  }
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

by("app-search").addEventListener("input", showApps);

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

function setConnection(connected) {
  const node = by("connection");
  node.dataset.state = connected ? "connected" : "disconnected";
  node.textContent = connected ? "Connected" : "Connection lost";
}

function disconnect() {
  stream?.abort();
  stream = null;
  by("send").disabled = false;
  by("stop").hidden = true;
  conversations = [];
  active = null;
  token = "";
  provider = "";
  apps = [];
  paired = false;
  document.body.dataset.paired = "false";
  by("settings").close();
  by("history-drawer").close();
  by("disconnect-confirm").open = false;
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

by("disconnect").addEventListener("click", disconnect);
by("open-settings").addEventListener("click", () => by("settings").showModal());
by("open-history").addEventListener("click", () => {
  renderConversations();
  by("history-drawer").showModal();
});
by("theme").addEventListener("change", event => {
  document.body.dataset.theme = event.target.value;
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
    showApps();
    by("token").value = "";
    paired = true;
    setConnection(true);
    document.body.dataset.paired = "true";
    by("pair-view").hidden = true;
    by("controls").hidden = false;
    by("provider-label").textContent = provider === "nvidia" ? "NVIDIA cloud provider" : "Local Ollama provider";
    document.querySelector('[data-panel="chat-panel"]').click();
    showModels(response.model);
    newConversation();
    status("");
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
