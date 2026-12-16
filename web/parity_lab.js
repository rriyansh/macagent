(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const set = (id, text) => { get(id).textContent = text; };
  const ink = globalThis.ParityOverlay.createOverlay(get('ink'), {enabled:true});
  ink.setRegion({x:.03,y:.04,width:.94,height:.92});
  let frames = 0, ticker, countdown, lastEsc, minimized = false;
  let phase = 'Stopped', voiceMode = false;
  let active = false, paused = false;
  const paintState = () => set('state', phase + (minimized ? ' · minimized' : ''));
  function cancel(message) {
    clearInterval(countdown); countdown = null;
    if (message) set('events', message);
  }
  function stop(reason) {
    active = false; paused = false; lastEsc = undefined;
    clearInterval(ticker); ticker = null; cancel(reason);
    phase = 'Stopped'; paintState();
  }
  function start() {
    if (active) return;
    active = true; paused = false; phase = 'Running'; paintState();
    set('events', 'Mock frames continue while a simulated action is pending.');
    ticker = setInterval(() => { if (!paused) set('frames', String(++frames)); }, 350);
  }
  function escape() {
    if (!active) return;
    const now = performance.now();
    if (lastEsc !== undefined && now - lastEsc <= 1000) stop('Stopped by double Escape (mock).');
    else { lastEsc = now; set('events', 'Escape 1 of 2: second press within one second stops the mock.'); }
  }
  get('stream').onclick = start;
  get('stop').onclick = () => stop('Stopped by button (mock).');
  get('minimize').onclick = () => {
    minimized = !minimized; paintState();
    set('events', minimized ? 'Minimized without stopping; count remains visible.' : 'Mock panel restored.');
  };
  get('escape').onclick = escape;
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !e.repeat) escape(); });
  get('takeover').onclick = () => {
    if (!active) start();
    paused = true; phase = 'Paused for owner input'; paintState();
    cancel('Owner took over. The mock invalidated the pending approval.');
  };
  get('resume').onclick = () => {
    if (!active) return;
    paused = false; phase = 'Running'; paintState();
    set('events','Resumed explicitly. Previously queued approvals do not revive.');
  };
  get('mode').onclick = () => {
    voiceMode = !voiceMode;
    set('mode', voiceMode ? 'Switch to text' : 'Switch to voice');
    set('voice', voiceMode ? 'Input: voice (mock only)' : 'Input: text');
  };
  get('partial').onclick = () => {
    if (!voiceMode) get('mode').click();
    set('voice','Partial (synthetic): “Show me where…” · old proposal invalidated');
    cancel('Simulated voice barge-in cancelled stale planning.');
  };
  get('shapes').onclick = () => {
    ink.clearAll();
    ink.add({kind:'circle',points:[[.12,.30],[.51,.54]],style:{stroke:'#9e4611'}});
    ink.add({kind:'arrow',points:[[.63,.66],[.46,.48]],style:{stroke:'#084da4'}});
    ink.add({kind:'text',points:[[.55,.77]],text:'Search field',style:{background:'#084da4'}});
    get('ink').classList.add('enabled'); set('events', 'Scoped shapes drawn. Hover a shape to dismiss it.');
  };
  get('ink').addEventListener('pointermove', e => { const b=e.target.getBoundingClientRect(); ink.pointer('move', [(e.clientX-b.left)/b.width,(e.clientY-b.top)/b.height]); });
  get('ink').addEventListener('click', e => { const b=e.target.getBoundingClientRect(); ink.pointer('click', [(e.clientX-b.left)/b.width,(e.clientY-b.top)/b.height]); });
  get('clear').onclick = () => {
    ink.clearAll(); get('ink').classList.remove('enabled');
    set('events','Overlay cleared; no shape data saved.');
  };
  get('confirm').onclick = () => {
    if (!active) start();
    if (paused) return;
    cancel(); let remain = 3;
    set('events','Review: ' + remain + ' seconds · no action can fire');
    countdown = setInterval(() => {
      remain--;
      if (remain <= 0) cancel('Review time elapsed. No action dispatched; fresh approval is required.');
      else set('events','Review: ' + remain + ' seconds · no action can fire');
    }, 1000);
  };
  get('cancel').onclick = () => cancel('Review cancelled. Zero actions dispatched.');
  get('usage').onclick = () => {
    if (!active) start();
    paused = true; phase = 'Paused at local usage threshold'; paintState();
    set('meter','Usage: 50% · paused · synthetic, not billing');
  };
  get('permissions').onclick = () => { get('permission-list').hidden = false; };
  get('instructions').addEventListener('input',e => set('preference',
    e.target.value ? 'Instruction staged in this fixture only. Not sent or stored.' : 'No instruction in this isolated fixture.'));
  window.addEventListener('pagehide', () => stop());
})();
