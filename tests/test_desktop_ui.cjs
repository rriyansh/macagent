const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { runInNewContext } = require('node:vm');

const web = join(__dirname, '../web');
const html = readFileSync(join(web, 'index.html'), 'utf8');
const script = readFileSync(join(web, 'app.js'), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));
const event = (event) => 'data: ' + JSON.stringify(event) + '\n\n';
const encode = text => new TextEncoder().encode(text);
const fixture = (parts) => ({
  ok: true,
  body: { getReader: () => ({ read: async () => parts.length
    ? { value: encode(parts.shift()), done: false }
    : { done: true } }) },
});

function startDesktop(options = {}) {
  const requests = [];
  const values = new Map([['history', JSON.stringify(['Earlier test message'])]]);
  if (options.connected) values.set('token', 'fixture-token');
  function element(tag = 'div') {
    const classes = new Set();
    return {
      tag, children: [], style: {}, attrs: {}, textContent: '', value: '', focused: false,
      classList: {
        add: c => classes.add(c),
        remove: c => classes.delete(c),
        toggle(c, state) { if (state) classes.add(c); else classes.delete(c); },
        contains: c => classes.has(c),
      },
      replaceChildren() { this.children = []; },
      append(...children) {
        for (const child of children) child.parent = this;
        this.children.push(...children);
      },
      remove() {
        if (this.parent) this.parent.children = this.parent.children.filter(c => c !== this);
      },
      focus() { this.focused = true; },
      setAttribute(name, value) { this.attrs[name] = value; },
      removeAttribute(name) { delete this.attrs[name]; delete this[name]; },
      addEventListener(name, cb) { this[name] = cb; },
    };
  }
  const elements = new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(([, id]) => ['#' + id, element()]));
  const lifecycle = {};
  function listen(name, callback) {
    const previous = lifecycle[name];
    lifecycle[name] = (...args) => { previous?.(...args); callback(...args); };
  }
  const doc = { querySelector: s => elements.get(s) ?? null, createElement: element,
    hidden: false, addEventListener: listen };
  runInNewContext(script, {
    document: doc,
    localStorage: { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) },
    crypto: { randomUUID: () => 'fixture-session' },
    navigator: { language: 'en-IN', mediaDevices: options.media },
    window: { addEventListener: listen, ...options.window },
    TextDecoder, AbortController, setTimeout, clearTimeout,
    fetch: async (path, opts) => {
      requests.push([path, opts]);
      if (path === '/api/ping') return { ok: true, json: async () => ({ ok: true, model: 'fixture', model_ready: true, skydive_preview: options.skydive === true }) };
      if (path.startsWith('/api/desktop/preview?')) return options.preview?.(opts);
      if (path === '/api/confirm') return { ok: true, json: async () => ({ message: 'Fixture review receipt' }) };
      if (path === '/api/reset') return { ok: true };
      if (path === '/api/chat/stop') return options.stop?.(opts) ?? { ok: true, json: async () => ({ status: 'stopped' }) };
      if (path === '/api/chat') return options.chat?.(opts) ?? fixture([event({ type: 'final', text: 'Fixture answer' })]);
      throw new Error('Unexpected path: ' + path);
    },
  });
  const get = id => elements.get('#' + id);
  const input = get('input');
  const composer = get('composer');
  composer.requestSubmit = () => composer.submit({ preventDefault() {} });
  return {
    get, requests, input, lifecycle, doc, submit: () => composer.requestSubmit(),
    press(key, options = {}) {
      const e = { key, ...options, preventDefault() { this.prevented = true; } };
      input.keydown(e);
      return !!e.prevented;
    },
    messages: () => requests.filter(r => r[0] === '/api/chat').map(r => JSON.parse(r[1].body).message),
  };
}

test('desktop initializes and keeps unavailable on-device speech hidden', () => {
  const ui = startDesktop();
  assert.equal(typeof ui.get('loginform').submit, 'function');
  assert.equal(typeof ui.get('newchat').onclick, 'function');
  assert.equal(ui.get('mic').style.display, 'none');
  assert.equal(ui.get('send').disabled, true);
});

test('history or starter cards fill a draft without dispatching', async () => {
  const ui = startDesktop({ connected: true });
  await flush();
  assert.equal(ui.get('history').open, true);
  assert.equal(ui.get('modelDetail').textContent, 'Ready on your Mac');
  ui.get('historylist').children[0].onclick();
  assert.equal(ui.input.value, 'Earlier test message');
  ui.get('chips').children[0].onclick();
  assert.equal(ui.input.value, 'Earlier test message\nWhat is my battery percentage?');
  assert.deepEqual(ui.messages(), []);
});

