// Runs the built index.html code in Node with a stub page (no browser).
// Usage: node web_harness.js <index.html>   -> prints a JSON report; used by test_web.py
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const page = fs.readFileSync(process.argv[2], 'utf8');
const scripts = [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
assert.strictEqual(scripts.length, 3, 'data + local.js + app.js');
const [dataJs, localJs, appJs] = scripts;

function makeContext(store, withUi) {
  const els = {}, opened = [], listeners = {};
  const el = sel => els[sel] || (els[sel] = {
    sel, innerHTML: '', textContent: '', value: '', className: '', hidden: false, checked: true, open: false, isConnected: true, dataset: {},
    classList: { toggle() {} }, addEventListener() {}, showModal() { this.open = true; }, close() { this.open = false; }, click() {},
  });
  const ctx = {
    console, setTimeout: () => 0, clearTimeout() {}, Blob, URL,
    localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } },
    document: {
      // like a page: an id inside a section exists only if something rendered it
      querySelector: sel => el(sel), querySelectorAll: () => [], createElement: () => el('new'),
      addEventListener: (t, f) => { listeners[t] = f; },
    },
    open: () => { const w = { html: '', document: { write(h) { w.html += h; }, close() {} } }; opened.push(w); return w; },
    fetch: () => { throw new Error('the light version must not use the network'); },
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(dataJs, ctx); vm.runInContext(localJs, ctx);
  if (withUi === 'server') { // the start.bat version: same UI, data over fetch, no window.LOCAL
    const api = ctx.LOCAL;
    ctx.LOCAL = undefined; // (delete does not reach into a vm context)
    ctx.fetch = async (path, o) => ({ ok: true, json: () => api.call(path, o && o.body ? JSON.parse(o.body) : undefined) });
  }
  if (withUi) vm.runInContext(appJs, ctx);
  return { ctx, els, opened, call: (p, b) => ctx.LOCAL.call(p, b), click: ds => listeners.click({ target: { closest: () => ({ dataset: ds }) }, stopPropagation() {} }) };
}
// by value: arrays from another vm context are never reference-equal for assert
const same = (a, b) => assert.strictEqual(JSON.stringify(a), JSON.stringify(b));
const settle = () => new Promise(r => setImmediate(() => setImmediate(() => setImmediate(r))));
const rejects = (p, re) => assert.rejects(p, e => re.test(e.message));

