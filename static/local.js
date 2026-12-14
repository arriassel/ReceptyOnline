// Light version: the same JSON API as app.py, but running inside the page.
// build_web.py puts this file, the recipes (window.DATA) and the UI into one HTML file.
// Votes, plans and settings are kept in this browser (localStorage).
(() => {
  const { recipes: RECIPES, rules: RULES, settings: DEFAULTS } = window.DATA;
  const BY_ID = new Map(RECIPES.map(r => [r.id, r]));
  const STORE = 'receptyapp';
  const clone = x => JSON.parse(JSON.stringify(x));

  // ---------- storage ----------
  const emptyDb = () => ({ version: 1, seq: 0, votes: [], plans: [], overrides: {}, settings: {} });
  let DB = emptyDb();
  try { DB = { ...DB, ...JSON.parse(localStorage.getItem(STORE) || '{}') }; } catch (e) { /* storage blocked: memory only */ }
  const save = () => { try { localStorage.setItem(STORE, JSON.stringify(DB)); } catch (e) { /* memory only */ } };
  const nextId = () => ++DB.seq;

  function nowIso() {
    const d = new Date();
    return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
  }
  const daysSince = iso => Math.floor((Date.now() - new Date(iso)) / 86400000);
  const settings = () => ({ ...clone(DEFAULTS), ...clone(DB.settings) });
  const sentPlans = () => DB.plans.filter(p => p.status === 'sent').sort((a, b) => (a.sent_at < b.sent_at ? 1 : -1));
  const catPath = r => r.category + (r.subcategory ? ' / ' + r.subcategory : '');

  // ---------- recipes with votes / history ----------
  function allRecipes() {
    const stats = new Map(RECIPES.map(r => [r.id, { ups: 0, downs: 0, last_sent: null, times_sent: 0, passed: 0 }]));
    for (const v of DB.votes) { const s = stats.get(v.recipe_id); if (s) s[v.value > 0 ? 'ups' : 'downs']++; }
    for (const p of DB.plans.filter(p => p.status === 'sent')) {
      for (const sl of p.slots) {
        for (const id of new Set(sl.seen)) {
          const s = stats.get(id);
          if (s && id !== sl.chosen) s.passed++;
        }
        const c = stats.get(sl.chosen);
        if (c) { c.times_sent++; if (!c.last_sent || p.sent_at > c.last_sent) c.last_sent = p.sent_at; }
      }
    }
    return RECIPES.map(r => {
      const o = DB.overrides[r.id] || {}, s = stats.get(r.id);
      return { ...r, ...s, net: s.ups - s.downs, missing: 0, active: o.active === false ? 0 : 1,
               difficulty_override: o.difficulty || null, difficulty_effective: o.difficulty || r.difficulty };
    });
  }
  const getRecipe = id => allRecipes().find(r => r.id === id) || null;

  // ---------- picking rules (same as receptyapp/planner.py, see plan.md) ----------
  const DIFFS = { any: ['easy', 'medium', 'complex'], easy: ['easy'], notcomplex: ['easy', 'medium'], medium: ['medium'], complex: ['complex'] };

  function matches(r, slot, st) {
    if (!r.active || r.net <= -2 || !st.meal_categories.includes(r.category)) return false;
    if (r.status === 'untested' && !st.include_untested) return false;
    if (r.status === 'soso' && !st.include_soso) return false;
    const path = catPath(r);
    if (slot.category && path !== slot.category && !path.startsWith(slot.category + ' / ')) return false;
    if (!(DIFFS[slot.difficulty] || DIFFS.any).includes(r.difficulty_effective)) return false;
    const src = slot.source || 'any';
    if (r.subcategory === RULES.explore) return slot.category === path && (src === 'any' || src === r.source);
    return src === 'any' ? r.source !== 'idea' : r.source === src;
  }
  function weight(r) {
    return 1.5 ** Math.max(-1, Math.min(3, r.net)) * 0.8 ** Math.min(r.passed, 4) * ({ untested: 0.8, soso: 0.5 }[r.status] || 1);
  }
  function weightedSample(items, k) {
    const pool = [...items], out = [];
    while (pool.length && out.length < k) {
      let x = Math.random() * pool.reduce((sum, r) => sum + weight(r), 0), i = 0;
      for (; i < pool.length - 1; i++) { x -= weight(pool[i]); if (x <= 0) break; }
      out.push(pool.splice(i, 1)[0]);
    }
    return out;
  }
  function pick(all, slot, k, exclude, st) {
    const cands = all.filter(r => !exclude.has(r.id) && matches(r, slot, st));
    const due = r => r.net > 0 && daysSince(r.last_sent) >= st.repeat_liked_after_weeks * 7;
    const picks = weightedSample(cands.filter(r => !r.last_sent || due(r)), k);
    if (picks.length < k) { // nothing new left: the longest-ago sent ones
      const rest = cands.filter(r => r.last_sent && !picks.includes(r)).sort((a, b) => (a.last_sent < b.last_sent ? -1 : 1));
      picks.push(...rest.slice(0, k - picks.length));
    }
    return picks;
  }
  function pickOptions(all, slot, k, exclude, st) {
    let idea = [];
    if (st.idea_option && (slot.source || 'any') === 'any' && k >= 2) idea = pick(all, { ...slot, source: 'idea' }, 1, exclude, st);
    return [...pick(all, slot, k - idea.length, exclude, st), ...idea].map(r => r.id);
  }

  // ---------- shopping list (same as receptyapp/shopping.py; word lists come from there) ----------
  const rx = src => new RegExp(src, 'iu');
  const NUM = '\\d+\\s*[½¼¾⅓⅔]|\\d+(?:[.,]\\d+)?(?:\\s*/\\s*\\d+)?|[½¼¾⅓⅔]';
  const QTY = new RegExp(`^(${NUM})(?:\\s*[-–]\\s*(${NUM}))?\\s*(.*)$`, 'u');
  const FRACTIONS = { '½': 0.5, '¼': 0.25, '¾': 0.75, '⅓': 1 / 3, '⅔': 2 / 3 };
  const BARE_UNIT = /^(lžíce|lžička|lžičku|hrst|svazek|balení|plechovka|hrnek)(?![\p{L}\p{N}_])/iu;
  const SKIP = rx(RULES.skip), PANTRY = rx(RULES.pantry), NOT_PANTRY = rx(RULES.not_pantry);
  const SECTIONS = RULES.sections.map(([name, src]) => [name, rx(src)]);
  const strip = (s, chars) => { while (s && chars.includes(s[0])) s = s.slice(1); while (s && chars.includes(s[s.length - 1])) s = s.slice(0, -1); return s; };

  function toNum(s) {
    if (s === undefined) return null;
    s = s.replace(/ /g, '');
    if (s in FRACTIONS) return FRACTIONS[s];
    if (s.slice(-1) in FRACTIONS) return Number(s.slice(0, -1)) + FRACTIONS[s.slice(-1)]; // "1 ½"
    if (s.includes('/')) { const [a, b] = s.split('/').map(Number); return b ? a / b : null; }
    return Number(s.replace(',', '.'));
  }
  function parseLine(line) {
    let text = line.trim().replace(/^[-•–* ]+/, '').trim(), low = null, high = null, unit = '';
    const optional = text.startsWith('(') && text.endsWith(')');
    if (optional) text = text.slice(1, -1).trim();
    let m = text.match(QTY);
    if (!m && BARE_UNIT.test(text)) m = ('1 ' + text).match(QTY);
    if (m) {
      low = toNum(m[1]); high = toNum(m[2]); text = m[3];
      const u = text.match(/^(\p{L}+)(?![\p{N}_])\.?\s*(.*)$/u), known = u && RULES.units[u[1].toLowerCase()];
      if (known) {
        unit = known[0]; text = u[2];
        if (low !== null) low *= known[1];
        if (high !== null) high *= known[1];
      }
    }
    return { low, high, unit, name: strip(text, ' ,'), optional };
  }
  const nameKey = n => strip(n.toLowerCase().replace(/\(.*?\)/g, '').replace(/\s+/g, ' '), ' ,.');
  function sectionOf(name) {
    if (PANTRY.test(name) && !NOT_PANTRY.test(name)) return null;
    const hit = SECTIONS.find(([, r]) => r.test(name));
    return hit ? hit[0] : RULES.other;
  }
  function fmtNum(x) {
    if (x === null) return '';
    if (Math.abs(x - Math.round(x)) < 1e-9) return String(Math.round(x));
    return x.toFixed(2).replace(/0+$/, '').replace(/\.$/, '').replace('.', ',');
  }
  function fmtAmount(low, high, unit) {
    const big = { g: 'kg', ml: 'l' }[unit];
    if (big && low >= 1000) return fmtAmount(low / 1000, high ? high / 1000 : null, big);
    return `${fmtNum(low)}${high ? '–' + fmtNum(high) : ''} ${unit}`.trim();
  }
  function shopping(recipes) {
    const merged = new Map();
    for (const r of recipes) for (const raw of r.ingredients) {
      const line = raw.trim();
      if (!line || line.endsWith(':') || SKIP.test(line)) continue;
      const p = parseLine(line);
      if (!p.name) continue;
      const hasQty = p.low !== null, key = nameKey(p.name) + '|' + (hasQty ? p.unit : '-');
      if (!merged.has(key)) merged.set(key, { name: p.name, low: null, high: null, unit: p.unit, hasQty, recipes: [], optional: true });
      const it = merged.get(key);
      it.optional = it.optional && p.optional;
      if (hasQty) {
        const before = it.low || 0;
        it.low = before + p.low;
        if (p.high !== null || it.high !== null) it.high = (it.high || before) + (p.high || p.low);
      }
      if (!it.recipes.includes(r.title)) it.recipes.push(r.title);
    }
    const sections = new Map(RULES.section_order.map(s => [s, []]));
    for (const it of merged.values()) {
      const sec = sectionOf(it.name);
      if (sec) sections.get(sec).push({ amount: it.hasQty ? fmtAmount(it.low, it.high, it.unit) : '',
                                        name: it.name + (it.optional ? ' (nepovinné)' : ''), recipes: it.recipes });
    }
    const low = i => i.name.toLowerCase();
    return { sections: [...sections].filter(([, items]) => items.length)
      .map(([name, items]) => ({ name, items: items.sort((a, b) => (low(a) < low(b) ? -1 : low(a) > low(b) ? 1 : 0)) })) };
  }

  // ---------- plans ----------
  const draft = () => DB.plans.find(p => p.status === 'draft') || null;
  function load(id) {
    const p = DB.plans.find(p => p.id === id);
    if (!p) throw new Error(`Plán ${id} neexistuje.`);
    return p;
  }
  function slotOf(p, i) {
    if (!p.slots[i]) throw new Error('Toto jídlo v plánu není.');
    return p.slots[i];
  }
  const chosenIds = p => p.slots.map(s => s.chosen).filter(id => BY_ID.has(id));
  function view(p) {
    save();
    const by = new Map(allRecipes().map(r => [r.id, r]));
    const out = clone(p);
    for (const s of out.slots) s.options_full = s.options.filter(id => by.has(id)).map(id => by.get(id));
    out.shopping = shopping(chosenIds(p).map(id => by.get(id)));
    return out;
  }
  const newSlot = (slot, ids) => ({ ...slot, options: ids, seen: [...ids], chosen: ids.length ? ids[0] : null });

  function generate() {
    const st = settings(), all = allRecipes(), used = new Set();
    const slots = st.slots.map(s => {
      const ids = pickOptions(all, s, st.options_per_slot, used, st);
      ids.forEach(id => used.add(id));
      return newSlot(s, ids);
    });
    DB.plans = DB.plans.filter(p => p.status !== 'draft');
    const p = { id: nextId(), created: nowIso(), status: 'draft', slots };
    DB.plans.push(p);
    return view(p);
  }
  function reroll(p, i) {
    const st = settings(), all = allRecipes(), slot = slotOf(p, i);
    const others = p.slots.flatMap((s, j) => (j === i ? [] : s.options));
    let ids = pickOptions(all, slot, st.options_per_slot, new Set([...others, ...slot.seen]), st);
    if (!ids.length) { // went through everything: start over
      slot.seen = [];
      ids = pickOptions(all, slot, st.options_per_slot, new Set([...others, ...slot.options]), st);
    }
    if (ids.length) { slot.options = ids; slot.chosen = ids[0]; slot.seen = [...slot.seen, ...ids]; }
    return view(p);
  }
  function choose(p, i, id) {
    const slot = slotOf(p, i);
    if (!slot.options.includes(id)) slot.options.unshift(id);
    slot.chosen = id;
    return view(p);
  }
  function addSlot(p, slot) {
    const st = settings(), used = new Set(p.slots.flatMap(s => s.options));
    p.slots.push(newSlot(slot, pickOptions(allRecipes(), slot, st.options_per_slot, used, st)));
    return view(p);
  }
  function send(p) {
    if (p.status !== 'draft') throw new Error('Tento plán už byl odeslán.');
    if (!chosenIds(p).length) throw new Error('Není vybraný žádný recept.');
    p.status = 'sent';
    p.sent_at = nowIso();
    save();
    return { plan_id: p.id };
  }
  function history() {
    const by = new Map(allRecipes().map(r => [r.id, r]));
    return sentPlans().map(p => ({
      id: p.id, sent_at: p.sent_at,
      slots: p.slots.map(s => ({
        label: s.label, chosen: by.get(s.chosen) || null,
        passed: [...new Set(s.seen)].filter(id => id !== s.chosen && by.has(id)).map(id => by.get(id)),
      })),
    }));
  }

  // ---------- decision log (same content as receptyapp/decisions.py) ----------
  function decisions() {
    const hist = history(), all = allRecipes();
    const slots = hist.flatMap(p => p.slots), chosen = slots.map(s => s.chosen).filter(Boolean);
    const names = l => (l.length ? l.slice(0, 25).join(', ') + (l.length > 25 ? ` … (+${l.length - 25})` : '') : '–');
    const count = f => {
      const m = new Map();
      chosen.forEach(r => m.set(f(r), (m.get(f(r)) || 0) + 1));
      return [...m].sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k} ${v}`).join(', ') || '–';
    };
    const L = ['# Záznam rozhodnutí', '', '## Shrnutí chutí', '',
      `- Odeslaných plánů: ${hist.length} · vybraných jídel: ${chosen.length}`,
      `- Vybráno podle zdroje: ${count(r => r.source)}`,
      `- Vybráno podle náročnosti: ${count(r => r.difficulty_effective)}`,
      `- Vybráno podle kategorie: ${count(catPath)}`,
      `- Oblíbené (čisté hlasy): ${names(all.filter(r => r.net > 0).sort((a, b) => b.net - a.net).map(r => `${r.title} (+${r.net})`))}`,
      `- Neoblíbené (čisté hlasy): ${names(all.filter(r => r.net < 0).sort((a, b) => a.net - b.net).map(r => `${r.title} (${r.net})`))}`,
      `- Často přeskočené: ${names(all.filter(r => r.passed >= 2).sort((a, b) => b.passed - a.passed).map(r => `${r.title} (×${r.passed})`))}`,
      `- Vybrané nové nápady: ${names(chosen.filter(r => r.source === 'idea').map(r => r.title))}`,
      `- Přeskočené nové nápady: ${names([...new Set(slots.flatMap(s => s.passed).filter(r => r.source === 'idea').map(r => r.title))])}`,
      '', '## Záznam (nejnovější nahoře)', ''];
    for (const p of hist) {
      L.push(`### ${p.sent_at.slice(0, 16).replace('T', ' ')} – plán ${p.id}`);
      for (const s of p.slots) L.push(`- ${s.label}: ${s.chosen ? `**${s.chosen.title}** (${s.chosen.source}, ${s.chosen.difficulty_effective})` : '_nic_'} · přeskočeno: ${names(s.passed.map(r => r.title))}`);
      L.push('');
    }
    return L.join('\n') + '\n';
  }

  // ---------- the finished plan as a page (same look as receptyapp/emailer.py) ----------
  const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
  function planPage(id) {
    const p = load(id), by = new Map(allRecipes().map(r => [r.id, r]));
    const recipes = chosenIds(p).map(i => by.get(i));
    const date = new Date(p.sent_at).toLocaleDateString('cs-CZ');
    const DIFF = { easy: 'jednoduché', medium: 'střední', complex: 'náročnější' };
    const h3 = t => `<h3 style="font-size:14px;margin:12px 0 4px">${esc(t)}</h3>`;
    const shop = shopping(recipes).sections.map(s => h3(s.name) + '<ul style="margin:0;padding:0;list-style:none">' +
      s.items.map(it => `<li>☐ <b>${esc(it.amount)}</b> ${esc(it.name)} <span style="color:#a09890;font-size:12px">– ${esc(it.recipes.join(', '))}</span></li>`).join('') + '</ul>').join('');
    const body = recipes.map((r, i) => `<div style="border-top:1px solid #e5e0d8;padding:18px 0">
      <h2 style="margin:0 0 4px;font-size:20px">${i + 1}. ${esc(r.title)}</h2>
      <div style="color:#8a8178;font-size:13px">${esc([r.portions, r.minutes ? r.minutes + ' min' : '', DIFF[r.difficulty_effective]].filter(Boolean).join(' · '))}</div>
      ${r.ingredients.length ? h3('Suroviny') + '<ul style="margin:0;padding-left:18px">' + r.ingredients.map(x => `<li${x.endsWith(':') ? ' style="list-style:none;font-weight:bold"' : ''}>${esc(x)}</li>`).join('') + '</ul>' : ''}
      ${h3('Postup')}<ol style="margin:0;padding-left:18px">${r.steps.map(x => `<li style="margin-bottom:6px">${esc(x)}</li>`).join('')}</ol>
      ${r.notes ? `<p style="color:#777;font-size:13px">${esc(r.notes)}</p>` : ''}</div>`).join('');
    return `<!DOCTYPE html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Jídelníček ${esc(date)}</title></head>
<body style="margin:0;background:#f6f3ee;font-family:Segoe UI,Arial,sans-serif;color:#2d2a26"><div style="max-width:680px;margin:0 auto;background:#fff;padding:24px">
<h1 style="font-size:26px;margin:0 0 4px">Jídelníček · ${esc(date)}</h1>
<ul style="padding-left:18px">${p.slots.filter(s => by.has(s.chosen)).map(s => `<li><b>${esc(s.label)}:</b> ${esc(by.get(s.chosen).title)}</li>`).join('')}</ul>
<div style="background:#f6f3ee;border-radius:8px;padding:6px 18px 16px;margin:18px 0"><h2 style="font-size:18px;margin:12px 0 0">Nákupní seznam</h2>${shop}
<p style="color:#a09890;font-size:12px">Sůl, mouka, olej a koření nejsou uvedeny.</p></div>${body}</div></body></html>`;
  }

  // ---------- routes ----------
  function state() {
    const all = allRecipes(), cats = {};
    for (const r of all) for (const p of new Set([r.category, catPath(r)])) cats[p] = (cats[p] || 0) + 1;
    const n = src => all.filter(r => r.source === src).length;
    return { settings: settings(), next_send: null, explore: RULES.explore,
             categories: Object.keys(cats).sort().map(path => ({ path, count: cats[path] })),
             counts: { total: all.length, mine: n('mine'), added: n('added'), idea: n('idea'), never_sent: all.filter(r => !r.last_sent).length } };
  }
  function vote(id, value) {
    if (value) DB.votes.push({ recipe_id: id, value: value > 0 ? 1 : -1, created: nowIso() });
    else { const i = DB.votes.map(v => v.recipe_id).lastIndexOf(id); if (i >= 0) DB.votes.splice(i, 1); }
    save();
    return getRecipe(id);
  }
  function update(id, body) {
    const o = DB.overrides[id] = DB.overrides[id] || {};
    if ('active' in body) o.active = !!body.active;
    if ('difficulty_override' in body) o.difficulty = body.difficulty_override || null;
    save();
    return getRecipe(id);
  }
  function saveSettings(body) {
    for (const k of Object.keys(DEFAULTS)) if (k in body) DB.settings[k] = clone(body[k]);
    save();
    return settings();
  }

  const ROUTES = [
    [/^\/api\/state$/, () => state()],
    [/^\/api\/recipes$/, () => allRecipes()],
    [/^\/api\/recipes\/(\d+)$/, (id, b) => (b ? update(id, b) : getRecipe(id))],
    [/^\/api\/recipes\/(\d+)\/vote$/, (id, b) => vote(id, b.value)],
    [/^\/api\/settings$/, (_, b) => saveSettings(b)],
    [/^\/api\/plan$/, () => (draft() ? view(draft()) : null)],
    [/^\/api\/plan\/generate$/, () => generate()],
    [/^\/api\/plan\/(\d+)\/reroll$/, (id, b) => reroll(load(id), b.slot)],
    [/^\/api\/plan\/(\d+)\/choose$/, (id, b) => choose(load(id), b.slot, b.recipe_id)],
    [/^\/api\/plan\/(\d+)\/add_slot$/, (id, b) => addSlot(load(id), b.slot)],
    [/^\/api\/plan\/(\d+)\/remove_slot$/, (id, b) => { const p = load(id); slotOf(p, b.slot); p.slots.splice(b.slot, 1); return view(p); }],
    [/^\/api\/plan\/(\d+)\/send$/, id => send(load(id))],
    [/^\/api\/history$/, () => history()],
    [/^\/api\/decisions$/, () => ({ markdown: decisions() })],
  ];

  window.LOCAL = {
    async call(path, body) {
      for (const [re, fn] of ROUTES) { const m = path.match(re); if (m) return clone(fn(Number(m[1]), body)); }
      throw new Error('Neznámá adresa ' + path);
    },
    planPage, shopping,
    // the decision log is included so that it can be read without the app
    backup: () => JSON.stringify({ app: STORE, saved: nowIso(), db: DB, decisions: decisions() }, null, 1),
    restore(text) {
      let b = null;
      try { b = JSON.parse(text); } catch (e) { /* reported below */ }
      if (!b || b.app !== STORE || !b.db || !Array.isArray(b.db.plans) || !Array.isArray(b.db.votes)) throw new Error('Tohle není záloha ReceptyApp.');
      DB = { ...emptyDb(), ...b.db };
      save();
    },
  };
})();
