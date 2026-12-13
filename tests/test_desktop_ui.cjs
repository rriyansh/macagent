const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { runInNewContext } = require('node:vm');

const web = join(__dirname, '../web');
const html = readFileSync(join(web, 'index.html'), 'utf8');
const script = readFileSync(join(web, 'app.js'), 'utf8');

function startDesktop() {
  const makeElement = () => ({
    attrs: {},
    children: [],
    classList: { add() {}, remove() {}, toggle() {} },
    style: {},
    replaceChildren() { this.children = []; },
    append(...children) { this.children.push(...children); },
    addEventListener(name, callback) { this[name] = callback; },
  });
  const elements = new Map(
    [...html.matchAll(/\bid="([^"]+)"/g)].map(([, id]) => ['#' + id, makeElement()]),
  );
  const values = new Map([['history', JSON.stringify(['Earlier test message'])]]);
  runInNewContext(script, {
    document: {
      querySelector: (selector) => elements.get(selector) ?? null,
      createElement: () => makeElement(),
    },
    localStorage: {
      getItem: (key) => values.get(key) ?? null,
      setItem: (key, value) => values.set(key, value),
    },
    crypto: { randomUUID: () => 'fixture-session' },
    window: {},
    navigator: {},
  });
  return elements;
}

test('desktop initializes when optional upload and sidebar controls are absent', () => {
  const elements = startDesktop();
  assert.equal(typeof elements.get('#loginform').submit, 'function');
  assert.equal(typeof elements.get('#newchat').onclick, 'function');
  assert.equal(elements.get('#mic').style.display, 'none');
});

test('desktop rehydrates local history with no sidebar markup', () => {
  const elements = startDesktop();
  assert.equal(elements.get('#historylist').children[0].textContent, 'Earlier test message');
  assert.equal(elements.get('#history').open, true);
});
