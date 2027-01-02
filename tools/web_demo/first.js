// On a phone, show a picture of the opening streets and ask for the first pieces of the map now: the program that draws them is far bigger
// and still on its way.
window.EARLY = {};
if (innerWidth <= 760) {
  const city = new URLSearchParams(location.hash.slice(1)).get('city'), key = Object.hasOwn(FIRST, city) ? city : Object.keys(FIRST)[0];
  document.documentElement.dataset.open = key;
  for (const [at, size] of FIRST[key].pieces) EARLY[`${key} ${at} ${size}`] = fetch(FIRST[key].url, { headers: { Range: `bytes=${at}-${at + size - 1}` } }).then(async r => { const b = r.status === 206 && await r.arrayBuffer(); return b && b.byteLength === size ? b : null; }).catch(() => null);
}