async function rules() {
  const store = {}, A = makeContext(store);
  const all = await A.call('/api/recipes'), by = new Map(all.map(r => [r.id, r]));
  const { settings: st, explore } = await A.call('/api/state');
  const isNew = id => by.get(id).subcategory === explore;
  assert(all.filter(r => isNew(r.id)).length > 10 && !all.some(r => isNew(r.id) && r.source === 'mine'));
  // votes: two dislikes ban a recipe; switching off bans it too
  const mains = all.filter(r => r.category === 'Hlavní jídla' && r.source !== 'idea' && r.difficulty === 'easy' && !isNew(r.id));
  const [banned, off] = mains;
  for (let i = 0; i < 2; i++) await A.call(`/api/recipes/${banned.id}/vote`, { value: -1 });
  await A.call(`/api/recipes/${off.id}`, { active: false });
  for (let i = 0; i < 150; i++) {
    const p = await A.call('/api/plan/generate', {}), ids = p.slots.flatMap(s => s.options);
    assert.strictEqual(new Set(ids).size, ids.length, 'no duplicates across meals');
    assert(!ids.includes(banned.id) && !ids.includes(off.id), 'banned / switched off never offered');
    assert(!ids.some(isNew), explore + ' is never offered by itself');
    p.slots.forEach((s, j) => {
      assert.strictEqual(s.options.length, st.options_per_slot);
      assert.strictEqual(s.chosen, s.options[0]);
      s.options.forEach((id, k) => {
        assert.strictEqual(by.get(id).category, st.slots[j].category);
        assert.strictEqual(by.get(id).source === 'idea', k === s.options.length - 1, 'exactly the last option is a new idea');
        if (st.slots[j].difficulty === 'easy') assert.strictEqual(by.get(id).difficulty, 'easy');
        if (st.slots[j].difficulty === 'notcomplex') assert.notStrictEqual(by.get(id).difficulty, 'complex');
      });
    });
  }
  // undo a vote
  assert.strictEqual((await A.call(`/api/recipes/${banned.id}/vote`, { value: 0 })).net, -1);
  // reroll
  let p = await A.call('/api/plan');
  const before = p.slots[0].options, others = p.slots.slice(1).flatMap(s => s.options);
  p = await A.call(`/api/plan/${p.id}/reroll`, { slot: 0 });
  assert(!p.slots[0].options.some(id => before.includes(id) || others.includes(id)));
  // choose from the library, add and remove a meal
  p = await A.call(`/api/plan/${p.id}/choose`, { slot: 0, recipe_id: off.id });
  assert.strictEqual(p.slots[0].chosen, off.id);
  p = await A.call(`/api/plan/${p.id}/add_slot`, { slot: { label: 'X', category: 'Saláty', difficulty: 'any', source: 'any' } });
  assert.strictEqual(p.slots.length, 4);
  p = await A.call(`/api/plan/${p.id}/remove_slot`, { slot: 3 });
  assert.strictEqual(p.slots.length, 3);
  await rejects(A.call(`/api/plan/${p.id}/reroll`, { slot: 9 }), /není/);
  await rejects(A.call('/api/plan/999/reroll', { slot: 0 }), /neexistuje/);
  // finish it
  const chosen = p.slots.map(s => s.chosen);
  await A.call(`/api/plan/${p.id}/send`, {});
  await rejects(A.call(`/api/plan/${p.id}/send`, {}), /už byl odeslán/);
  // reload the page: everything is still there
  const B = makeContext(store);
  const hist = await B.call('/api/history');
  same(hist[0].slots.map(s => s.chosen.id), chosen);
  assert(hist[0].slots[0].passed.length >= 5, 'rerolled-away options are logged as passed over');
  for (let i = 0; i < 100; i++) {
    const q = await B.call('/api/plan/generate', {});
    assert(!q.slots.flatMap(s => s.options).some(id => chosen.includes(id)), 'already sent is not offered again');
  }
  // the "something new" section is picked from only when a meal asks for it by name
  const D = makeContext({}), cat = 'Hlavní jídla / ' + explore;
  await D.call('/api/settings', { slots: [{ label: 'N', category: cat, difficulty: 'any', source: 'any' }] });
  const only = (await D.call('/api/plan/generate', {})).slots[0].options;
  assert(only.length === 3 && only.every(isNew));
  // nothing new left -> oldest sent first; liked ones return after N weeks
  const salads = all.filter(r => r.category === 'Saláty' && r.source !== 'idea'), db = JSON.parse(store.receptyapp);
  db.plans = salads.map((r, i) => ({ id: 1000 + i, status: 'sent', created: 'x', sent_at: `2020-01-${String(10 + i)}T10:00:00`, slots: [{ label: 'S', options: [r.id], seen: [r.id], chosen: r.id }] }));
  db.settings = { slots: [{ label: 'S', category: 'Saláty', difficulty: 'any', source: 'any' }], options_per_slot: 2, idea_option: false };
  store.receptyapp = JSON.stringify(db);
  same((await makeContext(store).call('/api/plan/generate', {})).slots[0].options, [salads[0].id, salads[1].id]);
  const liked = salads[salads.length - 1];
  db.votes = [{ recipe_id: liked.id, value: 1, created: 'x' }];
  store.receptyapp = JSON.stringify(db);
  same((await makeContext(store).call('/api/plan/generate', {})).slots[0].options, [liked.id, salads[0].id]);
  // backup -> another device
  const store2 = {}, C = makeContext(store2);
  C.ctx.LOCAL.restore(B.ctx.LOCAL.backup());
  same((await makeContext(store2).call('/api/history'))[0].slots.map(s => s.chosen.id), chosen);
  assert.throws(() => C.ctx.LOCAL.restore('{"x":1}'), /není záloha/);
  assert.throws(() => C.ctx.LOCAL.restore('nonsense'), /není záloha/);
}

