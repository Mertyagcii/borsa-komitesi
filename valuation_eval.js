/* Değerleme ve derece karnesi (ileri test): haftalık temel veri kayıtlarından (fundamentals/*.json) her başlangıç tarihi için modelin "fark" (upside), dört derece ve klasik oranları hesaplanır;
   sonraki kayıtlara kadar gerçekleşen getiriyle (piyasa medyanına göre fazla getiri) sıra korelasyonu (IC) ve en iyi/en kötü beşte bir ölçülür.
   Not: yalnızca "o gün bilinen" rakamlar kullanılır (kayıt tarihindeki değerler); sonuç, o günkü modelin ileri performansıdır. Pencereler üst üste biner: bağımsız gözlem sayısı pencere sayısından azdır.
   Kullanım: node valuation_eval.js [site]  → valuation_eval.json (kök ve site/) */
const fs = require("fs"), path = require("path"), {load} = require("./corectx");
const SITE = process.argv[2] || "site", ROOT = __dirname;
const C = load(SITE);
if (!C) { console.log("veri yok: valuation_eval atlandı"); process.exit(0); }
const dir = path.join(ROOT, "fundamentals");
const files = fs.existsSync(dir) ? fs.readdirSync(dir).filter(f => /^\d{4}-\d{2}-\d{2}\.json$/.test(f)).sort() : [];
const snaps = files.map(f => { const j = JSON.parse(fs.readFileSync(path.join(dir, f), "utf8")); const m = {}; (j.rows || []).forEach(r => { const o = {}; j.cols.forEach((c, i) => o[c] = r[i]); m[o.name] = o; }); return {d: j.d, m}; });
const sector = Object.fromEntries(C.aux.data.stocks.map(s => [s.name, s.sector]));
const res = C.run(`(() => {
  const snaps = ${JSON.stringify(snaps)}, sector = ${JSON.stringify(sector)};
  const med = a => { a = a.slice().sort((x, y) => x - y); return a.length ? a[Math.floor((a.length - 1) / 2)] : null; };
  const rank = a => { const idx = a.map((v, i) => [v, i]).sort((x, y) => x[0] - y[0]); const r = new Array(a.length); idx.forEach((p, k) => r[p[1]] = k); return r; };
  const spear = (x, y) => { const n = x.length; if (n < 20) return null; const a = rank(x), b = rank(y), ma = (n - 1) / 2; let sxy = 0, sxx = 0, syy = 0; for (let i = 0; i < n; i++) { sxy += (a[i] - ma) * (b[i] - ma); sxx += (a[i] - ma) ** 2; syy += (b[i] - ma) ** 2; } return sxy / Math.sqrt(sxx * syy); };
  const out = [];
  for (let a = 0; a < snaps.length - 1; a++) for (let b = a + 1; b < snaps.length; b++) {
    const s0 = snaps[a], s1 = snaps[b], wk = Math.round((new Date(s1.d) - new Date(s0.d)) / 6048e5); if (wk < 2) continue;
    const rows = [];
    for (const n in s0.m) {
      const o = Object.assign({ok: true, sector: sector[n] || "Diğer"}, s0.m[n]), o1 = s1.m[n]; if (!o1 || !(o.close > 0) || !(o1.close > 0) || !(o.mcap >= 2e9)) continue;
      const ret = (o1.close / o.close - 1) * 100; if (Math.abs(ret) > 70) continue; // olası bedelsiz/bölünme
      let v, g; try { v = valuation(o); g = stockGrades(o); } catch (e) { continue; }
      const gm = ["mali", "nakit", "buyume", "karlilik"].map(k => g[k].p).filter(x => x != null);
      rows.push({ret, up: v.fair != null ? v.upside : null, grade: gm.length >= 3 ? gm.reduce((x, y) => x + y, 0) / gm.length : null, kar: g.karlilik.p, buy: g.buyume.p, pb: o.pb > 0 ? o.pb : null, pe: o.pe > 0 ? o.pe : null});
    }
    const m = med(rows.map(r => r.ret)); rows.forEach(r => r.ex = r.ret - m);
    const f = (key, inv) => { const xs = rows.filter(r => r[key] != null); const ic = spear(xs.map(r => inv ? -r[key] : r[key]), xs.map(r => r.ex)); const so = xs.slice().sort((p, q) => (inv ? -1 : 1) * (q[key] - p[key])), k = Math.floor(so.length / 5);
      return {n: xs.length, ic: ic == null ? null : +ic.toFixed(3), top: k >= 4 ? +med(so.slice(0, k).map(r => r.ex)).toFixed(2) : null, bot: k >= 4 ? +med(so.slice(-k).map(r => r.ex)).toFixed(2) : null}; };
    out.push({from: s0.d, to: s1.d, wk, mkt: +m.toFixed(2), upside: f("up"), grade: f("grade"), karlilik: f("kar"), buyume: f("buy"), pb: f("pb", true), pe: f("pe", true)});
  }
  return out;
})()`);
const keys = ["upside", "grade", "karlilik", "buyume", "pb", "pe"];
const summary = {};
const wins = res.filter(r => r.to === (snaps[snaps.length - 1] || {}).d && r.wk >= 2); // son kayda kadar biten pencereler (üst üste biner)
keys.forEach(k => {
  const ics = wins.map(r => r[k].ic).filter(x => x != null), tops = wins.map(r => r[k].top - r[k].bot).filter(x => Number.isFinite(x));
  const mean = a => a.length ? a.reduce((x, y) => x + y, 0) / a.length : null;
  summary[k] = {windows: ics.length, meanIC: ics.length ? +mean(ics).toFixed(3) : null, positive: ics.filter(x => x > 0).length, meanSpread: tops.length ? +mean(tops).toFixed(2) : null};
});
const outObj = {generated: new Date().toISOString().slice(0, 16).replace("T", " "), snapshots: snaps.length, first: (snaps[0] || {}).d || null, last: (snaps[snaps.length - 1] || {}).d || null,
  note: "IC = model/derece sırası ile piyasa medyanına göre fazla getiri sırası arasındaki Spearman korelasyonu; üst-alt = en iyi beşte bir ile en kötü beşte birin medyan fazla getiri farkı (puan). Pencereler üst üste biner ve tek bir piyasa dönemini kapsar.",
  summary, windows: res};
const txt = JSON.stringify(outObj);
fs.writeFileSync(path.join(ROOT, "valuation_eval.json"), txt);
if (fs.existsSync(path.join(ROOT, SITE))) fs.writeFileSync(path.join(ROOT, SITE, "valuation_eval.json"), txt);
console.log("valuation_eval:", snaps.length, "kayıt,", res.length, "pencere;", JSON.stringify(summary));
