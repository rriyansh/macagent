'use strict';

const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {initialState, transition} = require('../web/practice/practice.js');
const act = (state, type, fields = {}) => transition(state, {type, ...fields});

test('requires a preview and an explicit approval before applying a fake change', () => {
  const start = initialState();
  assert.equal(act(start, 'approve'), start);
  assert.equal(act(start, 'complete', {run: 0}), start);
  const preview = act(start, 'preview');
  assert.equal(preview.phase, 'preview');
  assert.deepEqual(preview.values, start.values);
  const running = act(preview, 'approve');
  assert.equal(running.phase, 'running');
  assert.deepEqual(running.values, start.values);
  assert.equal(act(running, 'select', {task: 'priority'}), running);
  assert.equal(act(running, 'approve'), running);
  const done = act(running, 'complete', {run: running.run});
  assert.deepEqual(done.values, {...start.values, note: 'Ready for review'});
  assert.equal(act(done, 'preview'), done);
});

test('denial and cancellation preserve mock state; stale callbacks cannot apply a later run', () => {
  const start = initialState();
  const preview = act(start, 'preview');
  const denied = act(preview, 'deny');
  assert.equal(denied.phase, 'denied');
  assert.deepEqual(denied.values, start.values);
  assert.equal(act(denied, 'approve'), denied);
  const a = act(preview, 'approve');
  const stopped = act(a, 'stop');
  assert.equal(stopped.phase, 'stopped');
  assert.deepEqual(stopped.values, start.values);
  assert.equal(act(stopped, 'complete', {run: a.run}), stopped);
  const reset = act(stopped, 'reset');
  const b = act(act(act(reset, 'select', {task: 'priority'}), 'preview'), 'approve');
  assert.equal(act(b, 'complete', {run: a.run}), b);
  assert.deepEqual(act(b, 'complete', {run: b.run}).values, {...start.values, priority: 'High'});
});

test('only built-in tasks are accepted and the page blocks external actions', () => {
  const start = initialState();
  for (const task of ['__proto__', 'constructor', 'https://example.org', undefined]) {
    assert.equal(act(start, 'select', {task}), start);
  }
  const html = fs.readFileSync(path.join(__dirname, '../web/practice/index.html'), 'utf8');
  const js = fs.readFileSync(path.join(__dirname, '../web/practice/practice.js'), 'utf8');
  assert.match(html, /connect-src 'none'/);
  assert.match(html, /form-action 'none'/);
  assert.match(html, /role="status"/);
  assert.doesNotMatch(html, /(?:src|href)="(?:https?:|\/\/)/);
  assert.doesNotMatch(js, /\b(?:fetch|XMLHttpRequest|WebSocket|localStorage|getUserMedia|webkit|eval)\b/);
});
