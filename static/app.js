// ReceptyApp – front end (čisté JS), mluví s JSON API v app.py.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// Light version (index.html): no server, static/local.js answers instead.
const LITE = !!window.LOCAL;

async function api(path, body) {
  if (LITE) return window.LOCAL.call(path, body);
  const opts = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

let toastTimer;
function toast(msg, error = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'show' + (error ? ' error' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = ''), 2600);
}

const DIFF = { easy: 'Jednoduché', medium: 'Střední', complex: 'Náročnější' };
const SRC = { mine: 'Náš recept', added: 'Běžný recept', idea: 'Nový nápad' };
const STATUS = { untested: 'nevyzkoušené', soso: 'tak napůl' };
const SLOT_DIFF = { any: 'Jakákoli náročnost', easy: 'Jednoduché', notcomplex: 'Jednoduché nebo střední', medium: 'Střední', complex: 'Náročnější' };
const SLOT_SRC = { any: 'Naše + běžné (+1 nový nápad)', mine: 'Jen naše', added: 'Jen běžné', idea: 'Jen nové nápady' };
const WEEKDAYS = ['Po', 'Út', 'St', 'Čt', 'Pá', 'So', 'Ne'];

const S = {
  tab: 'plan', state: null, plan: null, recipes: null, lastSent: null, exploreOpen: false,
  filters: { q: '', cat: 'Hlavní jídla', diff: '', src: '', never: false, off: false },
};

