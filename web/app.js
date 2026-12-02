
(() => {
  const $ = (s) => document.querySelector(s);
  const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36));
  const S = { token: localStorage.getItem('token') || '', sid: localStorage.getItem('sid') || uid(), busy: false };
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

  function bubble(kind, html) {
    const b = el('div', 'msg ' + kind);
    if (html) b.innerHTML = html;
    log.append(b);
    scroll();
    return b;
  }

  function showLogin(msg) {
    $('#loginmsg').textContent = msg || '';
    $('#login').classList.remove('hidden');
    setDot('bad');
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
      const j = await (await api('/api/ping')).json();
      $('#login').classList.add('hidden');
      setDot(j.model_ready ? 'ok' : 'warn');
      if (!j.model_ready) bubble('note', 'Model ' + j.model + ' is not downloaded on the Mac yet.');
    } catch (e) {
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
          current = el('div', 'step', '\u23F3 ' + ev.label + (args ? ': ' + args : ''));
          steps.append(current); break;
        }
        case 'result': {
          if (!current) break;
          const label = current.textContent.replace('\u23F3 ', '');
          current.className = 'step ' + (ev.ok ? 'ok' : 'err');
          const d = el('details'); d.append(el('summary', '', (ev.ok ? '\u2713 ' : '\u2717 ') + label), el('pre', '', ev.text));
          current.replaceChildren(d); break;
        }
        case 'token': raw += ev.text; body.innerHTML = fmt(raw); break;
        case 'confirm': confirmCard(a, ev); break;
        case 'final': {
          body.innerHTML = fmt(ev.text);
          if (ev.files && ev.files.length) {
            const row = el('div', 'files');
            ev.files.forEach((p) => { const b = el('button', '', '\uD83D\uDCC4 ' + p.split('/').pop()); b.onclick = () => openFile(p); row.append(b); });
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
      if (e.message !== 'unauthorized') { a.classList.add('err'); body.textContent = 'Connection lost: ' + e.message; }
    } finally {
      S.busy = false; $('#send').disabled = false; setStatus('idle');
    }
  }

  const chips = [
    ['\uD83D\uDCC1 Workspace', 'List the files in my workspace.', true],
    ['\uD83D\uDD0E Search web', 'Search the web for ', false],
    ['\uD83D\uDCDD Summarize', 'Summarize the file ', false],
    ['\uD83D\uDD0B Mac status', 'Run pmset -g batt and uptime and report battery and load.', true],
    ['\u2B07\uFE0F Download', 'Download this file: ', false],
  ];
  chips.forEach(([label, text, auto]) => {
    const b = el('button', '', label);
    b.onclick = () => { if (auto) send(text); else { const i = $('#input'); i.value = text; i.focus(); } };
    $('#chips').append(b);
  });

  const input = $('#input');
  input.addEventListener('input', () => { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 140) + 'px'; });
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('#composer').requestSubmit(); } });
  $('#composer').addEventListener('submit', (e) => { e.preventDefault(); const t = input.value; input.value = ''; input.style.height = 'auto'; send(t); });
  $('#loginform').addEventListener('submit', (e) => { e.preventDefault(); S.token = $('#token').value.trim(); localStorage.setItem('token', S.token); connect(); });
  $('#close').onclick = () => $('#modal').classList.add('hidden');
  $('#newchat').onclick = async () => {
    if (S.busy) return;
    try { await api('/api/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: S.sid }) }); } catch (_) { /* ignore */ }
    S.sid = uid(); localStorage.setItem('sid', S.sid); log.replaceChildren(); bubble('note', 'New conversation');
  };

  bubble('note', 'Tip: tap the mic on the iOS keyboard to dictate.');
  connect();
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
})();
