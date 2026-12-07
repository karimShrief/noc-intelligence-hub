'use strict';

// Some offline workstations use an embedded browser with the older DOM API.
if (!Element.prototype.replaceChildren) {
  Element.prototype.replaceChildren = function (...children) {
    this.textContent = '';
    this.append(...children);
  };
}
const $ = s => document.querySelector(s);
const main = $('#main'),
  dialog = $('#drawer');
const state = {
  stats: null,
  route: '',
  epoch: 0,
  selectA: null,
  selectB: null,
  signedOut: true
};
const titles = {
  overview: 'Overview', exceptions: 'Monitoring Exceptions', explore: 'CI Explorer',
  cables: 'Physical Connectivity',
  services: 'Service dependencies',
  check: 'Relationship Analyzer',
  topology: 'Topology',
  quality: 'Data quality',
  manage: 'Data management',
  detail: 'CI details'
};
const marks = {
  overview:'M3 12h7V3H3z M14 3h7v6h-7z M3 16h7v5H3z M14 13h7v8h-7z', exceptions:'M12 3l10 18H2z M12 8v6m0 3v1',
  explore: 'M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z',
  cables: 'm8 15-2 2a3 3 0 0 1-4-4l4-4a3 3 0 0 1 4 0 M16 9l2-2a3 3 0 0 1 4 4l-4 4a3 3 0 0 1-4 0 M8 16l8-8',
  services: 'M3 4h18v6H3z M3 14h18v6H3z M6 7h2m-2 10h2',
  check: 'M5 5v14m0-8h8q5 0 5-5 M15 6l3-3 3 3 M2 16l3 3 3-3',
  topology: 'M9 3h6v5H9z M2 17h6v5H2z M16 17h6v5h-6z M12 8v4M5 17v-5h14v5',
  quality: 'm12 3 10 18H2z M12 9v5m0 3v1',
  manage: 'M3 5q9-6 18 0v14q-9 6-18 0z M3 5q9 6 18 0M3 12q9 6 18 0',
  search: 'M15 15l6 6 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
  sun: 'M12 2v2m0 16v2M2 12h2m16 0h2M5 5l2 2m10 10 2 2M19 5l-2 2M7 17l-2 2M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0'
};
function el(tag, cls, ...kids) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  add(e, ...kids);
  return e;
}
function add(e, ...kids) {
  for (const k of kids.flat(Infinity)) {
    if (k !== null && k !== undefined && k !== false) e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return e;
}
function ico(name) {
  const ns = 'http://www.w3.org/2000/svg',
    s = document.createElementNS(ns, 'svg'),
    p = document.createElementNS(ns, 'path');
  s.setAttribute('viewBox', '0 0 24 24');
  s.setAttribute('class', 'ico');
  s.setAttribute('aria-hidden', 'true');
  p.setAttribute('d', marks[name]);
  s.append(p);
  return s;
}
function btn(label, fn, cls = 'quiet') {
  const b = el('button', cls, label);
  b.type = 'button';
  b.onclick = async () => {
    try {
      await fn();
    } catch (e) {
      toast(e.message);
    }
  };
  return b;
}
function small(t) {
  return el('span', 'sub', t);
}
function truncated(t, n = 100) {
  return t && t.length > n ? t.slice(0, n) + '…' : t;
}
function badge(t, c = '') {
  return el('span', 'pill ' + c, t);
}
function num(n) {
  return Number(n).toLocaleString();
}
function toast(t) {
  $('#toast').textContent = t;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => $('#toast').textContent = '', 6500);
}
function options(values, first, selected = '') {
  const s = el('select');
  for (const [v, label] of [['', first], ...values.map(x => Array.isArray(x) ? x : [x, x])]) {
    if (label === null) continue;
    const o = el('option', '', label);
    o.value = v;
    s.add(o);
  }
  s.value = selected;
  return s;
}
function box(label, value = '', key = false) {
  const input = el('input');
  input.type = 'search';
  input.placeholder = label;
  input.setAttribute('aria-label', label);
  input.value = value;
  const clear=btn('×',()=>{input.value='';input.dispatchEvent(new Event('input'));input.focus()},'clear');
  clear.setAttribute('aria-label','Clear '+label);
  return [el('div', 'inputwrap', ico('search'), input,clear, key ? el('span', 'key', '/') : null), input];
}
let searchNumber = 0;
function liveSearch(wrap, input, criteria, fullResults) {
  wrap.classList.add('live-search');
  wrap.closest('.tool')?.classList.add('search-tool');
  const list = el('div','suggestions');
  list.id = 'matches-' + ++searchNumber;
  list.hidden = true;
  list.setAttribute('role','listbox');
  wrap.append(list);
  input.setAttribute('role','combobox');
  input.setAttribute('aria-controls',list.id);
  input.setAttribute('aria-expanded','false');
  input.setAttribute('aria-autocomplete','list');
  let timer, revision = 0, active = -1, controller;
  function close() {
    ++revision;
    clearTimeout(timer);
    controller?.abort();
    list.hidden = true;
    list.replaceChildren();
    active = -1;
    input.removeAttribute('aria-activedescendant');
    input.setAttribute('aria-expanded','false');
    if (closeSuggestions === close) closeSuggestions = null;
  }
  function search() {
    closeSuggestions?.();
    close();
    const term = input.value.trim();
    if (term.replace(/\s/g,'').length < 2) return;
    closeSuggestions = close;
    const version = revision;
    list.hidden = false;
    list.replaceChildren(small('Searching…'));
    input.setAttribute('aria-expanded','true');
    timer = setTimeout(async () => {
      controller = new AbortController();
      try {
        const data = await api('search',{...criteria(),q:term,suggest:1,limit:8},{signal:controller.signal});
        if (version !== revision || !input.isConnected) return;
        list.replaceChildren();
        function option(label, action) {
          const item = btn(label,()=>{close();action()},'suggestion');
          item.id = list.id+'-'+list.children.length;
          item.setAttribute('role','option');
          item.tabIndex = -1;
          list.append(item);
        }
        for (const ci of data.items) {
          const icon = /Website|Application|service/i.test(ci.kind) ? 'services' :
            /port|interface/i.test(ci.kind) ? 'cables' : 'explore';
          option([ico(icon),el('span','',el('strong','',ci.name),
            small([ci.kind,ci.address,classification(ci)].filter(Boolean).join(' · ')))],
            ()=>{input.dataset.restoreMatches='1';go('detail',{id:ci.id})});
        }
        if (!data.total) list.append(small('No matching configuration items.'));
        if (data.total > data.items.length) option('View all '+num(data.total)+' results',fullResults);
      } catch (error) {
        if (version===revision && error.name!=='AbortError') list.replaceChildren(small(error.message));
      }
    },250);
  }
  input.addEventListener('input',search);
  input.addEventListener('focus',search);
  input.addEventListener('keydown',e=>{
    const choices = Array.from(list.querySelectorAll('[role=option]'));
    if (e.key==='Escape') {e.preventDefault();close();return}
    if (e.key==='Enter') {
      e.preventDefault();
      if (choices[active]) choices[active].click();
      else {close();fullResults()}
    }
    if (choices.length && ['ArrowDown','ArrowUp'].includes(e.key)) {
      e.preventDefault();
      active = (active + (e.key==='ArrowDown'?1:active<0?0:-1) + choices.length) % choices.length;
      choices.forEach((x,i)=>x.setAttribute('aria-selected',String(i===active)));
      input.setAttribute('aria-activedescendant',choices[active].id);
      choices[active].scrollIntoView({block:'nearest'});
    }
  });
  wrap.addEventListener('focusout',e=>{if(!wrap.contains(e.relatedTarget))close()});
}
document.addEventListener('pointerdown',e=>{
  if (!e.target.closest('.inputwrap')?.querySelector('.suggestions')) closeSuggestions?.();
});

