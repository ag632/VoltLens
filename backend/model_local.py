"""Runs the trained model INSIDE the backend (no Colab, no ngrok).

Put the file  voltlens_bundle.joblib  (made by the Colab notebook, Step 12)
in the folder  backend/model/ .  This file is the same prediction code as the notebook's
predict_battery() - only written to read everything from the saved bundle.
"""
import os

import joblib
import numpy as np
import pandas as pd

BUNDLE_PATH = os.getenv("MODEL_FILE", os.path.join(os.path.dirname(__file__), "model", "voltlens_bundle.joblib"))
EOL_SOH = 80.0
_bundle = None


def available() -> bool:
    return os.path.exists(BUNDLE_PATH)


def bundle() -> dict:
    """Load the trained model once, then keep it in memory."""
    global _bundle
    if _bundle is None:
        _bundle = joblib.load(BUNDLE_PATH)
    return _bundle


def to_cell_voltage(voltage_v, series_cells):
    # Pack voltage (e.g. 360 V) -> single-cell voltage (e.g. 3.75 V). Values under 10 V are already cell voltage.
    if voltage_v is None:
        return None
    return voltage_v / series_cells if voltage_v > 10 else voltage_v


def anomaly_status(b, v_cell, t):
    """'Normal', 'Unusual' or 'Sensor error' for one reading."""
    a = b["anomaly"]
    if t is not None and not (a["t_limits"][0] <= t <= a["t_limits"][1]):
        return "Sensor error"
    if v_cell is not None and not (a["v_limits"][0] <= v_cell <= a["v_limits"][1]):
        return "Sensor error"
    if t is not None and not (a["t_safe"][0] <= t <= a["t_safe"][1]):
        return "Unusual"
    if v_cell is not None and t is not None:
        d = np.array([v_cell, t]) - np.array(a["mu"])
        if float(np.sqrt(d @ np.array(a["inv"]) @ d)) > a["thresh"]:
            return "Unusual"
    return "Normal"


def predict(p: dict) -> dict:
    b = bundle()
    rated, cycles, temp = p["rated_range_km"], p["cycles"], p["temp_c"]
    cycle_life, series = p.get("cycle_life") or 1000, p.get("series_cells") or 96
    life_frac = cycles / cycle_life
    X = pd.DataFrame([{"life_frac": life_frac}])

    # SoH over the whole life (never-increasing, so the graph is smooth)
    fr = np.arange(0, 1.61, 0.05)
    curve = np.minimum.accumulate(np.clip(b["soh_model"].predict(pd.DataFrame({"life_frac": fr})), 0, 100))
    soh = float(np.interp(life_frac, fr, curve))
    below = np.where(curve <= EOL_SOH)[0]
    if len(below) and below[0] > 0:
        j = below[0]
        f0 = fr[j - 1] + (curve[j - 1] - EOL_SOH) / max(curve[j - 1] - curve[j], 1e-9) * 0.05
        eol_cycles = float(f0 * cycle_life)
    else:
        eol_cycles = float(fr[-1] * cycle_life)

    health_class = str(b["class_model"].predict(X)[0])
    rul_cycles = float(max(0.0, b["rul_model"].predict(X)[0]) * cycle_life)

    v_cell = to_cell_voltage(p.get("voltage_v"), series)
    if v_cell is not None:
        soc = float(np.clip(b["soc_model"].predict(pd.DataFrame([{"v": v_cell, "t": temp}]))[0], 0, 100))
    elif p.get("soc_percent") is not None:
        soc = float(p["soc_percent"])
    else:
        raise ValueError("Send soc_percent or voltage_v")

    range_km = float(b["range_model"].predict([[rated, soc, soh, temp]])[0])
    f_t = float(np.clip(1 - 0.007 * abs(temp - 25), 0.7, 1.0))
    formula = rated * soc / 100 * soh / 100 * f_t

    status, flagged = anomaly_status(b, v_cell, temp), []
    for n, r in enumerate(p.get("readings") or []):
        s = anomaly_status(b, to_cell_voltage(r.get("voltage_v"), series), r.get("temp_c"))
        if s != "Normal":
            flagged.append({"row": n, "status": s})
    if flagged:
        status = "Sensor error" if any(f["status"] == "Sensor error" for f in flagged) else max(status, "Unusual")
    return dict(anomaly=status, anomaly_rows=flagged[:200], soc=round(soc, 1), soh=round(soh, 1),
                health_class=health_class, rul_cycles=round(rul_cycles), range_km=round(range_km, 1),
                range_formula_km=round(formula, 1), eol_cycles=round(eol_cycles),
                curve=[{"cycle": round(float(f * cycle_life), 1), "soh": round(float(s), 2)} for f, s in zip(fr, curve)],
                model_version=b["version"])
