(() => {
  const $ = (s) => document.querySelector(s);
  const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36));
  const S = {
    token: localStorage.getItem('token') || '',
    sid: localStorage.getItem('sid') || uid(),
    history: [], pending: 0, active: null, reviewRun: null, connected: false, checking: false, resetting: false,
  };
  localStorage.setItem('sid', S.sid);

  const esc = (t) => String(t ?? '').replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
  const fmt = (t) => esc(t)
    .replace(/```(?:\w+)?\n?([\s\S]*?)```/g, (_, c) => '<pre>' + c + '</pre>')
    .replace(/`([^`\n]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>')
    .replace(/\n/g, '<br>');
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const log = $('#log');
  const input = $('#input');
  const timeline = $('#timeline');
  const composer = $('#composer');
  const scroll = () => {
    const viewport = $('.conversation-scroll');
    if (viewport) viewport.scrollTop = viewport.scrollHeight;
  };
  const resize = () => { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 120) + 'px'; };
  const setStatus = (text, tone = '') => { $('#status').textContent = text; $('#dot').className = 'dot ' + tone; };
  function updateControls() {
    $('#send').disabled = !S.connected || Boolean(S.active) || S.resetting || S.pending > 0;
    $('#newchat').disabled = !S.connected || Boolean(S.active) || S.resetting || S.pending > 0;
    $('#checkModel').disabled = !S.connected || Boolean(S.active) || S.checking;
    const stoppable = S.active || S.reviewRun;
    $('#stop').classList.toggle('hidden', !stoppable);
    $('#stop').disabled = !S.connected || !stoppable?.accepted || stoppable.stopping || stoppable.terminal && !S.reviewRun;
  }
  function setConnection(connected, text) {
    S.connected = connected;
    $('#connDot').className = 'dot ' + (connected ? 'ok' : 'bad');
    $('#connText').textContent = text;
    updateControls();
  }
  function addEvent(text, kind = '') {
    const item = el('li', '', text);
    item.setAttribute('data-kind', kind);
    timeline.append(item);
    if (timeline.children.length > 40) timeline.firstElementChild.remove();
    $('#timelineEmpty').classList.add('hidden');
  }
  function clearTimeline() {
    timeline.replaceChildren();
    $('#timelineEmpty').classList.remove('hidden');
  }
  function bubble(kind, html) {
    const b = el('div', 'msg ' + kind);
    if (html) b.innerHTML = html;
    log.append(b);
    scroll();
    return b;
  }
  function putDraft(text, { append = false } = {}) {
    const current = input.value || '';
    if (append && current.trim()) text = current.trimEnd() + '\n' + text;
    input.value = text.slice(0, 4000);
    resize();
    input.focus();
  }
  function renderHistory() {
    const list = $('#historylist');
    list.replaceChildren();
    S.history.forEach((command) => {
      const shortened = command.length > 60 ? command.slice(0, 60) + '…' : command;
      const b = el('button', '', shortened);
      b.type = 'button';
      b.onclick = () => putDraft(command, { append: Boolean((input.value || '').trim()) });
      list.append(b);
    });
    $('#historyEmpty').classList.toggle('hidden', S.history.length > 0);
    $('#history').open = S.history.length > 0;
  }
  function addHistory(text) {
    S.history = [text, ...S.history.filter(x => x !== text)].slice(0, 50);
    localStorage.setItem('history', JSON.stringify(S.history));
    renderHistory();
  }
  function showLogin(msg) {
    $('#loginmsg').textContent = msg || '';
    $('#login').classList.remove('hidden');
    setConnection(false, 'Not connected');
    $('#model').textContent = 'Not connected';
    $('#modelDetail').textContent = 'Connect to check model availability.';
  }
  async function api(path, opts = {}) {
    const r = await fetch(path, { ...opts, headers: { ...(opts.headers || {}), Authorization: 'Bearer ' + S.token } });
    if (r.status === 401) { showLogin('Check your access token.'); throw new Error('unauthorized'); }
    if (r.status === 429) throw new Error('Too many requests. Try again in a minute.');
    if (!r.ok) throw new Error('Request returned HTTP ' + r.status);
    return r;
  }
  async function connect() {
    if (!S.token) return showLogin();
    if (S.checking) return;
    S.checking = true;
    updateControls();
    $('#modelDetail').textContent = 'Checking…';
    try {
      const j = await (await api('/api/ping')).json();
      if (j.ok !== true) throw new Error('Invalid connection response');
      $('#login').classList.add('hidden');
      $('#model').textContent = j.model || 'Ollama';
      $('#modelDetail').textContent = j.model_ready ? 'Ready on your Mac' : 'Not ready in Ollama';
      setConnection(true, 'Mac connected');
    } catch (e) {
      if (e.message !== 'unauthorized') {
        if (!S.connected) showLogin('Could not connect: ' + e.message);
        else $('#modelDetail').textContent = 'Connection check failed: ' + e.message;
      }
    } finally {
      S.checking = false;
      updateControls();
    }
  }

  let previewUrl = null;
  let previewTrigger = null;
  function closeFile() {
    $('#modal').classList.add('hidden');
    $('#modalbody').replaceChildren();
    $('#save').onclick = null;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    previewTrigger?.focus();
    previewTrigger = null;
  }
  async function openFile(path, trigger) {
    try {
      const blob = await (await api('/api/file?path=' + encodeURIComponent(path))).blob();
      const name = path.split('/').pop();
      const textPreview = (blob.type || '').startsWith('image/') || blob.type === 'application/pdf' ? null : (await blob.slice(0, 20000).text());
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      const url = previewUrl = URL.createObjectURL(blob);
      previewTrigger = trigger;
      $('#previewTitle').textContent = name;
      const body = $('#modalbody');
      body.replaceChildren();
      if ((blob.type || '').startsWith('image/')) {
        const img = el('img'); img.src = url; img.alt = name; body.append(img);
      } else if (blob.type === 'application/pdf') {
        const frame = el('iframe'); frame.src = url; frame.title = name; body.append(frame);
      } else {
        body.append(el('pre', '', textPreview));
      }
      $('#save').onclick = async () => {
        const file = new File([blob], name, { type: blob.type });
        if (navigator.canShare && navigator.canShare({ files: [file] })) await navigator.share({ files: [file] }).catch(() => {});
        else { const link = el('a'); link.href = url; link.download = name; link.click(); }
      };
      $('#modal').classList.remove('hidden');
      $('#close').focus();
    } catch (e) {
      setStatus('Could not open file', 'bad');
    }
  }

  function confirmCard(parent, ev, run) {
    const card = el('div', 'confirm');
    card.append(el('h3', '', 'Review before running'), el('p', '', ev.text));
    if (Object.keys(ev.args || {}).length) card.append(el('pre', '', JSON.stringify(ev.args, null, 2)));
    const row = el('div', 'row');
    const feedback = el('p');
    feedback.setAttribute('role', 'status');
    const yes = el('button', '', 'Approve');
    const no = el('button', 'ghost', 'Deny');
    yes.type = no.type = 'button';
    S.pending++;
    S.reviewRun = run;
    let settled = false;
    const settle = () => {
      if (settled) return;
      settled = true;
      row.remove();
      S.pending--;
      run.revokeReviews.delete(revoke);
      if (!S.pending) S.reviewRun = null;
      updateControls();
    };
    const revoke = () => {
      if (!yes.disabled) feedback.textContent = 'Unapproved request cancelled.';
      settle();
    };
    run.revokeReviews.add(revoke);
    updateControls();
    const done = async (approve) => {
      if (yes.disabled || settled || run.stopping) return;
      yes.disabled = no.disabled = true;
      feedback.textContent = approve ? 'Sending approval…' : 'Sending denial…';
      try {
        const r = await api('/api/confirm', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: ev.id, approve }) });
        const data = await r.json();
        if (typeof data.message !== 'string') throw new Error('Invalid confirmation response');
        feedback.textContent = data.message;
        settle();
        addEvent('Review response received');
        if (!S.active && !run.stopping) setStatus(S.pending ? 'Needs your approval' : 'Review finished', S.pending ? '' : 'ok');
      } catch (e) {
        feedback.textContent = 'Review result not received. It may already have been handled; check your Mac before trying again.';
        yes.disabled = no.disabled = false;
      }
    };
    yes.onclick = () => done(true);
    no.onclick = () => done(false);
    row.append(yes, no);
    card.append(row, feedback);
    parent.append(card);
  }

  async function receiveEvents(stream, onEvent) {
    const reader = stream.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    const decodeFrames = () => {
      let end;
      while ((end = /\r?\n\r?\n/.exec(buffer))) {
        const lines = buffer.slice(0, end.index).split(/\r?\n/);
        buffer = buffer.slice(end.index + end[0].length);
        const data = lines.filter(l => l.startsWith('data:')).map(l => l.slice(5).replace(/^ /, '')).join('\n');
        if (data) onEvent(JSON.parse(data));
      }
      if (buffer.length > 1_000_000) throw new Error('Response frame was too large');
    };
    for (;;) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      decodeFrames();
      if (done) break;
    }
  }

  async function send(text) {
    text = text.trim();
    if (!text || S.active || !S.connected || S.resetting || S.pending > 0) return;
    const run = { id: uid(), session: S.sid, accepted: false, terminal: false, failed: false,
      stopping: false, stopped: false, revokeReviews: new Set() };
    S.active = run;
    updateControls();
    clearTimeline();
    setStatus('Starting task');
    $('#welcome').classList.add('hidden');
    bubble('user', fmt(text));
    const answer = bubble('bot');
    const steps = el('div', 'steps');
    const body = el('div', 'body');
    answer.append(steps, body);
    let raw = '';
    let current = null;
    const handle = (ev) => {
      switch (ev.type) {
        case 'task_accepted':
          run.accepted = ev.task_id === run.id;
          updateControls();
          break;
        case 'task_stopped':
          if (ev.task_id === run.id) finishStop(run);
          break;
        case 'run_started': addEvent('Task started'); break;
        case 'status': if (!run.stopping) setStatus(ev.text || 'Working'); break;
        case 'model_turn': addEvent('Model turn ' + ev.turn); break;
        case 'tool': {
          const detail = el('details', 'step');
          const label = ev.label || ev.name || 'Tool';
          const heading = el('summary', '', label);
          const payload = el('pre', '', JSON.stringify(ev.args || {}, null, 2));
          detail.append(heading, payload);
          steps.append(detail);
          current = { detail, heading, payload, label };
          addEvent('Tool: ' + label);
          break;
        }
        case 'result':
          if (current) {
            current.detail.classList.add(ev.ok ? 'ok' : 'err');
            current.heading.textContent = current.label + (ev.ok ? ' · done' : ' · not completed');
            current.payload.append(el('span', '', '\n' + (ev.text || '')));
            current = null;
          }
          break;
        case 'tool_result':
          addEvent(ev.name + ': ' + ev.status, ev.status === 'succeeded' ? 'success' : ev.status === 'awaiting approval' ? '' : 'error');
          break;
        case 'token': raw += ev.text || ''; body.innerHTML = fmt(raw); break;
        case 'confirm':
          confirmCard(answer, ev, run);
          addEvent('Action needs your approval');
          setStatus('Needs your approval');
          break;
        case 'final': {
          run.terminal = true;
          body.innerHTML = fmt(ev.text || raw);
          if (Array.isArray(ev.files) && ev.files.length) {
            const row = el('div', 'files');
            ev.files.forEach((path) => {
              if (typeof path !== 'string') return;
              const b = el('button', '', path.split('/').pop());
              b.type = 'button';
              b.onclick = () => openFile(path, b);
              row.append(b);
            });
            answer.append(row);
          }
          break;
        }
        case 'error':
          run.failed = run.terminal = true;
          answer.classList.add('err');
          body.textContent = ev.text || 'The task failed.';
          break;
        default: break;
      }
      scroll();
    };
    try {
      const r = await api('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message: text, session_id: run.session, task_id: run.id }) });
      if (!r.body) throw new Error('Stream unavailable');
      await receiveEvents(r.body, handle);
      if (run.stopped) return;
      if (!run.terminal) throw new Error('The stream ended before the task reported a result.');
      if (!run.failed && !S.pending) {
        addHistory(text);
        addEvent('Task completed', 'success');
        setStatus('Complete', 'ok');
      } else if (run.failed) {
        addEvent('Task failed', 'error');
        setStatus('Task failed', 'bad');
      } else {
        setStatus('Needs your approval');
      }
    } catch (error) {
      answer.classList.add('err');
      body.textContent = 'Task interrupted: ' + error.message;
      setStatus('Task interrupted', 'bad');
      addEvent('No completed result received', 'error');
    } finally {
      S.active = null;
      updateControls();
    }
  }

  [
    ['Check battery', 'What is my battery percentage?'],
    ['Explore workspace', 'List the files in my workspace.'],
    ['Summarize a file', 'Summarize this file in my workspace: '],
    ['Plan a task', 'Suggest a plan for this task without making changes: '],
  ].forEach(([label, text]) => {
    const b = el('button', '', label);
    b.type = 'button';
    const arrow = el('span', 'starter-arrow');
    arrow.setAttribute('aria-hidden', 'true');
    b.append(arrow);
    b.onclick = () => putDraft(text, { append: Boolean((input.value || '').trim()) });
    $('#chips').append(b);
  });

  input.addEventListener('input', resize);
  input.addEventListener('keydown', (e) => {
    // WebKit may report the confirming Enter after composition ends.
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing || e.keyCode === 229) return;
    e.preventDefault();
    if (!$('#send').disabled) composer.requestSubmit();
  });
  composer.addEventListener('submit', (e) => {
    e.preventDefault();
    const text = (input.value || '').trim();
    if ($('#send').disabled || !text) return;
    input.value = '';
    resize();
    void send(text);
  });
  function finishStop(run) {
    if (run.stopped) return;
    run.stopped = run.terminal = true;
    for (const revoke of run.revokeReviews) revoke();
    setStatus('Task stopped');
    addEvent('No new work will start. Already-dispatched actions may still finish.');
    updateControls();
  }
  $('#stop').onclick = async () => {
    const run = S.active || S.reviewRun;
    if (!run || $('#stop').disabled) return;
    run.stopping = true;
    setStatus('Requesting stop');
    updateControls();
    try {
      const r = await api('/api/chat/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: run.session, task_id: run.id }) });
      const { status } = await r.json();
      if (status === 'stopped') finishStop(run);
      else if (status === 'stop_requested') {
        for (const revoke of run.revokeReviews) revoke();
        if (!run.stopped) setStatus('Stopping at the next safe boundary');
      } else {
        throw new Error('Invalid stop response');
      }
    } catch (error) {
      run.stopping = false;
      if (!run.stopped && (!run.terminal || S.reviewRun === run)) {
        setStatus('Stop not confirmed; try again', 'bad');
        addEvent('The server did not confirm the stop request.', 'error');
      }
    } finally {
      updateControls();
    }
  };
  $('#checkModel').onclick = () => connect();

  function initVoice() {
    const mic = $('#mic');
    const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    const feedback = $('#voiceFeedback');
    if (!Speech || typeof Speech.available !== 'function' || !('processLocally' in Speech.prototype)) {
      mic.style.display = 'none';
      return;
    }
    let recognition;
    const say = (message) => {
      feedback.textContent = message;
      feedback.classList.toggle('hidden', !message);
    };
    const notListening = () => {
      recognition = null;
      mic.classList.remove('listening');
      mic.setAttribute('aria-pressed', 'false');
    };
    mic.onclick = async () => {
      if (recognition) { recognition.stop(); return; }
      mic.disabled = true;
      try {
        const lang = navigator.language || 'en-US';
        if (await Speech.available({ langs: [lang], processLocally: true }) !== 'available') {
          say('On-device dictation needs an installed browser language pack.');
          return;
        }
        recognition = new Speech();
        recognition.lang = lang;
        recognition.processLocally = true;
        recognition.onresult = (event) => {
          putDraft(event.results[0][0].transcript, { append: true });
          say('Review the draft, then send when ready.');
        };
        recognition.onerror = () => { notListening(); say('On-device dictation could not complete.'); };
        recognition.onend = notListening;
        recognition.start();
        mic.classList.add('listening');
        mic.setAttribute('aria-pressed', 'true');
        say('Listening on this device…');
      } catch (error) {
        notListening();
        say('On-device dictation is unavailable here.');
      } finally {
        mic.disabled = false;
      }
    };
  }

  $('#loginform').addEventListener('submit', (e) => {
    e.preventDefault();
    if (S.checking) return;
    S.token = $('#token').value.trim();
    $('#token').value = '';
    localStorage.setItem('token', S.token);
    void connect();
  });
  $('#close').onclick = closeFile;
  $('#modal').addEventListener('keydown', e => {
    if (e.key === 'Escape') closeFile();
    else if (e.key === 'Tab') {
      const first = $('#save');
      const last = $('#close');
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });
  $('#newchat').onclick = async () => {
    if ($('#newchat').disabled) return;
    S.resetting = true;
    updateControls();
    try {
      await api('/api/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: S.sid }) });
      S.sid = uid();
      localStorage.setItem('sid', S.sid);
      log.replaceChildren();
      clearTimeline();
      $('#welcome').classList.remove('hidden');
      setStatus('Idle');
      input.focus();
    } catch (error) {
      setStatus('Could not start a new session', 'bad');
    } finally {
      S.resetting = false;
      updateControls();
    }
  };

  initVoice();
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
  try {
    const saved = JSON.parse(localStorage.getItem('history') || '[]');
    if (Array.isArray(saved)) S.history = saved.filter(t => typeof t === 'string').slice(0, 50);
  } catch (_) { /* use an empty history */ }
  renderHistory();
  updateControls();
  void connect();
})();