async function ui() {
  const U = makeContext({}, true), html = id => U.els['#tab-' + id].innerHTML;
  await settle();
  assert.match(U.els['#stats'].textContent, /našich/);
  assert.match(html('plan'), /Vygenerovat možnosti/);
  await U.els['#gen'].onclick(); await settle();
  assert.match(html('plan'), /Nákupní seznam/);
  assert.strictEqual((html('plan').match(/data-choose=/g) || []).length, 9, '3 meals x 3 cards');
  const [slot, id] = html('plan').match(/data-choose="(\d+:\d+)"/g)[1].match(/\d+/g).map(Number);
  await U.click({ choose: `${slot}:${id}` }); await settle();
  assert.strictEqual((await U.call('/api/plan')).slots[slot].chosen, id);
  await U.click({ open: String(id) }); await settle();
  assert.match(U.els['#modal'].innerHTML, /Postup|Text/);
  // open a soup from the "something new" section: its card is there and the soup meal is preselected
  const soup = (await U.call('/api/recipes')).find(r => r.subcategory === 'Chci vařit něco nového!' && r.category === 'Polévky');
  assert.match(html('plan'), /<details class="slot explore"[\s\S]*Chci vařit něco nového!/);
  assert(html('plan').split('<details')[1].includes(`data-open="${soup.id}"`));
  await U.click({ open: String(soup.id) }); await settle();
  assert.match(U.els['#modal'].innerHTML, /<option value="2" selected>Polévka/);
  U.ctx.document.querySelector('#m-slot').value = '2';
  await U.els['#m-use'].onclick(); await settle();
  assert.strictEqual((await U.call('/api/plan')).slots[2].chosen, soup.id);
  await U.click({ vote: '1', id: String(id) }); await settle();
  assert.strictEqual((await U.call(`/api/recipes/${id}`)).net, 1);
  await U.els['#send'].onclick(); await U.els['#send'].onclick(); await settle();
  assert.strictEqual(U.opened.length, 1, 'finished plan opens');
  assert.match(U.opened[0].html, /Jídelníček[\s\S]*Nákupní seznam[\s\S]*Postup/);
  for (const tab of ['library', 'decisions', 'settings']) { vm.runInContext(`switchTab('${tab}')`, U.ctx); await settle(); }
  assert.match(U.els['#lib-table'].innerHTML, /<tr class="">/);
  assert.match(html('decisions'), /přeskočeno/);
  assert.match(html('decisions'), /data-plan-page=/);
  assert.match(html('settings'), /Stáhnout zálohu/);
  for (const t of ['plan', 'library', 'decisions', 'settings']) {
    assert.doesNotMatch(html(t), /undefined|NaN|\[object|decisions\.md|outbox|Znovu načíst/, t + ' tab');
  }
  assert.doesNotMatch(U.opened[0].html, /undefined|NaN|\[object/);
}

async function serverUi() {
  const U = makeContext({}, 'server'), html = id => U.els['#tab-' + id].innerHTML;
  await settle();
  await U.els['#gen'].onclick(); await settle();
  assert.match(html('plan'), /Odeslat plán/);
  await U.els['#send'].onclick(); await U.els['#send'].onclick(); await settle();
  assert.match(html('plan'), /Plán odeslán/);
  for (const tab of ['library', 'decisions', 'settings']) { vm.runInContext(`switchTab('${tab}')`, U.ctx); await settle(); }
  assert.match(html('library'), /Znovu načíst složku/);
  assert.match(html('settings'), /Odesílání/);
  assert.doesNotMatch(html('settings'), /Záloha/);
}

(async () => {
  await rules();
  await ui();
  await serverUi();
  // shopping lists for test_web.py to compare with the Python implementation
  const A = makeContext({}), rs = A.ctx.DATA.recipes, lists = rs.map(r => A.ctx.LOCAL.shopping([r]));
  for (let i = 0; i < rs.length; i += 4) lists.push(A.ctx.LOCAL.shopping(rs.slice(i, i + 4)));
  lists.push(A.ctx.LOCAL.shopping(rs));
  console.log(JSON.stringify({ ok: true, lists }));
})().catch(e => { console.error(e.stack); process.exit(1); });