// ---------- pomocné ----------
function daysAgo(iso) {
  const d = Math.floor((Date.now() - new Date(iso)) / 86400000);
  return d <= 0 ? 'dnes' : d === 1 ? 'včera' : `před ${d} dny`;
}
function fmtDate(iso) {
  return iso ? new Date(iso).toLocaleString('cs-CZ', { day: 'numeric', month: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
}
function badges(r) {
  const d = r.difficulty_effective;
  let b = `<span class="badge ${d}">${DIFF[d] || d}</span>`;
  b += r.source === 'idea' ? `<span class="badge idea">✦ Nový nápad</span>` : `<span class="badge">${SRC[r.source]}</span>`;
  if (STATUS[r.status]) b += `<span class="badge ${r.status}">${STATUS[r.status]}</span>`;
  b += r.last_sent ? `<span class="badge" title="posláno ${r.times_sent}×">posláno ${daysAgo(r.last_sent)}</span>`
                   : (r.source !== 'idea' ? `<span class="badge new">ještě neposláno</span>` : '');
  return b;
}
function netHtml(r) {
  const n = r.net || 0;
  return n > 0 ? `<span class="net-pos">+${n}</span>` : n < 0 ? `<span class="net-neg">${n}</span>` : '';
}
function votesHtml(r) {
  return `<span class="votes"><button data-vote="1" data-id="${r.id}" title="Chutná nám">👍 ${r.ups || ''}</button>` +
         `<button data-vote="-1" data-id="${r.id}" title="Nechutná nám">👎 ${r.downs || ''}</button></span>`;
}
function catPath(r) { return r.category + (r.subcategory ? ' / ' + r.subcategory : ''); }
function recipesWord(n) { return n === 1 ? 'recept' : n >= 2 && n <= 4 ? 'recepty' : 'receptů'; }

// ---------- hotový plán: e-mail v outbox/, nebo (lehká verze) stránka složená přímo tady ----------
const SEND = LITE ? 'Hotovo, uložit plán ✓' : 'Odeslat plán ✉';
function planLink(id, file, text, cls) {
  if (LITE) return `<button class="${cls}" data-plan-page="${id}">${text}</button>`;
  return file ? `<a class="${cls}" href="/outbox/${esc(file)}" target="_blank">${text}</a>` : '';
}
function openPlanPage(id) {
  const w = window.open('', '_blank');
  if (!w) return toast('Prohlížeč zablokoval nové okno – otevři plán tlačítkem.', true);
  w.document.write(window.LOCAL.planPage(id));
  w.document.close();
}
function bindBackup() {
  $('#backup').onclick = () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([window.LOCAL.backup()], { type: 'application/json' }));
    a.download = `recepty-zaloha-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  $('#restore').onchange = async e => {
    try {
      window.LOCAL.restore(await e.target.files[0].text());
      S.lastSent = null;
      await Promise.all([loadState(), refreshRecipes()]);
      renderSettings();
      toast('Záloha nahrána');
    } catch (err) { toast(err.message, true); }
  };
}

// ---------- data ----------
async function loadState() {
  S.state = await api('/api/state');
  const c = S.state.counts;
  $('#stats').textContent = `${c.mine} našich · ${c.added} běžných · ${c.idea} nových nápadů · ${c.never_sent} ještě neposláno`;
}
async function refreshRecipes() { S.recipes = await api('/api/recipes'); }

// ---------- sekce „Chci vařit něco nového!“ ----------
// Recepty, které plánovač sám nenabízí – do plánu se dostanou jen odtud.
function exploreHtml() {
  const rs = S.recipes.filter(r => r.subcategory === S.state.explore && r.active && !r.missing);
  if (!rs.length) return '';
  const cards = rs.map(r => `
    <div class="card idea" data-open="${r.id}">
      <div class="title">${esc(r.title)}</div>
      <div class="row small muted">${esc(r.category)}${r.minutes ? ' · ' + r.minutes + ' min' : ''}${r.portions ? ' · ' + esc(r.portions) : ''}</div>
      <div class="row"><span class="badge ${r.difficulty_effective}">${DIFF[r.difficulty_effective]}</span>${r.last_sent ? `<span class="badge">vařeno ${daysAgo(r.last_sent)}</span>` : ''}</div>
      <div class="actions"><span class="spacer"></span>${votesHtml(r)} ${netHtml(r)}</div>
    </div>`).join('');
  return `<details class="slot explore" id="explore" ${S.exploreOpen ? 'open' : ''}>
    <summary><b>✨ ${esc(S.state.explore)}</b> <span class="muted small">${rs.length} ${recipesWord(rs.length)}</span></summary>
    <p class="muted small">Tyhle recepty se samy nenabízejí. ${S.plan ? 'Klikni na některý a dej ho do plánu.' : 'Až vygeneruješ plán, můžeš z nich některý vybrat.'}</p>
    <div class="options">${cards}</div></details>`;
}
function bindExplore() {
  const d = $('#explore');
  if (d) d.ontoggle = () => { S.exploreOpen = d.open; };
}

// ---------- PLÁN ----------
async function renderPlan() {
  S.plan = await api('/api/plan');
  const el = $('#tab-plan');
  const sched = S.state.next_send
    ? `Naplánováno: další odeslání ${fmtDate(S.state.next_send)} (automatické maily zatím nejsou – použij tlačítko).`
    : LITE ? `Hotový plán uložíš tlačítkem „${SEND}“.` : `Odesílá se zatím ručně tlačítkem „${SEND}“.`;
  const sent = !S.lastSent ? ``
    : LITE ? `<div class="notice">Plán je hotový ✓ — ${planLink(S.lastSent.plan_id, null, 'otevřít recepty a nákupní seznam', 'link')}. Najdeš ho i v Rozhodnutích.</div>`
    : `<div class="notice">Plán odeslán ✓ — <a href="${esc(S.lastSent.url)}" target="_blank">otevřít e-mail</a>. Uložen v <code>outbox/${esc(S.lastSent.email_file)}</code> a zapsán v Rozhodnutích.</div>`;

  if (!S.plan) {
    el.innerHTML = `${sent}<div class="empty"><h2>Žádný rozpracovaný plán</h2>
      <p class="muted">Vygeneruj možnosti pro ${S.state.settings.slots.length} jídla, u každého jednu vyber a odešli.</p>
      <button class="btn primary" id="gen">Vygenerovat možnosti</button></div><br>${exploreHtml()}`;
    $('#gen').onclick = generate;
    bindExplore();
    return;
  }
  const p = S.plan;
  const slots = p.slots.map((s, i) => {
    const cards = s.options_full.map(r => `
      <div class="card ${r.id === s.chosen ? 'chosen' : ''} ${r.source === 'idea' ? 'idea' : ''}" data-choose="${i}:${r.id}">
        <div class="title">${esc(r.title)}</div>
        <div class="row small muted">${esc(catPath(r))}${r.minutes ? ' · ' + r.minutes + ' min' : ''}${r.portions ? ' · ' + esc(r.portions) : ''}</div>
        <div class="row">${badges(r)}</div>
        <div class="actions"><button class="btn ghost small" data-open="${r.id}">Zobrazit recept</button><span class="spacer"></span>${votesHtml(r)} ${netHtml(r)}</div>
      </div>`).join('') || `<p class="muted">Sem nic nepasuje – uvolni filtry v Nastavení.</p>`;
    return `<div class="slot">
      <div class="slot-head"><b>${esc(s.label)}</b>
        <span class="muted small">${esc(s.category || 'Jakákoli kategorie')} · ${SLOT_DIFF[s.difficulty] || s.difficulty} · ${SLOT_SRC[s.source] || s.source}</span>
        <span class="spacer"></span>
        <button class="btn ghost" data-reroll="${i}" title="Ukázat jiné možnosti">↻ Jiné možnosti</button>
        <button class="btn ghost" data-remove-slot="${i}" title="Odebrat toto jídlo z plánu">✕</button>
      </div>
      <div class="options">${cards}</div></div>`;
  }).join('');

  el.innerHTML = `${sent}
    <div class="bar"><div><h2>Rozpracovaný plán</h2><div class="muted small">Kliknutím na kartu ji vybereš. ${esc(sched)}</div></div>
      <span class="spacer"></span>
      <button class="btn" id="gen">↻ Začít znovu</button>
      <button class="btn primary" id="send">${SEND}</button></div>
    <div class="plan-grid">
      <div>${slots}<button class="btn" id="add-slot">+ Přidat jídlo</button><br><br>${exploreHtml()}</div>
      <aside class="shop">${shoppingHtml(p.shopping)}</aside>
    </div>`;
  $('#gen').onclick = generate;
  $('#send').onclick = sendPlan;
  bindExplore();
  $('#add-slot').onclick = async () => {
    const slot = { label: `Hlavní jídlo ${p.slots.filter(s => s.category === 'Hlavní jídla').length + 1}`, category: 'Hlavní jídla', difficulty: 'any', source: 'any' };
    await api(`/api/plan/${p.id}/add_slot`, { slot }); renderPlan();
  };
}

function shoppingHtml(shop) {
  if (!shop || !shop.sections.length) return '<h2>Nákupní seznam</h2><p class="muted">Vyber recepty a seznam se objeví.</p>';
  let h = '<h2>Nákupní seznam</h2>';
  for (const sec of shop.sections) {
    h += `<h3>${esc(sec.name)}</h3><ul>` + sec.items.map(it =>
      `<li><b>${esc(it.amount)}</b> ${esc(it.name)} <span class="from" title="${esc(it.recipes.join(', '))}">· ${it.recipes.length > 1 ? it.recipes.length + ' ' + recipesWord(it.recipes.length) : esc(it.recipes[0])}</span></li>`).join('') + '</ul>';
  }
  return h + '<p class="small muted">Sůl, mouka, olej a koření se nevypisují.</p>';
}

async function generate() {
  try { S.lastSent = null; await api('/api/plan/generate', {}); renderPlan(); }
  catch (e) { toast(e.message, true); }
}
async function sendPlan() {
  const btn = $('#send');
  if (btn.dataset.armed !== '1') {
    btn.dataset.armed = '1'; btn.textContent = LITE ? 'Klikni znovu pro potvrzení' : 'Klikni znovu pro odeslání';
    setTimeout(() => { if (btn.isConnected) { btn.dataset.armed = ''; btn.textContent = SEND; } }, 4000);
    return;
  }
  try {
    S.lastSent = await api(`/api/plan/${S.plan.id}/send`, {});
    await Promise.all([loadState(), refreshRecipes()]);
    renderPlan();
    if (LITE) openPlanPage(S.lastSent.plan_id); else window.open(S.lastSent.url, '_blank');
  } catch (e) { toast(e.message, true); }
}

// ---------- KNIHOVNA ----------
async function renderLibrary() {
  if (!S.recipes) await refreshRecipes();
  const f = S.filters;
  const el = $('#tab-library');
  const cats = S.state.categories.map(c => `<option value="${esc(c.path)}" ${c.path === f.cat ? 'selected' : ''}>${esc(c.path)} (${c.count})</option>`).join('');
  el.innerHTML = `
    <div class="bar"><div><h2>Knihovna</h2><div class="muted small">Hlasy a přepínač „používat“ rozhodují, co může plánovač vybrat.
      Vybírá se jen z kategorií: ${esc(S.state.settings.meal_categories.join(', '))}.</div></div>
      <span class="spacer"></span>${LITE ? '' : '<button class="btn" id="rescan">Znovu načíst složku recepty</button>'}</div>
    <div class="filters">
      <input type="search" id="f-q" placeholder="Hledat název nebo surovinu…" value="${esc(f.q)}">
      <select id="f-cat"><option value="">Všechny kategorie</option>${cats}</select>
      <select id="f-diff"><option value="">Jakákoli náročnost</option>${Object.entries(DIFF).map(([k, v]) => `<option value="${k}" ${f.diff === k ? 'selected' : ''}>${v}</option>`).join('')}</select>
      <select id="f-src"><option value="">Všechny zdroje</option>${Object.entries(SRC).map(([k, v]) => `<option value="${k}" ${f.src === k ? 'selected' : ''}>${v}</option>`).join('')}</select>
      <label><input type="checkbox" id="f-never" ${f.never ? 'checked' : ''}> ještě neposláno</label>
      <label><input type="checkbox" id="f-off" ${f.off ? 'checked' : ''}> ukázat vypnuté / chybějící</label>
      <span class="muted small" id="f-count"></span>
    </div>
    <div id="lib-table"></div>`;
  const bind = (id, key, prop = 'value') => $(id).addEventListener('input', e => { f[key] = e.target[prop]; drawTable(); });
  bind('#f-q', 'q'); bind('#f-cat', 'cat'); bind('#f-diff', 'diff'); bind('#f-src', 'src');
  bind('#f-never', 'never', 'checked'); bind('#f-off', 'off', 'checked');
  if (!LITE) $('#rescan').onclick = async () => {
    const r = await api('/api/rescan', {});
    toast(`Načteno: ${r.added} nových, ${r.updated} aktualizováno, ${r.missing} chybí`);
    await Promise.all([refreshRecipes(), loadState()]); renderLibrary();
  };
  drawTable();
}

function drawTable() {
  const f = S.filters, q = f.q.trim().toLowerCase();
  const rows = S.recipes.filter(r =>
    (f.off || (r.active && !r.missing)) &&
    (!f.cat || catPath(r) === f.cat || catPath(r).startsWith(f.cat + ' / ')) &&
    (!f.diff || r.difficulty_effective === f.diff) &&
    (!f.src || r.source === f.src) &&
    (!f.never || !r.last_sent) &&
    (!q || r.title.toLowerCase().includes(q) || r.ingredients.some(i => i.toLowerCase().includes(q))));
  $('#f-count').textContent = `${rows.length} ${recipesWord(rows.length)}`;
  $('#lib-table').innerHTML = `<table><thead><tr><th>Recept</th><th>Kategorie</th><th>Štítky</th><th>Hlasy</th><th>Používat</th></tr></thead><tbody>` +
    rows.map(r => `<tr class="${r.active && !r.missing ? '' : 'off'}">
      <td><a data-open="${r.id}">${esc(r.title)}</a>${r.missing ? ' <span class="badge">soubor chybí</span>' : ''}</td>
      <td class="small muted">${esc(catPath(r))}</td>
      <td>${badges(r)}</td>
      <td style="white-space:nowrap">${votesHtml(r)} ${netHtml(r)}</td>
      <td><input type="checkbox" data-active="${r.id}" ${r.active ? 'checked' : ''} title="Plánovač ho může vybrat"></td></tr>`).join('') +
    `</tbody></table>`;
}

// ---------- DETAIL RECEPTU ----------
async function openRecipe(id) {
  const r = await api(`/api/recipes/${id}`);
  const m = $('#modal');
  // předvyber jídlo stejné kategorie (polévku k polévce)
  const fits = S.plan ? S.plan.slots.findIndex(s => (s.category || '').split(' / ')[0] === r.category) : -1;
  const slotPicker = S.plan && S.plan.status === 'draft'
    ? `<select id="m-slot">${S.plan.slots.map((s, i) => `<option value="${i}" ${i === fits ? 'selected' : ''}>${esc(s.label)}</option>`).join('')}</select><button class="btn" id="m-use">Dát do plánu</button>` : '';
  const ings = r.ingredients.map(i => i.endsWith(':') ? `<li style="list-style:none;margin-left:-18px;font-weight:600">${esc(i)}</li>` : `<li>${esc(i)}</li>`).join('');
  m.innerHTML = `<div class="modal-body">
    <button class="btn ghost modal-close" id="m-close">✕</button>
    <h2>${esc(r.title)}</h2>
    <div class="muted small">${esc(catPath(r))}${r.portions ? ' · ' + esc(r.portions) : ''}${r.minutes ? ' · ' + r.minutes + ' min' : ''}</div>
    <div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap">${badges(r)}</div>
    <div class="controls">
      ${votesHtml(r)} ${netHtml(r)} <button class="btn ghost small" data-vote="0" data-id="${r.id}" title="Smazat poslední hlas">vrátit hlas</button>
      <label class="small">Náročnost <select id="m-diff">
        <option value="">automaticky (${DIFF[r.difficulty]})</option>
        ${Object.entries(DIFF).map(([k, v]) => `<option value="${k}" ${r.difficulty_override === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label class="small"><input type="checkbox" id="m-active" ${r.active ? 'checked' : ''}> plánovač ho může vybrat</label>
      ${slotPicker}
    </div>
    ${ings ? `<h3>Suroviny</h3><ul>${ings}</ul>` : ''}
    <h3>${r.structured ? 'Postup' : 'Text'}</h3><ol>${r.steps.map(s => `<li>${esc(s)}</li>`).join('')}</ol>
    ${r.notes ? `<h3>Poznámky</h3><div class="notes">${esc(r.notes)}</div>` : ''}
    <p class="small muted">Posláno ${r.times_sent}×${r.last_sent ? ', naposledy ' + daysAgo(r.last_sent) : ''} · ${r.source === 'mine' ? 'soubor: recepty/' + esc(r.key) : esc(r.key)}</p>
  </div>`;
  $('#m-close').onclick = () => m.close();
  $('#m-diff').onchange = async e => { await api(`/api/recipes/${id}`, { difficulty_override: e.target.value }); afterRecipeChange(id); toast('Náročnost uložena'); };
  $('#m-active').onchange = async e => { await api(`/api/recipes/${id}`, { active: e.target.checked }); afterRecipeChange(id); };
  if (slotPicker) $('#m-use').onclick = async () => {
    await api(`/api/plan/${S.plan.id}/choose`, { slot: +$('#m-slot').value, recipe_id: id });
    m.close(); switchTab('plan');
  };
  if (!m.open) m.showModal();
}
async function afterRecipeChange(id) {
  await refreshRecipes();
  if (S.tab === 'library') drawTable();
  if (S.tab === 'plan') renderPlan();
  if (S.tab === 'decisions') renderDecisions();
  if ($('#modal').open && id) openRecipe(id);
}

// ---------- ROZHODNUTÍ ----------
async function renderDecisions() {
  const [hist, dec] = await Promise.all([api('/api/history'), api('/api/decisions')]);
  const summary = dec.markdown.split('## Záznam')[0].split('\n').filter(l => l.startsWith('- '))
    .map(l => `<li>${esc(l.slice(2)).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')}</li>`).join('');
  const plans = hist.map(p => `<div class="history-plan">
      <div class="bar" style="margin-bottom:6px"><b>${fmtDate(p.sent_at)}</b><span class="spacer"></span>
        ${planLink(p.id, p.email_file, LITE ? 'Otevřít plán' : 'Otevřít e-mail', 'btn')}</div>
      ${p.slots.map(s => `<div class="slotline"><span class="muted small" style="min-width:110px">${esc(s.label)}</span>
        ${s.chosen ? `<a class="link" data-open="${s.chosen.id}">✓ ${esc(s.chosen.title)}</a> ${s.chosen.source === 'idea' ? '<span class="badge idea">✦ Nový nápad</span>' : ''} ${votesHtml(s.chosen)} ${netHtml(s.chosen)}` : '<i class="muted">nic</i>'}
        ${s.passed.length ? `<span class="passed">přeskočeno: ${s.passed.map(r => `<a class="link" data-open="${r.id}">${esc(r.title)}</a>`).join(', ')}</span>` : ''}</div>`).join('')}
    </div>`).join('');
  $('#tab-decisions').innerHTML = `
    <div class="bar"><div><h2>Rozhodnutí</h2><div class="muted small">Co se kdy vybralo a co se přeskočilo. Po uvaření ohodnoť: „jak to chutnalo?“.
      ${LITE ? 'Ukládá se jen v tomto prohlížeči – zálohu najdeš v Nastavení.' : 'Ukládá se i do <code>data/decisions.md</code>, aby to Claude mohl číst při návrzích nových nápadů.'}</div></div></div>
    <div class="taste"><h3 style="margin-top:4px">Shrnutí chutí</h3><ul>${summary}</ul></div>
    ${plans || '<div class="empty"><p class="muted">Zatím nic neodesláno.</p></div>'}`;
}

// ---------- NASTAVENÍ ----------
function renderSettings() {
  const s = JSON.parse(JSON.stringify(S.state.settings));
  const allTop = [...new Set(S.state.categories.map(c => c.path.split(' / ')[0]))];
  const sel = (opts, val, attr) => `<select ${attr}>${opts.map(([k, v]) => `<option value="${esc(k)}" ${k === val ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select>`;
  const draw = () => {
    const cats = ['', ...S.state.categories.map(c => c.path).filter(p => s.meal_categories.includes(p.split(' / ')[0]))];
    $('#tab-settings').innerHTML = `
      <div class="bar"><div><h2>Nastavení</h2></div><span class="spacer"></span><button class="btn primary" id="save">Uložit nastavení</button></div>
      <div class="settings-grid">
        <div class="panel"><h3 style="margin-top:0">Jídla v plánu</h3>
          <div class="muted small" style="margin-bottom:8px">Každý řádek je jedno jídlo; plánovač u každého nabídne ${s.options_per_slot} možnosti.</div>
          ${s.slots.map((sl, i) => `<div class="slot-row">
            <input type="text" data-slot="${i}" data-k="label" value="${esc(sl.label)}">
            ${sel(cats.map(c => [c, c || 'Jakákoli kategorie']), sl.category, `data-slot="${i}" data-k="category"`)}
            ${sel(Object.entries(SLOT_DIFF), sl.difficulty, `data-slot="${i}" data-k="difficulty"`)}
            ${sel(Object.entries(SLOT_SRC), sl.source, `data-slot="${i}" data-k="source"`)}
            <button class="btn ghost" data-del-slot="${i}">✕</button></div>`).join('')}
          <button class="btn" id="add-row">+ Přidat jídlo</button>
        </div>
        <div class="panel"><h3 style="margin-top:0">Výběr</h3>
          <div class="field">Kategorie, ze kterých se vybírá (jídla k obědu):
            ${allTop.map(c => `<label><input type="checkbox" data-mealcat="${esc(c)}" ${s.meal_categories.includes(c) ? 'checked' : ''}> ${esc(c)}</label>`).join(' ')}</div>
          <div class="field">Možností u každého jídla <input type="number" min="1" max="6" id="s-opts" value="${s.options_per_slot}" style="width:70px"></div>
          <div class="field"><label><input type="checkbox" id="s-idea" ${s.idea_option ? 'checked' : ''}> Jedna možnost u každého jídla je <b>nový nápad</b>, který jsme ještě nevařili</label></div>
          <div class="field">Oblíbené recepty se smí vrátit po <input type="number" min="1" id="s-repeat" value="${s.repeat_liked_after_weeks}" style="width:70px"> týdnech</div>
          <div class="field"><label><input type="checkbox" id="s-untested" ${s.include_untested ? 'checked' : ''}> zahrnout „nevyzkoušené“</label>
            <label><input type="checkbox" id="s-soso" ${s.include_soso ? 'checked' : ''}> zahrnout „tak napůl“</label></div>
        </div>
        ${LITE ? `<div class="panel"><h3 style="margin-top:0">Záloha</h3>
          <div class="muted small">Hlasy, plány a nastavení jsou uložené jen v tomto prohlížeči. Zálohou je přeneseš do jiného telefonu nebo počítače.</div>
          <div class="field"><button class="btn" id="backup">Stáhnout zálohu</button>
            <label class="btn">Nahrát zálohu <input type="file" id="restore" accept=".json,application/json" hidden></label></div>
        </div>` : `<div class="panel"><h3 style="margin-top:0">Odesílání (na později)</h3>
          <div class="muted small">Ukládá se už teď; použije se, až bude hotové automatické posílání e-mailů.</div>
          <div class="field"><label><input type="checkbox" id="s-sched" ${s.schedule.enabled ? 'checked' : ''}> Posílat automaticky</label>
            <span class="weekdays">${WEEKDAYS.map((d, i) => `<label><input type="checkbox" data-wd="${i}" ${s.schedule.weekdays.includes(i) ? 'checked' : ''}> ${d}</label>`).join('')}</span>
            v <input type="time" id="s-time" value="${esc(s.schedule.time)}"></div>
          <div class="field">Poslat na <input type="email" id="s-email" value="${esc(s.email_to)}" placeholder="vy@example.com" style="min-width:260px"></div>
        </div>`}
      </div>`;
    $$('[data-slot]').forEach(e => e.addEventListener('input', () => { s.slots[+e.dataset.slot][e.dataset.k] = e.value; }));
    $$('[data-del-slot]').forEach(b => b.onclick = () => { s.slots.splice(+b.dataset.delSlot, 1); draw(); });
    $$('[data-mealcat]').forEach(c => c.onchange = () => {
      s.meal_categories = $$('[data-mealcat]').filter(x => x.checked).map(x => x.dataset.mealcat); draw();
    });
    $('#add-row').onclick = () => { s.slots.push({ label: `Jídlo ${s.slots.length + 1}`, category: 'Hlavní jídla', difficulty: 'any', source: 'any' }); draw(); };
    if (LITE) bindBackup();
    $('#save').onclick = async () => {
      s.options_per_slot = Math.max(1, +$('#s-opts').value || 3);
      s.idea_option = $('#s-idea').checked;
      s.repeat_liked_after_weeks = Math.max(1, +$('#s-repeat').value || 8);
      s.include_untested = $('#s-untested').checked;
      s.include_soso = $('#s-soso').checked;
      if (!LITE) s.schedule = { enabled: $('#s-sched').checked, time: $('#s-time').value || '17:00',
                     weekdays: $$('[data-wd]').filter(c => c.checked).map(c => +c.dataset.wd) };
      if (!LITE) s.email_to = $('#s-email').value.trim();
      await api('/api/settings', s);
      await loadState();
      toast('Uloženo – platí od dalšího „Vygenerovat“');
    };
  };
  draw();
}

// ---------- globální události ----------
document.addEventListener('click', async e => {
  const t = e.target.closest('button, a, .card, input');
  if (!t) return;
  try {
    if (t.dataset.vote !== undefined) {
      e.stopPropagation();
      await api(`/api/recipes/${t.dataset.id}/vote`, { value: +t.dataset.vote });
      toast(+t.dataset.vote > 0 ? 'Chutná 👍' : +t.dataset.vote < 0 ? 'Nechutná 👎' : 'Poslední hlas smazán');
      return afterRecipeChange($('#modal').open ? +t.dataset.id : null);
    }
    if (t.dataset.planPage) return openPlanPage(+t.dataset.planPage);
    if (t.dataset.open) return openRecipe(+t.dataset.open);
    if (t.dataset.active) {
      await api(`/api/recipes/${t.dataset.active}`, { active: t.checked });
      return refreshRecipes().then(drawTable);
    }
    if (t.dataset.reroll !== undefined) { await api(`/api/plan/${S.plan.id}/reroll`, { slot: +t.dataset.reroll }); return renderPlan(); }
    if (t.dataset.removeSlot !== undefined) { await api(`/api/plan/${S.plan.id}/remove_slot`, { slot: +t.dataset.removeSlot }); return renderPlan(); }
    if (t.dataset.choose) {
      const [slot, id] = t.dataset.choose.split(':').map(Number);
      await api(`/api/plan/${S.plan.id}/choose`, { slot, recipe_id: id });
      return renderPlan();
    }
  } catch (err) { toast(err.message, true); }
});

function switchTab(tab) {
  S.tab = tab;
  $$('nav button').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  $$('main > section').forEach(s => (s.hidden = s.id !== 'tab-' + tab));
  ({ plan: renderPlan, library: renderLibrary, decisions: renderDecisions, settings: renderSettings })[tab]();
}
$$('nav button').forEach(b => (b.onclick = () => switchTab(b.dataset.tab)));
$('#modal').addEventListener('click', e => { if (e.target.id === 'modal') e.target.close(); });

(async () => {
  await loadState();
  await refreshRecipes();
  switchTab('plan');
})();
