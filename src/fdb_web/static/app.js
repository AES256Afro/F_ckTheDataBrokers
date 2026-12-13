'use strict';
// The whole page. Text from brokers, replies and the broker list is only ever put in with textContent, never as HTML.
(function () {
  const app = document.getElementById('app');
  const toastBox = document.getElementById('toast');
  const S = { people: [], pid: '', overview: null, version: '', toolVersion: '', busy: 0, seq: 0, ids: 0, bf: null, rf: null };
  const NAV = [['overview', 'Overview'], ['details', 'Your details'], ['brokers', 'Brokers'], ['letters', 'Letters'], ['forms', 'Forms'],
    ['replies', 'Replies'], ['requests', 'Requests'], ['chase', 'Chase'], ['more', 'More'], ['-', 'Watch and protect'], ['agent', 'Agent'], ['exposure', 'Exposure'], ['sites', 'Website watch'],
    ['scam', 'Scam check'], ['evidence', 'Evidence']];
  const TONE = { draft: 'grey', form: 'amber', id_wall: 'red', sent: 'blue', acknowledged: 'blue', answered: 'amber', refused: 'red',
    bounced: 'red', done: 'green', no_record: 'green', overdue: 'red' };
  const KIND_TONE = { done: 'green', no_record: 'green', received: 'blue', refused: 'red', wants_id: 'red', wants_details: 'red',
    use_form: 'amber', click_link: 'amber', bounced: 'red', moved: 'amber', unclear: 'grey', delayed: 'grey', unconfirmed: 'amber',
    stranger: 'amber', unreadable: 'grey' };
  const POLICY = 'https://github.com/gary23w/f-ck_data_brokers/blob/main/policy.md';
  const ISSUES = 'https://github.com/gary23w/f-ck_data_brokers/issues';

  class Quiet extends Error {}

  // Building blocks -------------------------------------------------------------------------------------------

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === 'class') el.className = value;
      else if (key === 'value') el.value = value;
      else if (key === 'checked') el.checked = true;
      else if (key.startsWith('on')) el.addEventListener(key.slice(2), value);
      else el.setAttribute(key, value === true ? '' : value);
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid instanceof Node ? kid : String(kid));
    }
    return el;
  }

  // The DOM's own append turns null into the text "null" and an array into "[object ...]".
  const clean = (kids) => kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false);
  function fill(el, ...kids) { el.replaceChildren(...clean(kids)); return el; }
  function put(el, ...kids) { el.append(...clean(kids)); return el; }

  const fmt = (n) => Number(n || 0).toLocaleString();
  const plural = (n, one, many) => fmt(n) + ' ' + (Number(n) === 1 ? one : (many || one + 's'));
  const pad = (n) => String(n).padStart(2, '0');

  function safe(url) {
    try {
      const u = new URL(url);
      return ['https:', 'http:', 'mailto:'].includes(u.protocol) ? u.href : '';
    } catch (e) {
      return '';
    }
  }

  function ext(url, label, cls) {
    const href = safe(url);
    if (!href) return null;
    return href.startsWith('mailto:') ? h('a', { href, class: cls }, label || url) : h('a', { href, class: cls, target: '_blank', rel: 'noopener noreferrer' }, label || url);
  }

  function linkify(text) {
    const out = [], re = /https:\/\/[^\s<>"')\]]+/g;
    let last = 0, m;
    text = String(text || '');
    while ((m = re.exec(text))) {
      const url = m[0].replace(/[.,;:!?]+$/, '');
      out.push(text.slice(last, m.index), ext(url, url));
      last = m.index + url.length;
      re.lastIndex = last;
    }
    out.push(text.slice(last));
    return out;
  }

  function toast(message, kind) {
    toastBox.textContent = message;
    toastBox.className = 'show ' + (kind || '');
    clearTimeout(S.toastTimer);
    S.toastTimer = setTimeout(() => { toastBox.className = ''; }, kind === 'bad' ? 12000 : 6000);
  }
  toastBox.addEventListener('click', () => { toastBox.className = ''; });

  function busy(change) {
    S.busy += change;
    const bar = document.getElementById('busy');
    if (bar) bar.hidden = S.busy === 0;
  }

  async function call(path, body) {
    busy(1);
    try {
      const options = body === undefined ? { credentials: 'same-origin' } : {
        method: 'POST', credentials: 'same-origin', body: JSON.stringify(body),
        headers: { 'Content-Type': 'application/json', 'X-FDB-Request': '1' },
      };
      let res;
      try {
        res = await fetch(path, options);
      } catch (e) {
        throw new Error('The server cannot be reached.');
      }
      let data;
      try {
        data = await res.json();
      } catch (e) {
        data = { error: 'The server answered with something that is not JSON (' + res.status + ').' };
      }
      if (res.status === 401 && path !== '/api/login') {
        showLogin();
        throw new Quiet();
      }
      if (!res.ok) throw new Error(data.error || 'It failed (' + res.status + ').');
      return data;
    } finally {
      busy(-1);
    }
  }

  const act = (name, args) => call('/api/p/' + S.pid + '/' + name, { args: args || {} });

  async function run(button, work) {
    if (button) button.disabled = true;
    try {
      return await work();
    } catch (e) {
      if (!(e instanceof Quiet)) toast(e.message, 'bad');
    } finally {
      if (button) button.disabled = false;
    }
  }

  function btn(label, work, cls) {
    const b = h('button', { type: 'button', class: cls || null }, label);
    b.addEventListener('click', () => run(b, () => work(b)));
    return b;
  }

  function copyText(value) {
    return new Promise((resolve, reject) => {
      const old = () => {
        const area = h('textarea', { readonly: true, class: 'offscreen' });
        area.value = value;
        document.body.append(area);
        area.select();
        let done = false;
        try { done = document.execCommand('copy'); } catch (e) { done = false; }
        area.remove();
        if (done) resolve(); else reject(new Error('copy'));
      };
      if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(value).then(resolve, old);
      else old();
    });
  }

  function copyButton(label, value) {
    const b = h('button', { type: 'button', class: 'small' }, label);
    b.addEventListener('click', () => copyText(value).then(() => {
      b.textContent = 'Copied';
      setTimeout(() => { b.textContent = label; }, 1500);
    }, () => toast('Could not copy. Select the text by hand.', 'bad')));
    return b;
  }

  function field(label, input, hint) {
    input.id = input.id || 'f' + (++S.ids);
    return h('div', { class: 'field' }, h('label', { for: input.id }, label, hint ? h('span', { class: 'hint' }, ' ' + hint) : null), input);
  }

  function formOf(submit, ...kids) {
    const form = h('form', {}, ...kids);
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      run(form.querySelector('button[type=submit]'), () => submit(form));
    });
    return form;
  }

  const stamp = (key, words) => h('span', { class: 'stamp ' + (TONE[key] || 'grey') }, words || key);
  const kindStamp = (kind) => h('span', { class: 'stamp ' + (KIND_TONE[kind] || 'grey') }, String(kind || '').replace(/_/g, ' '));
  const numberOf = (key) => pad(NAV.filter(([k]) => k !== '-').findIndex(([k]) => k === key) + 1);
  const head = (n, title, lead) => [h('div', { class: 'kicker' }, n ? (/^\d/.test(n) ? '§ ' + n : n) : 'Household'), h('h1', {}, title), lead ? h('p', { class: 'lead' }, lead) : null];
  const panel = (title, ...kids) => h('section', { class: 'panel' }, title ? h('h2', {}, title) : null, ...kids);
  const requestLink = (ref) => h('a', { class: 'ref', href: '#/request/' + encodeURIComponent(ref) }, ref);

  function download(name, text, type) {
    const url = URL.createObjectURL(new Blob([text], { type: type || 'text/plain' }));
    const a = h('a', { href: url, download: name, class: 'offscreen' });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }

  function readFile(input, most) {
    return new Promise((resolve, reject) => {
      const file = input.files && input.files[0];
      if (!file) return reject(new Error('Choose a file first.'));
      if (file.size > most) return reject(new Error('That file is too big.'));
      const reader = new FileReader();
      reader.onload = () => resolve({ name: file.name, text: String(reader.result) });
      reader.onerror = () => reject(new Error('The file could not be read.'));
      reader.readAsText(file);
    });
  }

  // A file as base64, for files that are not text (a spreadsheet) as well as those that are.
  function readFileData(input, most) {
    return new Promise((resolve, reject) => {
      const file = input.files && input.files[0];
      if (!file) return reject(new Error('Choose a file first.'));
      if (file.size > most) return reject(new Error('That file is too big.'));
      const reader = new FileReader();
      reader.onload = () => resolve({ name: file.name, data: String(reader.result).replace(/^data:[^,]*,/, '') });
      reader.onerror = () => reject(new Error('The file could not be read.'));
      reader.readAsDataURL(file);
    });
  }

  // A set of ticked items and the bar that acts on them.
  function ticker(noun, actions) {
    const picked = new Map();
    const words = h('strong', {}, '');
    const bar = h('div', { class: 'ticker', hidden: true }, words, actions.map(([label, work, cls]) => btn(label, () => work([...picked.keys()], [...picked.values()]), 'small ' + (cls || ''))),
      btn('Untick all', () => { for (const box of picked.values()) box.checked = false; picked.clear(); show(); }, 'small'));
    function show() {
      bar.hidden = !picked.size;
      words.textContent = plural(picked.size, noun) + ' ticked';
    }
    function box(key, label) {
      const input = h('input', { type: 'checkbox', 'aria-label': 'Tick ' + label });
      input.addEventListener('change', () => { if (input.checked) picked.set(key, input); else picked.delete(key); show(); });
      return input;
    }
    return { bar, box, picked, show };
  }

  function debounce(fn, wait) {
    let timer;
    return () => { clearTimeout(timer); timer = setTimeout(fn, wait); };
  }

  function pager(data, go) {
    if (data.pages <= 1) return null;
    return h('div', { class: 'pager' },
      data.page > 1 ? btn('Previous', () => go(data.page - 1), 'small') : null,
      'Page ' + data.page + ' of ' + data.pages,
      data.page < data.pages ? btn('Next', () => go(data.page + 1), 'small') : null);
  }

  // Sign in, people and the frame ------------------------------------------------------------------------------

  function showLogin() {
    const input = h('input', { type: 'password', autocomplete: 'current-password', required: true });
    const error = h('p', { class: 'err', role: 'alert' });
    const form = formOf(async () => {
      error.textContent = '';
      try {
        await call('/api/login', { password: input.value });
      } catch (e) {
        error.textContent = e.message;
        return;
      }
      input.value = '';
      await loadPeople();
      render();
    }, h('div', { class: 'title' }, 'F*ck The Data Brokers'), h('div', { class: 'sub' }, 'Deletion requests, replies and deadlines'),
    field('Site password', input), h('button', { type: 'submit', class: 'primary' }, 'Sign in'), error);
    form.className = 'login';
    fill(app, h('div', { class: 'login-wrap' }, form));
    input.focus();
  }

  async function loadPeople() {
    S.people = (await call('/api/people')).people;
    const saved = localStorage.getItem('fdb-person');
    S.pid = S.people.some((p) => p.id === saved) ? saved : (S.people[0] ? S.people[0].id : '');
  }

  function choose(pid) {
    S.pid = pid;
    localStorage.setItem('fdb-person', pid);
  }

  async function signOut() {
    await run(null, () => call('/api/logout', {}));
    showLogin();
  }

  function frame(current) {
    const select = h('select', { 'aria-label': 'Person' }, S.people.map((p) => h('option', { value: p.id, selected: p.id === S.pid }, p.label)));
    select.addEventListener('change', () => { choose(select.value); render(); });
    let n = 0;
    const nav = h('nav', { class: 'index', 'aria-label': 'Sections' }, NAV.map(([key, label]) => key === '-' ? h('div', { class: 'group' }, label) :
      h('a', { href: '#/' + key, class: key === current ? 'on' : null, 'data-key': key, 'aria-current': key === current ? 'page' : null },
        h('span', { class: 'n' }, pad(++n)), h('span', {}, label), h('span', { class: 'count' }))));
    const main = h('main', { id: 'main', tabindex: '-1' });
    fill(app, 
      h('header', { class: 'mast' },
        h('div', {}, h('a', { class: 'title', href: '#/overview' }, 'F*ck The Data Brokers'), h('div', { class: 'sub' }, 'Deletion requests, replies and deadlines')),
        h('div', { class: 'who' },
          S.people.length ? h('label', { class: 'inline' }, h('span', {}, 'Person'), select) : null,
          h('a', { href: '#/people', class: current === 'people' ? 'on' : null }, 'People'),
          h('a', { href: '#/settings', class: current === 'settings' ? 'on' : null }, 'Settings'),
          h('button', { type: 'button', class: 'link', onclick: signOut }, 'Sign out'))),
      h('div', { class: 'busy', id: 'busy', hidden: S.busy === 0 }, 'Working'),
      h('div', { class: 'frame' }, (current === 'people' || current === 'settings') && !S.people.length ? h('nav', { class: 'index' }) : nav, main,
        h('footer', { class: 'foot' }, 'Web interface ' + S.version + ', tool ' + S.toolVersion + '. Free and open source. You send the letters, in your own name, and you are responsible for them: ',
          ext(POLICY, 'the policy'), '.')));
    return main;
  }

  async function counts() {
    if (!S.pid) return;
    let o;
    try { o = S.overview = await act('overview'); } catch (e) { return; }
    const set = (key, n, bad) => {
      const el = document.querySelector('.index a[data-key="' + key + '"] .count');
      if (!el) return;
      el.textContent = n ? fmt(n) : '';
      el.classList.toggle('bad', Boolean(bad));
    };
    set('letters', o.waiting_to_send);
    set('forms', o.forms_waiting);
    set('chase', o.status ? o.status.overdue : 0, true);
  }

  function route() {
    const parts = (location.hash.replace(/^#\/?/, '') || 'overview').split('/');
    return { name: parts[0], arg: decodeURIComponent(parts.slice(1).join('/')) };
  }

  async function render() {
    const r = route(), seq = ++S.seq;
    if (!S.people.length && r.name !== 'people' && r.name !== 'settings') {
      location.hash = '#/people';
      return;
    }
    const main = frame(r.name);
    put(main, h('p', { class: 'muted' }, 'Loading'));
    const box = h('div', { class: 'view' });
    try {
      await (VIEWS[r.name] || VIEWS.overview)(box, r.arg);
    } catch (e) {
      if (e instanceof Quiet) return;
      fill(box, h('div', { class: 'caution' }, h('p', {}, e.message)));
    }
    if (seq !== S.seq) return;
    fill(main, box);
    if (location.hash !== S.shown) window.scrollTo(0, 0);
    S.shown = location.hash;
    if (r.name !== 'people' && r.name !== 'settings') counts();
  }

  const placeLabel = (o) => ((o.places || []).find((p) => p.key === (o.profile || {}).place) || {}).label || '';

  // Views ---------------------------------------------------------------------------------------------------

  const VIEWS = {};

  VIEWS.overview = async (box) => {
    const o = S.overview = await act('overview');
    put(box, ...head('01', 'Overview', o.label ? 'Requests made in the name of ' + o.label + '.' : null));
    if (!o.profile) {
      put(box, h('div', { class: 'note' },
        h('p', {}, 'Start with the details the letters carry: a name, an email address, and where you live, which decides the law each letter quotes.'),
        h('a', { class: 'btn primary', href: '#/details' }, 'Enter your details')));
      return;
    }
    const st = o.status;
    const steps = [
      [true, 'Your details', [o.profile.name, o.profile.email, placeLabel(o)].join(', '), h('a', { class: 'btn small', href: '#/details' }, 'Edit')],
      [o.brokers_known > 0, 'Broker list', o.brokers_known ? fmt(o.brokers_known) + ' brokers on your list' : 'Not fetched yet', btn('Refresh the list', async () => {
        const r = await act('brokers_refresh');
        toast(fmt(r.new) + ' new, ' + fmt(r.dropped) + ' removed, from ' + r.from + '.');
        render();
      }, 'small')],
      [st.requests > 0, 'Write letters', 'Written 20 at a time. Nothing goes out until you send it.', btn('Write 20 letters', async () => {
        const r = await act('letters_write', { limit: 20 });
        toast(r.written.length ? 'Wrote ' + plural(r.written.length, 'letter') + '.' : 'Every broker with an email address has a letter already.');
        location.hash = '#/letters';
      }, 'small')],
      [!o.waiting_to_send && st.requests > 0, 'Send', o.waiting_to_send ? plural(o.waiting_to_send, 'email') + ' waiting to send' : 'Nothing waiting', h('a', { class: 'btn small', href: '#/letters' }, 'Letters')],
      [!o.forms_waiting && st.requests > 0, 'Forms', o.forms_waiting ? plural(o.forms_waiting, 'form') + ' to fill in' : 'No forms waiting', h('a', { class: 'btn small', href: '#/forms' }, 'Forms')],
      [false, 'Replies', 'Paste what a broker wrote back, or read your mailbox.', h('a', { class: 'btn small', href: '#/replies' }, 'Replies')],
      [!st.overdue && st.requests > 0, 'Chase', st.overdue ? plural(st.overdue, 'broker') + ' past the deadline' : 'Nobody is late yet', h('a', { class: 'btn small', href: '#/chase' }, 'Chase')],
    ];
    put(box, h('ol', { class: 'steps' }, steps.map(([done, title, words, action], i) =>
      h('li', { class: done ? 'done' : null }, h('span', { class: 'n' }, pad(i + 1)), h('div', {}, h('strong', {}, title), h('div', { class: 'muted' }, words)), action))));

    put(box, progressPanel(o));

    const keys = Object.keys(o.counts || {});
    put(box, h('h2', {}, 'Requests'));
    if (keys.length) {
      put(box, h('div', { class: 'tally' }, keys.map((key) => h('a', { href: '#/requests/' + key }, h('b', {}, fmt(o.counts[key])), stamp(key, o.words[key] || key)))));
    } else {
      put(box, h('p', { class: 'muted' }, 'No requests yet.'));
    }
    put(box, h('div', { class: 'note' }, h('p', {}, st.note)));
    if (o.drop_tip) put(box, h('div', { class: 'note' }, h('p', {}, linkify(o.drop_tip))));

    const auto = h('input', { type: 'checkbox', checked: o.auto });
    auto.addEventListener('change', () => run(null, async () => {
      const r = await act('schedule', { on: auto.checked });
      toast(r.auto ? 'The routine runs every week on this server.' : 'The weekly routine is off.');
    }));
    const readBox = h('input', { type: 'checkbox', checked: o.auto_read });
    const sendBox = h('input', { type: 'checkbox', checked: o.auto_send });
    const handsOff = () => run(null, async () => {
      await act('hands_off', { read: readBox.checked, send: sendBox.checked });
      toast('Saved.');
    });
    readBox.addEventListener('change', handsOff);
    sendBox.addEventListener('change', handsOff);
    put(box, panel('Routine',
      h('p', {}, 'Refreshes the broker list, writes the next 20 letters, and writes reminders for brokers past their deadline. On its own it sends nothing and reads no mail: that needs your app password.'),
      h('div', { class: o.remembered_any ? 'note' : 'muted' },
        o.remembered_any ? [h('p', {}, 'App passwords are kept in memory for this person until the server restarts. This server may use them to:'),
          h('label', { class: 'check' }, readBox, 'Read the mailboxes for replies' + (o.mail_hours ? (o.mail_hours === 24 ? ' every day' : ' every ' + plural(o.mail_hours, 'hour')) + ', and' : '') + ' before each weekly run'),
          h('label', { class: 'check' }, sendBox, 'Send what is waiting after each weekly run' + (o.remembered ? '' : ' (needs the main mailbox\'s password kept)')),
          h('div', { class: 'row' }, btn('Forget the passwords now', async () => { await act('forget'); toast('Forgotten.'); render(); }, 'small danger'))]
          : h('p', {}, 'To let this server read replies or send on its own, tick "Keep it in memory" when you next test a mailbox, send, or read your mailbox.')),
      o.last_mail_sync ? h('p', { class: 'muted' }, 'Mailboxes last read ' + new Date(o.last_mail_sync * 1000).toLocaleString() + '. ' + (o.last_mail_result || '')) : null,
      h('div', { class: 'row' }, btn('Run it now', async () => {
        const r = await act('routine', { limit: 20 });
        toast(plural(r.letters_written, 'letter') + ' and ' + plural(r.reminders_written, 'reminder') + ' written, ' + fmt(r.new_brokers) + ' new brokers. ' + (r.notes || []).join(' '));
        render();
      }, 'primary')),
      h('label', { class: 'check' }, auto, 'Run it every week on this server'),
      o.last_auto ? h('p', { class: 'muted' }, 'Last run ' + new Date(o.last_auto * 1000).toLocaleString() + '. ' + (o.last_auto_result || '')) : null));
  };

  function progressPanel(o) {
    const g = o.progress;
    if (!g || !g.on_list) return null;
    const seg = (n, cls) => {
      if (!n) return null;
      const el = h('span', { class: 'seg ' + cls, title: fmt(n) });
      el.style.flexGrow = n;
      return el;
    };
    const dueTable = (rows, late) => h('table', {}, h('thead', {}, h('tr', {}, ['Reference', 'Company', 'Where it stands', 'Due', ''].map((t) => h('th', {}, t)))),
      h('tbody', {}, rows.map((r) => h('tr', {}, h('td', {}, requestLink(r.ref)), h('td', {}, r.broker), h('td', {}, r.words), h('td', { class: 'mono' }, r.due),
        h('td', { class: late ? 'late' : 'muted' }, late ? plural(-r.days, 'day') + ' late' : r.days < 1 ? 'today' : 'in ' + plural(r.days, 'day'))))));
    return [
      panel('Progress',
        h('div', { class: 'bar', role: 'img', 'aria-label': fmt(g.done) + ' done, ' + fmt(g.refused) + ' refused or bounced, ' + fmt(g.waiting) + ' waiting, ' + fmt(g.not_asked) + ' not asked, of ' + fmt(g.on_list) },
          seg(g.done, 'green'), seg(g.refused, 'red'), seg(g.waiting, 'blue'), seg(g.not_asked, 'grey')),
        h('ul', { class: 'legend' },
          h('li', { class: 'green' }, fmt(g.done) + ' say deleted or hold nothing'), h('li', { class: 'red' }, fmt(g.refused) + ' refused or bounced'),
          h('li', { class: 'blue' }, fmt(g.waiting) + ' waiting for an answer'), h('li', { class: 'grey' }, fmt(g.not_asked) + ' not asked yet')),
        h('p', { class: 'muted' }, fmt(g.asked) + ' of ' + plural(g.on_list, 'broker') + ' asked. A broker asked twice counts once, by its latest request.')),
      o.overdue_list.length ? panel('Past the deadline', dueTable(o.overdue_list, true), h('div', { class: 'row' }, h('a', { class: 'btn small primary', href: '#/chase' }, 'Chase them'))) : null,
      o.due_soon.length ? panel('Due in the next two weeks', dueTable(o.due_soon, false)) : null,
      o.activity.length ? panel('Recent activity', h('ol', { class: 'log' }, o.activity.map((a) => h('li', {}, a.day + '  ', h('strong', {}, a.broker), ' ', requestLink(a.ref), '  ' + a.text)))) : null,
    ];
  }

  // One mailbox's settings and the guide for its provider. The main mailbox sends and is read; the others are only read.
  function mailboxForm(o, saved, main) {
    const P = o.providers;
    let current = saved.provider || (main ? o.provider_guess : '') || 'other';
    if (!P[current]) current = 'other';
    const provider = h('select', {}, Object.entries(P).map(([key, p]) => h('option', { value: key, selected: key === current }, p.label)));
    const input = (value, attrs) => h('input', Object.assign({ value: value || '' }, attrs));
    const f = {
      address: main ? null : input(saved.address, { type: 'email', required: true, maxlength: 200, placeholder: 'name@example.com' }),
      smtp_host: main ? input(saved.smtp_host, { placeholder: o.smtp_host || 'smtp.example.com', maxlength: 253 }) : null,
      smtp_port: main ? input(saved.smtp_port, { placeholder: '587', inputmode: 'numeric', class: 'short', maxlength: 5 }) : null,
      imap_host: input(saved.imap_host, { placeholder: 'imap.example.com', maxlength: 253 }),
      imap_port: input(saved.imap_port, { placeholder: '993', inputmode: 'numeric', class: 'short', maxlength: 5 }),
      user: input(main ? saved.smtp_user : saved.user, { placeholder: main ? (o.profile || {}).email || '' : 'the address above', maxlength: 200 }),
      folders: input(main ? saved.imap_folders : saved.folders, { placeholder: 'INBOX', maxlength: 500 }),
      ssl: h('input', { type: 'checkbox', checked: saved.ssl === '1' }),
      tls_cert: h('textarea', { class: 'cert', spellcheck: 'false', placeholder: '-----BEGIN CERTIFICATE-----' }),
    };
    f.tls_cert.value = saved.tls_cert || '';
    const preset = (key) => (P[key] || {}).fill || {};
    // A mailbox set up for the first time starts with its provider's servers filled in.
    if (!saved.provider) for (const [key, value] of Object.entries(preset(current))) if (f[key] && !f[key].value) f[key].value = value;
    const guide = h('div', { class: 'guide' });
    const certBox = h('details', { open: Boolean(saved.tls_cert) || current === 'proton' });
    const showGuide = () => {
      const p = P[provider.value] || P.other;
      fill(guide, h('ol', { class: 'howto' }, p.steps.map((step) => h('li', {}, linkify(step)))), p.note ? h('p', { class: 'muted' }, linkify(p.note)) : null);
    };
    provider.addEventListener('change', () => {
      const before = preset(current), after = preset(provider.value);
      for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
        if (!f[key]) continue;
        if (key in after) f[key].value = after[key];
        else if (f[key].value === before[key]) f[key].value = '';
      }
      current = provider.value;
      if (current === 'proton') certBox.open = true;
      showGuide();
    });
    showGuide();

    const certNote = h('div', { class: 'result' }, saved.fingerprint ? h('p', { class: 'muted' }, 'Trusted now: SHA-256 ', h('span', { class: 'mono print' }, saved.fingerprint)) : null);
    const servers = () => Object.assign({ main, imap_host: f.imap_host.value, imap_port: f.imap_port.value, ssl: f.ssl.checked },
      main ? { smtp_host: f.smtp_host.value, smtp_port: f.smtp_port.value } : {});
    const fetchCert = btn('Fetch it from the server', async () => {
      const r = await act('mail_cert', servers());
      if (r.public) {
        f.tls_cert.value = '';
        fill(certNote, h('p', {}, r.said));
        return;
      }
      f.tls_cert.value = r.cert;
      fill(certNote, h('div', { class: 'note' },
        h('p', {}, 'Shown by ' + r.from + ': issued to ' + (r.subject || 'no name') + ' by ' + (r.issuer || 'no name') + (r.until ? ', valid until ' + r.until : '') + '.'),
        h('p', {}, 'SHA-256 ', h('span', { class: 'mono print' }, r.fingerprint)),
        h('p', {}, 'Save to trust it. Fetch it only while you know the server is yours, such as Bridge running beside this site.')));
    }, 'small');

    const values = () => Object.assign({ provider: provider.value, imap_host: f.imap_host.value, imap_port: f.imap_port.value, ssl: f.ssl.checked, tls_cert: f.tls_cert.value },
      main ? { smtp_host: f.smtp_host.value, smtp_port: f.smtp_port.value, smtp_user: f.user.value, imap_folders: f.folders.value }
        : { id: saved.id || '', address: f.address.value, user: f.user.value, folders: f.folders.value });
    // The server fills an empty server or port from the provider; the form shows what was kept.
    const save = async () => {
      if (main) {
        const r = await act('mail_settings', values());
        Object.assign(saved, r.mail, { provider: r.mail.provider || 'other' });
        for (const [key, name] of [['smtp_host', 'smtp_host'], ['smtp_port', 'smtp_port'], ['imap_host', 'imap_host'], ['imap_port', 'imap_port']]) f[key].value = r.mail[name];
      } else {
        const r = await act('mailbox_save', values());
        Object.assign(saved, r.mailbox);
        f.imap_host.value = r.mailbox.imap_host;
        f.imap_port.value = r.mailbox.imap_port;
      }
    };
    const password = h('input', { type: 'password', autocomplete: 'off', spellcheck: 'false' });
    const keep = h('input', { type: 'checkbox' });
    const checks = h('div', { class: 'result' });
    let form = null;
    const tester = btn('Save and test the connection', async () => {
      if (!form.reportValidity()) return;
      await save();
      let r;
      try {
        r = await act('mail_test', { mailbox: main ? 'main' : saved.id, password: password.value, remember: keep.checked });
      } finally {
        password.value = '';
      }
      fill(checks, h('ul', { class: 'log' }, r.checks.map((c) => h('li', {}, stamp(c.ok ? 'done' : 'refused', c.ok ? 'works' : 'failed'), ' ', h('strong', {}, c.what), '. ', c.said))));
    });
    form = formOf(async () => {
      const added = !main && !saved.id;
      await save();
      toast('Saved.');
      if (added) render();
    },
    main ? null : field('Address', f.address, 'Where brokers may write to you.'),
    field('Provider', provider),
    guide,
    main ? h('div', { class: 'grid2' }, field('Sending server', f.smtp_host), field('Sending port', f.smtp_port, '587, or 465 for SSL from the first byte.')) : null,
    h('div', { class: 'grid2' }, field('Reading server', f.imap_host, main ? 'Worked out from the sending server when empty.' : ''), field('Reading port', f.imap_port, '993 unless the guide says otherwise.')),
    h('div', { class: 'grid2' }, field('Sign-in name', f.user, 'Only if it is not the address.'), field('Folders to read', f.folders, 'Separated by commas. INBOX when empty.')),
    h('label', { class: 'check' }, f.ssl, 'SSL from the first byte on any port, instead of STARTTLS'),
    put(certBox, h('summary', {}, 'Certificate'),
      h('p', { class: 'muted' }, 'Only for a server that makes its own certificate, such as Proton Mail Bridge. Leave it empty for Gmail and other providers.'),
      field('Trusted certificate', f.tls_cert), h('div', { class: 'row' }, fetchCert), certNote),
    h('div', { class: 'row' }, h('button', { type: 'submit' }, 'Save')),
    h('h3', {}, 'Test'),
    field('App password', password, 'Used for the test only. It is never saved.'),
    h('label', { class: 'check' }, keep, 'Keep it in memory until the server restarts, so the daily read and the weekly routine can use it. It is never written to disk.'),
    h('div', { class: 'row' }, tester), checks);
    return form;
  }

  function mailboxesPanel(o) {
    const P = o.providers;
    const labelOf = (key) => (P[key] || P.other).label;
    return panel('Mailboxes',
      o.outlook ? h('div', { class: 'caution' }, h('p', {}, 'Outlook.com, Hotmail and Live take only Microsoft\'s own sign-in, so letters cannot be sent or replies read from here. Open each letter in your mail app instead.')) : null,
      o.profile ? [h('h3', {}, 'Main mailbox: ' + o.profile.email), h('p', { class: 'muted' }, 'Letters go out from it, and replies come back to it.'),
        o.outlook ? null : mailboxForm(o, Object.assign({}, o.mail), true)]
        : h('p', {}, 'Save your details first: the main mailbox is the email address given there.'),
      h('h3', {}, 'Other mailboxes to read'),
      h('p', { class: 'muted' }, 'Up to ' + o.mailboxes_most + ', only read and never sent from. Brokers often write to the address they already hold, and some send confirmation links there, so a mailbox brokers know is worth reading too.'),
      (o.mailboxes || []).map((m) => h('details', { class: 'mailbox' },
        h('summary', {}, m.address + ', ' + labelOf(m.provider) + (m.remembered ? ', password kept in memory' : '')),
        mailboxForm(o, Object.assign({}, m), false),
        h('div', { class: 'row' }, btn('Remove this mailbox', async () => {
          if (!confirm('Stop reading ' + m.address + '? Its settings go, and its password if one is kept in memory.')) return;
          await act('mailbox_remove', { id: m.id });
          toast('Removed.');
          render();
        }, 'small danger')))),
      (o.mailboxes || []).length < o.mailboxes_most ? h('details', { class: 'mailbox' }, h('summary', {}, 'Add a mailbox to read'), mailboxForm(o, {}, false)) : null);
  }

  VIEWS.details = async (box) => {
    const o = S.overview = await act('overview');
    const p = o.profile || {};
    const f = {
      name: h('input', { value: p.name || '', autocomplete: 'name', required: true, maxlength: 200 }),
      email: h('input', { type: 'email', value: p.email || '', autocomplete: 'email', required: true, maxlength: 200 }),
      email2: h('input', { value: p.email2 || '', maxlength: 1000 }),
      reply_only: h('input', { type: 'checkbox', checked: Boolean(p.reply_only) }),
      country: h('input', { value: p.country || '', autocomplete: 'country-name', maxlength: 200 }),
      city: h('input', { value: p.city || '', autocomplete: 'address-level2', maxlength: 200 }),
      region: h('input', { value: p.region || '', autocomplete: 'address-level1', maxlength: 200 }),
      place: h('select', { required: true }, h('option', { value: '' }, 'Choose'), o.places.map((x) => h('option', { value: x.key, selected: x.key === p.place }, x.label))),
      alias_domain: h('input', { value: p.alias_domain || '', placeholder: 'optout.example.com', maxlength: 200 }),
    };
    const result = h('div', { class: 'result' });
    put(box, ...head('02', 'Your details', 'What each letter carries. Never a street address, birthday, phone number or ID.'));
    put(box, panel(null, formOf(async () => {
      const args = {};
      for (const [key, input] of Object.entries(f)) args[key] = input.type === 'checkbox' ? input.checked : input.value;
      const r = await act('setup', args);
      fill(result, h('div', { class: 'note' },
        h('p', {}, 'Saved. Letters give brokers ' + r.emails.join(', ') + ' to find you by.'),
        r.rewritten.length ? h('p', {}, plural(r.rewritten.length, 'letter') + ' not sent yet now carry these details.') : null,
        r.drop_tip ? h('p', {}, linkify(r.drop_tip)) : null));
      toast('Saved.');
      counts();
    },
    h('div', { class: 'grid2' }, field('Full legal name', f.name), field('Email address', f.email, 'Brokers reply here, and letters are sent from it.')),
    field('Other email addresses brokers may hold', f.email2, 'Optional, separated by commas.'),
    h('label', { class: 'check' }, f.reply_only, 'My email address above is new, made only for these requests. Letters then give brokers only the other addresses to find me by.'),
    field('Where you live', f.place, 'Decides which law each letter quotes. Pick "Anywhere else" for a request under the broker\'s own policy.'),
    h('div', { class: 'grid3' }, field('Country or territory', f.country, 'Optional.'), field('Town or city', f.city, 'Optional.'), field('County, state or region', f.region, 'Optional.')),
    h('details', {}, h('summary', {}, 'Your own domain'), field('Catch-all domain', f.alias_domain, 'Optional. Each broker is then written from an address of its own at this domain.')),
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'primary' }, 'Save details'))), result));

    put(box, mailboxesPanel(o));
  };

  VIEWS.brokers = async (box) => {
    const F = S.bf || (S.bf = { text: '', region: '', show: 'all', page: 1 });
    put(box, ...head('03', 'Brokers', 'The companies registered as data brokers in California, Oregon and Texas, plus companies reported and checked by hand. You decide who gets a letter.'));
    const refreshed = h('div', { class: 'result' });
    put(box, panel(null, h('div', { class: 'row' }, btn('Refresh from the registries', async () => {
      const r = await act('brokers_refresh');
      fill(refreshed, h('p', {}, fmt(r.in_registry) + ' entries from ' + r.from + '. New to your list: ' + fmt(r.new) + '. With an email address: ' + fmt(r.with_email) + '. Removed: ' + fmt(r.dropped) + '.'));
      await load();
    }, 'primary')), refreshed));

    const search = h('input', { type: 'search', value: F.text, placeholder: 'Part of a name' });
    const region = h('select', {}, h('option', { value: '' }, 'Every region'));
    const show = h('select', {}, [['all', 'Everyone'], ['not_asked', 'Not asked yet'], ['asked', 'Asked'], ['skipped', 'Skipped'], ['unchecked', 'Unchecked'], ['imported', 'Imported']]
      .map(([v, l]) => h('option', { value: v, selected: v === F.show }, l)));
    const list = h('div', {});
    const uncheckedNote = h('div', {});
    const tick = ticker('broker', [
      ['Write to ticked', async (keys) => {
        const r = await act('letters_for', { keys });
        toast('Wrote ' + plural(r.written.length, 'letter') + '.' + (r.missed.length ? ' Not written: ' + r.missed.join(', ') + ' (asked already, skipped, form only, or for other places).' : ''), r.missed.length ? 'bad' : '');
        await load();
        tick.picked.clear();
        tick.show();
      }, 'primary'],
      ['Skip ticked', async (keys) => {
        if (!confirm('Skip ' + plural(keys.length, 'broker') + '? They are never written to, and letters to them that have not gone out are thrown away.')) return;
        await act('broker_skip', { keys });
        await load();
        tick.picked.clear();
        tick.show();
      }, 'danger'],
      ['Approve ticked', async (keys) => {
        if (!confirm('Approve ' + plural(keys.length, 'company', 'companies') + '? Do this only after looking at each address on the company\'s own website. Their letters can then be sent from here.')) return;
        const r = await act('broker_review', { keys });
        toast('Approved ' + plural(r.approved.length, 'company', 'companies') + '.');
        await load();
        tick.picked.clear();
        tick.show();
      }],
      ['Remove ticked', async (keys) => {
        if (!confirm('Remove the ticked companies you added or imported? Their letters that have not gone out are thrown away. Companies from the registries are not removed: skip those instead.')) return;
        const r = await act('broker_remove', { keys });
        toast('Removed ' + plural(r.removed.length, 'company', 'companies') + '.' + (r.kept.length ? ' Kept, because a letter already went: ' + r.kept.join(', ') + '.' : ''), r.kept.length ? 'bad' : '');
        await load();
        tick.picked.clear();
        tick.show();
      }, 'danger'],
    ]);
    put(box, uncheckedNote, h('div', { class: 'filters' }, field('Name', search), field('Region', region, 'Recorded coverage.'), field('Show', show)), tick.bar, list);

    let regionsFilled = false;
    let last = null;
    async function load() {
      const d = await act('brokers', F);
      last = d;
      fill(uncheckedNote, d.unchecked && F.show !== 'unchecked' ? h('div', { class: 'caution' },
        h('p', {}, plural(d.unchecked, 'company', 'companies') + ' on your list ' + (d.unchecked === 1 ? 'is' : 'are') + ' unchecked: imported from a file or added by an assistant. '
          + 'Their letters are written but not sent from here until you look at each and approve it.'),
        h('div', { class: 'row' }, btn('Show them', async () => { F.show = 'unchecked'; show.value = 'unchecked'; F.page = 1; await load(); }, 'small'))) : null);
      if (!regionsFilled) {
        regionsFilled = true;
        put(region, ...d.regions.map((r) => h('option', { value: r, selected: r === F.region }, r)), h('option', { value: 'unspecified', selected: F.region === 'unspecified' }, 'Region unspecified'));
      }
      fill(list, h('p', { class: 'muted' }, plural(d.matching, 'broker')),
        d.rows.length ? h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, ''), h('th', {}, 'Company'), h('th', {}, 'Contact'), h('th', {}, 'Where it stands'), h('th', {}, ''))),
          h('tbody', {}, d.rows.map(brokerRow))) : null,
        pager(d, (page) => { F.page = page; return load(); }));
    }
    function brokerRow(r) {
      const actions = [];
      if (!r.skipped && !r.requests.length && r.email && !r.elsewhere) {
        actions.push(btn('Write letter', async () => {
          const w = await act('letter_for', { key: r.key });
          toast('Letter written to ' + w.written[0].broker + '. It waits under Letters.');
          await load();
        }, 'small'));
      }
      if (r.unseen) {
        actions.push(btn('Approve', async () => {
          if (!confirm('Approve ' + r.name + '? Check first that ' + (r.email || r.form || 'its address') + ' is on the company\'s own website.')) return;
          await act('broker_review', { key: r.key });
          toast(r.name + ' approved. Its letters can be sent from here.');
          await load();
        }, 'small primary'));
      }
      actions.push(r.skipped ? btn('Put back', async () => { await act('broker_skip', { key: r.key, undo: true }); await load(); }, 'small')
        : btn('Skip', async () => {
          if (r.requests.length && !confirm('Skip ' + r.name + '? It is never written to again, and a letter to it that has not gone out is thrown away.')) return;
          await act('broker_skip', { key: r.key });
          await load();
        }, 'small'));
      if (r.removable) {
        actions.push(btn('Remove', async () => {
          if (!confirm('Remove ' + r.name + ' from your list? A letter to it that has not gone out is thrown away.')) return;
          await act('broker_remove', { key: r.key });
          await load();
        }, 'small danger'));
      }
      const pick = tick.box(r.key, r.name);
      if (tick.picked.has(r.key)) { pick.checked = true; tick.picked.set(r.key, pick); }
      return h('tr', { class: r.skipped ? 'skipped' : null }, h('td', { class: 'pick' }, pick),
        h('td', {}, r.name, r.business ? h('span', { class: 'tag' }, 'work contacts') : null, r.elsewhere ? h('span', { class: 'tag' }, 'other places') : null,
          r.unseen ? h('span', { class: 'tag' }, 'unchecked address') : null, r.website ? h('div', {}, ext(/^https?:/.test(r.website) ? r.website : 'https://' + r.website, r.website.replace(/^https?:\/\//, ''))) : null,
          r.imported ? h('div', { class: 'muted' }, 'Imported from ' + r.imported) : null,
          r.unseen && r.warnings.length ? h('ul', { class: 'warnings' }, r.warnings.map((w) => h('li', {}, w))) : null),
        h('td', {}, r.email ? h('span', { class: 'mono' }, r.email) : r.form ? ext(r.form, 'Form only') : h('span', { class: 'muted' }, 'none')),
        h('td', {}, r.status, r.requests.map((q) => h('div', {}, requestLink(q.ref), ' ', h('span', { class: 'muted' }, q.sent)))),
        h('td', { class: 'actions' }, actions));
    }
    const reload = () => { F.page = 1; run(null, load); };
    search.addEventListener('input', debounce(() => { F.text = search.value; reload(); }, 300));
    region.addEventListener('change', () => { F.region = region.value; reload(); });
    show.addEventListener('change', () => { F.show = show.value; reload(); });
    await load();

    put(box, importPanel(last, async (shown) => { if (shown) { F.show = shown; show.value = shown; F.page = 1; } await load(); }));

    const add = { name: h('input', { required: true, maxlength: 200 }), email: h('input', { type: 'email', required: true, maxlength: 200 }), website: h('input', { maxlength: 500, placeholder: 'https://' }) };
    put(box, panel('Add a broker',
      h('p', {}, 'A company on no list. Use only a privacy address published on the company\'s own website.'),
      formOf(async (form) => {
        const r = await act('broker_add', { name: add.name.value, email: add.email.value, website: add.website.value });
        form.reset();
        toast('Added ' + r.name + '.');
        await load();
      }, h('div', { class: 'grid3' }, field('Name', add.name), field('Privacy email', add.email), field('Website', add.website, 'Optional.')),
      h('div', { class: 'row' }, h('button', { type: 'submit' }, 'Add broker')))));

    const b = await act('business');
    const businessBox = h('div', {});
    const drawBusiness = (state) => fill(businessBox, 
      h('p', {}, state.what),
      h('p', { class: 'muted' }, plural(state.companies, 'company', 'companies') + ' on the list. ' + (state.written_to ? 'They are written to.' : 'They are not written to.')),
      h('div', { class: 'row' }, btn(state.written_to ? 'Stop writing to them' : 'Write to them too', async () => {
        if (state.written_to && !confirm('Stop writing to sellers of work contacts? Their letters that have not gone out are thrown away.')) return;
        drawBusiness(await act('business', { on: !state.written_to }));
      })));
    drawBusiness(b);
    put(box, panel('Sellers of work contacts', businessBox));
  };

  // Many brokers at once from a file. Where to get one is right beside it: each registry's page, its download, and a template.
  function importPanel(d, reload) {
    const file = h('input', { type: 'file', accept: '.csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    const result = h('div', { class: 'result' });
    const where = h('ul', { class: 'sources' }, d.import_sources.map((s) => h('li', {}, h('strong', {}, s.name), ': ',
      s.links.map(([label, url], i) => [i ? ' · ' : null, ext(url, label)]), h('div', { class: 'muted' }, s.how))));
    async function undo(id) {
      if (!confirm('Take every company from this import off your list? Letters to them that have not gone out are thrown away.')) return;
      const r = await act('broker_remove', { import: id });
      fill(result, h('p', {}, 'Removed ' + plural(r.removed.length, 'company', 'companies') + '.' + (r.kept.length ? ' Kept, because a letter already went: ' + r.kept.join(', ') + '.' : '')));
      await reload();
    }
    function report(r) {
      const read = Object.entries(r.columns).filter(([k]) => k !== 'status').map(([k, v]) => ({ name: 'name', email: 'email', website: 'website', rights_url: 'privacy page', evidence: 'evidence' }[k] + ' from "' + v + '"'));
      return h('div', { class: 'note' },
        h('p', {}, 'Read ' + plural(r.rows, 'row') + '. Added ' + plural(r.added, 'company', 'companies') + ', unchecked' + (r.warned ? ' (' + fmt(r.warned) + ' with warnings to look at)' : '') + '. Left out: ' + fmt(r.left_out_count) + '.'),
        h('p', { class: 'muted' }, 'Columns used: ' + read.join(', ') + '. ' + (r.domains ? 'Looked up the mail servers of ' + fmt(r.mail_checked) + ' of ' + plural(r.domains, 'domain') + '.' : '')),
        r.left_out.length ? h('details', {}, h('summary', {}, 'Left out and why'), h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, 'Row'), h('th', {}, 'Company'), h('th', {}, 'Why'))),
          h('tbody', {}, r.left_out.map((x) => h('tr', {}, h('td', {}, String(x.row)), h('td', {}, x.name), h('td', {}, x.why)))))) : null,
        r.added ? h('div', { class: 'row' }, btn('Look over the new companies', () => reload('unchecked'), 'small primary'), btn('Undo this import', () => undo(r.id), 'small danger')) : null);
    }
    return panel('Import a list',
      h('p', {}, 'Add many companies at once from a CSV or Excel (.xlsx) file: a state registry\'s download, or a list you made. Up to ' + fmt(d.import_most) + ' a file. '
        + 'Each company is checked, then added unchecked: its letters are written but not sent from here until you approve it.'),
      h('h3', {}, 'Where to get a list'), where,
      h('h3', {}, 'Your own list'),
      h('p', {}, 'One company per row, with headings in the first row: name, email (its privacy address), website, rights_url (its privacy request page) and evidence (a page that shows it is a broker). '
        + 'Only name is required, with an email, website or privacy page. The registry downloads above import as they are.'),
      h('div', { class: 'row' }, btn('Download the template', () => download('broker-list-template.csv', d.import_template, 'text/csv'), 'small')),
      h('h3', {}, 'What is checked'),
      h('ul', {}, ['An address at a free mailbox (Gmail, Outlook, Proton and the like) is left out: anyone can open one.',
        'An address whose domain does not exist or takes no mail is left out. This looks up each domain\'s mail server once.',
        'A company already on your list, by name or by address, or listed twice in the file, is left out.',
        'An inactive or expired registration is left out, when the file says so.',
        'An address on a different domain from the company\'s website, or with no website to compare, is added with a warning to look at.'].map((x) => h('li', {}, x))),
      formOf(async () => {
        const f = await readFileData(file, 4 * 1024 * 1024);
        fill(result, h('p', { class: 'muted' }, 'Reading ' + f.name + ' and looking up each domain. A long list takes up to a minute.'));
        const r = await act('broker_import', f);
        file.value = '';
        fill(result, report(r));
        toast('Added ' + plural(r.added, 'company', 'companies') + ', unchecked.');
        await reload();
      }, field('File', file, 'CSV or .xlsx.'), h('div', { class: 'row' }, h('button', { type: 'submit', class: 'primary' }, 'Import'))), result);
  }

  function letterCard(item, gone, tick) {
    const isFirst = item.label === 'request';
    let card;
    const actions = h('div', { class: 'row' },
      ext(item.mailto, 'Open in my mail app', 'btn small primary'), ext(item.gmail, 'Open in Gmail', 'btn small'),
      copyButton('Copy address', item.to), copyButton('Copy subject', item.subject), copyButton('Copy letter', item.body),
      btn('Mark sent', async () => {
        await act('mark_sent', { refs: [item.key] });
        toast('Recorded as sent. The deadline starts today.');
        gone(card);
      }, 'small'),
      btn('Leave out', async () => {
        const words = isFirst ? 'Leave out ' + item.broker + '? It is never written to, and you can put it back on the Brokers page.'
          : 'Set this ' + item.kind + ' aside? It is not counted as sent.';
        if (!confirm(words)) return;
        await act('set_aside', { key: item.key });
        gone(card);
      }, 'small danger'));
    card = h('article', { class: 'card' },
      h('header', {}, h('label', { class: 'pick' }, tick ? tick.box(item.key, item.broker) : null, h('strong', {}, item.broker), isFirst ? null : h('span', { class: 'tag' }, item.kind)), requestLink(item.ref)),
      h('div', { class: 'body' },
        h('dl', { class: 'meta' }, h('dt', {}, 'To'), h('dd', { class: 'mono' }, item.to),
          item.from !== S.overview?.profile?.email ? [h('dt', {}, 'From'), h('dd', { class: 'mono' }, item.from)] : null,
          h('dt', {}, 'Subject'), h('dd', {}, item.subject)),
        item.held ? h('div', { class: 'caution' }, h('p', {}, item.held_why
          ? 'This company was ' + item.held_why + ' and nobody has checked its address, so its letter is not sent from here. Check the address on the company\'s website, then approve it on the Brokers page or send this one yourself.'
          : 'Added by an assistant: nobody has checked this address, so it is never sent from here. Check it on the company\'s website and send it yourself.')) : null,
        item.paste ? h('p', { class: 'muted' }, 'This letter is too long for some mail apps to open in one go. If it opens empty, copy the letter and paste it in.') : null,
        actions, h('details', {}, h('summary', {}, 'Letter'), h('pre', {}, item.body))));
    return card;
  }

  // The app password field, with the choice to keep it in memory until the server restarts.
  function passwordBox(o) {
    const input = h('input', { type: 'password', autocomplete: 'off', spellcheck: 'false' });
    const keep = h('input', { type: 'checkbox' });
    return {
      input, keep,
      parts: [field('App password', input, o.remembered ? 'Optional: one is kept in memory for this person.' : ''),
        o.remembered ? null : h('label', { class: 'check' }, keep, 'Keep it in memory until the server restarts, so the weekly routine can use it. It is never written to disk.')],
      args() { return { password: input.value, remember: keep.checked }; },
      clear() { input.value = ''; },
    };
  }

  // Pages that write letters or read replies need the details the letters carry.
  async function needProfile(box) {
    const o = S.overview = await act('overview');
    if (o.profile) return o;
    put(box, h('div', { class: 'note' }, h('p', {}, 'Enter your details first: the letters carry them.'), h('a', { class: 'btn primary', href: '#/details' }, 'Your details')));
    return null;
  }

  VIEWS.letters = async (box) => {
    put(box, ...head('04', 'Letters', 'Every email waiting to go: first letters, answers, reminders and final notices. Each goes from your own mailbox.'));
    if (!await needProfile(box)) return;
    const d = await act('outbox');
    const limit = h('input', { type: 'number', min: 1, max: 200, value: 20, class: 'short' });
    const match = h('input', { placeholder: 'Any', maxlength: 200 });
    put(box, panel('Write letters',
      h('p', {}, 'Letters go to brokers not asked yet, in name order. Each carries your name and email address, plus any other emails and location you entered.'),
      formOf(async () => {
        const r = await act('letters_write', { limit: limit.value, match: match.value });
        toast(r.written.length ? 'Wrote ' + plural(r.written.length, 'letter') + '.' : 'No broker left to write to' + (match.value ? ' with that name.' : '.'));
        render();
      }, h('div', { class: 'grid2' }, field('How many', limit), field('Only companies whose name contains', match, 'Optional.')),
      h('div', { class: 'row' }, h('button', { type: 'submit', class: 'primary' }, 'Write letters')))));

    if (!d.items.length) {
      put(box, h('p', { class: 'muted' }, 'Nothing waiting to send.'));
      return;
    }
    const password = passwordBox(S.overview);
    const count = h('input', { type: 'number', min: 1, max: 200, value: Math.min(20, d.items.length), class: 'short' });
    const sendResult = h('div', { class: 'result' });
    let sending;
    if (d.outlook) {
      sending = h('div', { class: 'caution' }, h('p', {}, 'Outlook.com, Hotmail and Live take only Microsoft\'s own sign-in, so the server cannot send for you. Use "Open in my mail app" on each letter.'));
    } else if (!d.smtp_host) {
      sending = h('p', {}, 'The tool does not know your provider\'s sending server. Enter it under ', h('a', { href: '#/details' }, 'Your details'), ', or use the buttons on each letter.');
    } else {
      sending = formOf(async () => {
        const n = Number(count.value || 20);
        if (!confirm('Send up to ' + plural(n, 'first letter') + ', and every follow-up waiting, from ' + d.from + ' through ' + d.smtp_host + '? Letters go out about two seconds apart.')) return;
        let r;
        try {
          r = await act('send', Object.assign(password.args(), { limit: n }));
        } finally {
          password.clear();
        }
        fill(sendResult, h('div', { class: 'note' }, h('p', {}, 'Sent ' + plural(r.sent.length, 'email') + '. ' + fmt(r.left) + ' still waiting.'),
          r.held.length ? h('p', {}, r.held_note) : null));
        toast('Sent ' + plural(r.sent.length, 'email') + '.');
        render();
      }, h('p', {}, 'Sends through ' + d.smtp_host + ' as ' + d.from + '. It needs an app password, made in your mail account\'s security settings once two-step sign-in is on. It is used for this run and never saved to disk.'),
      h('div', { class: 'grid2' }, password.parts[0], field('First letters to send', count, 'Follow-ups always go.')), password.parts[1],
      h('div', { class: 'row' }, h('button', { type: 'submit', class: 'primary' }, 'Send from my mailbox')));
    }
    let left = d.items.length;
    const waiting = h('h2', {}, plural(left, 'email') + ' waiting');
    put(box, panel(null, waiting,
      h('p', {}, 'Either send them all from here, or open each one in your mail app and press send there. Mark each one sent so its deadline starts.'),
      sending, sendResult,
      h('div', { class: 'row' }, btn('I sent them all myself', async () => {
        if (!confirm('Record every email on this page as sent? Do this only once they have gone out from your mailbox.')) return;
        const r = await act('mark_sent', { refs: 'all' });
        toast('Recorded ' + plural(r.marked.length, 'email') + ' as sent.');
        render();
      }, 'small'))));
    if (d.held_note) put(box, h('div', { class: 'caution' }, h('p', {}, d.held_note)));
    // A card that was sent or left out goes away where it is, so working down a long list does not jump to the top.
    const gone = (card) => {
      card.remove();
      left -= 1;
      waiting.textContent = plural(left, 'email') + ' waiting';
      counts();
      if (!left) render();
    };
    const cards = new Map();
    const tick = ticker('letter', [
      ['Mark ticked sent', async (keys) => {
        if (!confirm('Record ' + plural(keys.length, 'email') + ' as sent? Do this only once they have gone out from your mailbox.')) return;
        await act('mark_sent', { refs: keys });
        toast('Recorded ' + plural(keys.length, 'email') + ' as sent.');
        render();
      }, 'primary'],
      ['Leave ticked out', async (keys) => {
        if (!confirm('Leave out ' + plural(keys.length, 'email') + '? A first letter left out means that broker is never written to; a follow-up is set aside and not counted as sent.')) return;
        await act('set_aside', { keys });
        toast('Left out ' + plural(keys.length, 'email') + '.');
        render();
      }, 'danger'],
    ]);
    put(box, tick.bar, h('div', {}, d.items.map((item) => {
      const card = letterCard(item, gone, tick);
      cards.set(item.key, card);
      return card;
    })));
  };

  VIEWS.forms = async (box) => {
    put(box, ...head('05', 'Forms', 'Brokers that will not act on an email, or publish no email address. You fill in their form; the copy buttons hold exactly what to give them.'));
    if (!await needProfile(box)) return;
    const d = await act('forms');
    const prepare = h('input', { type: 'number', min: 1, max: 100, value: 10, class: 'short' });
    const match = h('input', { placeholder: 'Any', maxlength: 200 });
    put(box, panel('Prepare form sheets',
      h('p', {}, 'For brokers with no email address: a sheet with their form and your request text.'),
      formOf(async () => {
        const r = await act('forms', { prepare: prepare.value, match: match.value });
        toast(r.prepared ? 'Prepared ' + plural(r.prepared, 'form sheet') + '.' : 'No broker without an email address is left' + (match.value ? ' with that name.' : '.'));
        render();
      }, h('div', { class: 'grid2' }, field('How many', prepare), field('Only companies whose name contains', match, 'Optional.')),
      h('div', { class: 'row' }, h('button', { type: 'submit' }, 'Prepare')))));
    if (!d.items.length) {
      put(box, h('p', { class: 'muted' }, 'No forms waiting.'));
      return;
    }
    const e = d.enter;
    put(box, h('div', { class: 'note' },
      h('p', {}, 'Pick "delete" and "do not sell or share". Give only what is here. Do their CAPTCHA and press submit yourself. If a form demands a photo of your ID, close it and press "It demands my ID": the request carries on without it.'),
      h('div', { class: 'row' }, copyButton('Copy name', e.name), e.emails.map((a, i) => copyButton(i ? 'Copy other email' : 'Copy email', a)),
        e.city ? copyButton('Copy town', e.city) : null, e.region ? copyButton('Copy region', e.region) : null, e.country ? copyButton('Copy country', e.country) : null)));
    for (const item of d.items) {
      const asks = h('div', {}, item.asks ? h('p', {}, h('strong', {}, 'What it asks: '), item.asks) : null);
      put(box, h('article', { class: 'card' },
        h('header', {}, h('div', {}, h('strong', {}, item.broker), item.reminder ? h('span', { class: 'tag' }, 'reminder') : null), requestLink(item.ref)),
        h('div', { class: 'body' }, asks,
          h('div', { class: 'row' }, ext(item.form, 'Open their form', 'btn small primary'),
            item.form ? btn('Check what it asks', async () => {
              const r = await act('form_check', { ref: item.ref });
              fill(asks, h('p', {}, h('strong', {}, 'What it asks: '), r.meaning));
            }, 'small') : null,
            copyButton('Copy request text', item.body),
            btn('I submitted it', async () => {
              await act('mark_sent', { refs: [item.ref] });
              toast('Recorded as submitted. The deadline starts today.');
              render();
            }, 'small'),
            btn('It demands my ID', async () => {
              const r = await act('form_noid', { ref: item.ref });
              toast(r.meaning || 'Recorded.');
              render();
            }, 'small danger')),
          h('details', {}, h('summary', {}, 'Request text'), h('pre', {}, item.body)))));
    }
  };

  function replyCard(r, pasted) {
    const help = h('div', {});
    if (r.kind === 'unclear' && pasted) {
      fill(help, h('div', { class: 'row' }, btn('Ask the model what it means', async () => {
        const g = await act('suggest_meaning', { text: pasted.text });
        fill(help, h('div', { class: 'note' },
          h('p', {}, 'The model reads it as ', h('strong', {}, g.kind.replace(/_/g, ' ')), ': ' + g.meaning),
          g.why ? h('p', { class: 'muted' }, g.why) : null,
          g.phrase ? h('p', {}, 'Words to teach: ', h('span', { class: 'mono' }, '"' + g.phrase + '"')) : h('p', {}, g.note),
          g.phrase ? h('div', { class: 'row' }, btn('Teach this and read it again', async () => {
            await act('teach', { kind: g.kind, phrase: g.phrase });
            const again = await act('reply', { ref: pasted.ref, text: pasted.text, eml: pasted.eml });
            pasted.done(replyCard(again, pasted));
          }, 'small primary')) : null,
          h('p', { class: 'muted' }, 'A suggestion from a language model. Check it against the reply before you teach it.')));
      }, 'small')));
    }
    return h('article', { class: 'card' },
      h('header', {}, h('div', {}, h('strong', {}, r.broker || 'Reply'), ' ', r.ref ? requestLink(r.ref) : null), kindStamp(r.kind)),
      h('div', { class: 'body' },
        r.subject ? h('p', { class: 'muted' }, 'Subject: ' + r.subject) : null,
        r.meaning ? h('p', {}, linkify(r.meaning)) : null,
        r.reads_as ? h('p', { class: 'muted' }, 'It reads as: ' + String(r.reads_as).replace(/_/g, ' ')) : null,
        r.their_ref ? h('p', {}, 'Their number for it: ', h('span', { class: 'mono' }, r.their_ref)) : null,
        r.form ? h('div', { class: 'row' }, ext(r.form, 'Open their form', 'btn small')) : null,
        r.answer ? [h('h3', {}, 'Your answer'),
          h('p', { class: 'muted' }, r.answer.to ? 'Written, not sent. It waits under Letters, addressed to ' + r.answer.to + '.' : 'They publish no email address: send it through their form.'),
          h('pre', {}, r.answer.body)] : null, help));
  }

  VIEWS.replies = async (box) => {
    put(box, ...head('06', 'Replies', 'What a broker wrote back, read for what it means, with your answer written. Nothing here clicks a link or sends an ID.'));
    const o = await needProfile(box);
    if (!o) return;
    const ref = h('input', { placeholder: 'req-1a2b3c4d', maxlength: 40, class: 'mono' });
    const reply = h('textarea', { required: true, placeholder: 'Paste their whole email, subject line included.' });
    const result = h('div', { class: 'result' });
    const file = h('input', { type: 'file', accept: '.eml,.txt,message/rfc822,text/plain' });
    let eml = false;
    file.addEventListener('change', () => run(null, async () => {
      const f = await readFile(file, 2 * 1024 * 1024);
      eml = /\.eml$/i.test(f.name) || /^(from|subject|received|return-path|delivered-to|message-id):/im.test(f.text.slice(0, 2000));
      reply.value = f.text;
      toast('Loaded ' + f.name + '. Press "Read it".');
    }));
    reply.addEventListener('input', () => { eml = false; });
    put(box, panel('Paste a reply', formOf(async () => {
      const pasted = { ref: ref.value, text: reply.value, eml, done: (card) => fill(result, card) };
      const r = await act('reply', { ref: pasted.ref, text: pasted.text, eml });
      fill(result, replyCard(r, pasted));
      counts();
    }, field('Their reply', reply), h('div', { class: 'grid2' }, field('Or load a saved email', file, 'A .eml or .txt file.'), field('Reference', ref, 'Optional when the reply contains it.')),
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'primary' }, 'Read it'))), result));

    // One password field for each mailbox that can be read: the main one, unless it is Outlook, and the others.
    const boxes = (o.outlook ? [] : [{ id: 'main', address: o.profile.email, remembered: o.remembered }])
      .concat((o.mailboxes || []).map((m) => ({ id: m.id, address: m.address, remembered: m.remembered })))
      .map((b) => Object.assign(b, { input: h('input', { type: 'password', autocomplete: 'off', spellcheck: 'false' }) }));
    const keep = h('input', { type: 'checkbox' });
    const found = h('div', { class: 'result' });
    const several = boxes.length > 1;
    put(box, panel('Read my mailbox',
      o.outlook ? h('div', { class: 'caution' }, h('p', {}, 'Outlook.com, Hotmail and Live cannot be read from here. Paste each reply above.')) : null,
      boxes.length ? [
        h('p', {}, 'Opens ' + (several ? 'each mailbox' : 'your mailbox') + ' read-only and reads only mail about your requests, from the broker\'s own domain. Messages are not marked as read. '
          + (several ? 'Each app password is used for this run and never saved; a mailbox left empty is passed over unless its password is kept in memory.' : 'The app password is used for this run and never saved.')),
        formOf(async () => {
          const args = { remember: keep.checked, passwords: {} };
          for (const b of boxes) {
            if (b.id === 'main') args.password = b.input.value;
            else args.passwords[b.id] = b.input.value;
          }
          let r;
          try {
            r = await act('inbox', args);
          } finally {
            boxes.forEach((b) => { b.input.value = ''; });
          }
          fill(found, r.mailboxes.length > 1
            ? h('ul', { class: 'log' }, r.mailboxes.map((m) => h('li', {}, h('strong', {}, m.address), ': ', m.problem || plural(m.read, 'new reply', 'new replies') + '.')))
            : h('p', {}, plural(r.replies.length, 'new reply', 'new replies') + '.'),
          r.missing_folders.length ? h('div', { class: 'caution' }, h('p', {}, 'Not read, because there is no folder named: ' + r.missing_folders.join(', '))) : null,
          r.replies.map(replyCard));
          counts();
        },
        boxes.map((b) => field(several ? 'App password for ' + b.address : 'App password', b.input, b.remembered ? 'Optional: one is kept in memory.' : '')),
        boxes.every((b) => b.remembered) ? null : h('label', { class: 'check' }, keep, 'Keep ' + (several ? 'them' : 'it') + ' in memory until the server restarts, so the daily read and the weekly routine can use ' + (several ? 'them' : 'it') + '. Never written to disk.'),
        h('div', { class: 'row' }, h('button', { type: 'submit' }, several ? 'Check my mailboxes' : 'Check my mailbox')))] : null,
      h('p', { class: 'muted' }, 'Providers, servers and other mailboxes are set under ', h('a', { href: '#/details' }, 'Your details'), '.'),
      found));

    const kind = h('select', {}, o.kinds.map((k) => h('option', { value: k }, k.replace(/_/g, ' '))));
    const rules = h('div', { class: 'result' });
    const phrase = h('input', { maxlength: 300, placeholder: 'please use our online form' });
    put(box, panel('Teach it a reply',
      h('p', {}, 'When a reply reads as "unclear" and you can see what it means, give its meaning and 2 to 12 words copied from it. The next one like it is read correctly. No names, numbers, addresses or links.'),
      formOf(async (form) => {
        const r = await act('teach', { kind: kind.value, phrase: phrase.value });
        form.reset();
        toast('Learned. Rules you taught it: ' + r.rules_you_taught + '. Paste the reply again.');
        await showRules();
      }, h('div', { class: 'grid2' }, field('What it meant', kind), field('Words from the reply', phrase)),
      h('div', { class: 'row' }, h('button', { type: 'submit' }, 'Teach'))), rules));
    async function showRules() {
      const r = await act('shared_rules');
      fill(rules, r.rules.length ? [h('h3', {}, 'Rules you taught it'),
        h('p', { class: 'muted' }, 'Nothing about you is in these. Post them as an issue on the tool\'s project page and every copy learns them.'),
        h('pre', {}, r.rules.join('\n')), h('div', { class: 'row' }, copyButton('Copy rules', r.rules.join('\n')), ext(ISSUES, 'Open the project\'s issues', 'btn small'))] : null);
    }
    await showRules();
  };

  VIEWS.requests = async (box, which) => {
    const F = S.rf || (S.rf = { text: '', page: 1 });
    F.state = which || '';
    put(box, ...head('07', 'Requests', 'Every request on one line: its reference, the company, where it stands, and the company\'s own number once a reply gives one.'));
    const search = h('input', { type: 'search', value: F.text, placeholder: 'Company or reference' });
    const state = h('select', {}, h('option', { value: '' }, 'Any'), h('option', { value: 'overdue', selected: F.state === 'overdue' }, 'past the deadline'));
    const list = h('div', {});
    put(box, h('div', { class: 'filters' }, field('Search', search), field('Where it stands', state), h('div', {})), list);
    let filled = false;
    async function load() {
      const d = await act('requests', F);
      if (!filled) {
        filled = true;
        put(state, ...Object.entries(d.words).map(([k, w]) => h('option', { value: k, selected: k === F.state }, w)));
      }
      fill(list, h('p', { class: 'muted' }, plural(d.matching, 'request')),
        d.rows.length ? h('table', {},
          h('thead', {}, h('tr', {}, ['Reference', 'Company', 'Where it stands', 'Sent', 'Due', 'Their number'].map((t) => h('th', {}, t)))),
          h('tbody', {}, d.rows.map((r) => h('tr', {}, h('td', {}, requestLink(r.ref)), h('td', {}, r.broker),
            h('td', {}, stamp(r.overdue ? 'overdue' : r.state, r.overdue ? 'past deadline' : r.words)),
            h('td', { class: 'mono' }, r.sent), h('td', { class: 'mono' }, r.due), h('td', { class: 'mono' }, r.theirs))))) : null,
        pager(d, (page) => { F.page = page; return load(); }));
    }
    search.addEventListener('input', debounce(() => { F.text = search.value; F.page = 1; run(null, load); }, 300));
    state.addEventListener('change', () => { location.hash = '#/requests/' + state.value; });
    await load();
  };

  VIEWS.request = async (box, ref) => {
    const r = await act('request', { ref });
    put(box, h('div', { class: 'kicker' }, h('a', { href: '#/requests' }, '§ 07 Requests')), h('h1', {}, r.broker.name),
      h('p', {}, h('span', { class: 'mono' }, r.ref), ' ', stamp(r.state, r.words)),
      h('div', { class: 'row noprint' }, h('button', { type: 'button', class: 'small', onclick: () => window.print() }, 'Print or save as PDF')),
      h('p', { class: 'printonly' }, 'Record printed ' + new Date().toLocaleString() + ' from the requests kept for ' + (S.overview?.profile?.name || '') + '.'));
    const theirs = h('input', { value: r.their_ref, maxlength: 60, class: 'mono' });
    put(box, panel(null,
      h('dl', { class: 'meta' },
        h('dt', {}, 'Law'), h('dd', {}, r.law),
        h('dt', {}, 'Sent'), h('dd', { class: 'mono' }, r.sent || 'not yet'),
        h('dt', {}, 'Due'), h('dd', { class: 'mono' }, r.due || ''),
        h('dt', {}, 'Address'), h('dd', { class: 'mono' }, r.broker.email || 'none published'),
        r.broker.website ? [h('dt', {}, 'Website'), h('dd', {}, ext(/^https?:/.test(r.broker.website) ? r.broker.website : 'https://' + r.broker.website, r.broker.website))] : null,
        h('dt', {}, 'From'), h('dd', {}, r.broker.source)),
      formOf(async () => {
        await act('their_ref', { ref: r.ref, number: theirs.value });
        toast('Their number is noted.');
      }, field('Their number for it', theirs, 'As the company wrote it, from a reply the reader missed.'), h('div', { class: 'row' }, h('button', { type: 'submit', class: 'small' }, 'Save number')))));
    if (r.form_waiting) {
      put(box, panel('Their form', r.asks ? h('p', {}, h('strong', {}, 'What it asks: '), r.asks) : null,
        h('div', { class: 'row' }, ext(r.form, 'Open their form', 'btn small primary'), h('a', { class: 'btn small', href: '#/forms' }, 'Forms page'))));
    }
    if (r.waiting.length) {
      put(box, panel('Waiting to send', h('ul', { class: 'plain' }, r.waiting.map((w) => h('li', {}, w.label + ': ' + w.subject + ' (to ' + w.to + ')'))),
        h('div', { class: 'row' }, h('a', { class: 'btn small', href: '#/letters' }, 'Letters'))));
    }
    put(box, panel('Record', h('ol', { class: 'log' }, r.log.map((line) => h('li', {}, line)))));
    put(box, panel('The request', h('p', {}, h('strong', {}, r.subject)), h('pre', {}, r.body)));
    if (r.regulator.name) {
      put(box, panel('Where to complain', h('p', {}, 'If they refuse or stay silent after a reminder, complain to ' + r.regulator.name + '.'), h('p', {}, linkify(r.regulator.how)),
        h('p', { class: 'muted' }, 'Include this record: the request, the dates above, anything they wrote back, and your reminder.')));
    }
  };

  VIEWS.chase = async (box) => {
    put(box, ...head('08', 'Chase', 'Reminders for brokers past their deadline, and where to complain about the ones that refused or never answered.'));
    if (!await needProfile(box)) return;
    const result = h('div', {});
    put(box, panel(null, h('p', {}, 'Writes a reminder for each broker past its deadline that has had none yet. Reminders wait under Letters; nothing is sent.'),
      h('div', { class: 'row' }, btn('Write reminders and list complaints', async () => {
        const r = await act('chase');
        fill(result, 
          h('h2', {}, plural(r.reminders.length, 'reminder') + ' written'),
          r.reminders.length ? h('ul', { class: 'plain' }, r.reminders.map((m) => h('li', {}, h('strong', {}, m.broker), ' ', requestLink(m.ref), m.to ? ', to ' + m.to : ', on the Forms page'))) : h('p', { class: 'muted' }, 'Nobody new is late.'),
          h('h2', {}, plural(r.complaints.length, 'complaint') + ' ready'),
          r.complaints.length ? r.complaints.map((c) => h('article', { class: 'card' },
            h('header', {}, h('strong', {}, c.broker), requestLink(c.ref)),
            h('div', { class: 'body' }, h('p', {}, 'It ' + c.why + '. Complain to ' + c.regulator + '.'), h('p', {}, linkify(c.how)), h('p', { class: 'muted' }, 'Include: ' + c.include)))) : h('p', { class: 'muted' }, 'No complaints are due.'));
        counts();
      }, 'primary'))), result);
  };

  VIEWS.more = async (box) => {
    put(box, ...head('09', 'More', 'Free official steps beyond brokers, the big platforms, and a password check.'));
    if (!await needProfile(box)) return;
    const m = await act('more');
    put(box, panel('Free steps where you live', m.steps.length ? h('ul', { class: 'plain' }, m.steps.map((s) => h('li', {}, linkify(s)))) : h('p', { class: 'muted' }, 'None listed for where you live.')));

    const search = h('input', { type: 'search', placeholder: 'Part of a name' });
    const list = h('div', {});
    async function loadApps() {
      const d = await act('apps', { text: search.value });
      fill(list, d.platforms.length ? h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, 'Company'), h('th', {}, 'Their pages'), h('th', {}, ''))),
        h('tbody', {}, d.platforms.map((p) => h('tr', {}, h('td', {}, p.name),
          h('td', {}, [ext(p.their_privacy_page, 'Privacy'), ext(p.download_your_data_first, 'Download your data'), ext(p.close_your_account_yourself, 'Close your account')].filter(Boolean).map((a) => [a, ' '])),
          h('td', { class: 'actions' }, p.letter.startsWith('letters') && p.key ? btn('Write a letter', async () => {
            const w = await act('letter_for', { key: p.key });
            toast('Letter written to ' + w.written[0].broker + '. It leaves your account alone. It waits under Letters.');
          }, 'small') : h('span', { class: 'muted' }, 'no privacy email')))))) : h('p', { class: 'muted' }, 'None found.'));
    }
    search.addEventListener('input', debounce(() => run(null, loadApps), 300));
    put(box, panel('Social media, shops and big tech',
      h('p', {}, 'Never written to unless you choose one here. That letter leaves your account alone; only you can close an account. Download your data first if you want it.'),
      field('Name', search), list));
    await loadApps();

    const hide = h('input', { type: 'checkbox' });
    const backupFile = h('input', { type: 'file', accept: '.json,application/json' });
    put(box, panel('Your record',
      h('p', {}, 'Every request as a spreadsheet. The companies a person wrote to say a lot about that person: tick the box to leave their names out of a list you mean to share.'),
      h('label', { class: 'check' }, hide, 'Leave company names out'),
      h('div', { class: 'row' }, btn('Download CSV', async () => {
        const r = await act('export', { hide: hide.checked });
        download(r.name, r.csv, 'text/csv');
      }, 'small')),
      h('h3', {}, 'Backup'),
      h('p', {}, 'The whole record for this person as one file: details, broker list, letters, replies and dates. Keep it somewhere private; it holds the name and email address the letters carry.'),
      h('div', { class: 'row' }, btn('Download backup', async () => {
        const r = await act('backup');
        download('fdb-backup-' + (r.label || 'person').replace(/[^A-Za-z0-9-]+/g, '-') + '-' + r.made + '.json', JSON.stringify(r, null, 1), 'application/json');
      }, 'small')),
      h('p', {}, 'Restore goes only into a person with no requests yet, so an older backup cannot make the tool forget letters that went out since. To restore, add a new person, open them, and load the file here.'),
      h('div', { class: 'grid2' }, field('Backup file', backupFile)),
      h('div', { class: 'row' }, btn('Restore', async () => {
        const f = await readFile(backupFile, 30 * 1024 * 1024);
        let data;
        try { data = JSON.parse(f.text); } catch (e) { throw new Error('That file is not a backup.'); }
        const r = await act('restore', { backup: data });
        toast('Restored ' + plural(r.requests, 'request') + ' and ' + plural(r.brokers, 'broker') + '.');
        location.hash = '#/overview';
      }, 'small danger'))));

    const password = h('input', { type: 'password', autocomplete: 'off' });
    const verdict = h('div', { class: 'result' });
    put(box, panel('Is a password of mine in a leak?',
      h('p', {}, 'Only the first five characters of its SHA-1 fingerprint leave this server, to Have I Been Pwned. The password is not kept.'),
      formOf(async () => {
        let r;
        try {
          r = await call('/api/password-check', { password: password.value });
        } finally {
          password.value = '';
        }
        fill(verdict, h('div', { class: r.leaked ? 'caution' : 'note' }, h('p', {}, r.verdict)));
      }, field('Password', password), h('div', { class: 'row' }, h('button', { type: 'submit' }, 'Check'))), verdict));
  };

  VIEWS.people = async (box) => {
    S.people = (await call('/api/people')).people;
    put(box, ...head('', 'People', 'One copy can look after a household. Each person has their own details, letters and record. Letters go out in that person\'s name, so send them from that person\'s mailbox.'));
    if (S.people.length) {
      put(box, h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, 'Person'), h('th', {}, ''))),
        h('tbody', {}, S.people.map((p) => {
          const confirmBox = h('div', {});
          return h('tr', {}, h('td', {}, h('strong', {}, p.label), p.id === S.pid ? h('span', { class: 'tag' }, 'open') : null, confirmBox),
            h('td', { class: 'actions' },
              btn('Open', () => { choose(p.id); location.hash = '#/overview'; }, 'small'),
              btn('Rename', async () => {
                const label = prompt('New name for ' + p.label, p.label);
                if (!label) return;
                S.people = (await call('/api/people/' + p.id + '/rename', { label })).people;
                render();
              }, 'small'),
              btn('Remove', () => {
                const typed = h('input', { maxlength: 60, placeholder: p.label });
                fill(confirmBox, h('div', { class: 'caution' },
                  h('p', {}, 'This deletes every record kept for ' + p.label + ': details, letters, replies and deadlines. It cannot be undone. Type their name to confirm.'),
                  typed, h('div', { class: 'row' }, btn('Remove for good', async () => {
                    S.people = (await call('/api/people/' + p.id + '/remove', { confirm: typed.value })).people;
                    if (S.pid === p.id) choose(S.people[0] ? S.people[0].id : '');
                    toast('Removed.');
                    render();
                  }, 'small danger'))));
              }, 'small danger')));
        }))));
    } else {
      put(box, h('div', { class: 'note' }, h('p', {}, 'Nobody yet. Add the first person: their requests, deadlines and replies are kept apart from everyone else\'s.')));
    }
    const label = h('input', { required: true, maxlength: 60, placeholder: 'A first name is enough' });
    put(box, panel('Add a person', formOf(async () => {
      const r = await call('/api/people', { label: label.value });
      S.people = r.people;
      choose(r.id);
      location.hash = '#/details';
    }, field('Who is this for?', label, 'Shown only here. The letters use the full name entered under Your details.'),
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'primary' }, 'Add person')))));
  };

  function chatLine(m) {
    if (m.role === 'user') return h('div', { class: 'msg you' }, h('div', { class: 'speaker' }, 'You'), h('div', { class: 'said' }, m.content));
    if (m.role === 'event') return h('div', { class: 'msg event' }, h('div', { class: 'said' }, m.content));
    if (m.role === 'tool') return h('details', { class: 'msg tool' }, h('summary', {}, 'What ' + m.name.replace(/_/g, ' ') + ' returned'), h('pre', {}, m.content));
    return h('div', { class: 'msg agent' }, h('div', { class: 'speaker' }, 'Agent'),
      m.content ? h('div', { class: 'said' }, m.content) : null,
      (m.calls || []).map((c) => h('div', { class: 'call' }, (c.name.startsWith('write') || c.name.startsWith('skip') || c.name.startsWith('record') || c.name.startsWith('note') || c.name.startsWith('prepare') ? 'Asks to: ' : 'Looks up: ') + c.name.replace(/_/g, ' '))));
  }

  VIEWS.agent = async (box) => {
    const seq = S.seq;
    put(box, ...head(numberOf('agent'), 'Agent', 'Ask about your requests in plain words. It looks things up itself. Anything that would change your record waits below until you approve it. It cannot send mail, mark mail sent, read your mailbox or see a password.'));
    if (!await needProfile(box)) return;
    const log = h('div', { class: 'chat', 'aria-live': 'polite' });
    const queue = h('div', {});
    const status = h('p', { class: 'busyline' });
    const input = h('textarea', { maxlength: 8000, placeholder: 'For example: who is past their deadline, and what should I do next?' });
    const sendButton = h('button', { type: 'submit', class: 'primary' }, 'Send');
    let timer = 0;
    const decide = (name, id) => async () => { draw(await act(name, { id })); counts(); };
    function draw(st) {
      if (seq !== S.seq) return;
      fill(log, st.messages.length ? st.messages.map(chatLine) : h('p', { class: 'muted' }, 'Nothing said yet.'));
      log.scrollTop = log.scrollHeight;
      fill(queue, st.pending.length ? panel('Waiting for your approval',
        st.pending.map((item) => h('div', { class: 'approval' }, h('span', { class: 'mono' }, item.id), h('p', {}, item.words),
          h('div', { class: 'row' }, btn('Approve', decide('agent_approve', item.id), 'small primary'), btn('Decline', decide('agent_decline', item.id), 'small')))),
        st.pending.length > 1 ? h('div', { class: 'row' }, btn('Approve all', decide('agent_approve', 'all'), 'small'), btn('Decline all', decide('agent_decline', 'all'), 'small danger')) : null) : null);
      status.textContent = st.busy ? st.busy + ' (' + st.model + ')' : '';
      sendButton.disabled = Boolean(st.busy);
      clearTimeout(timer);
      if (st.busy) timer = setTimeout(() => act('agent_state').then(draw, () => {}), 1500);
    }
    const st = await act('agent_state');
    if (!st.ready) {
      put(box, h('div', { class: 'caution' }, h('p', {}, 'No language model is set up. Give its address under ', h('a', { href: '#/settings' }, 'Settings'), '. A local one keeps everything on this server: Ollama with a model that can call tools, such as qwen3 or hermes3.')));
      return;
    }
    put(box, h('div', { class: 'panel chatbox' }, log, status, formOf(async () => {
      const text = input.value;
      if (!text.trim()) return;
      const next = await act('agent_send', { text });
      input.value = '';
      draw(next);
    }, field('Message', input), h('div', { class: 'row' }, sendButton,
      btn('Keep this chat as evidence and start again', async () => {
        if (!confirm('Save this conversation to your evidence list and clear it?')) return;
        draw(await act('agent_clear', { keep: true }));
      }, 'small'),
      btn('Clear', async () => {
        if (!confirm('Clear this conversation? Approvals still waiting are dropped.')) return;
        draw(await act('agent_clear', {}));
      }, 'small danger')))), queue,
      h('p', { class: 'muted' }, 'Model: ' + st.model + '. Its answers can be wrong; the record on the Requests page is what counts.'));
    draw(st);
  };

  const when = (t) => t ? new Date(t * 1000).toLocaleString() : 'never';

  VIEWS.exposure = async (box) => {
    put(box, ...head(numberOf('exposure'), 'Exposure', 'Where your details have leaked or are listed. A breach cannot be undone, but you can close what it opened. A listing comes down when the broker acts on your letter.'));
    if (!await needProfile(box)) return;
    const breaches = h('div', {});
    const listings = h('div', {});
    function draw(x) {
      const emails = Object.entries(x.breaches);
      fill(breaches, emails.length ? [
        emails.map(([address, b]) => h('div', { class: 'approval' }, h('p', {}, h('span', { class: 'mono' }, address), ': ',
          b.names.length ? h('strong', { class: 'late' }, 'in ' + plural(b.names.length, 'breach', 'breaches')) : 'in no known breach', h('span', { class: 'muted' }, ' (' + b.service + ', ' + when(b.checked) + ')')),
          b.names.length ? h('p', {}, b.names.join(', ')) : null)),
        emails.some(([, b]) => b.names.length) ? h('div', { class: 'note' }, h('p', {}, x.breach_plan), h('a', { class: 'btn small', href: '#/more' }, 'Check a password')) : null]
        : h('p', { class: 'muted' }, 'Not checked yet.'));
      fill(listings, x.scanned ? [h('p', { class: 'muted' }, 'Last scan ' + when(x.scanned) + '. ' + plural(x.listings.length, 'listing') + ' found.'),
        x.listings.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Site', 'What it shows', 'Next step', ''].map((t) => h('th', {}, t)))),
          h('tbody', {}, x.listings.map((l) => h('tr', {},
            h('td', {}, h('strong', {}, l.broker_name || l.domain), l.new ? h('span', { class: 'tag' }, 'new') : null, h('div', { class: 'muted mono' }, l.domain)),
            h('td', {}, ext(l.url, l.title || l.url)),
            h('td', {}, l.plan),
            h('td', { class: 'actions' }, l.step === 'write' ? btn('Write to them', async () => {
              const w = await act('letter_for', { key: l.broker });
              toast('Letter written to ' + w.written[0].broker + '. It waits under Letters.');
              counts();
            }, 'small') : l.step === 'form' ? h('a', { class: 'btn small', href: '#/forms' }, 'Forms') : l.step === 'add' ? h('a', { class: 'btn small', href: '#/brokers' }, 'Add broker') : null))))) : null]
        : h('p', { class: 'muted' }, 'Not scanned yet.'));
    }
    const auto = h('input', { type: 'checkbox' });
    auto.addEventListener('change', () => run(null, async () => draw(await act('exposure_schedule', { on: auto.checked }))));
    const x = await act('exposure');
    auto.checked = x.auto;
    put(box,
      panel('Breached email addresses',
        h('p', {}, 'Checks the addresses your letters give brokers against ' + x.breach_service + '. Each address is sent to that service to look it up; nothing else is.'),
        h('div', { class: 'row' }, btn('Check my addresses', async () => draw(await act('breach_check')), 'primary')), breaches),
      panel('Listings on people-search sites',
        x.search_ready ? [
          h('p', {}, 'Searches for your name and town, and keeps results on people-search sites and brokers on your list. Each comes with the next step.'),
          h('div', { class: 'row' }, btn('Scan now', async () => draw(await act('listing_scan')), 'primary')),
          h('label', { class: 'check' }, auto, 'Scan every week and tell me about new listings')]
          : h('p', {}, 'This needs a SearXNG search server. The site owner sets its address under ', h('a', { href: '#/settings' }, 'Settings'), '.'),
        listings));
    draw(x);
  };

  VIEWS.sites = async (box) => {
    put(box, ...head(numberOf('sites'), 'Website watch', 'Up to three sites you run or rely on, checked every few hours: up or down, speed, certificate expiry, security headers and changes to the page.'));
    const list = h('div', {});
    const url = h('input', { placeholder: 'https://example.com', maxlength: 500, required: true });
    function card(site) {
      const l = site.last || {};
      const recent = (site.history || []).slice(0, 20);
      return h('article', { class: 'card' },
        h('header', {}, h('strong', {}, site.url), l.at ? stamp(l.ok ? 'done' : 'refused', l.ok ? 'up' : 'down') : null),
        h('div', { class: 'body' },
          l.problem ? h('div', { class: 'caution' }, h('p', {}, l.problem)) : null,
          l.at ? h('dl', { class: 'meta' },
            h('dt', {}, 'Checked'), h('dd', {}, when(l.at)),
            l.status ? [h('dt', {}, 'Answer'), h('dd', { class: 'mono' }, l.status + ' in ' + l.ms + ' ms' + (l.server ? ', ' + l.server : ''))] : null,
            l.cert_days !== null && l.cert_days !== undefined ? [h('dt', {}, 'Certificate'), h('dd', { class: l.cert_days <= 14 ? 'late' : null }, 'runs out in ' + plural(l.cert_days, 'day'))] : null,
            l.ok && !l.https ? [h('dt', {}, 'Encryption'), h('dd', { class: 'late' }, 'none: the site answers over plain http')] : null,
            l.missing ? [h('dt', {}, 'Headers'), h('dd', {}, l.missing.length ? 'Missing: ' + l.missing.join('; ') : 'All the usual security headers are sent.')] : null) : null,
          recent.length ? h('div', { class: 'spark', 'aria-label': 'Last ' + recent.length + ' checks' }, recent.slice().reverse().map((c) => h('span', { class: c.ok ? 'up' : 'down', title: when(c.at) + (c.ms ? ', ' + c.ms + ' ms' : '') }))) : null,
          (site.news || []).length ? [h('h3', {}, 'Changes'), h('ol', { class: 'log' }, site.news.slice(0, 8).map((n) => h('li', {}, when(n.at) + '  ' + n.text)))] : null,
          h('div', { class: 'row' }, btn('Check now', async () => draw(await act('site_check', { url: site.url })), 'small'),
            btn('Stop watching', async () => {
              if (!confirm('Stop watching ' + site.url + '? Its history goes too.')) return;
              draw(await act('site_remove', { url: site.url }));
            }, 'small danger'))));
    }
    const draw = (d) => fill(list, d.sites.length ? d.sites.map(card) : h('p', { class: 'muted' }, 'No sites watched yet.'));
    put(box, panel('Watch a site', h('p', {}, 'Only public sites: addresses on your own network are refused. A change is noted when the page text differs from the last check; busy pages change often.'),
      formOf(async (form) => {
        const d = await act('site_add', { url: url.value });
        form.reset();
        draw(d);
      }, field('Address', url), h('div', { class: 'row' }, h('button', { type: 'submit', class: 'primary' }, 'Watch it')))), list);
    draw(await act('site_list'));
  };

  VIEWS.scam = async (box) => {
    put(box, ...head(numberOf('scam'), 'Scam check', 'Paste a link, a text message or an email you are not sure about. The link is never opened; the check reads it and looks up how old its domain is.'));
    const text = h('textarea', { required: true, maxlength: 20000, placeholder: 'Your package could not be delivered. Pay the $1.99 fee within 24 hours at https://usps-redelivery.example-help.top' });
    const explain = h('input', { type: 'checkbox' });
    const keep = h('input', { type: 'checkbox' });
    const result = h('div', { class: 'result' });
    const settingsNow = await call('/api/settings');
    put(box, panel(null, formOf(async () => {
      const r = await act('scam_check', { text: text.value, explain: explain.checked, keep: keep.checked });
      fill(result, h('div', { class: r.score >= 2 ? 'caution' : 'note' },
        h('p', {}, h('strong', {}, r.verdict + '.')),
        r.signs.length ? h('ul', { class: 'plain' }, r.signs.map((x) => h('li', {}, x))) : null,
        r.explained ? h('p', {}, r.explained) : null,
        h('p', {}, r.advice),
        r.links.length ? h('p', { class: 'muted' }, 'Links read: ' + r.links.map((l) => l.host).join(', ')) : null,
        r.kept ? h('p', {}, 'Kept in your ', h('a', { href: '#/evidence' }, 'evidence'), '.') : null));
    }, field('Link or message', text),
    settingsNow.llm_url ? h('label', { class: 'check' }, explain, 'Also have the language model explain it (slower)') : null,
    S.pid ? h('label', { class: 'check' }, keep, 'Keep the result in my evidence') : null,
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'primary' }, 'Check it'))), result));
    put(box, panel('Block known scam sites for the whole household',
      h('p', {}, 'A filtering DNS resolver refuses to look up names known for phishing and malware, on every device that uses it. Set it once on your router (its DNS or DHCP settings) and every phone and laptop at home gets it.'),
      h('ul', { class: 'plain' },
        h('li', {}, h('strong', {}, 'Pi-hole'), ' on your own server: blocks ads and trackers too, and shows what each device looks up. Install it from your server\'s app catalog and give its address to the router as the only DNS server.'),
        h('li', {}, h('strong', {}, 'Quad9'), ': 9.9.9.9 and 149.112.112.112. Free, blocks known malicious domains, keeps no IP addresses.'),
        h('li', {}, h('strong', {}, 'Cloudflare for Families'), ': 1.1.1.2 and 1.0.0.2 block malware; 1.1.1.3 and 1.0.0.3 also block adult content.')),
      h('p', { class: 'muted' }, 'Pi-hole can use Quad9 as its upstream, so you get both. Phones on mobile data do not use the home resolver: set Private DNS (Android) or a DNS profile (iPhone) to dns.quad9.net for that.')));
  };

  VIEWS.evidence = async (box) => {
    put(box, ...head(numberOf('evidence'), 'Evidence', 'Notes, checks and conversations you chose to keep, for a complaint or your own record. Kept on this server only.'));
    const list = h('div', {});
    const title = h('input', { maxlength: 200, required: true });
    const text = h('textarea', { required: true });
    function card(item) {
      return h('article', { class: 'card' },
        h('header', {}, h('div', {}, h('strong', {}, item.title), h('span', { class: 'tag' }, item.kind)), h('span', { class: 'mono' }, new Date(item.at * 1000).toLocaleString())),
        h('div', { class: 'body' }, item.ref ? h('p', {}, 'Request ', requestLink(item.ref)) : null, h('pre', {}, item.text),
          h('div', { class: 'row' }, copyButton('Copy', item.text),
            h('button', { type: 'button', class: 'small', onclick: () => download(item.title.replace(/[^A-Za-z0-9-]+/g, '-').slice(0, 60) + '.txt', item.title + '\n' + new Date(item.at * 1000).toISOString() + '\n\n' + item.text) }, 'Download'),
            btn('Remove', async () => {
              if (!confirm('Remove "' + item.title + '" for good?')) return;
              draw((await act('evidence_remove', { id: item.id })).items);
            }, 'small danger'))));
    }
    const draw = (items) => fill(list, items.length ? items.map(card) : h('p', { class: 'muted' }, 'Nothing kept yet.'));
    put(box, panel('Keep a note', formOf(async (form) => {
      await act('evidence_save', { title: title.value, text: text.value });
      form.reset();
      draw((await act('evidence_list')).items);
    }, field('Title', title), field('Note', text, 'What happened, when, and who said it.'), h('div', { class: 'row' }, h('button', { type: 'submit' }, 'Keep it')))), list);
    draw((await act('evidence_list')).items);
  };

  VIEWS.settings = async (box) => {
    const c = await call('/api/settings');
    put(box, ...head('Site', 'Settings', 'For the whole site, every person on it. A value set in the server\'s environment is shown here and cannot be changed from the page.'));
    const inputs = {};
    const text = (name, label, hint, placeholder) => {
      const input = inputs[name] = h('input', { value: c[name] || '', placeholder: placeholder || '', maxlength: 500, disabled: c[name + '_pinned'] });
      return field(label, input, c[name + '_pinned'] ? 'Set by the server.' : hint);
    };
    const secret = (name, label, hint) => {
      const input = inputs[name] = h('input', { type: 'password', autocomplete: 'off', placeholder: c[name] ? 'Set. Leave empty to keep it.' : 'Not set', disabled: c[name + '_pinned'] });
      const clear = inputs['clear_' + name] = h('input', { type: 'checkbox' });
      return [field(label, input, c[name + '_pinned'] ? 'Set by the server.' : hint), c[name] && !c[name + '_pinned'] ? h('label', { class: 'check' }, clear, 'Remove it') : null];
    };
    const kind = inputs.notify_kind = h('select', { disabled: c.notify_kind_pinned }, [['ntfy', 'ntfy'], ['gotify', 'Gotify'], ['webhook', 'Webhook (JSON)']].map(([v, l]) => h('option', { value: v, selected: v === c.notify_kind }, l)));
    const save = async () => {
      const args = {};
      for (const [name, input] of Object.entries(inputs)) if (!input.disabled) args[name] = input.type === 'checkbox' ? input.checked : input.value;
      await call('/api/settings', args);
      toast('Settings saved.');
      render();
    };
    put(box, formOf(save,
      panel('Language model',
        h('p', {}, 'Used by the agent and to suggest what an unclear reply means. Any server that speaks the OpenAI chat API: Ollama, llama.cpp, LM Studio, vLLM. Nothing is sent to it unless a person opens the agent or asks for a suggestion.'),
        h('div', { class: 'grid3' }, text('llm_url', 'Address', 'Ollama: http://host:11434', 'http://host.docker.internal:11434'), text('llm_model', 'Model', 'One that can call tools, such as qwen3 or hermes3.'),
          text('llm_ctx', 'Context window', 'Tokens. Ollama only; 16384 fits the tools.')),
        h('div', { class: 'row' }, btn('List the models it has', async () => {
          const r = await call('/api/settings/models', {});
          toast(r.models.length ? 'It has: ' + r.models.join(', ') : 'It answered, with no models.');
        }, 'small')),
        secret('llm_key', 'Key', 'Only if the server asks for one.')),
      panel('Notifications',
        h('p', {}, 'After each weekly run, a message with counts and the person\'s first name. No company, address or letter is in it.'),
        h('div', { class: 'grid2' }, field('Service', kind), text('notify_url', 'Address', 'ntfy: the topic address. Gotify: the server address.', 'https://ntfy.example.com/data-brokers')),
        secret('notify_token', 'Token', 'An access token, if the service needs one.'),
        h('div', { class: 'row' }, btn('Send a test', async () => { await call('/api/settings/test', {}); toast('Sent. Check your phone.'); }, 'small'))),
      panel('Exposure checks',
        h('p', {}, 'The listing scan searches a SearXNG instance you run. The breach check uses XposedOrNot, which needs no key, or Have I Been Pwned when a key is set here.'),
        h('div', { class: 'grid2' }, text('search_url', 'SearXNG address', 'It must allow JSON results.', 'http://searxng:8080')), secret('hibp_key', 'Have I Been Pwned key', 'Optional.')),
      h('div', { class: 'row' }, h('button', { type: 'submit', class: 'primary' }, 'Save settings'))));
  };

  window.addEventListener('hashchange', render);

  (async function boot() {
    let s;
    try {
      s = await call('/api/session');
    } catch (e) {
      fill(app, h('p', { class: 'caution' }, e.message));
      return;
    }
    S.version = s.version;
    S.toolVersion = s.tool_version;
    if (!s.signed_in) {
      showLogin();
      return;
    }
    try {
      await loadPeople();
    } catch (e) {
      if (!(e instanceof Quiet)) fill(app, h('p', { class: 'caution' }, e.message));
      return;
    }
    render();
  })();
})();