function heading(title, sub, eyebrow) {
  return el('div', 'pagehead', eyebrow ? el('div', 'eyebrow', eyebrow) : null, el('h1', '', title), el('p', 'subtitle', sub));
}
function card(title, ...content) {
  return el('section', 'card', el('div', 'cardhead', el('h2', '', title)), ...content);
}
function table(head, body) {
  const t = el('table', '', el('thead', '', el('tr', '', head.map(h => el('th', '', h)))), el('tbody', '', body.map(r => el('tr', '', r.map(c => el('td', '', c))))));
  return el('div', 'scroll', t);
}
function kv(obj, raw=false) {
  return el('dl', 'kv', Object.entries(obj).filter(([k,v])=>raw || !/^comments?$/i.test(k) || meaningful(v)).map(([k, v]) => [el('dt', '', k), el('dd', '', String(v ?? '—'))]));
}
function empty(t) {
  return el('div', 'empty', t);
}
// Hold recent investigation views in this tab so pagination, filters and expanded rows survive traversal.
const views = new Map();
if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
let currentEntry = null;
let viewReady = false;
let entryNumber = 0;
let closeSuggestions = null;
function newEntry(previous = false) {
  return {hubEntry: ++entryNumber, previous};
}
function go(route, q = {}) {
  const suffix = new URLSearchParams(q).toString();
  const h = '#' + route + (suffix ? '?' + suffix : '');
  if (location.hash === h) return;
  history.pushState(newEntry(true), '', h);
  render();
}
function readRoute() {
  const [v, params] = location.hash.slice(1).split('?');
  return [titles[v] ? v : 'overview', Object.fromEntries(new URLSearchParams(params))];
}
async function api(name, q = {}, opt = {}) {
  const headers = {
    'X-Snapshot': state.stats?.snapshot || '',
    'X-Noc-Request':'1','X-CSRF':state.stats?.token || '',
    ...opt.headers
  };
  const res = await fetch('/api/' + name + '?' + new URLSearchParams(q), {
    ...opt,
    headers
  });
  const data = await res.json();
  if (res.status===401 && name!=='login') signIn();
  if (!res.ok) throw Error(data.error || 'Request failed.');
  return data;
}
function ciButton(c) {
  return el('div','',btn(c.name, () => go('detail', {
    id: c.id
  }), 'namebtn'), warnings(c));
}
function sourceLink(r, label) {
  return btn(label || r.sheet + ' · row ' + r.excel_row, () => showRecord(r.record), 'link');
}
const drawerHistory = [];
dialog.addEventListener('close',()=>{drawerHistory.length=0});
function showDialog(...kids) {
  if (state.signedOut) return;
  const body = $('#dialogbody');
  if (dialog.open) drawerHistory.push(Array.from(body.childNodes));
  const back = btn('← Back', () => {
    if (drawerHistory.length) body.replaceChildren(...drawerHistory.pop());
    else dialog.close();
  }, 'back');
  body.replaceChildren(back,...kids);
  if (!dialog.open) dialog.showModal();
}
async function showRecord(id) {
  const r = await api('record', {
    id
  });
  showDialog(el('div', 'eyebrow', r.role), el('h2', '', r.sheet + ' · row ' + r.excel_row), el('p', 'sourcekey spaced', r.filename), kv(r.fields,true), r.issues.length ? card('Review notes', el('div', 'pad', r.issues.map(i => el('p', 'spaced', badge(i.kind, 'warn'), ' ', i.detail)))) : el('span'), el('details', '', el('summary', '', 'Original cells, formula text and merge anchors'), el('pre', '', JSON.stringify(r.raw, null, 2))), Object.keys(r.formatting).length ? el('details', '', el('summary', '', 'Original fill signatures'), el('pre', '', JSON.stringify(r.formatting, null, 2))) : el('span'));
}
function pager(data, change) {
  const prev = btn('Previous', () => change(Math.max(0, data.offset - data.limit)), 'mini'),
    next = btn('Next', () => change(data.offset + data.limit), 'mini');
  prev.disabled = data.offset === 0;
  next.disabled = data.offset + data.limit >= data.total;
  return el('div', 'pager', el('span', '', data.total ? num(data.offset + 1) + '–' + num(Math.min(data.offset + data.limit, data.total)) + ' of ' + num(data.total) : '0 results'), el('span', 'end'), prev, next);
}
function listing(target, fetchPage, head, row, none = 'No matching records.') {
  let run = 0;
  return async function load(offset = 0) {
    const n = ++run;
    try {
      const d = await fetchPage(offset);
      if (n !== run) return;
      target.replaceChildren(d.items.length ? table(head, d.items.map(row)) : empty(none), pager(d, load));
    } catch (e) {
      if (n === run) target.replaceChildren(empty(e.message));
    }
  };
}
function debounce(fn) {
  let timer;
  return (...a) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...a), 170);
  };
}
function nav() {
  const area = $('#nav');
  area.replaceChildren();
  const sections = [['Investigation', ['overview','explore', 'cables', 'services', 'topology','check','exceptions']]];
  sections.push(state.stats.readOnly ? ['Reference', ['quality']] : ['Administration', ['quality', 'manage']]);
  for (const [label, items] of sections) {
    add(area, el('div', 'navlabel', label));
    for (const k of items) {
      const b = btn([ico(k), titles[k]], () => go(k), 'navitem' + ((state.route === 'detail' ? 'explore' : state.route) === k ? ' active' : ''));
      add(area, b);
    }
  }
}
function statStrip() {
  const s = state.stats;
  return el('div', 'stats', [[s.ci, 'Configuration items', 'explore'], [s.edges, 'Documented relationships', 'topology'], [s.cables, 'Cable observations', 'cables'], [s.issues, 'Review entries', 'quality']].map(([v, t, r]) => btn([ico(r), el('b', '', num(v)), el('span', '', t)], () => go(r), 'stat')));
}
function searchView(service, q) {
  const st = state.stats;
  add(main, heading(service ? 'Service dependencies' : 'CI explorer', service ? 'Trace published websites, backend systems, virtualization clusters and storage references.' : 'Find an infrastructure component to inspect its ownership, connections and source evidence.', service ? 'Logical infrastructure' : 'Asset directory'));
  const [wrap, input] = box(service ? 'Search websites, services or storage…' : 'Search hostname, IP, VM, interface, entity, serial or service…', q.q || '', true);
  const kinds = st.kinds.filter(x => !service || ['Website', 'Published endpoint', 'Application', 'Business service', 'Storage share', 'Backup target label', 'Virtualization cluster', 'vCenter'].includes(x.kind));
  const sel = options(kinds.map(x => [x.kind, x.kind + ' (' + num(x.n) + ')']), 'All CI types', q.kind || '');
  sel.setAttribute('aria-label', 'Filter CI type');
  add(main, el('section', 'tool', el('h2', '', service ? 'Find a dependency' : 'Universal search'), el('div', 'controls', wrap, sel), btn('Search original worksheet rows', () => rawLookup(input.value), 'link spaced')));
  const filterDefs=[['lifecycle','Lifecycle',['Active inventory','Decommissioned','Conflict']],['scope','Classification',['Internal / shared','External entity','Unclassified']],['comments','Comments',[['1','Has comments']]],['exceptions','Monitoring',[['1','Has monitoring exceptions']]]];
  const flags=Object.fromEntries(filterDefs.map(([k,l,vals])=>[k,options(vals,l,q[k]||'')]));
  const people=Object.fromEntries(['owner','team','member','entity'].map(k=>[k,entry('Filter '+k,q[k]||'')]));
  add(main,el('details','filterbox',el('summary','','Filter results'),el('div','toolbar',Object.values(flags),Object.values(people))));
  const host = el('div');
  add(main, card(service ? 'Service directory' : 'Configuration items', host));
  const load = listing(host, o => api('search', {
    q: input.value,
    kind: sel.value,
    group: service ? 'Service' : '',
    ...Object.fromEntries(Object.entries({...flags,...people}).map(([k,v])=>[k,v.value])),
    offset: o
  }), ['Configuration item', 'Type', 'Owner / entity', 'Classification'], r => [el('div', '', ciButton(r), small(truncated(r.match || [r.address, r.caption].filter(Boolean).join(' · '))), r.match && r.caption && ['Website', 'Published endpoint'].includes(r.kind) ? small('Virtual server · ' + r.caption) : null), [badge(r.kind),small(r.reference)], owners(r), classification(r)]);
  const criteria = () => ({kind:sel.value,group:service?'Service':'',
    ...Object.fromEntries(Object.entries({...flags,...people}).map(([k,v])=>[k,v.value]))});
  liveSearch(wrap,input,criteria,()=>{load();host.scrollIntoView({block:'start'})});
  input.oninput = debounce(() => load());
  for(const f of Object.values(flags)) f.onchange=()=>load();
  for(const f of Object.values(people)) f.oninput=debounce(()=>load());
  sel.onchange = () => load();
  load();
}
function picker(label, initial, onselect) {
  const shell = el('div', 'picker'),
    [wrap, input] = box('Find a configuration item…'),
    choices = el('div', 'choices'),
    selected = el('div', 'spaced');
  let version = 0;
  function set(c) {
    selected.replaceChildren();
    if (c) add(selected, badge(c.kind, 'ok'), ' ', btn(c.name, () => go('detail', {
      id: c.id
    }), 'namebtn'), small([c.address,c.caption,c.reference].filter(Boolean).join(' · ')), owners(c),warnings(c));
    choices.replaceChildren();
    input.value = '';
  }
  async function lookup(offset=0) {
    const task=++version,value=input.value.trim();
    if(!value){choices.replaceChildren();return;}
    try{
      const d=await api('search',{q:value,offset,limit:12});
      if(task!==version || input.value.trim()!==value)return;
      choices.replaceChildren(...d.items.map(c=>btn([el('strong','',c.name),small([c.kind,c.address,c.entity,c.owner,c.lifecycle,c.reference].filter(Boolean).join(' · '))],()=>{
        version++;set(c);onselect(c);
      },'choice')),d.total?pager(d,lookup):empty('No matching CIs.'));
    }catch(e){toast(e.message)}
  }
  input.oninput=debounce(()=>lookup());
  set(initial);
  add(shell, el('div', 'fieldlabel', label), selected, wrap, choices);
  return shell;
}
function ownership(ci, fields) {
  const contact = Object.entries(fields).find(([key]) => /responsib|spoc/i.test(key))?.[1];
  return {
    'Service owner': ci.owner || 'Not Documented',
    'Responsible members / SPOC': contact || 'Not Documented',
    'Associated entity': ci.entity || 'Not Documented',
    'Classification': classification(ci)
  };
}
function backendPanel(backends) {
  const columns = ['Backend node', 'Primary IP', 'Service owner', 'Responsible members / SPOC', 'Classification'];
  const summary = backends.nodes.map(node => {
    const details = ownership(node, node.sources[0].fields);
    return [ciButton(node), node.addresses.join(', ') || '—', details['Service owner'],
      details['Responsible members / SPOC'], details['Classification']];
  });
  const inventory = backends.nodes.map(node => {
    const records = node.sources.map(source => el('section', 'spaced',
      el('p', 'sourcekey', source.filename), sourceLink(source), kv(source.fields)));
    const evidence = node.websiteEvidence.map(r =>
      el('div', 'evidence', sourceLink(r), ' · ' + r.detail));
    return el('details', 'backend-record', el('summary', '', node.name + ' · Full inventory details'),
      el('div', 'pad', owners(node,true),warnings(node,true),kv(ownership(node, node.sources[0].fields)),
        el('h3', 'spaced', 'Website backend evidence'), evidence,
        el('h3', 'spaced', 'Backend inventory records'), records));
  });
  const review = backends.exceptions.length ? el('details', 'backend-record',
    el('summary', '', 'Backend references to review (' + backends.exceptions.length + ')'),
    el('div', 'pad', backends.exceptions.map(r =>
      el('p', 'spaced', badge(r.kind, 'warn'), ' ', r.detail, ' · ', sourceLink(r))))) : null;
  const content = summary.length ? table(columns, summary) : empty('No backend inventory records could be matched for this publication.');
  return card('Backend nodes and ownership', content, el('div', 'backend-inventory', inventory, review));
}
async function detail(q, epoch) {
  const d = await api('ci', {
    id: q.id
  });
  if (epoch !== state.epoch) return;
  const c = d.ci;
  add(main, heading(c.name, c.caption || c.first?.sheet, c.kind), el('div', 'actions', badge(classification(c)), btn('View topology', () => go('topology', {
    id: c.id
  })), btn('Check relationship', () => {
    state.selectA = c;
    go('check');
  }), d.connections ? btn('Cable records (' + d.connections + ')', () => go('cables', {
    id: c.id
  })) : null));
  const f = d.first.fields;
  add(main,warnings(c,true));
  if (d.backends) add(main, backendPanel(d.backends));
  add(main, el('div', 'split',
    card(d.backends ? 'Website publication' : 'Operational ownership', el('div', 'pad', kv(d.backends ? {
      'Associated entity': c.entity || 'Not Documented',
      'Virtual server address': f['VS Address'] || 'Not Documented',
      'Public IP / exposure': f['New Public IP'] || 'Not Documented',
      'Backend port': f['Backend Port'] || 'Not Documented'
    } : ownership(c, f)),owners(c,true))),
    card('Source reference', el('div', 'pad', el('strong', '', d.first.filename),
      el('p', 'spaced', sourceLink(d.first)), small(num(d.originCount) + ' contributing source rows')))));
  const related = el('div'),
    filter = options(['Physical', 'Virtualization', 'Service', 'Identity'], 'All relationship types');
  filter.setAttribute('aria-label', 'Relationship type');
  add(main, el('section', 'card', el('div', 'cardhead', el('h2', '', 'Related configuration items'), filter), related));
  const load = listing(related, o => api('neighbors', {
    id: c.id,
    family: filter.value,
    offset: o
  }), ['Related CI', 'Relationship', 'Evidence'], r => [el('div', '', ciButton(r), small(r.kind)), [r.a === c.id ? '→ ' : '← ', r.relation], btn(num(r.proofs) + ' references', () => showEvidence(r.edge), 'link')], 'No qualifying relationships are documented.');
  filter.onchange = () => load();
  load();
  add(main, card('Technical attributes', el('div', 'pad', kv(f), Object.keys(f).length ? null : sourceLink(d.first, 'Inspect rack diagram cells'), el('details', '', el('summary', '', 'Search identifiers'), kv(Object.fromEntries(d.alias.map(x => [x.role + ' · ' + x.value, x.value])))))));
  const sources = el('div');
  add(main, card('Contributing source rows', sources));
  listing(sources, o => api('origins', {
    id: c.id,
    offset: o
  }), ['Workbook', 'Source row', 'Field'], r => [r.filename, sourceLink(r), r.field])();
}
async function showEvidence(edge) {
  const area = el('div');
  showDialog(el('h2', 'spaced', 'Relationship evidence'), area);
  await listing(area, o => api('evidence', {
    id: edge,
    offset: o
  }), ['Source row', 'Recorded basis'], r => [sourceLink(r), r.detail])();
}
function cablesView(q) {
  add(main, heading('Connectivity explorer', 'Inspect both physical endpoints, original audit details and the decision used by the relationship checker.', 'Physical infrastructure'));
  const [wrap, input] = box('Search device, rack, port, cable label or remarks…', q.q || ''),
    sel = options(state.stats.decisions.map(x => [x.decision, x.decision + ' (' + num(x.n) + ')']), 'All verification states', q.decision || '');
  const labels=options(state.stats.labels,'All label states',q.label||'');labels.onchange=()=>load();
  sel.setAttribute('aria-label', 'Filter verification state');
  add(main, el('div', 'tool', el('h2', '', 'Cable master'), el('div', 'controls', wrap, sel,labels), q.id ? btn('Clear CI filter', () => go('cables'), 'link spaced') : null));
  const host = el('div');
  add(main, card('Cable observations', host));
  function endpoint(r, side) {
    const f = r.fields,
      id = side === 'Source' ? r.port_a || r.device_a : r.port_b || r.device_b;
    return el('div', '', id ? btn(f[side + ' Device'] || 'Not Documented', () => go('detail', {
      id
    }), 'namebtn') : 'Not Documented', small([f[side + ' Rack'], f[side + ' Port']].filter(Boolean).join(' · ')), ...[...new Set(side==='Source'?[r.device_a,r.port_a]:[r.device_b,r.port_b])].filter(Boolean).map(k=>[owners(r.endpoints[k],false,true),warnings(r.endpoints[k])]));
  }
  const load = listing(host, o => api('cables', {
    id: q.id || '',
    q: input.value,
    decision: sel.value,label:labels.value,
    offset: o
  }), ['Source endpoint', 'Destination endpoint', 'Cable / audit', 'Verification', 'Source'], r => [endpoint(r, 'Source'), endpoint(r, 'Destination'), el('div', '', r.fields['Cable Type'] || '—', small(truncated(r.fields['Label ID'], 55)),labelBadge(r.label), small([r.fields['Verified By'], (r.fields['Audit Date'] || '').slice(0, 10)].filter(Boolean).join(' · '))), el('div', '', badge(r.colour, r.decision === 'Documented cable' ? 'ok' : 'warn'), small(r.meaning), small(r.decision)), sourceLink(r, 'Row ' + r.excel_row)]);
  input.oninput = debounce(() => load());
  sel.onchange = () => load();
  load();
}
function qualityView(q={}) {
  add(main, heading('Data quality', 'Review conflicting evidence, unresolved identifiers and source rows that need clarification.', 'Source integrity'));
  const [wrap, input] = box('Search issue, worksheet or source value…',q.q||''),
    sel = options(state.stats.issuesByKind.map(x => [x.kind, x.kind + ' (' + num(x.n) + ')']), 'All issue types',q.kind||'');
  const resolution=options(['Open','Reviewed'],'All review states');resolution.onchange=()=>load();
  sel.setAttribute('aria-label', 'Issue type');
  add(main, el('div', 'tool', el('h2', '', 'Review queue'), el('div', 'controls', wrap, sel,resolution)));
  const host = el('div');
  add(main, card('Review entries', host));
  const load = listing(host, o => api('issues', {
    q: input.value,
    kind: sel.value,resolution:resolution.value,
    offset: o
  }), ['Issue', 'Details', 'Evidence'], r => [badge(r.kind, 'warn'), [r.detail,r.review?small('Reviewed · '+r.review.actor+' · '+r.review.note):small('Open')], [sourceLink(r),!state.stats.readOnly ? btn('Review',()=>reviewIssue(r),'link') : null]]);
  input.oninput = debounce(() => load());
  sel.onchange = () => load();
  load();
}
function checker() {
  add(main, heading('Relationship Analyzer', 'Compare two components and inspect the evidence for each documented link.', 'Manual investigation'));
  const host = el('div'),
    mode = options(['Operational', 'Physical', 'All associations'], null, 'Operational'),
    depth = options([2, 4, 6, 8, 10, 12].map(x => [x, x + ' hops']), null, '8');
  mode.setAttribute('aria-label', 'Path scope');
  depth.setAttribute('aria-label', 'Maximum hops');
  const clear = () => host.replaceChildren();
  const start = picker('Starting CI', state.selectA, c => {
      state.selectA = c;
      clear();
    }),
    end = picker('Ending CI', state.selectB, c => {
      state.selectB = c;
      clear();
    });
  const note = el('p', 'sub spaced');
  const explain = () => {
    note.textContent = {
      Operational: 'Includes physical and logical links. Broad service labels, backup targets and vCenters may only appear at the ends of a path.',
      Physical: 'Includes interface membership, documented cables and qualified hardware identity links.',
      'All associations': 'Allows shared service labels, backup targets and vCenters as intermediate nodes.'
    }[mode.value];
    clear();
  };
  mode.onchange = explain;
  depth.onchange = clear;
  explain();
  const run = btn('Check relationship', async () => {
    if (!state.selectA || !state.selectB) {
      toast('Select a starting CI and an ending CI.');
      return;
    }
    const a = state.selectA.id,
      b = state.selectB.id,
      m = mode.value,
      h = depth.value;
    const d = await api('path', {
      a,
      b,
      mode: m,
      depth: h
    });
    if (state.selectA.id !== a || state.selectB.id !== b || mode.value !== m || depth.value !== h) return;
    investigation(host,d);
  }, 'primary');
  add(main, el('div', 'split', card('First component', el('div', 'pad', start)), card('Second component', el('div', 'pad', end))), el('div', 'tool', el('div', 'toolbar', mode, depth, run), note), host);
}
async function topology(q, epoch) {
  add(main, heading('Interactive topology', 'Expand a component to follow its documented relationships. Select an edge in the list to inspect its evidence.', 'Relationship map'));
  const choose = picker('Root component', null, c => go('topology', {
    id: c.id
  }));
  add(main, el('div', 'tool', choose));
  if (!q.id) {
    add(main, empty('Select a CI to open its topology.'));
    return;
  }
  const {
    ci: root
  } = await api('ci', {
    id: q.id
  });
  if (epoch !== state.epoch) return;
  const nodes = new Map([[root.id, {
      ...root,
      level: 0
    }]]),
    edges = new Map(),
    offsets = new Map(), expandedBy=new Map();
  const canvas = el('div', 'graphcanvas'),
    legend = el('div', 'pad'),
    inspector = el('div', 'pad');
  let focus = root.id,
    version = 0;
  const graph = el('div', 'graphwrap', canvas);
  const depth=options([1,2,3,4,6,8,12].map(n=>[n,n+' levels']),null,'4');
  depth.setAttribute('aria-label','Maximum topology depth');
  const collapse=()=>{for(const [id,n] of nodes)if(n.level>0)nodes.delete(id);edges.clear();offsets.clear();expandedBy.clear();inspect(root.id)};
  depth.onchange=collapse;
  add(main, card(root.name,el('div','pad toolbar',depth,btn('Collapse map',collapse),zoomTools(canvas)),graph, legend), card('Selected component', inspector));
  function draw() {
    canvas.replaceChildren();
    const levels = new Map(),
      xy = new Map();
    for (const n of nodes.values()) {
      if (!levels.has(n.level)) levels.set(n.level, []);
      levels.get(n.level).push(n);
    }
    const height = Math.max(285, ...[...levels.values()].map(l => l.length * 80 + 35)),
      width = (levels.size - 1) * 224 + 222;
    canvas.style.width = width + 'px';
    canvas.style.height = height + 'px';
    for (const [level, items] of levels) items.forEach((n, i) => xy.set(n.id, [20 + level * 224, Math.max(15, (height - items.length * 80) / 2) + i * 80]));
    const ns = 'http://www.w3.org/2000/svg',
      lines = document.createElementNS(ns, 'svg');
    lines.setAttribute('class', 'graphlines');
    lines.setAttribute('width', width);
    lines.setAttribute('height', height);
    const defs=document.createElementNS(ns,'defs'),marker=document.createElementNS(ns,'marker'),arrow=document.createElementNS(ns,'path');
    marker.id='direction';for(const [k,v] of Object.entries({viewBox:'0 0 10 10',refX:5,refY:5,markerWidth:6,markerHeight:6,orient:'auto'}))marker.setAttribute(k,v);
    arrow.setAttribute('d','M 0 0 L 10 5 L 0 10 z');arrow.style.fill='var(--blue)';marker.append(arrow);defs.append(marker);lines.append(defs);
    canvas.append(lines);
    for (const e of edges.values()) {
      const [x1, y1] = xy.get(e.a),
        [x2, y2] = xy.get(e.b),
        line = document.createElementNS(ns, 'path');
      const sx = x1 + 87,
        ex = x2 + 87,
        sy = y1 + 28,
        ey = y2 + 28;
      line.setAttribute('d', 'M' + sx + ' ' + sy + ' C' + (sx + ex) / 2 + ' ' + sy + ' ' + (sx + ex) / 2 + ' ' + ey + ' ' + ex + ' ' + ey);
      if(e.relation!=='Cabled to'){
        const midx=(sx+ex)/2,midy=(sy+ey)/2;
        line.setAttribute('d','M'+sx+' '+sy+' Q'+midx+' '+sy+' '+midx+' '+midy+' T'+ex+' '+ey);
        line.setAttribute('marker-mid','url(#direction)');
      }
      const title = document.createElementNS(ns, 'title');
      title.textContent = e.relation;
      line.setAttribute('class',e.family==='Physical'?'physical':'logical');line.append(title);
      lines.append(line);
    }
    for (const n of nodes.values()) {
      const [x, y] = xy.get(n.id);
      const b = btn([el('b', '', n.name), el('small', '', n.kind)], () => inspect(n.id), 'gnode' + (n.id === focus ? ' focus' : ''));
      b.title = n.name + ' · ' + n.kind;
      b.style.left = x + 'px';
      b.style.top = y + 'px';
      canvas.append(b);
    }
    legend.replaceChildren(el('span', 'sourcekey', nodes.size + ' components · ' + edges.size + ' relationships visible'));
  }
  async function expand(id) {
    if(nodes.get(id).level>=Number(depth.value))return toast('Depth limit reached. Set this CI as root to continue.');
    const offset = offsets.get(id) || 0;
    const data = await api('neighbors', {
      id,
      offset,
      limit: 6
    });
    let consumed = 0;
    for (const n of data.items) {
      if (!nodes.has(n.id) && nodes.size >= 60) {
        toast('Map limit reached. Use “Set as root” to continue from this CI.');
        break;
      }
      if (!nodes.has(n.id)) nodes.set(n.id, {
        ...n,
        level: nodes.get(id).level + 1
      });
      edges.set(n.edge, n);
      if(!expandedBy.has(id))expandedBy.set(id,new Set());expandedBy.get(id).add(n.edge);
      consumed++;
    }
    offsets.set(id, offset + consumed);
    await inspect(id);
  }
  function collapseBranch(id){
    expandedBy.delete(id);offsets.delete(id);
    const kept=new Set([...expandedBy.values()].flatMap(set=>[...set]));
    for(const key of edges.keys())if(!kept.has(key))edges.delete(key);
    const seen=new Set([root.id]),queue=[root.id];
    for(let i=0;i<queue.length;i++)for(const e of edges.values()){
      const peer=e.a===queue[i]?e.b:e.b===queue[i]?e.a:null;
      if(peer&&!seen.has(peer)){seen.add(peer);nodes.get(peer).level=nodes.get(queue[i]).level+1;queue.push(peer);}
    }
    for(const key of nodes.keys())if(!seen.has(key)){nodes.delete(key);offsets.delete(key);expandedBy.delete(key);}
    for(const [key,e] of edges)if(!seen.has(e.a)||!seen.has(e.b))edges.delete(key);
    inspect(seen.has(id)?id:root.id);
  }
  async function inspect(id) {
    focus = id;
    const v = ++version;
    draw();
    const n = nodes.get(id),
      count = offsets.get(id) || 0,
      rels = await api('neighbors', {
        id,
        limit: 1
      });
    if (v !== version) return;
    const visible = [...edges.values()].filter(e => e.a === id || e.b === id);
    const more = btn(count ? 'Expand next connections' : 'Expand connections', async () => {
      more.disabled = true;
      try {
        await expand(id);
      } finally {
        more.disabled = false;
      }
    }, 'primary');
    more.disabled = count >= rels.total;
    inspector.replaceChildren(el('h2', '', n.name),owners(n),warnings(n,true) || document.createDocumentFragment(), small(n.kind + ' · ' + rels.total + ' adjacent relationships'), el('div', 'toolbar', more,count?btn('Collapse this branch',()=>collapseBranch(id)):null, btn('Open CI details', () => go('detail', {
      id
    })), btn('Set as root', () => go('topology', {
      id
    }))), visible.length ? table(['Relationship', 'Connected CI', 'Evidence'], visible.map(e => [(e.a===id?'→ ':'← ')+e.relation+ ' · '+e.family+' · '+(e.verification||'Documented'), nodes.get(e.a === id ? e.b : e.a).name, btn('Inspect', () => showEvidence(e.edge), 'link')])) : empty('No visible edges for this component.'));
  }
  await expand(root.id);
}
function rawLookup(value) {
  const [wrap, input] = box('Search original cell contents…', value);
  const host = el('div');
  showDialog(el('h2', 'spaced', 'Original worksheet rows'), wrap, host);
  const load = listing(host, o => api('rows', {
    q: input.value,
    offset: o
  }), ['Workbook', 'Source row'], r => [r.filename, sourceLink(r)]);
  input.oninput = debounce(() => load());
  load();
}
function sourcesDialog(s) {
  const host = el('div');
  showDialog(el('h2', 'spaced', s.title), host);
  listing(host, o => api('rows', {
    sheet: s.id,
    offset: o,
    limit: 40
  }), ['Workbook', 'Worksheet row'], r => [r.filename, sourceLink(r)])();
}
function theme() {
  let val = localStorage.getItem('noc-theme') || 'dark';
  document.documentElement.dataset.theme = val;
  $('#theme').replaceChildren(ico('sun'), document.createTextNode(val === 'dark' ? 'Light theme' : 'Dark theme'));
}
$('#theme').onclick = () => {
  localStorage.setItem('noc-theme', document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  theme();
};
$('#menubtn').onclick = () => document.body.classList.toggle('menu');
$('#close').onclick = () => dialog.close();
document.addEventListener('keydown', e => {
  if (e.key === '/' && !dialog.open && !['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement.tagName)) {
    e.preventDefault();
    const field = main.querySelector('input[type=search]');
    if (field) field.focus();else go('explore');
  }
});
async function render() {
  if (state.signedOut) return;
  closeSuggestions?.();
  if (!history.state?.hubEntry) history.replaceState(newEntry(), '');
  const nextEntry = history.state.hubEntry;
  entryNumber = Math.max(entryNumber, nextEntry);
  if (currentEntry !== nextEntry && currentEntry && viewReady && state.route !== 'manage') {
    views.set(currentEntry, {nodes: Array.from(main.childNodes), y: window.scrollY,
      a: state.selectA, b: state.selectB});
    if (views.size > 20) views.delete(views.keys().next().value);
  }
  currentEntry = nextEntry;
  viewReady = false;
  const epoch = ++state.epoch;
  const [requested, q] = readRoute();
  const route = state.stats.readOnly && requested === 'manage' ? 'overview' : requested;
  state.route = route;
  if (dialog.open) dialog.close();
  document.body.classList.remove('menu');
  $('#crumb').textContent = titles[route];
  nav();
  const cached = views.get(nextEntry);
  if (cached) {
    views.delete(nextEntry);
    main.replaceChildren(...cached.nodes);
    state.selectA = cached.a;
    state.selectB = cached.b;
    const search = main.querySelector('input[data-restore-matches]');
    if (search) {delete search.dataset.restoreMatches;search.focus({preventScroll:true})}
    window.scrollTo(0, cached.y);
    viewReady = true;
    return;
  }
  const back = btn('← Back', () => {
    if (history.state?.previous) history.back();
    else if (route !== 'overview') {
      history.replaceState(newEntry(), '', '#overview');
      render();
    }
  }, 'back');
  back.disabled = !history.state?.previous && route === 'overview';
  main.replaceChildren(back);
  window.scrollTo(0, 0);
  try {
    if (!state.stats.ready && route!=='manage') {add(main,heading('No inventory published','The operator can publish the first workbook from the Hub host.'));return;}
    if(route==='overview') overview();else if(route==='exceptions') exceptionsView(q);else if (route === 'explore' || route === 'services') searchView(route === 'services', q);else if (route === 'detail') await detail(q, epoch);else if (route === 'cables') cablesView(q);else if (route === 'check') checker();else if (route === 'topology') await topology(q, epoch);else if (route === 'quality') qualityView(q);else if(route==='manage' && !state.stats.readOnly) await manage();else go('overview');
  } catch (e) {
    if (epoch === state.epoch) add(main, empty(e.message));
  } finally {
    if (epoch === state.epoch) viewReady = true;
  }
}
function entry(label,value='',type='text') {
  const x=el('input','entry');x.type=type;x.value=value;x.placeholder=label;x.setAttribute('aria-label',label);return x;
}
function clock(value) {
  return value ? new Intl.DateTimeFormat('en-GB',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Dubai'}).format(new Date(value))+' UAE' : 'No successful import';
}
function unique(values) {return [...new Set(values.filter(Boolean))];}
function groups(c) {
  const out={};
  for(const k of c.ownership||[]) (out[k.category] || (out[k.category]=[])).push(k.value);
  return Object.fromEntries(Object.entries(out).map(([k,v])=>[k,unique(v)]));
}
function owners(c,full=false,compact=false) {
  const g=groups(c), result=el('div','ownerlist');
  const own=g['Service owner']||unique([c.owner]), tech=g['Technical team']||[];
  if(!compact||own.length||tech.length) {
    add(result,small('Owner · '+(own.join(' / ')||'Not Documented')),small('Technical team · '+(tech.join(' / ')||'Not Documented')));
    if((own.length>1||tech.length>1))add(result,badge('Multiple documented values · validate responsibility','warn'));
  }
  for(const [k,vals] of Object.entries(g)) if(!['Service owner','Technical team'].includes(k)&&(full||['Responsible member','Entity','SPOC'].includes(k)))add(result,small(k+' · '+vals.join(' / ')));
  if(c.entity&&!g.Entity)add(result,small('Entity · '+c.entity));
  for(const n of c.hardwareOwners||[])add(result,small('Inventory · '+n.name+' · '+n.category+' · '+n.value));
  for(const n of c.backendOwners||[])add(result,small(n.name+' · '+n.category+' · '+n.value));
  if(full && c.ownership?.length)add(result,el('details','spaced',el('summary','','Ownership evidence'),c.ownership.map(r=>el('p','spaced',r.field+' · '+r.value+' · ',sourceLink(r)))));
  return result;
}
function classification(c) {
  if ((c.scope || '').toLowerCase() !== 'external entity') return c.scope || '';
  return ['External Entity', c.entity].filter(Boolean).join(' — ');
}
function meaningful(text) {
  const normalized = String(text ?? '').trim().toLowerCase().replace(/\s+/g,' ').replace(/\.+$/, '').trim();
  return !['','-','--','—','none','nil','null','na','n/a','not applicable','no comment','no comments','no remarks'].includes(normalized);
}
function commentBlock(item,evidence) {
  const text = item.routing || item.body;
  if (!meaningful(text)) return null;
  const tone = item.routing ? 'routing' : /^warning\s*[:—-]/i.test(text.trim()) ? 'warning' :
    /^critical\s*[:—-]/i.test(text.trim()) ? 'critical' : 'ordinary';
  return el('div','comment '+tone,el('strong','',item.routing?'Escalation Routing':'Operational comment'),
    el('span','',text.trim()),evidence && item.record ? sourceLink(item) : null);
}
function warnings(c,evidence=false) {
  const area=el('div','signalset');
  if(c.lifecycle==='Decommissioned')add(area,badge('DECOMMISSIONED','danger'));
  if(c.conflict)add(area,badge('Lifecycle Conflict — Validation Required','danger'));
  for(const item of c.comments||[])add(area,commentBlock(item,evidence));
  if(evidence)for(const r of c.labelWarnings||[])add(area,el('div','',labelBadge(r.status),' ',sourceLink(r)));
  for(const e of c.exceptions||[])add(area,el('div','excflag',el('b','','Monitoring exception · '+(e.category||'Type undocumented')),small([e.classification,e.interface,e.component,e.scope||'Scope requires validation',e.reason||'Reason undocumented'].filter(Boolean).join(' · ')),small([e.tool,e.timing,e.expires,e.approval].filter(Boolean).join(' · '))));
  for(const n of c.backendSignals||[]){
    const signals=warnings(n);
    if(signals)add(area,el('details','',el('summary','','Backend notes · '+n.name),signals));
  }
  return area.childElementCount ? area : null;
}
function labelBadge(v){return badge(v,v==='MISSING LABEL'?'danger':v==='Label Present'?'ok':v==='Not Applicable'?'':'warn')}
function post(name,obj){return api(name,{}, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(obj)})}
function zoomTools(target){
  let factor=1;
  function scale(n){factor=Math.max(.5,Math.min(1.8,n));target.style.zoom=factor;}
  return [btn('Zoom −',()=>scale(factor-.15)),btn('Zoom +',()=>scale(factor+.15)),btn('Reset zoom',()=>scale(1))];
}
function overview(){
  const s=state.stats;
  add(main,heading('Operational overview','Explore the published inventory or start an investigation.','NOC Intelligence Hub'));
  const [wrap,input]=box('Search all configuration items…','',true), search=()=>go('explore',{q:input.value});
  liveSearch(wrap,input,()=>({}),search);
  add(main,el('div','tool search-tool',el('h2','','Universal search'),el('div','controls',wrap,btn('Search',search,'primary'))),statStrip());
  const routes={'Active inventory records':['explore',{lifecycle:'Active inventory'}],'Decommissioned records':['explore',{lifecycle:'Decommissioned'}],'Internal / shared':['explore',{scope:'Internal / shared'}],'External entity':['explore',{scope:'External entity'}],'CIs with comments':['explore',{comments:'1'}],'Websites':['services',{kind:'Website'}],'Missing physical labels':['cables',{label:'MISSING LABEL'}],'Lifecycle conflict pairs':['explore',{lifecycle:'Conflict'}],'Withheld cable observations':['cables',{q:'withheld'}],'CIs with exceptions':['explore',{exceptions:'1'}]};
  add(main,card('Inventory and verification',el('div','metricgrid',Object.entries(s.metrics).map(([k,v])=>btn([el('b','',num(v)),small(k)],()=>go(...routes[k]),'metric')))),card('Published sources',sourceTable(s.books)),small('CI totals include interfaces, service references, historical records and physical assets. Active inventory counts source-backed CI records.'));
}
function sourceTable(books){
  return table(['Source','Workbook','Last successful import','Source coverage'],books.map(b=>[b.role,b.filename,clock(b.updated),Object.entries(b.counts||{}).map(([k,v])=>small(k+' · '+num(v)))]));
}
function exceptionRow(x){
  return [el('div','',el('strong','',x.identity||'Identifier undocumented'),x.ci?btn(x.name,()=>go('detail',{id:x.ci}),'link'):null,small(x.state),x.responsibility?owners(x.responsibility):null),
    el('div','',badge(x.category||'Type undocumented','warn'),small(x.classification),small(x.scope||'Scope requires validation'),small([x.interface,x.component,x.tool].filter(Boolean).join(' · '))),
    [x.reason||'Reason undocumented',small(x.remarks),small('Team · '+(x.team||'Not Documented'))],
    [badge(x.timing,x.timing==='Expired'?'danger':'warn'),small([x.effective,x.expires].filter(Boolean).join(' → ')),small('Approval · '+(x.approval||'Not Documented')),small('Requester · '+(x.requester||'Not Documented'))],
    x.sources.map(r=>el('div','',sourceLink(r)))];
}
function exceptionsView(q) {
  const s=state.stats,source=s.books.find(b=>b.role==='Monitoring');
  add(main,heading('Monitoring Exceptions',source?'Monitoring Ignore List · '+source.filename+' · '+clock(source.updated):'No Monitoring Ignore List has been published.','Operational reference'));
  add(main,el('div','metricgrid',Object.entries(s.exceptionStats).map(([k,n])=>el('div','metric',el('b','',num(n)),small(k)))));
  const [wrap,input]=box('Search hostname, address, component, reason or tool…',q.q||'');
  const criteria={};
  for(const k of ['category','scope','tool'])criteria[k]=options(s.filters[k],'All '+k,q[k]||'');
  criteria.state=options(['Matched','Unmatched','Ambiguous'],'All match states',q.state||'');
  criteria.effective=entry('Effective date','','date');criteria.expires=entry('Expiry date','','date');
  const host=el('div');
  add(main,el('div','tool',wrap,el('div','toolbar',...Object.entries(criteria).map(([k,v])=>el('label','',small(k),v)))),card('Documented exceptions',host),small('Validate the documented scope and dates against the affected alert. Current monitoring-tool configuration requires separate verification.'));
  const load=listing(host,o=>api('exceptions',{q:input.value,offset:o,...Object.fromEntries(Object.entries(criteria).map(([k,v])=>[k,v.value]))}),['Identifier / match','Exception and scope','Reason / responsibility','Validity','Evidence'],exceptionRow);
  input.oninput=debounce(()=>load());for(const v of Object.values(criteria))v.onchange=()=>load();load();
}
function investigation(host,d){
  const selector=options([d,...d.alternatives].map((p,i)=>[i,(i+1)+' · '+p.state+' ('+p.steps.length+' hops)']),null,'0');
  const area=el('div','pad');
  const update=()=>{
    const p=[d,...d.alternatives][Number(selector.value)], nodes=p.nodes;
    const info=el('div','pathinfo'),canvas=el('div','pathdiagram');
    const inspect=c=>info.replaceChildren(el('h3','',c.name),small(c.kind+' · '+[c.lifecycle,classification(c)].filter(Boolean).join(' · ')),owners(c,true),warnings(c,true) || document.createDocumentFragment(),btn('Open CI details',()=>go('detail',{id:c.id}),'link'));
    nodes.forEach((c,i)=>{
      if(i)add(canvas,el('span','patharrow',p.steps[i-1]?(p.steps[i-1].kind==='Cabled to'?'↔':p.steps[i-1].forward?'→':'←'):'⋯'));
      add(canvas,btn([el('b','',c.name),small(c.kind)],()=>inspect(c),'pathnode'));
    });
    inspect(nodes[0]);
    const steps=p.steps.map(e=>el('details','backend-record',el('summary','',e.source+(e.kind==='Cabled to'?' ↔ ':' → ')+e.target+' · '+e.kind),el('div','pad',e.evidence.items.map(r=>el('p','evidence',sourceLink(r),' · '+r.detail)),btn('All source evidence',()=>showEvidence(e.id),'link'),e.cables.map(c=>el('div','notice',labelBadge(c.label),kv(c.fields),small(c.decision))))));
    const text=[p.state,...nodes.map(c=>[c.name,c.kind,c.lifecycle,c.conflict?'Lifecycle conflict':'',Object.entries(groups(c)).map(([k,v])=>k+' · '+v.join(' / ')).join('; ') || 'Owner and technical team not documented',...(c.backendOwners||[]).map(n=>n.name+' · '+n.category+' · '+n.value),...(c.comments||[]).filter(x=>meaningful(x.body)).map(x=>x.routing?'Escalation Routing · '+x.routing:'Comment · '+x.body),...(c.exceptions||[]).map(x=>'Exception: '+[x.category,x.scope,x.reason,x.timing].join(' · '))].filter(Boolean).join(' | ')),
      ...p.steps.flatMap(e=>[e.source+' — '+e.kind+' → '+e.target,...e.cables.map(c=>[c.fields['Source Port'],c.fields['Destination Port'],c.fields['Label ID'],c.label,c.decision].join(' · ')),...e.evidence.items.map(r=>[r.filename,r.sheet,'row '+r.excel_row,r.detail].join(' · '))]),
      ...d.withheld.map(r=>r.filename+' · '+r.sheet+' row '+r.excel_row+' · '+r.decision),p.guidance,d.caution].join('\n');
    const copy=btn('Copy investigation summary',async()=>{try{await navigator.clipboard.writeText(text);toast('Investigation summary copied.')}catch{const t=el('textarea','summarytext');t.value=text;showDialog(el('h2','','Investigation summary'),small('Press Ctrl+C to copy the selected text.'),t);t.focus();t.select();if(document.execCommand('copy')){dialog.close();toast('Investigation summary copied.');}}},'primary');
    area.replaceChildren(badge(p.state,p.state.includes('unverified')?'warn':''),el('p','notice',p.guidance),el('div','toolbar',copy,zoomTools(canvas)),el('div','pathscroll',canvas),info,...steps,
      ...d.withheld.map(r=>el('div','notice',badge(r.decision,'warn'),' ',sourceLink(r),small(r.meaning),labelBadge(r.label))),
      d.truncated?small('Traversal limit reached. Additional paths may exist.'):el('span'),el('p','notice',d.caution));
  };
  selector.onchange=update;host.replaceChildren(card('Investigation result',el('div','pad',selector),area));update();
}
async function reviewIssue(r){
  const note=el('textarea','summarytext');note.placeholder='Record validation, evidence checked and follow-up.';
  showDialog(el('h2','','Review '+r.kind),sourceLink(r),note,btn('Save review',async()=>{
    await post('admin/review',{record:r.record,kind:r.kind,note:note.value,generation:state.stats.snapshot});dialog.close();await render();toast('Review recorded in the audit history.');
  },'primary'));
}
function signIn(){
  closeSuggestions?.(); views.clear(); currentEntry=null; viewReady=false; history.replaceState(newEntry(), '');
  state.signedOut=true;state.stats=null;state.selectA=state.selectB=null;state.epoch++;
  clearTimeout(state.expiresTimer);
  if(dialog.open)dialog.close();$('#dialogbody').replaceChildren();$('#nav').replaceChildren();$('#identity').textContent='';$('#logout').hidden=true;
  $('#crumb').textContent='Sign in';document.body.classList.add('loginmode');
  const name=entry('Username'),pw=entry('Password','','password'),msg=el('p','notice'),form=el('form','loginform');
  name.required=pw.required=true;name.autocomplete='username';pw.autocomplete='current-password';msg.hidden=true;
  const submit=el('button','primary','Sign in');submit.type='submit';
  add(form,el('img','loginlogo'),heading('NOC Intelligence Hub','Sign in to the operational CMDB.','Central workspace'),el('label','',small('Username'),name),el('label','',small('Password'),pw),submit,msg);
  form.querySelector('img').src='/icon.svg';form.querySelector('img').alt='';
  main.replaceChildren(form);name.focus();
  form.onsubmit=async e=>{e.preventDefault();submit.disabled=true;try{await post('login',{username:name.value,password:pw.value});pw.value='';await boot()}catch(err){msg.textContent=err.message;msg.hidden=false;}finally{submit.disabled=false}};
}
async function boot(){
  theme();
  try{
    views.clear(); currentEntry=null; viewReady=false;
    state.stats=await api('status');state.signedOut=false;document.body.classList.remove('loginmode');
    $('#identity').textContent=state.stats.user+' · '+(state.stats.readOnly?'Read-only':'NOC Administrator');$('#logout').hidden=false;
    clearTimeout(state.expiresTimer);state.expiresTimer=setTimeout(signIn,Math.max(0,state.stats.expires*1000-Date.now()));
    await render();
  }catch(e){if(!main.querySelector('.loginform'))main.replaceChildren(empty(e.message))}
}
$('#logout').onclick=async()=>{try{await post('logout',{});signIn()}catch(e){toast(e.message)}};
window.addEventListener('hashchange',render);
function mappingEditor(info,container){
  const specs=[];
  for(const sheet of info.sheets){
    const check=el('input');check.type='checkbox';check.checked=info.sheets.length===1;
    const positions=options(sheet.rows.map(r=>[r.row,'Row '+r.row+' · '+r.values.filter(Boolean).slice(0,4).join(' / ')]),null,String(sheet.rows[0]?.row||''));
    const fields=el('div','mapgrid');let controls={};
    const populate=()=>{
      const headers=sheet.rows.find(r=>r.row===Number(positions.value))?.values.filter(Boolean)||[];
      controls=Object.fromEntries(info.fields.map(k=>[k,options(unique(headers),'Unmapped')]));
      fields.replaceChildren(...Object.entries(controls).map(([k,x])=>el('label','',small(k),x)));
    };
    positions.onchange=populate;populate();
    add(container,el('details','backend-record',el('summary','',sheet.sheet),el('div','pad',el('label','',check,' Use this sheet'),el('div','toolbar',small('Actual header row'),positions),fields)));
    specs.push(()=>check.checked?{sheet:sheet.sheet,header:Number(positions.value),fields:Object.fromEntries(Object.entries(controls).filter(([k,c])=>c.value).map(([k,c])=>[k,c.value]))}:null);
  }
  return ()=>specs.map(f=>f()).filter(Boolean);
}
async function manage(){
  const s=state.stats;if(s.readOnly)return;
  add(main,heading('Data Management','Preview a source update, inspect the changes and confirm publication to all agents.','Administration'));
  const sources=s.books||[],forms=el('div','panelgrid pad'),preview=el('div');
  add(main,card('Authoritative workbooks',forms),preview);
  for(const [role,title] of [['Inventory','Infrastructure Inventory'],['Connectivity','Master Connectivity'],['Monitoring','Monitoring Ignore List']]){
    const source=sources.find(b=>b.role===role),file=entry(title,'','file'),msg=small(''),mapping=el('div');
    file.accept='.xlsx';let getMap=null;
    const upload=(action,extra={})=>{
      const f=file.files[0];if(!f)throw Error('Choose an .xlsx workbook.');
      if(f.size>24*1024*1024)throw Error('Maximum upload size is 24 MiB.');
      return api('admin/'+action,{source:role},{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Filename':encodeURIComponent(f.name),...extra},body:f});
    };
    const inspect=btn('Inspect worksheet headers',async()=>{
      msg.textContent='Reading worksheet headers…';
      try{const data=await upload('inspect');mapping.replaceChildren();getMap=mappingEditor(data,mapping);msg.textContent='Choose the sheet, header row and source fields.'}
      catch(e){msg.textContent=e.message}
    });
    file.onchange=()=>{getMap=null;mapping.replaceChildren();msg.textContent='';preview.replaceChildren()};
    const prepare=btn('Preview '+title,async()=>{
      if(role==='Monitoring'&&!getMap&&!source){msg.textContent='Inspect the worksheet and map its source columns first.';return}
      prepare.disabled=true;msg.textContent='Validating source and computing changes…';preview.replaceChildren();
      try{
        const headers=getMap?{'X-Mapping':encodeURIComponent(JSON.stringify(getMap()))}:{};
        const d=await upload('preview',headers);msg.textContent='Preview ready. The published inventory is still available to agents.';
        const changes=table(['Dataset','Before','After'],Object.entries(d.after).map(([k,v])=>[k,num(d.before[k]||0),num(v)]));
        const confirm=btn('Confirm import',async()=>{
          confirm.disabled=true;
          try{await post('admin/confirm',{id:d.preview});await boot();toast('Import published.')}
          catch(e){confirm.disabled=false;toast(e.message)}
        },'primary');
        preview.replaceChildren(card('Preview · '+d.source,el('div','pad',
          kv({'Added worksheet rows':d.addedRows,'Changed worksheet rows':d.changedRows,'Removed worksheet rows':d.removedRows,'CI IDs added / removed':d.ci.added+' / '+d.ci.removed,'Monitoring exceptions added / changed / removed':[d.exceptionChanges.added,d.exceptionChanges.changed,d.exceptionChanges.removed].join(' / ')}),changes,
          el('details','spaced',el('summary','','Changed rows and validation issues'),el('pre','',JSON.stringify(d.sample||{},null,2))),
          el('div','toolbar',confirm,btn('Dismiss preview',()=>preview.replaceChildren())))));
        preview.scrollIntoView({block:'center'});
      }catch(e){msg.textContent=e.message}finally{prepare.disabled=false}
    });
    add(forms,el('section','sourceform',el('h3','',title),small(source?source.filename:'Awaiting first import'),small(clock(source?.updated)),el('div','spaced',file),el('div','toolbar',role==='Monitoring'?inspect:null,prepare),msg,mapping));
  }
  if(s.ready)add(main,card('Active sources',sourceTable(sources)),card('Worksheet coverage',table(['Worksheet','Source','Layout','Populated rows'],s.sheets.map(w=>[btn(w.title,()=>sourcesDialog(w),'link'),w.role,w.layout,num(JSON.parse(w.stats).populated_rows)]))),card('Connectivity colour key',table(['Colour','Meaning','Rule'],s.legend.map(l=>[sourceLink({record:l.record},l.name),l.meaning,l.rule]))));
  const history=await api('admin/history');
  if (!forms.isConnected || state.signedOut) return;
  if(state.route!=='manage'||state.signedOut)return;
  const restore=id=>showDialog(el('h2','','Recover this database backup?'),el('p','notice','This publishes the selected snapshot for all agents and retains the current snapshot as a rollback point.'),btn('Confirm recovery',async()=>{await post('admin/restore',{id});dialog.close();await boot();toast('Backup restored.')},'primary'));
  add(main,card('Imports and recovery',s.ready?el('div','pad',btn('Back up current database',async()=>{await post('admin/backup',{});await boot();toast('Current database backed up.')})):null,table(['Created (UAE)','Source','Status','Revision','Action'],history.imports.map(i=>[clock(i.created),i.source,i.status,i.id.slice(0,12),i.status==='backup'?btn('Recover',()=>restore(i.id)):null]))));
  if(history.sourceHistory.length)add(main,card('Source import history',table(['Time (UAE)','Source','Workbook','Outcome','Administrator'],history.sourceHistory.map(x=>[clock(x.at),x.role,x.filename,x.status,x.actor]))));
  if(s.ready)add(main,card('Reconciliation review',el('div','pad',btn('Open data quality queue',()=>go('quality')),btn('Unmatched monitoring exceptions',()=>go('exceptions',{state:'Unmatched'})),history.reviews.map(r=>el('p','spaced',badge('Reviewed','ok'),' ',r.kind+' · '+r.note+' · '+r.actor)))));
  const role=options(history.accounts.map(x=>[x.role,x.role]),null,'agent'),name=entry('Username'),pw=entry('New password','','password'),verify=entry('Current administrator password','','password');
  name.value=history.accounts.find(x=>x.role===role.value)?.username||'';
  role.onchange=()=>{name.value=history.accounts.find(x=>x.role===role.value)?.username||'';pw.value=''};
  add(main,card('Account settings',el('div','pad toolbar',role,name,pw,verify,btn('Update credentials',async()=>{
    await post('admin/accounts',{role:role.value,username:name.value,password:pw.value,current:verify.value});pw.value=verify.value='';
    if(role.value==='admin')signIn();else{toast('Agent credentials updated. Existing agent sessions were revoked.');await boot()}
  }))),card('Administrative audit history',table(['Time (UAE)','Account','Action','Detail'],history.audit.map(r=>[clock(r.at),r.actor,r.action,r.detail]))));
}
boot();

let checkingSession=false;
setInterval(async()=>{
  if(state.signedOut||document.hidden||checkingSession)return;
  checkingSession=true;
  try {
    const session=await api('session');
    if(state.stats && session.snapshot!==state.stats.snapshot){
      state.selectA=state.selectB=null;
      if(['detail','check','topology'].includes(state.route))location.hash='explore';
      await boot();toast('The administrator published an inventory update.');
    }
  }catch(e){if(!state.signedOut)toast(e.message)}
  finally{checkingSession=false}
},30000);
