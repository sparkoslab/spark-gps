
/* ---- only in the browser demo: build.py puts this behind the app's own imports ----
   DEMO.ask() stands in for the server. The questions go to worker.js, which answers them from a street file this page loads once for each city.
   The map is one file for each city. Only the pieces on the screen are fetched, and build.py already put its table of contents in DEMO_DATA. */
const calm = matchMedia('(prefers-reduced-motion: reduce)'), NOTE = 32;
const DEMO = (() => {
  const D = DEMO_DATA, base = new URL('.', location.href).href, waiting = new Map(), ready = {}; let worker, n = 0;
  function post(m, move = []) {
    if (!worker) {
      worker = new Worker('worker.js'); worker.postMessage({ known: D.KNOWN });
      worker.onmessage = ({ data: m }) => { waiting.get(m.id)?.(m.answer); waiting.delete(m.id); };
      worker.onerror = () => { waiting.forEach(f => f([500, { error: 'The route finder stopped. Refresh the page to start it again.' }])); waiting.clear(); worker.terminate(); worker = null; Object.keys(ready).forEach(k => delete ready[k]); };
    }
    return new Promise(done => { waiting.set(++n, done); worker.postMessage({ ...m, id: n }, move); });
  }
  const streets = key => ready[key] ||= (async () => {
    const r = await fetch(`maps/${key}.json?v=${D.MAPS[key].streets}`); if (!r.ok) throw 0; const data = await r.arrayBuffer(), [code] = await post({ city: key, data }, [data]); if (code !== 200) throw 0; ready[key].done = true;
  })().catch(() => { delete ready[key]; throw new Error(`The streets of ${D.MAPS[key].name} didn’t load. Check your connection and try again.`); });
  async function ask(path, body) {
    if (path === 'api/info') return D.INFO;
    const key = body ? body.city : new URLSearchParams(path.split('?')[1]).get('city');
    if (key) { const late = setTimeout(() => ready[key]?.done || toast(`Loading the streets of ${D.MAPS[key].name}, ${D.MAPS[key].mb} MB`), 350); try { await streets(key); } finally { clearTimeout(late); } }
    const [code, answer] = await post({ path, body }); if (code !== 200) throw new Error(answer.error); return answer;
  }
  // one piece of a map file, and never more: a host that sends something else is refused
  function file(c) {
    const m = D.MAPS[c.key], url = base + c.tiles, head = Uint8Array.from(atob(m.head), x => x.charCodeAt(0));
    const get = async (at, size, signal, cache = 'default') => {
      const r = await fetch(`${url}?v=${m.v}`, { signal, cache, headers: { Range: `bytes=${at}-${at + size - 1}` } });
      if (r.status === 206 && r.headers.get('content-range') === `bytes ${at}-${at + size - 1}/${m.size}`) {
        const data = await r.arrayBuffer(); if (data.byteLength === size) return { data };
        throw new Error(`asked for ${size} bytes of the map, got ${data.byteLength}`);      // Chromium can keep a cancelled piece and hand it back cut short
      }
      r.body?.cancel(); throw new Error(`asked for a piece of the map, got ${r.status}`);
    };
    const early = async (at, size) => { const k = `${c.key} ${at} ${size}`, e = window.EARLY?.[k]; if (!e) return null; delete EARLY[k]; const data = await e; return data && { data }; };      // first.js already asked for it
    return { getKey: () => url, getBytes: async (at, size, signal) => at < head.length ? { data: head.slice(at, at + size).buffer } : await early(at, size) || get(at, size, signal).catch(async e => { if (signal?.aborted) throw e; if (!/bytes/.test(e.message)) await new Promise(f => setTimeout(f, 700)); return get(at, size, signal, 'no-store'); }) };
  }
  function protocol() { const p = new pmtiles.Protocol(); D.INFO.cities.forEach(c => p.add(new pmtiles.PMTiles(file(c)))); return p.tile; }
  // first the streets, then their names, then the file for search and routes, so the first picture is as quick as it can be
  let names = [];
  const streetsFirst = style => { names = style.layers.filter(l => l.type === 'symbol'); return { ...style, layers: style.layers.filter(l => l.type !== 'symbol') }; };
  const live = () => { const see = () => { if (map.getSource('map') && map.areTilesLoaded()) { map.off('render', see); delete document.documentElement.dataset.open; } }; map.on('render', see); };      // the map takes over from the picture
  const label = () => { names.forEach(l => map.getLayer(l.id) || map.addLayer(l)); names = []; };
  const idle = key => map.once('idle', () => { if (!names.length) return fetchStreets(key); label(); map.once('idle', () => fetchStreets(key)); });
  const fetchStreets = key => { streets(key).catch(() => { /* asking again tries again */ }); };
  let said = 0; const trouble = () => { if (Date.now() - said > 9000) { said = Date.now(); toast('Part of the map didn’t load. Check your connection.'); } };
  const noMap = e => { console.warn(e); document.body.classList.add('nomap'); $('#nomap').hidden = false; $('#nomap p').textContent = /WebGL/i.test(e.message) ? 'This browser can’t draw the map: 3D graphics (WebGL 2) are off. Turn on graphics acceleration in its settings, or try another browser.' : 'The map didn’t start. Refresh the page, or try another browser.'; };
  addEventListener('online', () => { if (said) { said = 0; map.setStyle(mapStyle(S.city.tiles), { diff: false }); draw(); } });      // the missing pieces, once the internet is back
  return { ask, protocol, live, streetsFirst, idle, trouble, noMap };
})();
const focusOn = q => { const a = document.activeElement; if (!a || a === document.body || !a.isConnected || !a.offsetParent) $(q)?.focus({ preventScroll: true }); };

