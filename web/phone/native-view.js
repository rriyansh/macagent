(() => {
  "use strict";
  const byId = (id) => document.getElementById(id);
  const trigger = byId("open-native-view"), panel = byId("native-view");
  const choice = byId("native-view-app"), label = byId("native-view-status");
  const frame = byId("native-view-image"), start = byId("native-view-start");
  const names = {"com.apple.finder":"Finder", "com.apple.Notes":"Notes", "com.apple.TextEdit":"TextEdit"};
  let active, objectUrl;
  function clear() {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = null;
    frame.removeAttribute("src");
    frame.hidden = true;
  }
  function stop() {
    active?.abort();
    active = null;
    clear();
    start.disabled = false;
  }
  window.addEventListener("macagent:native-pair", ({detail}) => {
    const entries = Array.isArray(detail) ? detail.filter(item => Object.hasOwn(names, item)) : [];
    choice.replaceChildren(...entries.map(bundle => new Option(names[bundle], bundle)));
    trigger.hidden = !entries.length;
  });
  window.addEventListener("macagent:native-disconnect", () => {
    stop();
    if (panel.open) panel.close();
    trigger.hidden = true;
  });
  window.addEventListener("pagehide", stop);
  document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); });
  panel.addEventListener("close", stop);
  trigger.addEventListener("click", () => { label.textContent = ""; panel.showModal(); });
  start.addEventListener("click", async () => {
    if (!token || !panel.open) return;
    stop();
    const controller = new AbortController();
    active = controller;
    start.disabled = true;
    label.textContent = "Connecting to your locally approved window…";
    let input;
    try {
      const res = await fetch("/api/native/stream?app=" + encodeURIComponent(choice.value), {
        headers: {Authorization:"Bearer " + token}, cache:"no-store", signal:controller.signal,
      });
      if (!res.ok || !res.body) {
        const message = (await res.json().catch(() => ({}))).detail;
        throw new Error(message?.action || (res.status === 403 ? "Connect through your private Tailscale URL." : "Approve one window on the Mac and try again."));
      }
      input = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      while (active === controller) {
        const result = await input.read();
        if (result.done || active !== controller) break;
        buffer += result.value;
        for (let end; (end = buffer.indexOf("\n\n")) >= 0;) {
          const record = buffer.slice(0, end);
          buffer = buffer.slice(end + 2);
          if (record.length > 420_000) throw new Error("Preview frame was too large.");
          if (record.startsWith("event: paused") || record.startsWith("event: done")) {
            label.textContent = "Preview stopped. Approve the window again on your Mac to resume.";
            return;
          }
          if (!record.startsWith("event: frame\n")) continue;
          const data = JSON.parse(record.split("\ndata: ", 2)[1]);
          if (data.backend !== "macos") throw new Error("Preview requires macOS.");
          const bytes = Uint8Array.from(atob(data.data), c => c.charCodeAt(0));
          clear();
          objectUrl = URL.createObjectURL(new Blob([bytes], {type:"image/jpeg"}));
          frame.src = objectUrl;
          frame.hidden = false;
          label.textContent = "Live window · read only";
        }
        if (buffer.length > 420_000) throw new Error("Preview frame was too large.");
      }
      if (active === controller) label.textContent = "Preview ended.";
    } catch (err) {
      if (active === controller) label.textContent = err.message;
    } finally {
      await input?.cancel().catch(() => {});
      if (active === controller) stop();
    }
  });
})();
