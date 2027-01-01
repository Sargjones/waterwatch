// Draws every WaterWatch page from cities.js (words and figures), data/<city>.json (live readings) and data/sources.json.
(() => {
const $ = i => document.getElementById(i), esc = t => String(t ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const get = f => fetch(`data/${f}.json?t=${Date.now()}`).then(r => r.ok ? r.json() : Promise.reject());
const day = d => { const x = new Date(String(d).length === 10 ? d + 'T12:00:00' : d); return isNaN(x) ? '' : x.toLocaleDateString('en-CA', {month:'long', day:'numeric', year:'numeric'}); };
const IC = {src:'M2 7q2.500-2.500 5 0t5 0 5 0 5 0M2 13q2.500-2.500 5 0t5 0 5 0 5 0M2 19q2.500-2.500 5 0t5 0 5 0 5 0', store:'M4 8v9c0 2 3.500 3 8 3s8-1 8-3V8M4 8c0-2 3.500-3 8-3s8 1 8 3-3.500 3-8 3-8-1-8-3z', plant:'M3 21V10l6 4v-4l6 4V4h4v17zM7 17h2M13 17h2', pipe:'M2 9h13a4 4 0 0 1 4 4v8M2 15h9a2 2 0 0 1 2 2v4M2 7v10M11 21h10', city:'M4 21V11l8-7 8 7v10zM10 21v-6h4v6', out:'M12 3v11M8 10l4 4 4-4M3 19q2.250-2 4.500 0t4.500 0 4.500 0 4.500 0'};
const rule = r => { if (!r) return ''; const on = r.stage > 0, old = Date.now() - new Date(r.last_verified) > 5184e6;
  const t = on ? `Water restrictions: Stage ${r.stage}, checked ${day(r.last_verified)}` : r.in_season === false && r.next_season_start ? `No water restrictions until ${day(r.next_season_start)}` : old ? `No water restrictions when we last checked, ${day(r.last_verified)}` : `No water restrictions, checked ${day(r.last_verified)}`;
  return `<span class="tag${on ? ' on' : ''}"><i></i>${t}</span>`; };
const num = v => v >= 100 ? Math.round(v).toLocaleString('en-CA') : v >= 10 ? v.toFixed(0) : v.toFixed(1);

const boards = [['https://data.criticalto.ca/','Toronto'],['/','WaterWatch'],['https://rail.criticalto.ca/','RailWatch'],['https://fuel.criticalto.ca/','Refineries'],['https://global.criticalto.ca/','Global supply'],['https://pei.criticalto.ca/','Prince Edward Island']];
const city = document.body.dataset.city, here = document.body.dataset.page;
$('head').innerHTML = `<header><a class="mark" href="https://criticalto.ca/">CriticalTO</a><nav aria-label="Main"><a class="x" href="https://criticalto.ca/#now">Right now</a><a href="https://criticalto.ca/risk.html">Risk</a><a href="https://criticalto.ca/brief-2026-12-28.html">Brief</a><a href="https://data.criticalto.ca/follow.html">Follow</a><a href="https://criticalto.ca/about.html">About</a></nav></header>
<nav class="switch" aria-label="Boards">${boards.map(b => `<a href="${b[0]}"${b[1] === 'WaterWatch' ? ' aria-current="true"' : ''}>${b[1]}</a>`).join('')}</nav>
<nav class="switch" aria-label="WaterWatch cities"><a href="/"${here === 'home' ? ' aria-current="page"' : ''}>All cities</a>${Object.entries(WW).map(([k, c]) => `<a href="/${k}.html"${k === city ? ' aria-current="page"' : ''}>${c.name.replace(/^(Metro|Greater) /, '')}</a>`).join('')}<a href="/register.html"${here === 'register' ? ' aria-current="page"' : ''}>Every source</a></nav>`;
document.querySelectorAll('.switch [aria-current=page]').forEach(a => { const n = a.parentNode; n.scrollLeft = a.offsetLeft - n.clientWidth / 2 + a.offsetWidth / 2; });
$('foot').innerHTML = `<div class="w"><p>WaterWatch is part of CriticalTO. It is independent and is not affiliated with any city or utility. River readings: Environment and Climate Change Canada. Do not use it to decide whether water is safe to drink. Ask your city or water utility. Corrections: <a href="mailto:info@criticalto.ca">info@criticalto.ca</a></p></div>`;

if (here === 'home') {
  const K = Object.keys(WW), side = {victoria:[8,22,'start'], vancouver:[-10,-5,'end'], canmore:[-12,5,'end'], calgary:[11,8,'start'], edmonton:[0,-15,'middle'], regina:[0,-15,'middle'], winnipeg:[0,-15,'middle'], toronto:[-12,6,'end'], ottawa:[-10,-10,'end'],montreal:[11,-6,'start'], halifax:[0,-15,'middle']};
  $('pins').innerHTML = K.map(k => { const [x, y] = MAP[k], s = side[k]; return `<g class="pin${WW[k].weak ? ' k' : ''}" id="p-${k}" role="button" tabindex="0" aria-label="${WW[k].name}" transform="translate(${x} ${y})"><circle r="22" fill="transparent"/><circle class="r" r="13"/><circle class="d" r="6.5"/><text x="${s[0]}" y="${s[1]}" text-anchor="${s[2]}">${WW[k].name.replace(/^(Metro|Greater) /, '')}</text></g>`; }).join('');
  const live = {};
  const show = k => { const c = WW[k]; K.forEach(x => $('p-' + x).setAttribute('aria-pressed', x === k)); const d = live[k];
    $('pick').innerHTML = `<h2>${c.name}</h2><p>${c.lede}</p><dl><dt>Source</dt><dd>${c.short}</dd><dt>Weak point</dt><dd>${c.weak || 'No single one found'}</dd></dl><p>${d ? rule(d.restriction) : ''}</p><a class="btn" href="/${k}.html">Open ${c.name}</a>`; };
  let cur = 'winnipeg';
  $('pins').addEventListener('click', e => { const g = e.target.closest('.pin'); if (g) show(cur = g.id.slice(2)); });
  $('pins').addEventListener('keydown', e => { const g = e.target.closest('.pin'); if (g && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); show(cur = g.id.slice(2)); } });
  show(cur);
  $('res').innerHTML = K.filter(k => WW[k].res).sort((a, b) => WW[a].res[0] - WW[b].res[0]).map(k => { const r = WW[k].res; return `<li><b><a href="/${k}.html">${WW[k].name}</a></b><div class="bar" style="--f:${r[0] / 60}"><i></i><span>${r[1]}</span></div><small>${r[2]}</small></li>`; }).join('');
  const table = () => $('rows').innerHTML = K.map(k => { const c = WW[k], r = live[k]?.restriction; return `<tr><td><a href="/${k}.html">${c.name}</a><span class="sub">${c.pv}</span></td><td data-l="Source">${c.short}</td><td data-l="Weak point">${c.weak ? `<span class="bad">${c.weak}</span>` : 'No single one found'}</td><td data-l="Litres a day">${c.use || 'Unknown'}<span class="sub">${c.uses}</span></td><td data-l="Fluoride">${c.fl}</td><td data-l="Restrictions">${r ? (r.stage > 0 ? 'Stage ' + r.stage : 'None') + `<span class="sub">${r.in_season === false && r.next_season_start ? `starts again ${day(r.next_season_start)}` : `checked ${day(r.last_verified)}`}</span>` : ''}</td></tr>`; }).join('');
  table();
  Promise.allSettled(K.map(k => get(k).then(d => live[k] = d))).then(() => { table(); show(cur); });
}

if (city) {
  const c = WW[city];
  $('city').innerHTML = `<h1>${c.name}</h1><p class="lead">${c.lede}</p><p id="rule" style="margin-top:1.25rem;min-height:1.6em"></p><ol class="route">${c.route.map(r => `<li class="${r[3] ? 'k' : ''}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${IC[r[0]]}"/></svg><h2>${r[1]}</h2><p>${r[2]}</p>${r[3] ? `<em>${typeof r[3] === 'string' ? r[3] : 'The weak point: there is no full second way around it.'}</em>` : ''}</li>`).join('')}</ol>`;
  const m = c.bars && Math.max(...c.bars[2].map(x => x[1]));
  $('bars').innerHTML = c.bars ? `<div class="w band" style="padding-bottom:0"><h2>${c.bars[0]}</h2><p class="mute" style="margin-top:.75rem">In ${c.bars[1]}. These are limits, not what they treat on a normal day.</p><ul class="pb">${c.bars[2].map(x => `<li><b>${x[0]}</b><div style="--f:${x[1] / m}"><i></i><span>${x[1]}</span></div><p>${x[2]}</p></li>`).join('')}</ul></div>` : '';
  $('stories').innerHTML = c.stories.map(s => `<div><h2 style="font-size:1.875rem">${s.h}</h2>${s.p.map(x => `<p>${x}</p>`).join('')}${s.t ? `<ol>${s.t.map(x => `<li><time>${x[0]}</time>${x[1]}</li>`).join('')}</ol>` : ''}${s.a ? `<a href="${s.a[1]}">${s.a[0]}</a>` : ''}</div>`).join('');
  get(city).then(d => {
    $('rule').innerHTML = rule(d.restriction);
    const now = Date.now(), G = Object.values(d.watershed_inflow || {}).filter(g => g.level_m != null || g.discharge_cms != null);
    const src = G.some(g => /^Feeds/.test(c.gauges[g.station_id] || ''));
    $('rt').textContent = src ? 'The rivers behind it, right now' : 'Rivers nearby, right now';
    $('gs').innerHTML = G.map(g => {
      const low = c.floor?.[g.station_id], odd = low && g.discharge_cms != null && g.discharge_cms < low, flow = g.discharge_cms != null && !odd, R = (g.recent || []).filter(r => r[1] != null);
      let line = '', trend = '';
      if (R.length > 5) { const v = R.map(r => r[1]), a = Math.min(...v), b = Math.max(...v), h = b - a || 1, ch = v.at(-1) - v[0];
        line = `<svg viewBox="0 0 100 30" preserveAspectRatio="none" role="img" aria-label="Water level over the last two days"><polyline points="${v.map((x, i) => `${(i / (v.length - 1) * 100).toFixed(1)},${(b - a < .02 ? 15 : 28 - (x - a) / h * 26).toFixed(1)}`).join(' ')}"/></svg>`;
        trend = ` Level over two days: ${Math.abs(ch) < .02 ? 'steady' : (ch > 0 ? 'up ' : 'down ') + Math.round(Math.abs(ch) * 100) + ' cm'}.`; }
      const old = g.timestamp && now - new Date(g.timestamp) > 1728e5;
      return `<li><h3>${esc(g.station_name.replace(/ \(.*\)/, '').replace(' R. ', ' River '))}</h3><div class="v">${flow ? num(g.discharge_cms) + '<small>cubic metres a second</small>' : g.level_m.toFixed(2) + '<small>metres at the gauge</small>'}</div>${line}<p>${esc(c.gauges[g.station_id] || '')}</p><p>${odd ? 'The flow reading is too low to be believed, so we show the level. ' : !flow && g.discharge_cms == null ? 'The gauge is not reporting flow, so we show the level. ' : ''}${trend}</p><p>${old ? '<span class="bad">Last reading</span> ' : 'Read '}${new Date(g.timestamp).toLocaleString('en-CA', {month:'long', day:'numeric', hour:'numeric', minute:'2-digit'})}, your time</p></li>`; }).join('') || '<li><p>No gauge near this city is reporting right now.</p></li>';
    const q = d.glenmore; if (q?.pct_capacity != null) $('gs').insertAdjacentHTML('beforeend', `<li><h3>Glenmore Reservoir</h3><div class="v">${q.pct_capacity}%<small>full</small></div><p>${Number(q.storage_dam3 / 1000).toFixed(1)} billion litres on ${day(q.reading_date)}. Source: Alberta Rivers.</p></li>`);
  }).catch(() => { $('rule').textContent = 'The live readings could not be loaded.'; $('rivers').hidden = true; });
  const T = {primary:'City, utility or government', reporting:'News or trade press', party:'Interested party', unverified:'No source yet'};
  get('sources').then(a => { const r = a[city] || [];
    $('sources').innerHTML = `<h2>Where the figures come from</h2><p class="mute" style="margin-top:.875rem;max-width:62ch">${r.filter(x => x.tier === 'primary').length} of ${r.length} come from the city, the utility or a government. The rest are news reports we are working to replace. <a href="/register.html?city=${city}">See every figure we have checked, corrected or removed.</a></p><details><summary>Show all ${r.length} sources</summary><div class="tb"><table><thead><tr><th>Figure</th><th>Value</th><th>Source</th><th>As of</th><th>Type</th></tr></thead><tbody>${r.map(x => `<tr><td>${esc(x.figure)}</td><td>${esc(x.value)}</td><td>${x.url ? `<a href="${esc(x.url)}">${esc(x.source)}</a>` : esc(x.source)}</td><td>${esc(x.as_of)}</td><td>${T[x.tier] || ''}</td></tr>`).join('')}</tbody></table></div></details>`; }).catch(() => { $('sources').textContent = 'The list of sources could not be loaded.'; });
}
})();