test('desktop Enter respects composition, WebKit fallback, and Shift+Enter', async () => {
  const ui = startDesktop({ connected: true });
  await flush();
  ui.input.value = 'Fixture draft';
  assert.equal(ui.press('Enter', { isComposing: true }), false);
  assert.equal(ui.press('Enter', { keyCode: 229 }), false);
  assert.equal(ui.press('Enter', { shiftKey: true }), false);
  assert.equal(ui.input.value, 'Fixture draft');
  assert.deepEqual(ui.messages(), []);
  assert.equal(ui.press('Enter'), true);
  assert.equal(ui.input.value, '');
  assert.deepEqual(ui.messages(), ['Fixture draft']);
});

test('desktop preserves the next draft while streaming and parses split frames', async () => {
  let finish;
  let index = 0;
  const ui = startDesktop({
    connected: true,
    chat: () => ({
      ok: true,
      body: { getReader: () => ({ read: () => {
        if (index++ === 0) return Promise.resolve({ value: encode('data: {"type":"run_'), done: false });
        if (index === 2) return new Promise(resolve => { finish = resolve; });
        return Promise.resolve({ done: true });
      } }) },
    }),
  });
  await flush();
  ui.input.value = 'First';
  ui.press('Enter');
  ui.input.value = 'Second';
  ui.press('Enter');
  ui.submit();
  assert.equal(ui.get('send').disabled, true);
  assert.equal(ui.input.value, 'Second');
  assert.deepEqual(ui.messages(), ['First']);
  await flush();
  finish({ value: encode('started"}\r\n\r\n' + event({ type: 'final', text: 'Done' })), done: false });
  await flush();
  assert.equal(ui.get('send').disabled, false);
  assert.equal(ui.input.value, 'Second');
  assert.equal(ui.get('status').textContent, 'Complete');
  assert.deepEqual(ui.get('timeline').children.map(el => el.textContent), ['Task started', 'Task completed']);
});

test('a proposal waits for a separate review and sends exactly one decision', async () => {
  const ui = startDesktop({ connected: true, chat: () => fixture([
    event({ type: 'confirm', id: 'one-time', text: 'Write fixture.txt', args: { path: 'fixture.txt' } }),
    event({ type: 'final', text: 'Review needed' }),
  ]) });
  await flush();
  ui.input.value = 'Write a file';
  ui.submit();
  await flush();
  assert.equal(ui.get('status').textContent, 'Needs your approval');
  assert.equal(ui.get('newchat').disabled, true);
  assert.equal(ui.get('send').disabled, true);
  assert.equal(ui.requests.filter(r => r[0] === '/api/confirm').length, 0);
  const card = ui.get('log').children[1].children[2];
  const no = card.children[3].children[1];
  await Promise.all([no.onclick(), no.onclick()]);
  const confirms = ui.requests.filter(r => r[0] === '/api/confirm');
  assert.equal(confirms.length, 1);
  assert.deepEqual(JSON.parse(confirms[0][1].body), { id: 'one-time', approve: false });
  assert.equal(ui.get('status').textContent, 'Review finished');
  assert.equal(ui.get('newchat').disabled, false);
});

test('stopping waits for the matching task receipt and preserves the next draft', async () => {
  let resolveStream;
  let active;
  const ui = startDesktop({ connected: true,
    chat: ({ body }) => {
      active = JSON.parse(body);
      let first = true;
      return { ok: true, body: { getReader: () => ({ read: () => {
        if (first) {
          first = false;
          return Promise.resolve({ value: encode(event({ type: 'task_accepted', task_id: active.task_id })), done: false });
        }
        if (resolveStream) return Promise.resolve({ done: true });
        return new Promise(resolve => { resolveStream = resolve; });
      } }) } };
    },
    stop: ({ body }) => {
      assert.deepEqual(JSON.parse(body), { session_id: active.session_id, task_id: active.task_id });
      return { ok: true, json: async () => ({ status: 'stop_requested' }) };
    },
  });
  await flush();
  ui.input.value = 'Fixture task';
  ui.submit();
  await flush();
  ui.input.value = 'Next draft';
  await ui.get('stop').onclick();
  assert.equal(ui.get('status').textContent, 'Stopping at the next safe boundary');
  assert.equal(ui.get('send').disabled, true);
  resolveStream({ value: encode(event({ type: 'task_stopped', task_id: active.task_id })), done: false });
  await flush();
  assert.equal(ui.get('status').textContent, 'Task stopped');
  assert.match(ui.get('timeline').children[0].textContent, /Already-dispatched actions may still finish/);
  assert.equal(ui.input.value, 'Next draft');
  assert.equal(ui.get('send').disabled, false);
});