// ---- your place: the city, the trip and the drive are in the address, so a refresh, Back and a shared link all find it ----
let showing = 0;
function here() {
  const p = new URLSearchParams({ city: S.city.key });
  if (S.to) { p.set('to', `${+S.to.lat.toFixed(6)},${+S.to.lon.toFixed(6)}`); p.set('name', S.to.name); if (S.avoid) p.set('avoid', 1); if (S.pick) p.set('route', S.pick + 1); if (S.track) p.set('drive', Math.round(S.track.at)); }
  return '#' + p;
}
let left = Promise.resolve(), leaving = null;
async function note(push) { await left; const h = here(); if (h === location.hash) return; if (push && !showing) history.pushState({ mine: 1 }, '', h); else history.replaceState(history.state, '', h); }
// End and Close go back to where you came from. In a link somebody sent there is no before, so they only close.
function leave() { const mine = history.state?.mine; if (S.track) endDrive(); else clearTrip(); if (mine) { left = new Promise(done => { leaving = done; }); history.back(); } else note(); }
async function show() {
  const p = new URLSearchParams(location.hash.slice(1)), all = S.info.cities, c = all.find(x => x.key === p.get('city')) || all[0], [lat, lon] = (p.get('to') || '').split(',').map(Number), b = c.bbox, mine = ++showing;
  try {
    if (S.city !== c) openCity(c);
    const trip = lat >= b[0] && lat <= b[2] && lon >= b[1] && lon <= b[3];
    if (S.track && !(trip && p.has('drive'))) endDrive();
    if (!trip) { if (S.to) clearTrip(); return; }
    const avoid = p.get('avoid') === '1', name = (p.get('name') || 'Dropped pin').slice(0, 80);
    if (!S.to || S.to.name !== name || Math.abs(S.to.lat - lat) + Math.abs(S.to.lon - lon) > 2e-6 || S.avoid !== avoid) { if (S.track) endDrive(); S.avoid = avoid; await go({ name, detail: '', lat, lon }); if (mine !== showing || !S.to) return; }
    const pick = Math.min(S.routes.length, Math.max(1, parseInt(p.get('route')) || 1)) - 1; if (pick !== S.pick) { S.pick = pick; card(); draw(); }
    if (p.has('drive') && !S.track) { drive(true); const m = Math.min(+p.get('drive') || 0, S.track.total - 30); while (S.glide.a.m < m) S.glide.advance(.25); follow(S.glide.pose()); }
  } finally { if (mine === showing) { showing = 0; note(); } }
}
addEventListener('popstate', () => { if (leaving) { leaving(); leaving = null; note(); } else show(); });
setInterval(() => { if (S.track && !showing) note(); }, 3000);
$('#what').onclick = () => $('#demo').showModal(); $('#demox').onclick = () => $('#demo').close();
