import * as maplibre from './vendor/maplibre-gl.mjs';
import { mapStyle } from './style.js';
import { TURN } from './turns.js';
import { Track, Glide, Recorder, feet, miles, minutes, clock } from './drive.js';

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ICON = {
  pin: '<svg class="i" viewBox="0 0 24 24"><path d="M12 21s-7-6.500-7-11.500a7 7 0 0 1 14 0C19 14.500 12 21 12 21z"/><circle cx="12" cy="9.500" r="2.300"/></svg>',
  star: '<svg class="i" viewBox="0 0 24 24"><path d="M12 4l2.500 5.100 5.600.8-4 4 .900 5.600L12 16.900 7 19.500l.900-5.600-4-4 5.600-.8z"/></svg>',
  road: '<svg class="i" viewBox="0 0 24 24"><path d="M8 4L5 20M16 4l3 16M12 5v2M12 11v2M12 17v2"/></svg>',
  sound: '<svg class="i" viewBox="0 0 24 24"><path d="M5 9.500v5h3.500L13 18V6L8.500 9.500z"/><path d="M16.500 9a4.500 4.500 0 0 1 0 6M19 6.500a8 8 0 0 1 0 11"/></svg>',
  mute: '<svg class="i" viewBox="0 0 24 24"><path d="M5 9.500v5h3.500L13 18V6L8.500 9.500z"/><path d="M17 10l4 4M21 10l-4 4"/></svg>',
};
const PUCK = '<svg viewBox="0 0 54 54"><circle cx="27" cy="27" r="25" fill="rgba(80,215,255,.16)"/><path d="M27 7l14 35-14-7.500L13 42z" fill="#fff" stroke="#50d7ff" stroke-width="2.500" stroke-linejoin="round"/></svg>';

const S = { info: null, city: null, from: null, to: null, routes: [], pick: 0, avoid: false, track: null, glide: null, times: 1, watch: null, voice: false, said: '', me: null, learn: { on: false }, rec: null };
let map, origin, flag, puck, frame = 0;

async function api(path, body) {
  const r = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Spark': '1' }, body: JSON.stringify(body) } : undefined);
  const d = await r.json().catch(() => ({ error: 'the server sent something odd' }));
  if (!r.ok) throw new Error(d.error || r.statusText);
  return d;
}
function toast(t) { const e = $('#toast'); e.textContent = t; e.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(() => e.classList.remove('on'), 3200); }
const saved = () => { try { return JSON.parse(localStorage.getItem('places') || '[]'); } catch { return []; } };
const phone = () => innerWidth <= 760;

// ---- map ----
function marker(cls, html = '') { const e = document.createElement('div'); e.className = cls; e.innerHTML = html; return new maplibre.Marker({ element: e, rotationAlignment: cls === 'puck' ? 'map' : 'auto', pitchAlignment: cls === 'puck' ? 'map' : 'auto' }); }
function openCity(c) {
  endDrive(); clearTrip(); S.city = c; S.from = c.start; S.me = null;
  document.querySelectorAll('#cities button').forEach(b => b.setAttribute('aria-pressed', b.dataset.key === c.key));
  const view = { center: [c.view[1], c.view[0]], zoom: c.view[2] - (phone() ? .7 : 0), pitch: 0, bearing: 0 };
  if (!map) {
    maplibre.addProtocol('pmtiles', new pmtiles.Protocol().tile);
    map = window.gpsMap = new maplibre.Map({ container: 'map', style: mapStyle(c.tiles), ...view, attributionControl: { compact: false }, maxPitch: 70, fadeDuration: 150 });
    map.on('contextmenu', e => dropPin(e.lngLat));
    let hold; map.on('touchstart', e => { clearTimeout(hold); if (e.points.length === 1) hold = setTimeout(() => dropPin(e.lngLat), 600); });
    ['touchend', 'touchmove', 'move'].forEach(n => map.on(n, () => clearTimeout(hold)));
    map.on('pitchend', () => $('#tilt').setAttribute('aria-pressed', map.getPitch() > 20));
    map.on('error', e => console.error('map: ' + (e.error && e.error.message)));
  } else { map.setStyle(mapStyle(c.tiles)); map.jumpTo(view); }
  origin ||= marker('origin'); if (S.from) origin.setLngLat([S.from.lon, S.from.lat]).addTo(map); else origin.remove();
  chips();
}
function whenReady(fn) { if (map.getSource('route')) fn(); else map.once('styledata', () => whenReady(fn)); }
const line = c => ({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: c } });
function draw() {
  whenReady(() => {
    map.getSource('route').setData({ type: 'FeatureCollection', features: S.routes[S.pick] ? [line(S.routes[S.pick].coords)] : [] });
    map.getSource('others').setData({ type: 'FeatureCollection', features: S.track ? [] : S.routes.filter((_, i) => i !== S.pick).map(r => line(r.coords)) });
  });
}
function fit() {
  const b = new maplibre.LngLatBounds(); S.routes.forEach(r => r.coords.forEach(c => b.extend(c)));
  const p = phone() ? { top: 60, left: 40, right: 40, bottom: ($('#trip').offsetHeight || 300) + 40 } : { top: 80, left: 450, right: 90, bottom: 80 };
  map.fitBounds(b, { padding: p, pitch: 0, bearing: 0, duration: 700 });
}

