/* yarin_plani.js: olasılık konisinden eşik olasılıkları (coneProb) ve satır biçimi. run_tests.py çağırır. */
const {coneProb, probLine} = require("../yarin_plani.js");
const errs = [];
const f = [-5.7, -2.7, 0.3, 3.6, 7.5, 0.028, 0.053, 0.521];   // THYAO haftalık: q10,q25,q50,q75,q90 (%), P(>%10 kayıp), P(>%10 kazanç), P(yukarı)
const c = coneProb(f);
if (!c || Math.abs(c.up - 0.521) > 1e-9 || Math.abs(c.down - 0.479) > 1e-9) errs.push("yukarı/aşağı olasılığı f[7]'den gelmeli");
if (!(c.gt5 > 0.10 && c.gt5 < 0.25)) errs.push("P(>+%5) q75 (+3,6) ile q90 (+7,5) arasında olmalı: 0,10-0,25: " + c.gt5);
if (!(c.lt5 > 0.10 && c.lt5 < 0.25)) errs.push("P(<−%5) q10 (−5,7) ile q25 (−2,7) arasında olmalı: " + c.lt5);
if (!(c.gt5 >= 0 && c.gt5 <= 1 && c.lt5 >= 0 && c.lt5 <= 1)) errs.push("olasılıklar 0-1 dışında");
if (c.lt10 !== 0.028 || c.gt10 !== 0.053) errs.push("%10 kuyruk olasılıkları f[5], f[6] olmalı");
const wide = coneProb([-20, -9, 1, 12, 30, 0.2, 0.3, 0.55]);          // çok oynak hisse: kuyruklar ağır
if (!(wide.gt5 > c.gt5 && wide.lt5 > c.lt5)) errs.push("daha oynak hissede ±%5 olasılıkları daha büyük olmalı");
if (coneProb(null) !== null || coneProb([1, 2]) !== null) errs.push("eksik veride null dönmeli");
const line = probLine(f, 5), none = probLine(null, 5);
if (!/↑ %52 \/ ↓ %48/.test(line) || !/ortak yön oranı/.test(line) || !/≥\+%5: %\d+/.test(line) || /NaN/.test(line)) errs.push("olasılık satırı biçimi hatalı: " + line);
if (!/olasılık konisi yok/.test(none)) errs.push("konisi olmayan hissede açıklama yazılmalı");
console.log(JSON.stringify({errs}));
process.exit(errs.length ? 1 : 0);