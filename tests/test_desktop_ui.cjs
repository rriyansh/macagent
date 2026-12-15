const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { runInNewContext } = require('node:vm');

const web = join(__dirname, '../web');
const html = readFileSync(join(web, 'index.html'), 'utf8');
const script = readFileSync(join(web, 'app.js'), 'utf8');

function startDesktop({ fetch } = {}) {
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
    fetch,
    TextDecoder,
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


function desktopComposer(fetch) {
  const elements = startDesktop({ fetch });
  const input = elements.get('#input');
  const composer = elements.get('#composer');
  let requests = 0;
  composer.requestSubmit = () => {
    requests++;
    composer.submit({ preventDefault() {} });
  };
  return {
    input,
    composer,
    send: elements.get('#send'),
    requests: () => requests,
    press(key, options = {}) {
      const event = { key, ...options, preventDefault() { this.prevented = true; } };
      input.keydown(event);
      return !!event.prevented;
    },
  };
}

test('desktop Enter respects text composition, Safari fallback, and Shift+Enter', () => {
  const ui = desktopComposer(() => Promise.resolve({ body: { getReader: () => ({ read: async () => ({ done: true }) }) } }));
  ui.input.value = 'Fixture draft';
  assert.equal(ui.press('Enter', { isComposing: true }), false);
  assert.equal(ui.press('Enter', { keyCode: 229 }), false);
  assert.equal(ui.press('Enter', { shiftKey: true }), false);
  assert.equal(ui.requests(), 0);
  assert.equal(ui.input.value, 'Fixture draft');

  assert.equal(ui.press('Enter'), true);
  assert.equal(ui.requests(), 1);
  assert.equal(ui.input.value, '');
});

test('desktop keeps a second draft while the previous response is streaming', async () => {
  let finish;
  const chatRequests = [];
  const ui = desktopComposer((path, options) => {
    assert.equal(path, '/api/chat');
    chatRequests.push(JSON.parse(options.body).message);
    return Promise.resolve({ body: { getReader: () => ({
      read: () => new Promise(resolve => { finish = () => resolve({ done: true }); }),
    }) } });
  });

  ui.input.value = 'First fixture message';
  ui.press('Enter');
  assert.equal(ui.send.disabled, true);
  ui.input.value = 'Second fixture draft';
  ui.press('Enter');
  ui.composer.requestSubmit(); // Native submit path also needs a busy guard.
  assert.equal(ui.input.value, 'Second fixture draft');
  assert.deepEqual(chatRequests, ['First fixture message']);

  await new Promise(resolve => setImmediate(resolve));
  finish();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(ui.send.disabled, false);
  ui.press('Enter');
  assert.equal(ui.input.value, '');
  assert.deepEqual(chatRequests, ['First fixture message', 'Second fixture draft']);
});