// ---- search ----
function chips() {
  const mine = saved().filter(p => p.city === S.city.key);
  $('#chips').innerHTML = [...mine.map(p => [ICON.star, p]), ...S.city.try.map(p => ['', p])].map(([i, p], n) => `<button type="button" data-n="${n}">${i}${esc(p.name)}</button>`).join('');
  const all = [...mine, ...S.city.try]; $('#chips').onclick = e => { const b = e.target.closest('button'); if (b) go(all[b.dataset.n]); };
}
let ask = 0, found = [], sel = 0;
async function search() {
  const q = $('#q').value.trim(); $('#clear').hidden = !q; const n = ++ask;
  if (q.length < 2) { $('#results').hidden = true; found = []; return; }
  try {
    const near = S.from ? `&lat=${S.from.lat}&lon=${S.from.lon}` : '';
    const r = await api(`api/search?city=${S.city.key}&q=${encodeURIComponent(q)}${near}`); if (n !== ask) return;
    found = [...saved().filter(p => p.city === S.city.key && p.name.toLowerCase().includes(q.toLowerCase())).map(p => ({ ...p, saved: true })), ...r]; sel = 0;
    $('#results').innerHTML = found.map((p, i) => `<button type="button" role="option" aria-selected="${i === 0}" data-i="${i}">${p.saved ? ICON.star : p.detail === 'Street' || p.detail === 'Corner' ? ICON.road : ICON.pin}<span class="grow"><b class="ell">${esc(p.name)}</b><span class="ell">${esc(p.detail)}</span></span></button>`).join('')
      || `<p>Nothing called “${esc(q)}” on this map.</p>`;
    $('#results').hidden = false;
  } catch (e) { if (n === ask) toast(e.message); }
}
$('#q').addEventListener('input', () => { clearTimeout(search.t); search.t = setTimeout(search, 110); });
$('#q').addEventListener('keydown', e => {
  if (e.key === 'Escape') { $('#q').value = ''; search(); }
  if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && found.length) { e.preventDefault(); sel = (sel + (e.key === 'ArrowDown' ? 1 : found.length - 1)) % found.length; document.querySelectorAll('#results button').forEach((b, i) => b.setAttribute('aria-selected', i === sel)); }
});
$('#find').onsubmit = async e => { e.preventDefault(); clearTimeout(search.t); await search(); if (found[sel]) go(found[sel]); };
$('#clear').onclick = () => { $('#q').value = ''; search(); $('#q').focus(); };
$('#results').onclick = e => { const b = e.target.closest('button'); if (b) go(found[b.dataset.i]); };
async function dropPin(at) { if (S.track) return; try { go({ ...await api(`api/where?city=${S.city.key}&lat=${at.lat}&lon=${at.lng}`), detail: 'Dropped pin', lat: at.lat, lon: at.lng }); } catch (e) { toast(e.message); } }

