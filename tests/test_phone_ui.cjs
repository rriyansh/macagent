const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");

const dir = join(__dirname, "../web/phone");
const script = readFileSync(join(dir, "phone.js"), "utf8");
const html = readFileSync(join(dir, "index.html"), "utf8");
const start = script.indexOf("function showLaunchMode(");
const end = script.indexOf("async function loadAppCatalog(", start);

test("Apps explains which Mac settings enable an app and keeps native permissions separate", () => {
  assert.ok(start >= 0 && end > start);
  assert.match(html, /id="app-launch-help"[^>]*role="status"/);
  const help = {};
  const showLaunchMode = runInNewContext(script.slice(start, end) + "\nshowLaunchMode", {
    by: id => {
      assert.equal(id, "app-launch-help");
      return help;
    },
  });
  showLaunchMode({ available: true, launch_mode: "allowlist" });
  assert.match(help.textContent, /PHONE_LAUNCH_APPS.*PHONE_LAUNCH_DISCOVERED.*restart/);
  showLaunchMode({ available: true, launch_mode: "discovered" });
  assert.match(help.textContent, /separate permission/);
  showLaunchMode({ available: false, launch_mode: "allowlist" });
  assert.match(help.textContent, /requires macOS/);
});

test("Apps search matches keywords across names and bundle IDs without requiring accents", () => {
  function element() {
    return {
      children: [],
      value: "",
      dataset: {},
      append(...items) { this.children.push(...items); },
      replaceChildren(...items) { this.children = items; },
      setAttribute() {},
      addEventListener() {},
      querySelector() { return this.children[0] ||= element(); },
    };
  }
  const elements = Object.fromEntries(["app-search", "bundle", "apps", "app-catalog"].map(id => [id, element()]));
  const showAppsStart = script.indexOf("function appSearchText(");
  assert.ok(showAppsStart >= 0);
  const showApps = runInNewContext(script.slice(showAppsStart, start) + "\nshowApps", {
    by: id => elements[id],
    apps: ["com.vendor.LegacyTool"],
    appCatalog: { available: true, apps: [
      { name: "Visual Studio Code", bundle: "com.microsoft.VSCode", launchable: true },
      { name: "Café Notes", bundle: "com.example.cafe", launchable: false },
      { name: "Café Archive", bundle: "com.other.archive", launchable: false },
    ] },
    document: { createElement: element },
    Option: class Option { constructor(text, value) { this.text = text; this.value = value; } },
    iconObserver: null,
    appIconElement: element,
    observeAppIcons() {},
  });
  function names(query) {
    elements["app-search"].value = query;
    showApps();
    return elements["app-catalog"].children.map(row => row.children[1]?.children[0].textContent ?? row.textContent);
  }
  assert.deepEqual(names("  code   microsoft "), ["Visual Studio Code"]);
  assert.deepEqual(names("NOTES cafe"), ["Café Notes"]);
  assert.deepEqual(names("vendor tool"), ["com.vendor.LegacyTool"]);
  assert.deepEqual(names("notes missing"), ["No apps match your search."]);
  assert.deepEqual(names("code"), ["Visual Studio Code"]);
});

test("Health resumes after backgrounding, not after an explicit stop", () => {
  const events = {}, nodes = {}, signals = [];
  const listen = (type, fn) => { events[type] = fn; };
  const document = { hidden: false, addEventListener: listen };
  const begin = script.indexOf("let healthStream = null;");
  const finish = script.indexOf("function setConnection(", begin);
  assert.ok(begin >= 0 && finish > begin);
  const state = runInNewContext(script.slice(begin, finish) + "\n({startHealth, stopHealth})", {
    by: id => nodes[id] ||= { hidden: false, addEventListener: listen },
    window: { addEventListener: listen }, document, paired: true, AbortController, TextDecoder,
    api(path, body, signal) {
      assert.equal(path, "health_stream");
      signals.push(signal);
      return new Promise(() => {});
    },
  });
  const visibility = hidden => { document.hidden = hidden; events.visibilitychange(); };

  state.startHealth();
  visibility(true);
  assert.equal(signals[0].aborted, true);
  assert.equal(signals.length, 1);
  visibility(false);
  assert.equal(signals.length, 2);
  assert.equal(signals[1].aborted, false);

  events.click();
  visibility(true);
  visibility(false);
  assert.equal(signals[1].aborted, true);
  assert.equal(signals.length, 2);

  state.startHealth();
  visibility(true);
  // An explicit stop while paused (e.g. leaving the page) clears resume intent.
  state.stopHealth();
  visibility(false);
  assert.equal(signals.length, 3);

  state.startHealth();
  visibility(true);
  nodes["health-panel"].hidden = true;
  visibility(false);
  assert.equal(signals.length, 4);
});
