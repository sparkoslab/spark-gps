// The driving part: where am I on the route, what's the next turn, am I lost. No page code here, so tests can run it alone.
const R = 6371000, rad = Math.PI / 180;
export const meters = (a, b) => { const k = Math.cos((a[1] + b[1]) / 2 * rad); return R * Math.hypot((b[1] - a[1]) * rad, (b[0] - a[0]) * rad * k); };
export const heading = (a, b) => (Math.atan2((b[0] - a[0]) * Math.cos((a[1] + b[1]) / 2 * rad), b[1] - a[1]) / rad + 360) % 360;

export class Track {
  constructor(route) {
    this.route = route; this.c = route.coords; this.along = [0];
    for (let i = 1; i < this.c.length; i++) this.along.push(this.along[i - 1] + meters(this.c[i - 1], this.c[i]));
    this.total = this.along[this.along.length - 1] || 1; this.at = 0; this.index = 0; this.off = 0;
  }
  // the point `m` meters into the route
  point(m) {
    m = Math.max(0, Math.min(this.total, m)); let lo = 0, hi = this.along.length - 1;
    while (hi - lo > 1) { const k = lo + hi >> 1; if (this.along[k] <= m) lo = k; else hi = k; }
    const span = this.along[hi] - this.along[lo] || 1, t = (m - this.along[lo]) / span, a = this.c[lo], b = this.c[hi];
    return { at: [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t], index: lo, heading: this.look(m) };
  }
  // heading over the next 60 ft, so the map turns smoothly instead of snapping at every bend
  look(m) { const f = x => { let i = 0, j = this.along.length - 1; x = Math.max(0, Math.min(this.total, x)); while (j - i > 1) { const k = i + j >> 1; if (this.along[k] <= x) i = k; else j = k; }
    const s = this.along[j] - this.along[i] || 1, t = (x - this.along[i]) / s; return [this.c[i][0] + (this.c[j][0] - this.c[i][0]) * t, this.c[i][1] + (this.c[j][1] - this.c[i][1]) * t]; };
    const a = f(Math.min(m, this.total - 6) - 5), b = f(Math.min(m, this.total - 6) + 13); return heading(a, b); }
  // a GPS fix: snap it to the route near where we were. Returns false after three fixes in a row far from the line.
  fix(p, accuracy = 10) {
    let best = [1e9, this.at, this.index];
    for (let i = Math.max(0, this.index - 3); i < this.c.length - 1; i++) {
      if (this.along[i] > this.at + 700) break;
      const a = this.c[i], b = this.c[i + 1], k = Math.cos(p[1] * rad), dx = (b[0] - a[0]) * k, dy = b[1] - a[1], d2 = dx * dx + dy * dy;
      const t = d2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * k * dx + (p[1] - a[1]) * dy) / d2)) : 0;
      const d = meters(p, [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
      if (d < best[0]) best = [d, this.along[i] + t * (this.along[i + 1] - this.along[i]), i];
    }
    if (best[0] > 35 + Math.min(40, accuracy)) return ++this.off < 3;
    this.off = 0; this.at = best[1]; this.index = best[2]; return true;
  }
  // everything the driving screen shows
  status() {
    const s = this.route.steps; let n = s.findIndex((x, i) => i > 0 && x.at_m > this.at + 6); if (n < 0) n = s.length - 1;
    const lim = (this.route.limits || []).filter(l => this.along[l[0]] <= this.at + 1).pop();
    const left = Math.max(0, this.total - this.at);
    return { step: s[n], then: s[n + 1] && s[n + 1].at_m - s[n].at_m < 180 ? s[n + 1] : null, toTurn: Math.max(0, s[n].at_m - this.at), left, seconds: this.route.duration_s * left / this.total, limit: lim ? lim[1] : 0, arrived: left < 18 };
  }
}

export const feet = m => { const f = m * 3.28084; return f < 950 ? Math.max(0, Math.round(f / 50) * 50) + ' ft' : miles(m); };
export const miles = m => { const x = m / 1609.344; return (x < 10 ? x.toFixed(1) : Math.round(x)) + ' mi'; };
export const minutes = s => { const m = Math.max(1, Math.round(s / 60)); return m < 60 ? m + ' min' : Math.floor(m / 60) + ' hr ' + m % 60 + ' min'; };
export const clock = s => new Date(Date.now() + s * 1000).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });

// a pretend car for the demo: drives the limit, slows for turns
export class Car {
  constructor(track) { this.t = track; this.m = 0; this.mph = 0; }
  tick(dt, times = 1) {
    const s = this.t.status(), cruise = s.limit || 28;
    const gap = s.toTurn, soft = ['straight', 'slight left', 'slight right'].includes(s.step.turn);
    const want = gap < 60 && !soft ? Math.min(cruise, 9 + gap * .32) : cruise;
    this.mph += Math.max(-14 * dt, Math.min(7 * dt, want - this.mph)); this.m = Math.min(this.t.total, this.m + this.mph * .44704 * dt * times);
    const p = this.t.point(this.m); this.t.at = this.m; this.t.index = p.index; return p;
  }
}
