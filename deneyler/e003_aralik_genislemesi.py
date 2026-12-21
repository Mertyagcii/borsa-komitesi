import numpy as np
import pandas as pd

ID = "e003_aralik_genislemesi"
HIPOTEZ = "Bugünkü gün aralığının ortalama aralığa oranı (oynaklık genişlemesi) tavan öncesi enerji birikimini yakalar."


def ozellik(df):
    h, l, c = df.high.astype(float), df.low.astype(float), df.close.astype(float)
    rng = (h - l) / c
    return pd.DataFrame({"rngx": np.log1p((rng / rng.rolling(20).mean()).clip(0, 8)), "volx": np.log1p((df.volume.astype(float).rolling(5).mean() / df.volume.astype(float).rolling(30).mean()).clip(0, 20))}, index=df.index)