test('stop stays available for a finished stream with unapproved proposals', async () => {
  const ui = startDesktop({ connected: true, chat: ({ body }) => fixture([
    event({ type: 'task_accepted', task_id: JSON.parse(body).task_id }),
    event({ type: 'confirm', id: 'one-time', text: 'Write fixture.txt' }),
    event({ type: 'final', text: 'Review needed' }),
  ]) });
  await flush();
  ui.input.value = 'Review task';
  ui.submit();
  await flush();
  assert.equal(ui.get('stop').disabled, false);
  await ui.get('stop').onclick();
  assert.equal(ui.get('status').textContent, 'Task stopped');
  assert.equal(ui.get('send').disabled, false);
  assert.equal(ui.requests.filter(r => r[0] === '/api/confirm').length, 0);
});

test('a stream ending without a terminal result does not enter recent commands', async () => {
  const ui = startDesktop({ connected: true, chat: () => fixture([event({ type: 'token', text: 'Partial…' })]) });
  await flush();
  ui.input.value = 'Interrupted';
  ui.submit();
  await flush();
  assert.equal(ui.get('status').textContent, 'Task interrupted');
  assert.notEqual(ui.get('historylist').children[0].textContent, 'Interrupted');
});


test('dictation requests local speech and appends a draft instead of sending', async () => {
  let instance, availability;
  class SpeechRecognition {
    static async available(options) { availability = options; return 'available'; }
    get processLocally() { return this.local; }
    set processLocally(value) { this.local = value; }
    start() { instance = this; }
    stop() { this.onend(); }
  }
  const ui = startDesktop({ connected: true, window: { SpeechRecognition } });
  await flush();
  ui.input.value = 'Existing task';
  await ui.get('mic').onclick();
  assert.equal(availability.processLocally, true);
  assert.equal(availability.langs[0], 'en-IN');
  assert.equal(instance.processLocally, true);
  instance.onresult({ resultIndex: 0, results: [Object.assign([{ transcript: 'Voice draft' }], { isFinal: true })] });
  instance.onend();
  assert.equal(ui.input.value, 'Existing task\nVoice draft');
  assert.deepEqual(ui.messages(), []);
  assert.equal(ui.get('mic').attrs['aria-pressed'], 'false');
});

test('screen preview uses only a local video stream and stops on browser unshare and page exit', async () => {
  const clicks = [];
  const track = {
    readyState: 'live', stops: 0,
    addEventListener(name, cb) { this[name] = cb; },
    stop() { this.stops++; },
  };
  const stream = { getTracks: () => [track], getVideoTracks: () => [track], getAudioTracks: () => [] };
  const ui = startDesktop({ media: { getDisplayMedia: async options => { clicks.push(options); return stream; } } });
  const requestCount = ui.requests.length;
  const button = ui.get('screenShare');
  await button.onclick();
  assert.equal(clicks.length, 1);
  assert.equal(clicks[0].audio, false);
  assert.equal(clicks[0].video, true);
  assert.equal(ui.get('screenVideo').srcObject, stream);
  track.ended();
  assert.equal(track.stops, 1);
  assert.equal(ui.get('screenVideo').srcObject, null);
  await button.onclick();
  ui.lifecycle.pagehide();
  assert.equal(track.stops, 2);
  assert.equal(ui.get('screenVideo').srcObject, null);
  assert.equal(ui.requests.length, requestCount);
});

test('closing while the picker is open disposes late media and dismissal can be retried', async () => {
  let complete;
  const ui = startDesktop({ media: { getDisplayMedia: () => new Promise((resolve, reject) => { complete = { resolve, reject }; }) } });
  const button = ui.get('screenShare');
  const inFlight = button.onclick();
  ui.lifecycle.pagehide();
  let stops = 0;
  complete.resolve({ getTracks: () => [{ stop: () => stops++ }] });
  await inFlight;
  assert.equal(stops, 1);
  assert.equal(ui.get('screenVideo').srcObject, null);
  const retry = button.onclick();
  complete.reject(new Error('denied'));
  await retry;
  assert.match(ui.get('screenStatus').textContent, /No screen shared/);
  assert.equal(button.disabled, false);
});

