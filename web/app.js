(() => {
  const $ = (s) => document.querySelector(s);
  const uid = () => {
    if (crypto.randomUUID) return crypto.randomUUID();
    const b = new Uint8Array(16);
    crypto.getRandomValues(b);
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('');
    return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
  };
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
  function putDraft(text, { append = false, focus = true } = {}) {
    const current = input.value || '';
    if (append && current.trim()) text = current.trimEnd() + '\n' + text;
    input.value = text.slice(0, 4000);
    resize();
    if (focus) input.focus();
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
    skydivePreview.setEnabled(false);
    $('#model').textContent = 'Not connected';
    $('#modelDetail').textContent = 'Connect to check model availability.';
  }
  async function api(path, opts = {}, allowError = false) {
    const r = await fetch(path, { ...opts, headers: { ...(opts.headers || {}), Authorization: 'Bearer ' + S.token } });
    if (r.status === 401) { showLogin('Check your access token.'); throw new Error('unauthorized'); }
    if (r.status === 429) throw new Error('Too many requests. Try again in a minute.');
    if (!r.ok && !allowError) throw new Error('Request returned HTTP ' + r.status);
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
      skydivePreview.setEnabled(j.skydive_preview === true);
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
      return () => {};
    }

    let active = null;
    let ticket = 0;
    $('#voiceControls').classList.remove('hidden');
    const say = (message) => {
      feedback.textContent = message;
      feedback.classList.toggle('hidden', !message);
    };
    function finish(rec, message, abort = false) {
      if (!rec || rec !== active) return;
      active = null;
      clearTimeout(rec.deadline);
      mic.classList.remove('listening');
      mic.setAttribute('aria-pressed', 'false');
      say(message);
      if (abort) {
        try { rec.device.abort(); } catch (_) { /* Device already stopped. */ }
      }
    }
    function cancelVoice() {
      ticket++;
      mic.disabled = false;
      finish(active, 'Mic off. Finalized text stays in your draft.', true);
    }
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) cancelVoice();
    });
    mic.onclick = async () => {
      if (active) { cancelVoice(); return; }
      if (mic.disabled || document.hidden) return;
      const attempt = ++ticket;
      mic.disabled = true;
      try {
        const lang = $('#voiceLanguage').value || navigator.language || 'en-US';
        const available = await Speech.available({ langs: [lang], processLocally: true });
        if (attempt !== ticket) return;
        if (available !== 'available') {
          say('Install the selected on-device browser language pack first.');
          return;
        }
        const device = new Speech();
        const rec = { device, deadline: null, nextFinal: 0 };
        active = rec;
        device.lang = lang;
        device.processLocally = true;
        device.continuous = true;
        device.interimResults = true;
        // Ignore all callbacks from a stopped/replaced session.
        device.onresult = (event) => {
          if (active !== rec) return;
          for (let i = Math.max(rec.nextFinal, event.resultIndex); i < event.results.length; i++) {
            const result = event.results[i];
            const transcript = result[0]?.transcript?.trim();
            if (!result.isFinal) {
              if (transcript) say('Hearing: ' + transcript.slice(0, 180));
              break;
            }
            rec.nextFinal = i + 1;
            if (transcript) putDraft(transcript, { append: true, focus: false });
            say('Listening on this device. Review the draft before sending.');
          }
        };
        device.onerror = () => finish(rec, 'On-device dictation stopped. Check mic permissions and the language pack.', true);
        device.onend = () => finish(rec, 'Mic off. Review the draft before sending.');
        device.start();
        if (active !== rec) return;
        rec.deadline = setTimeout(() => finish(rec, 'Mic off after 60 seconds. Review the draft before sending.', true), 60000);
        mic.classList.add('listening');
        mic.setAttribute('aria-pressed', 'true');
        say('Listening on this device for up to 60 seconds…');
      } catch (_) {
        if (attempt !== ticket) return;
        finish(active, 'On-device dictation is unavailable here.', true);
        say('On-device dictation is unavailable here.');
      } finally {
        if (attempt === ticket) mic.disabled = false;
      }
    };
    return cancelVoice;
  }

  function initScreenPreview() {
    const button = $('#screenShare');
    const status = $('#screenStatus');
    const video = $('#screenVideo');
    const media = navigator.mediaDevices;
    if (typeof media?.getDisplayMedia !== 'function') {
      status.textContent = 'Screen preview needs a browser that supports screen sharing.';
      return () => {};
    }
    let stream = null;
    let picking = false;
    let attempt = 0;
    let deadline;
    const stop = (message = 'Screen preview is off.') => {
      attempt++;
      picking = false;
      clearTimeout(deadline);
      const oldStream = stream;
      stream = null;
      video.srcObject = null;
      video.classList.add('hidden');
      oldStream?.getTracks().forEach(track => track.stop());
      button.disabled = false;
      button.textContent = 'Choose screen source';
      status.textContent = message;
    };
    button.disabled = false;
    button.onclick = async () => {
      if (stream) { stop(); return; }
      if (picking) return;
      const request = ++attempt;
      picking = true;
      button.disabled = true;
      status.textContent = 'Choose a source in the browser picker.';
      try {
        const picked = await media.getDisplayMedia({ video: true, audio: false });
        if (request !== attempt) {
          picked.getTracks().forEach(track => track.stop());
          return;
        }
        const track = picked.getVideoTracks()[0];
        if (!track || track.readyState !== 'live' || picked.getAudioTracks().length) {
          picked.getTracks().forEach(item => item.stop());
          stop('No supported video-only source was shared.');
          return;
        }
        stream = picked;
        track.addEventListener('ended', () => {
          if (stream === picked) stop('Screen sharing ended.');
        }, { once: true });
        video.srcObject = picked;
        video.classList.remove('hidden');
        button.textContent = 'Stop screen preview';
        status.textContent = 'Live preview · only in this tab · stops after 5 minutes.';
        deadline = setTimeout(() => stop('Screen preview closed after 5 minutes.'), 300000);
      } catch (_) {
        if (request === attempt) stop('No screen shared. Check permissions or choose a source again.');
      } finally {
        if (request === attempt) {
          picking = false;
          button.disabled = false;
        }
      }
    };
    return stop;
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
      cancelVoice();
      closeScreenPreview();
      skydivePreview.stop();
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


  function initSkydivePreview() {
    const panel = $('#skydivePreview'), start = $('#skydiveStart'), stopButton = $('#skydiveStop');
    const target = $('#skydiveTarget'), status = $('#skydiveStatus'), frame = $('#skydiveFrame');
    const names = {
      'ai.openskydive.fixture': 'FixtureApp', 'com.apple.finder': 'Finder',
      'com.apple.Notes': 'Notes', 'com.apple.TextEdit': 'TextEdit',
    };
    const reasons = {
      frame_capture_blocked: 'No verified exact-window source is available.',
      native_window_not_approved: 'Approve this exact window locally first.',
      skydive_requires_screen_recording: 'Screen Recording permission is missing.',
      skydive_requires_accessibility: 'Accessibility permission is missing.',
      skydive_requires_permissions: 'Required macOS permissions are missing.',
      skydive_preview_busy: 'Another preview is already open.',
      skydive_audit_unavailable: 'The local audit log is unavailable.',
    };
    let enabled = false, run = null;
    function stop(message = 'Preview stopped.') {
      const old = run;
      run = null;
      old?.abort();
      frame.removeAttribute('src');
      frame.classList.add('hidden');
      start.disabled = !enabled;
      stopButton.disabled = true;
      target.disabled = false;
      status.textContent = message;
    }
    function setEnabled(value) {
      enabled = value;
      panel.classList.toggle('hidden', !enabled);
      if (!enabled) stop('Preview is off.');
      else if (!run) start.disabled = false;
    }
    async function begin() {
      const id = target.value;
      if (!enabled || run || !Object.hasOwn(names, id)) return;
      const controller = run = new AbortController();
      start.disabled = true;
      stopButton.disabled = false;
      target.disabled = true;
      status.textContent = 'Opening ' + names[id] + '…';
      let final = 'Preview ended.';
      try {
        const response = await api('/api/desktop/preview?app_id=' + encodeURIComponent(id),
          { signal: controller.signal, cache: 'no-store' }, true);
        if (run !== controller) return;
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          final = Object.hasOwn(reasons, body.detail) ? reasons[body.detail] : 'Preview unavailable.';
          return;
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let pending = '';
        try {
          while (run === controller) {
            const item = await reader.read();
            if (item.done || run !== controller) break;
            pending += decoder.decode(item.value, { stream: true });
            let end;
            while ((end = pending.indexOf('\n\n')) >= 0) {
              const packet = pending.slice(0, end);
              pending = pending.slice(end + 2);
              if (packet.length > 401000) throw new Error('Oversized frame');
              const match = packet.match(/^event: (frame|paused|done)\ndata: (.*)$/);
              if (!match) continue;
              const data = JSON.parse(match[2]);
              if (match[1] === 'paused') {
                final = Object.hasOwn(reasons, data.reason) ? reasons[data.reason] : 'Preview paused safely.';
                return;
              }
              if (match[1] === 'done') return;
              if (data.backend !== 'skydive' || data.target !== id ||
                  typeof data.data !== 'string' || data.data.length > 400000 ||
                  !/^[A-Za-z0-9+/]+={0,2}$/.test(data.data) ||
                  !Number.isInteger(data.fps) || data.fps < 1 || data.fps > 5)
                throw new Error('Invalid frame');
              frame.src = 'data:image/jpeg;base64,' + data.data;
              frame.classList.remove('hidden');
              status.textContent = names[id] + ' · ' + data.fps + ' fps';
            }
            if (pending.length > 401000) throw new Error('Oversized frame');
          }
        } finally {
          await reader.cancel?.().catch(() => {});
          reader.releaseLock?.();
        }
      } catch (_) {
        final = 'Preview unavailable.';
      } finally {
        if (run === controller) stop(final);
      }
    }
    start.onclick = () => void begin();
    stopButton.onclick = () => stop();
    document.addEventListener('visibilitychange', () => { if (document.hidden && run) stop(); });
    setEnabled(false);
    return { setEnabled, stop };
  }

  const cancelVoice = initVoice();
  const skydivePreview = initSkydivePreview();
  const closeScreenPreview = initScreenPreview();
  window.addEventListener?.('pagehide', () => {
    cancelVoice();
    closeScreenPreview();
    skydivePreview.stop();
  });
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
  try {
    const saved = JSON.parse(localStorage.getItem('history') || '[]');
    if (Array.isArray(saved)) S.history = saved.filter(t => typeof t === 'string').slice(0, 50);
  } catch (_) { /* use an empty history */ }
  renderHistory();
  updateControls();
  void connect();
})();
