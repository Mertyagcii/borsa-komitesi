/* Karne ufukları gerçek işlem takvimine bağlı: seqAt (core.js) k İŞLEM günü sonrası kaydı bulur; kayıt eksikse gözlem yok (etiketle uyumsuz kısa pencere sayılmaz). */
const fs = require("fs"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "core.js"), "utf8");
const m = src.match(/function seqAt\(ds, i, k\) \{[\s\S]*?\n\}/);
if (!m) { console.log("HATA seqAt bulunamadı"); process.exit(1); }
let ok = true; const chk = (n, c) => { ok = ok && !!c; console.log((c ? "OK   " : "HATA ") + n); };
const mk = (tcal) => new Function("__TCAL", m[0] + "; return seqAt;")(tcal);
const cal = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12"];
const full = cal.map(d => ({d})), gap = cal.filter(d => d !== "2026-11-05" && d !== "2026-11-10").map(d => ({d}));
const f = mk(cal);
chk("tam kayıtta 5 işlem günü sonrası doğru güne gider", f(full, 0, 5).d === "2026-11-09");
chk("eksik gün varsa 5 işlem günü sonrası KAYDI yoksa gözlem yok (7. kayıda kaymaz)", f(gap, 0, 6) === null && f(gap, 0, 4).d === "2026-11-06");
chk("eksik günlü kayıtta 5 işlem günü sonrası = 09.11 (eski mantık kayıt sırasıyla 11.11e giderdi)", f(gap, 0, 5).d === "2026-11-09" && gap[5].d === "2026-11-11");
chk("takvimin sonunu aşan ufuk null", f(full, 7, 5) === null);
chk("takvim yoksa eski kayıt-sırası davranışı korunur", mk(undefined)(full, 0, 3).d === "2026-11-05");
process.exit(ok ? 0 : 1);