test('local dictation shows interim text, appends each final once, never sends and ignores stale callbacks', async () => {
  let rec;
  class Speech {
    get processLocally() { return this.local; }
    set processLocally(value) { this.local = value; }
    constructor() { rec = this; }
    static async available(options) {
      assert.equal(options.langs[0], 'hi-IN');
      assert.equal(options.processLocally, true);
      return 'available';
    }
    start() { assert.equal(this.local, true); }
    abort() { this.aborted = true; }
  }
  const ui = startDesktop({ window: { SpeechRecognition: Speech } });
  ui.get('voiceLanguage').value = 'hi-IN';
  const mic = ui.get('mic');
  await mic.onclick();
  const p = (text, isFinal) => Object.assign([{ transcript: text }], { isFinal });
  rec.onresult({ resultIndex: 0, results: [p('Sample', false)] });
  assert.match(ui.get('voiceFeedback').textContent, /Hearing: Sample/);
  assert.equal(ui.input.value, '');
  rec.onresult({ resultIndex: 0, results: [p('Read my note', true)] });
  rec.onresult({ resultIndex: 0, results: [p('Read my note', true), p('Summarize', true)] });
  assert.equal(ui.input.value, 'Read my note\nSummarize');
  ui.doc.hidden = true;
  ui.lifecycle.visibilitychange();
  assert.equal(rec.aborted, true);
  rec.onresult({ resultIndex: 2, results: [p('Read my note', true), p('Summarize', true), p('late', true)] });
  assert.equal(ui.input.value, 'Read my note\nSummarize');
  assert.deepEqual(ui.messages(), []);
});

test('Skydive preview starts hidden, and flag off makes zero preview requests', async () => {
  const ui = startDesktop({ connected: true });
  await flush();
  assert.equal(ui.get('skydivePreview').classList.contains('hidden'), true);
  ui.get('skydiveTarget').value = 'ai.openskydive.fixture';
  ui.get('skydiveStart').onclick();
  assert.equal(ui.requests.filter(r => r[0].startsWith('/api/desktop/preview?')).length, 0);
});

test('Skydive preview surfaces exact-window source refusal without fallback', async () => {
  const ui = startDesktop({ connected: true, skydive: true, preview: () => ({
    ok: false, status: 503, json: async () => ({ detail: 'frame_capture_blocked' }),
  }) });
  await flush();
  assert.equal(ui.get('skydivePreview').classList.contains('hidden'), false);
  assert.equal(ui.requests.filter(r => r[0].startsWith('/api/desktop/preview?')).length, 0);
  ui.get('skydiveTarget').value = 'ai.openskydive.fixture';
  ui.get('skydiveStart').onclick();
  await flush();
  assert.equal(ui.get('skydiveStatus').textContent, 'No verified exact-window source is available.');
  assert.equal(ui.get('skydiveFrame').src, undefined);
});

test('Skydive preview renders only the selected mock frame and clears it on stop', async () => {
  let signal, finish;
  const image = '/9hGaXh0dXJl/9k=';
  const ui = startDesktop({ connected: true, skydive: true, preview: (opts) => {
    signal = opts.signal;
    let calls = 0;
    return { ok: true, body: { getReader: () => ({
      read: async () => calls++ === 0
        ? { value: encode('event: frame\ndata: ' + JSON.stringify({
          backend: 'skydive', target: 'ai.openskydive.fixture', fps: 2, data: image,
        }) + '\n\n'), done: false }
        : new Promise(resolve => { finish = resolve; }),
      cancel: async () => {},
    }) } };
  } });
  await flush();
  ui.get('skydiveTarget').value = 'ai.openskydive.fixture';
  ui.get('skydiveStart').onclick();
  await flush();
  assert.equal(ui.get('skydiveStatus').textContent, 'FixtureApp · 2 fps');
  assert.equal(ui.get('skydiveFrame').src, 'data:image/jpeg;base64,' + image);
  ui.get('skydiveStop').onclick();
  assert.equal(signal.aborted, true);
  assert.equal(ui.get('skydiveFrame').src, undefined);
  finish({ done: true });
});
