(() => {
  const $ = (s) => document.querySelector(s);
  const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36));
  const S = {
    token: localStorage.getItem('token') || '',
    sid: localStorage.getItem('sid') || uid(),
    busy: false,
    history: [],
    mic: false,
    recognition: null,
    uploads: [],
  };
  localStorage.setItem('sid', S.sid);

  const esc = (t) => t.replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
  const fmt = (t) => esc(t)
    .replace(/```(?:\w+)?\n?([\s\S]*?)```/g, (_, c) => `<pre>${c}</pre>`)
    .replace(/`([^`\n]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>')
    .replace(/\n/g, '<br>');
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const log = $('#log');
  const scroll = () => { log.scrollTop = log.scrollHeight; };
  const setStatus = (t) => { $('#status').textContent = t; };
  const setDot = (c) => { $('#dot').className = 'dot ' + c; };
  const setConn = (connected) => {
    const bar = $('#connBar');
    const dot = $('#connDot');
    const text = $('#connText');
    bar.classList.toggle('hidden', !connected);
    if (connected) { dot.className = 'dot ok'; text.textContent = 'Connected to Mac'; }
    else { dot.className = 'dot bad'; text.textContent = 'Mac offline'; }
  };

  function bubble(kind, html) {
    const b = el('div', 'msg ' + kind);
    if (html) b.innerHTML = html;
    log.append(b);
    scroll();
    return b;
  }

  function addHistory(text) {
    if (!text) return;
    S.history.unshift(text);
    S.history = S.history.slice(0, 50);
    localStorage.setItem('history', JSON.stringify(S.history));
    renderHistory();
    renderSidebar();
  }

  function renderHistory() {
    const list = $('#historylist');
    list.replaceChildren();
    S.history.forEach((t) => {
      const b = el('button', '', t.slice(0, 60) + (t.length > 60 ? '\u2026' : ''));
      b.onclick = () => { $('#input').value = t; $('#input').focus(); send(t); };
      list.append(b);
    });
    $('#history').open = S.history.length > 0;
  }

  function renderSidebar() {
    const list = $('#sidebarList');
    if (!list) return;
    list.replaceChildren();
    S.history.forEach((t, i) => {
      const b = el('button', 'sidebar-item', t.slice(0, 40));
      b.onclick = () => { $('#input').value = t; $('#input').focus(); send(t); $('#sidebar').classList.add('hidden'); };
      list.append(b);
    });
  }

  function showLogin(msg) {
    $('#loginmsg').textContent = msg || '';
    $('#login').classList.remove('hidden');
    setDot('bad');
    setConn(false);
  }

  async function api(path, opts = {}) {
    const r = await fetch(path, { ...opts, headers: { ...(opts.headers || {}), Authorization: 'Bearer ' + S.token } });
    if (r.status === 401) { showLogin('Invalid token'); throw new Error('unauthorized'); }
    if (r.status === 429) { showLogin('Too many attempts, wait a few minutes'); throw new Error('locked'); }
    return r;
  }

  async function connect() {
    if (!S.token) return showLogin();
    try {
      const r = await api('/api/ping');
      const j = await r.json();
      $('#login').classList.add('hidden');
      setDot(j.model_ready ? 'ok' : 'warn');
      setConn(true);
      if (!j.model_ready) bubble('note', 'Model ' + j.model + ' is not downloaded on the Mac yet.');
    } catch (e) {
      setConn(false);
      if (e.message !== 'unauthorized' && e.message !== 'locked') { showLogin('Cannot reach the Mac'); }
    }
  }

  async function openFile(path) {
    const r = await api('/api/file?path=' + encodeURIComponent(path));
    if (!r.ok) { setStatus('cannot open file'); return; }
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const name = path.split('/').pop();
    const body = $('#modalbody');
    body.replaceChildren();
    if ((blob.type || '').startsWith('image/')) {
      const img = el('img'); img.src = url; body.append(img);
    } else if (blob.type === 'application/pdf') {
      const f = el('iframe'); f.src = url; body.append(f);
    } else {
      body.append(el('pre', '', (await blob.text()).slice(0, 20000)));
    }
    $('#save').onclick = async () => {
      const f = new File([blob], name, { type: blob.type });
      if (navigator.canShare && navigator.canShare({ files: [f] })) { await navigator.share({ files: [f] }).catch(() => {}); }
      else { const a = el('a'); a.href = url; a.download = name; a.click(); }
    };
    $('#modal').classList.remove('hidden');
  }

  function confirmCard(parent, ev) {
    const c = el('div', 'confirm');
    c.append(el('div', '', ev.text + '?'));
    if (Object.keys(ev.args || {}).length) c.append(el('pre', '', JSON.stringify(ev.args, null, 2)));
    const row = el('div', 'row');
    const done = async (approve) => {
      const r = await api('/api/confirm', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: ev.id, approve }) });
      c.textContent = (await r.json()).message;
    };
    const yes = el('button', '', 'Approve'); yes.onclick = () => done(true);
    const no = el('button', 'ghost', 'Deny'); no.onclick = () => done(false);
    row.append(yes, no); c.append(row); parent.append(c);
  }

  async function send(text) {
    text = text.trim();
    if (!text || S.busy) return;
    S.busy = true; $('#send').disabled = true;
    bubble('user', fmt(text));
    const a = bubble('bot');
    const steps = el('div', 'steps'); const body = el('div', 'body');
    a.append(steps, body);
    let raw = ''; let current = null; let buf = '';

    const handle = (ev) => {
      switch (ev.type) {
        case 'status': setStatus(ev.text); break;
        case 'tool': {
          const args = Object.values(ev.args || {}).map(String).join(', ').slice(0, 60);
          current = el('div', 'step');
          current.innerHTML = `<summary>` + esc(ev.label) + (args ? ': <code>' + esc(args) + '</code>' : '') + `</summary><details open><pre>` + esc(JSON.stringify(ev.args || {}, null, 2)) + `</pre></details>`;
          steps.append(current); break;
        }
        case 'result': {
          if (!current) break;
          const label = current.textContent.replace('\u23F3 ', '');
          current.className = 'step ' + (ev.ok ? 'ok' : 'err');
          current.innerHTML = `<summary><span style="color:${ev.ok ? 'var(--ink)' : 'var(--danger)'}">${ev.ok ? '\u2713' : '\u2717'}</span> ${esc(label)}</summary><details open><pre>` + esc(ev.text) + `</pre></details>`;
          break;
        }
        case 'token': raw += ev.text; body.innerHTML = fmt(raw); break;
        case 'confirm': confirmCard(a, ev); break;
        case 'final': {
          body.innerHTML = fmt(ev.text || raw);
          addHistory(text);
          if (ev.files && ev.files.length) {
            const row = el('div', 'files');
            ev.files.forEach((p) => { const b = el('button', '', '' + p.split('/').pop()); b.onclick = () => openFile(p); row.append(b); });
            a.append(row);
          } break;
        }
        case 'error': a.classList.add('err'); body.textContent = ev.text; break;
        default: break;
      }
      scroll();
    };

    try {
      const r = await api('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message: text, session_id: S.sid }) });
      const reader = r.body.getReader(); const dec = new TextDecoder();
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
          if (chunk.startsWith('data: ')) handle(JSON.parse(chunk.slice(6)));
        }
      }
    } catch (e) {
      setConn(false);
      if (e.message !== 'unauthorized') { a.classList.add('err'); body.textContent = 'Connection lost: ' + e.message; }
    } finally {
      S.busy = false; $('#send').disabled = false; setStatus('idle');
    }
  }

  const quickChips = [
    ['\u26A1 Battery', 'What is my battery percentage?', true],
    ['Volume', 'Set volume to 50', false],
    ['Workspace', 'List the files in my workspace.', true],
    ['Search web', 'Search the web for ', false],
    ['Summarize', 'Summarize the file ', false],
    ['Screenshot', 'Take a screenshot.', true],
    ['Study Mode', 'start Study Mode', true],
    ['Work Mode', 'start Work Mode', true],
    ['Sleep Mode', 'start Sleep Mode', true],
  ];
  quickChips.forEach(([label, text, auto]) => {
    const b = el('button', auto ? 'primary' : '', label);
    b.onclick = () => { if (auto) send(text); else { const i = $('#input'); i.value = text; i.focus(); } };
    $('#chips').append(b);
  });

  const input = $('#input');
  input.addEventListener('input', () => { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 120) + 'px'; });
  const composer = $('#composer');
  input.addEventListener('keydown', (e) => {
    // WebKit can report the IME's confirming Enter after composition ends.
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing || e.keyCode === 229) return;
    e.preventDefault();
    if (!S.busy) composer.requestSubmit();
  });
  composer.addEventListener('submit', (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (S.busy || !text) return;
    input.value = '';
    input.style.height = 'auto';
    send(text);
  });

  // File upload
  const fileInput = $('#fileInput');
  const fileBtn = $('#fileBtn');
  if (fileBtn && fileInput) fileBtn.onclick = () => fileInput.click();
  fileInput?.addEventListener('change', async () => {
    const files = Array.from(fileInput.files || []);
    if (!files.length) return;
    S.uploads.push(...files);
    fileInput.value = '';
    for (const f of files) {
      bubble('user', `<div style="margin-bottom:8px;"><strong>${esc(f.name)}</strong> (${Math.round(f.size / 1024)} KB)</div>`);
      // Upload file to server
      const formData = new FormData();
      formData.append('file', f);
      try {
        const r = await api('/api/upload', { method: 'POST', body: formData });
        const j = await r.json();
        bubble('note', 'Uploaded: <code>' + esc(j.path) + '</code>');
      } catch (err) {
        bubble('err', 'Upload failed: ' + err.message);
      }
    }
  });

  // Voice input
  function initVoice() {
    const mic = $('#mic');
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) { mic.style.display = 'none'; return; }
    S.recognition = new SpeechRecognition();
    S.recognition.continuous = false;
    S.recognition.interimResults = false;
    S.recognition.lang = 'en-US';
    S.recognition.onresult = (event) => {
      const transcript = event.results[0][0].transcript;
      $('#input').value = transcript;
      mic.classList.remove('listening');
      S.mic = false;
      send(transcript);
    };
    S.recognition.onerror = () => { mic.classList.remove('listening'); S.mic = false; };
    S.recognition.onend = () => { mic.classList.remove('listening'); S.mic = false; };
    mic.onclick = () => {
      if (S.mic) { S.recognition.stop(); mic.classList.remove('listening'); S.mic = false; }
      else { try { S.recognition.start(); mic.classList.add('listening'); S.mic = true; } catch (e) { mic.classList.remove('listening'); S.mic = false; } }
    };
  }

  $('#loginform').addEventListener('submit', (e) => { e.preventDefault(); S.token = $('#token').value.trim(); localStorage.setItem('token', S.token); connect(); });
  $('#close').onclick = () => $('#modal').classList.add('hidden');
  $('#newchat').onclick = async () => {
    if (S.busy) return;
    try { await api('/api/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: S.sid }) }); } catch (_) { /* ignore */ }
    S.sid = uid(); localStorage.setItem('sid', S.sid); log.replaceChildren(); bubble('note', 'New conversation');
  };
  $('#sidebarBtn')?.addEventListener('click', () => $('#sidebar')?.classList.toggle('hidden'));
  $('#newchatSidebar')?.addEventListener('click', $('#newchat').onclick);

  bubble('note', 'Tip: press Enter to send or Shift+Enter for a new line.');
  connect();
  initVoice();
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
  try { const h = JSON.parse(localStorage.getItem('history') || '[]'); S.history = h; renderHistory(); renderSidebar(); } catch (_) { /* ignore */ }
})();
