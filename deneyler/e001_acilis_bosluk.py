import numpy as np
import pandas as pd

ID = "e001_acilis_bosluk"
HIPOTEZ = "Bugünkü açılış boşluğu (açılış / önceki kapanış) ve gün içi yön (kapanış / açılış), tavan olasılığına mevcut 12 özelliğin ötesinde bilgi ekler."


def ozellik(df):
    o, c = df.open.astype(float), df.close.astype(float)
    return pd.DataFrame({"gap0": (o / c.shift() - 1).clip(-0.11, 0.11) * 100, "oc0": (c / o - 1).clip(-0.11, 0.11) * 100}, index=df.index)
