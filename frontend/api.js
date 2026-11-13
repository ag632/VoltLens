/* VoltLens - connects the website to the backend.
 * It is loaded AFTER the main page script, so it can use the page's own functions
 * and replace the "demo" parts (login, saving, predictions) with real API calls.
 */
(() => {
  const API = (window.VOLTLENS_API || 'http://localhost:8000').replace(/\/$/, '');
  const token = () => localStorage.getItem('vl_token');

  // One helper for every request. Adds the login token and turns errors into messages.
  async function call(path, method = 'GET', body) {
    let res;
    try {
      res = await fetch(API + path, {
        method,
        headers: { 'Content-Type': 'application/json', ...(token() ? { Authorization: 'Bearer ' + token() } : {}) },
        body: body ? JSON.stringify(body) : undefined,
      });
    } catch (e) {
      throw new Error('Cannot reach the backend at ' + API + '. Is it running?');
    }
    let data = null;
    try { data = await res.json(); } catch (e) { /* empty answer */ }
    if (!res.ok) {
      const d = data && data.detail;
      throw new Error(typeof d === 'string' ? d : (Array.isArray(d) ? d.map(x => x.msg).join(', ') : 'Request failed (' + res.status + ')'));
    }
    return data;
  }

  /* 1) Predictions: Analyse button -> backend -> Colab model */
  window.VL_PREDICT = (S, META, CSV) => {
    const step = CSV ? Math.max(1, Math.ceil(CSV.rows.length / 2000)) : 1;   // send at most ~2000 rows
    const readings = CSV ? CSV.rows.filter((r, i) => i % step === 0)
      .map(r => ({ voltage_v: r.v ?? null, current_a: r.a ?? null, temp_c: r.temp ?? null })) : [];
    return call('/api/predict', 'POST', {
      car: { name: META.name, rated_range_km: S.R, battery_kwh: META.kwh ?? null, cycles: S.c },
      reading: { soc_percent: S.soc, temp_c: S.T, voltage_v: META.v ?? null, current_a: META.a ?? null },
      readings,
    });
  };

  /* 2) Saved analyses live in MongoDB (through the backend) */
  store.get = async () => null;
  store.set = async (id, v) => { await call('/api/analyses', 'POST', { id, ...v }); };
  store.del = async (id) => { await call('/api/analyses/' + id, 'DELETE'); };
  store.list = async () => call('/api/analyses');

  /* 3) Sign in / sign up with the backend (password is hashed with bcrypt there) */
  async function finishLogin(r) {
    localStorage.setItem('vl_token', r.token);
    await login(r.user);          // page function: shows name + avatar and loads saved analyses
    ad.close();
  }
  $('#si-go').onclick = async () => {
    const email = $('#si-e').value.trim(), password = $('#si-p').value;
    if (!email || !password) return set('#aerr', 'Enter your email and password.');
    try { await finishLogin(await call('/api/auth/login', 'POST', { email, password })); $('#si-p').value = ''; }
    catch (e) { set('#aerr', e.message); }
  };
  $('#su-go').onclick = async () => {
    const name = $('#su-n').value.trim(), email = $('#su-e').value.trim(), password = $('#su-p').value;
    if (name.length < 2) return set('#aerr', 'Please enter your name.');
    if (password.length < 8) return set('#aerr', 'Password must be at least 8 characters.');
    try { await finishLogin(await call('/api/auth/signup', 'POST', { name, email, password })); $('#su-p').value = ''; }
    catch (e) { set('#aerr', e.message); }
  };

  /* 4) Google sign-up (works when GOOGLE_CLIENT_ID is set in config.js and backend/.env) */
  $('#g-btn').onclick = () => {
    const id = window.GOOGLE_CLIENT_ID;
    if (!id) return set('#ainfo', 'Set GOOGLE_CLIENT_ID in config.js to enable Google sign-in.');
    const start = () => {
      google.accounts.id.initialize({
        client_id: id,
        callback: async (resp) => {
          try { await finishLogin(await call('/api/auth/google', 'POST', { credential: resp.credential })); }
          catch (e) { set('#aerr', e.message); }
        },
      });
      google.accounts.id.prompt();
    };
    if (window.google && google.accounts) return start();
    const s = document.createElement('script');
    s.src = 'https://accounts.google.com/gsi/client'; s.onload = start; document.head.appendChild(s);
  };

  /* 5) Sign out also forgets the token */
  const oldTab = tab;
  tab = function (t) {
    oldTab(t);
    if (t === 'acct') { const old = $('#so').onclick; $('#so').onclick = () => { localStorage.removeItem('vl_token'); old(); }; }
  };

  /* 6) Normal browsers can download files directly (PDF report, CSV template) */
  saveFile = async (name, data) => {
    const blob = data instanceof Blob ? data : new Blob([data], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  };

  /* 7) Keep the user signed in after a page refresh */
  (async () => {
    if (!token()) return;
    try { await login(await call('/api/auth/me')); }
    catch (e) { localStorage.removeItem('vl_token'); }
  })();
})();
