"""e010: KİLİTLİ tavan günü. Teşhis: düşük hacimli tavan günlerinde (kilit proxy) ertesi gün tavan olasılığı modelin verdiğinin 1,4-2 katı. Hacim yalnız dolaylı proxy; OHLC'den doğrudan ölçü var:
gün açılışta tavandan başlayıp (açılış >= günün zirvesinin %99,9'u) tavanda kapanmışsa tüm gün kilitli kalmıştır (hiç satıcı yok); ayrıca gün aralığı darlığı. Yalnız t günü OHLC'si."""
import numpy as np
import pandas as pd

ID = "e010_kilitli_tavan"
HIPOTEZ = "Açılıştan kapanışa tavanda kilitli kalan gün (açılış=zirve=kapanış, çok dar gün aralığı), kuyruk talebini gösterir ve ertesi gün tavan olasılığını hacim özelliğinden bağımsız artırır."


def ozellik(df):
    o, c, h, l = (df[x].astype(float) for x in ("open", "close", "high", "low"))
    ret = c / c.shift() - 1
    tav = ((ret >= 0.095) & (c >= h * 0.999))
    kilit = (tav & (o >= h * 0.999)).astype(float)
    dar = (1 - ((h - l) / c).clip(0, 0.2) / 0.2) * tav          # tavan gününde 1 = hiç aralık yok
    return pd.DataFrame({"kilit0": kilit, "dar0": dar.fillna(0.0)}, index=df.index)