// ---- choosing a route ----
async function go(place) {
  $('#q').value = ''; $('#q').blur(); $('#results').hidden = true; $('#clear').hidden = true;
  if (!S.from) return toast('Tap the arrow to use your location first.');
  S.to = place; flag ||= marker('flag'); flag.setLngLat([place.lon, place.lat]).addTo(map); await plan();
}
async function plan() {
  const to = S.to;
  try { const { routes } = await api('api/route', { city: S.city.key, points: [S.from, to], avoid_highways: S.avoid }); if (S.to !== to) return; S.routes = routes; S.pick = 0; }
  catch (e) { toast(e.message); if (!S.routes.length) clearTrip(); return; }
  document.body.classList.add('trip'); $('#browse').hidden = true; $('#trip').hidden = false; card(); draw(); fit();
}
function card() {
  const best = S.routes.reduce((n, o, i) => o.duration_s < S.routes[n].duration_s ? i : n, 0), r = S.routes[S.pick], kept = saved().some(p => p.name === S.to.name && p.city === S.city.key);
  $('#trip').innerHTML = `<div class="row"><div class="grow"><div class="to ell">${esc(S.to.name)}</div><div class="from ell">from ${esc(S.from.name)}</div></div>
    <button class="round" data-do="save" aria-pressed="${kept}" aria-label="Save place"${kept ? ' style="color:var(--ice)"' : ''}>${ICON.star}</button><button class="round" data-do="close" aria-label="Close"><svg class="i" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>
    <div id="options">${S.routes.map((o, i) => `<button data-pick="${i}" aria-pressed="${i === S.pick}"><span class="t num">${minutes(o.duration_s)}</span><span class="v grow"><b class="ell" style="display:block">${o.via ? 'via ' + esc(o.via) : 'Route ' + (i + 1)}</b><span class="num">${miles(o.distance_m)} · arrive ${clock(o.duration_s)}</span></span>${i === best && S.routes.length > 1 ? '<span class="pill ok plain">Fastest</span>' : ''}</button>`).join('')}</div>
    ${r.map_s ? `<p class="fit dim">Times fit ${S.learn.demo ? 'made-up trips' : 'how you drive'}. The map alone says ${minutes(r.map_s)}.</p>` : ''}
    <div class="line"><span>Avoid highways</span><button class="toggle" role="switch" aria-checked="${S.avoid}" aria-label="Avoid highways" data-do="avoid"></button></div>
    <div class="go"><button data-do="demo"${S.me ? '' : ' class="primary"'}>Demo drive</button><button data-do="start"${S.me ? ' class="primary"' : ''}>Start</button></div>
    <div id="steps">${r.steps.map(s => `<div>${TURN[s.turn] || TURN.straight}<span>${esc(s.text)}</span>${s.length_m > 15 ? `<em class="num">${feet(s.length_m)}</em>` : ''}</div>`).join('')}</div>`;
}
$('#trip').onclick = e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.pick) { S.pick = +b.dataset.pick; card(); draw(); return; }
  const d = b.dataset.do;
  if (d === 'close') clearTrip();
  if (d === 'avoid') { S.avoid = !S.avoid; plan(); }
  if (d === 'demo') drive(true);
  if (d === 'start') S.me ? drive(false) : locate(true);
  if (d === 'save') { const l = saved(), i = l.findIndex(p => p.name === S.to.name && p.city === S.city.key); if (i >= 0) l.splice(i, 1); else l.unshift({ name: S.to.name, detail: S.to.detail, lat: S.to.lat, lon: S.to.lon, city: S.city.key }); localStorage.setItem('places', JSON.stringify(l.slice(0, 50))); toast(i >= 0 ? 'Removed' : 'Saved in this browser'); card(); chips(); }
};
function clearTrip() { S.routes = []; S.to = null; S.pick = 0; document.body.classList.remove('trip'); $('#trip').hidden = true; $('#browse').hidden = false; if (flag) flag.remove(); if (map) draw(); }

