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
