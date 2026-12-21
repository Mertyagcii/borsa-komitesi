import numpy as np
import pandas as pd

ID = "e002_yukselis_serisi"
HIPOTEZ = "Art arda yükselen gün sayısı (tavan serisinden bağımsız) ve 20 günlük getiri, momentum etkisiyle tavan olasılığını açıklar."


def ozellik(df):
    c = df.close.astype(float)
    up = (c.diff() > 0).astype(int).to_numpy(); run = np.zeros(len(up)); k = 0
    for i, u in enumerate(up):
        k = k + 1 if u else 0
        run[i] = min(k, 8)
    return pd.DataFrame({"upRun": run, "ret20": (c / c.shift(20) - 1).clip(-0.6, 1.5) * 100}, index=df.index)