// ---- driving ----
function drive(demo) {
  S.track = new Track(S.routes[S.pick]); S.glide = demo ? new Glide(S.track) : null; S.said = ''; S.times = 1;
  document.body.classList.add('driving'); $('#panel').hidden = true; $('#drive').hidden = false; $('#faster').hidden = !demo; $('#faster').textContent = '1x'; origin.remove(); draw();
  puck ||= marker('puck', PUCK); const p = demo ? S.glide.pose() : S.track.point(0); puck.setLngLat(p.at).setRotation(p.heading).addTo(map); hud(0);
  map.jumpTo({ ...cam(p), zoom: 15 }); map.easeTo({ ...cam(p), duration: 1200 });
  S.rec = !demo && S.learn.on ? new Recorder(S.track) : null;
  if (demo) roll();
  else S.watch = navigator.geolocation.watchPosition(onFix, () => toast('Location is off'), { enableHighAccuracy: true, maximumAge: 1000 });
}
function cam(p) { return { center: p.at, bearing: p.bearing ?? p.heading, pitch: 60, zoom: phone() ? 16.2 : 16.7, padding: { top: Math.round(innerHeight * .42), bottom: 0, left: 0, right: 0 } }; }
// Demo drive, once per screen frame. It waits for the opening zoom to land.
function roll() {
  let last = 0, landed = false;
  const loop = now => { if (follow(S.glide.advance(landed ? Math.min(.1, (now - last) / 1000) : 0), landed).done) return; landed ||= !map.isMoving(); last = now; frame = requestAnimationFrame(loop); };
  cancelAnimationFrame(frame); frame = requestAnimationFrame(loop);
}
function follow(p, move = true) { if (move) { map.jumpTo(cam(p)); puck.setLngLat(p.at).setRotation(p.heading); hud(p.mph); } return p; }
// For filming and tests: hold the running demo drive at exactly t seconds and get back where everything is. null lets it run again.
window.__sparkGpsSetTime = t => {
  if (!S.glide) return null; cancelAnimationFrame(frame); map.stop();
  if (t === null) { roll(); return null; }
  if (!(Number.isFinite(t) && t >= 0)) throw new RangeError('the demo time is a number of seconds, 0 or more');
  return follow(S.glide.seek(t));
};
function onFix(g) {
  const at = [g.coords.longitude, g.coords.latitude], mph = (g.coords.speed || 0) * 2.23694; S.me = { name: 'Your location', lat: at[1], lon: at[0] };
  if (!S.track.fix(at, g.coords.accuracy)) return reroute(at);
  const p = S.track.off ? { at, heading: g.coords.heading ?? 0 } : S.track.point(S.track.at); puck.setLngLat(p.at).setRotation(p.heading); map.easeTo({ ...cam(p), duration: 900, easing: t => t }); hud(mph);
  if (S.rec && !S.track.off) { S.rec.fix(S.track.at, g.timestamp / 1000); if (S.track.status().arrived) { tellDrive(); S.rec = null; } else if (S.rec.since > 600) tellDrive(); }
}
// To your own server, and only while learning is on. Every ten minutes too, so that a closed page loses little.
function tellDrive() {
  const spans = S.rec ? S.rec.take() : [];
  if (spans.length) fetch('api/drove', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-Spark': '1' }, body: JSON.stringify({ spans }) }).catch(() => { /* the drive matters more */ });
}
addEventListener('pagehide', tellDrive);
async function reroute(at) {
  if (S.rerouting) return; S.rerouting = true; toast('Finding a new route');
  try { S.from = { name: 'Your location', lat: at[1], lon: at[0] }; S.routes = (await api('api/route', { city: S.city.key, points: [S.from, S.to], avoid_highways: S.avoid })).routes; S.pick = 0; if (S.track) { tellDrive(); S.track = new Track(S.routes[0]); if (S.rec) S.rec = new Recorder(S.track); } draw(); }
  catch (e) { toast(e.message); if (S.track) S.track.off = 0; }
  S.rerouting = false;
}
function hud(mph) {
  const s = S.track.status(), set = (q, v) => { const e = $(q); if (e.textContent !== v) e.textContent = v; };
  if (hud.step !== s.step) { hud.step = s.step; $('#turnicon').innerHTML = TURN[s.step.turn] || TURN.straight; set('#turntext', s.step.text); }
  set('#turndist', s.arrived ? 'Arrived' : s.toTurn < 12 ? 'Now' : feet(s.toTurn)); set('#mph', String(Math.round(mph)));
  if (hud.then !== s.then || hud.wide !== innerWidth) { hud.then = s.then; hud.wide = innerWidth; $('#then').hidden = !s.then; if (s.then) $('#then').innerHTML = 'Then ' + (TURN[s.then.turn] || TURN.straight) + esc(s.then.name || s.then.text); $('#then').style.top = $('#turn').offsetTop + $('#turn').offsetHeight + 8 + 'px'; }
  $('#limit').hidden = !s.limit; if (s.limit) { set('#limit b', String(s.limit)); $('#limit').classList.toggle('over', mph > s.limit + 5); }
  $('#eta').classList.toggle('there', s.arrived); set('#mins', s.arrived ? 'You made it' : minutes(s.seconds)); set('#rest', s.arrived ? esc(S.to.name) : `${miles(s.left)} · ${clock(s.seconds)}`);
  const call = s.arrived ? 'You have arrived' : s.toTurn < 40 ? s.step.text : s.toTurn < 420 && s.toTurn > 200 ? 'In ' + feet(s.toTurn).replace('ft', 'feet').replace('mi', 'miles') + ', ' + s.step.text : '';
  const key = s.step.index + (s.toTurn < 40 ? 'now' : 'soon'); if (call && key !== S.said) { S.said = key; speak(call); }
}
function endDrive() {
  if (!S.track) return; tellDrive(); S.rec = null; cancelAnimationFrame(frame); if (S.watch !== null) navigator.geolocation.clearWatch(S.watch); S.watch = null; S.track = S.glide = null; hud.step = hud.then = null;
  if ('speechSynthesis' in window) speechSynthesis.cancel();
  document.body.classList.remove('driving'); $('#drive').hidden = true; $('#panel').hidden = false; puck.remove(); if (S.from) origin.setLngLat([S.from.lon, S.from.lat]).addTo(map);
  map.setPadding({ top: 0, bottom: 0, left: 0, right: 0 }); draw(); if (S.routes.length) { card(); fit(); }
}
$('#end').onclick = endDrive;
$('#faster').onclick = () => { S.times = { 1: 4, 4: 10, 10: 1 }[S.times]; $('#faster').textContent = S.times + 'x'; S.glide.speed(S.times); };
// Spoken turns use a voice that is stored on this device; voices that need the internet are skipped.
function speak(t) { if (!S.voice || !('speechSynthesis' in window)) return; const v = speechSynthesis.getVoices().filter(x => x.localService && x.lang.startsWith('en')); if (!v.length) return; const u = new SpeechSynthesisUtterance(t); u.voice = v.find(x => x.default) || v[0]; speechSynthesis.cancel(); speechSynthesis.speak(u); }
function voiceButton() { $('#voice').innerHTML = S.voice ? ICON.sound : ICON.mute; $('#voice').setAttribute('aria-pressed', S.voice); }
$('#voice').onclick = () => { S.voice = !S.voice; voiceButton(); if (S.voice) { if (!('speechSynthesis' in window) || !speechSynthesis.getVoices().some(x => x.localService && x.lang.startsWith('en'))) toast('No offline voice on this device'); S.said = ''; } };

// ---- location, tilt, privacy ----
function locate(thenStart) {
  if (!navigator.geolocation || !isSecureContext) return toast('Location needs https or localhost. See the README.');
  navigator.geolocation.getCurrentPosition(async g => {
    const me = { name: 'Your location', lat: g.coords.latitude, lon: g.coords.longitude }, b = S.city.bbox;
    if (b && !(me.lat >= b[0] && me.lat <= b[2] && me.lon >= b[1] && me.lon <= b[3])) return toast(`You're outside the ${S.city.name} demo map. Try Demo drive.`);
    S.from = S.me = me; origin.setLngLat([me.lon, me.lat]).addTo(map); map.easeTo({ center: [me.lon, me.lat], zoom: 15 }); if (S.to) { await plan(); if (thenStart) drive(false); }
  }, () => toast('Location is off for this page'), { enableHighAccuracy: true, timeout: 12000 });
}
$('#locate').onclick = () => locate(false);
$('#tilt').onclick = () => { const on = map.getPitch() < 20; map.easeTo({ pitch: on ? 58 : 0, zoom: on ? Math.max(15, map.getZoom()) : map.getZoom(), duration: 700 }); };
// Count what this page really asked for, and from whom.
const hosts = {}; const count = e => { try { const u = new URL(e.name); if (u.protocol.startsWith('http')) hosts[u.host] = (hosts[u.host] || 0) + 1; } catch { /* not a web address */ } };
performance.setResourceTimingBufferSize(5000); new PerformanceObserver(l => { l.getEntries().forEach(count); tell(); }).observe({ type: 'resource', buffered: true });
function tell() { const out = Object.entries(hosts).filter(([h]) => h !== location.host).reduce((n, x) => n + x[1], 0); $('#outside').textContent = out; $('#local').textContent = `${hosts[location.host] || 0} requests went to ${location.host}.`; $('#private').className = 'pill ' + (out ? 'bad' : 'ok'); $('#private span').textContent = out ? out + ' requests left this computer' : 'Nothing left this computer'; }
$('#private').onclick = () => { tell(); $('#about').showModal(); api('api/learn').then(showLearn).catch(e => toast(e.message)); };
function showLearn(d) {
  S.learn = d; $('#learn').setAttribute('aria-checked', d.on); $('#clearlearn').hidden = !d.rows.length;
  $('#learnsays').textContent = d.trouble || (d.demo ? 'These trips are made up and only in memory. ' : '') + (d.on ? 'It adds up how long you take on each kind of road, by time of day. It never writes down where or when you drove, and it stays on the computer Spark GPS runs on.' : 'Off. No drive is written down. Switched on, it learns how long you take on each kind of road, so the times fit you.');
  $('#pace').innerHTML = d.rows.length ? `<table><thead><tr><th>Road</th><th>When</th><th>Speed</th><th>Than map</th></tr></thead><tbody>${d.rows.map(r => { const p = Math.round(r.longer * 100); return `<tr><td>${esc(r.road)}</td><td>${esc(r.when)}</td><td class="num">${Math.round(r.mps * 2.23694)} mph</td><td class="num">${p ? Math.abs(p) + '% ' + (p > 0 ? 'longer' : 'shorter') : 'the same'}</td></tr>`; }).join('')}</tbody></table><p class="fine dim num">Learned from ${miles(d.meters)}${d.on ? '' : '. Not used while it is off'}.</p>` : d.on ? '<p class="fine dim">Nothing learned yet. Real drives count, demo drives don’t.</p>' : '';
}
const learn = what => api('api/learn', { do: what }).then(d => { showLearn(d); if (S.to && !S.track) plan(); return d; }).catch(e => toast(e.message));
$('#learn').onclick = () => learn(S.learn.on ? 'off' : 'on');
$('#clearlearn').onclick = () => learn('clear').then(d => d && toast('Cleared')); $('#aboutx').onclick = () => $('#about').close();
$('#forget').onclick = () => { localStorage.removeItem('places'); chips(); toast('Forgotten'); };

voiceButton();
api('api/info').then(d => {
  S.info = d; S.learn = d.learn; $('#cities').hidden = d.cities.length < 2; $('#cities').innerHTML = d.cities.map(c => `<button type="button" data-key="${esc(c.key)}">${esc(c.name)}</button>`).join('');
  $('#cities').onclick = e => { const b = e.target.closest('button'); if (b) openCity(d.cities.find(c => c.key === b.dataset.key)); };
  openCity(d.cities[0]);
}).catch(e => toast(/WebGL/i.test(e.message) ? 'This browser can’t draw the map: 3D graphics (WebGL 2) are off. Turn on graphics acceleration in its settings, or try another browser.' : 'Can’t reach the server: ' + e.message));
