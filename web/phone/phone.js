"use strict";
const by = id => document.getElementById(id);
let token = "", current = null, history = [], stream = null;
const status = text => { by("status").textContent = text; };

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
  current = null;
  by("write").hidden = true;
  by("filetext").value = "";
  by("agree").checked = false;
}

function disconnect() {
  stream?.abort();
  history = [];
  token = "";
  clearFile();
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
    const {apps} = await (await api("apps")).json();
    by("bundle").replaceChildren(...apps.map(id => new Option(id, id)));
    by("apps").querySelector("button").disabled = apps.length === 0;
    by("token").value = "";
    by("pair").hidden = true;
    by("controls").hidden = false;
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
by("read").addEventListener("submit", async event => {
  event.preventDefault();
  clearFile();
  const button = event.submitter;
  button.disabled = true;
  const credential = token;
  try {
    const file = await (await api("file?name=" + encodeURIComponent(by("filename").value.trim()))).json();
    if (credential !== token) return;
    current = file;
    by("editing").textContent = "Editing " + file.name;
    by("filetext").value = file.content;
    by("write").hidden = false;
    status("Review before saving.");
  } catch(error) { status(error.message); }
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

function addText(text) {
  const line = document.createElement("p");
  line.textContent = text;
  by("messages").append(line);
  return line;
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
  addText("You: " + message);
  const answer = addText("MacAgent: ");
  let text = "";
  try {
    const res = await api("chat", {message, history}, abort.signal);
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
          answer.textContent = "MacAgent: " + text;
          by("messages").scrollTop = by("messages").scrollHeight;
        }
      }
    }
    if (!done) throw new Error("Chat ended before completion.");
    if (ownerToken === token && text) history = [
      ...history, {role:"user", content:message.slice(0,2000)}, {role:"assistant", content:text.slice(0,2000)}
    ].slice(-6);
  } catch(error) {
    if (ownerToken === token) status(error.name === "AbortError" ? "Response stopped." : error.message);
  } finally {
    stream = null;
    by("send").disabled = false;
    by("stop").hidden = true;
  }
});
