from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from ..config import get_settings

FEATURE_COLS = [
    "facility_id",
    "medicine_id",
    "weekday",
    "lag_1",
    "lag_2",
    "lag_3",
    "lag_7",
    "roll_7",
    "roll_14",
]


@dataclass
class ForecastResult:
    """Forecast output for a single (facility, medicine) pair."""

    facility_id: int
    medicine_id: int
    model_name: str
    daily_forecast: list[float]
    confidence: str
    missing_ratio: float


@dataclass
class BacktestMetrics:
    """Operational and error metrics from rolling-origin backtesting."""

    model_name: str
    horizon_days: int
    mae_units: float
    rmse_units: float
    missed_stockouts: int
    false_alerts: int
    avg_warning_days: float


def _prepare_clean_series(df: pd.DataFrame) -> pd.Series:
    """Prepare observed dispensing for forecasting without leaking actual demand.

    Missing reports stay NaN (unknown). Zero dispensing during a stockout is
    treated as censored demand and imputed from recent non-stockout days so
    stockouts do not artificially depress future demand predictions.
    """
    s = df["observed_dispensing"].astype(float).copy()
    missing_mask = df["missing_report"].fillna(False).astype(bool) | s.isna()
    s[missing_mask] = np.nan

    censored_mask = df["stockout_flag"].fillna(False).astype(bool) & (s == 0.0)
    if censored_mask.any():
        non_censored = s[~censored_mask & ~missing_mask]
        fallback_mean = float(non_censored.tail(14).mean()) if len(non_censored) > 0 else 0.0
        s_temp = s.copy()
        s_temp[censored_mask] = np.nan
        rolling_est = s_temp.rolling(window=14, min_periods=1).mean().ffill().fillna(fallback_mean)
        s[censored_mask] = rolling_est[censored_mask]

    return s


def trailing_average_forecast(series_df: pd.DataFrame, horizon: int = 14, window: int = 14) -> list[float]:
    """Compute flat trailing-average demand forecast over recent non-missing days."""
    clean = _prepare_clean_series(series_df).dropna()
    if len(clean) == 0:
        return [0.0] * horizon
    avg = float(clean.tail(window).mean())
    return [round(max(0.0, avg), 2)] * horizon


def weekday_baseline_forecast(
    series_df: pd.DataFrame, horizon: int = 14, last_day_index: int | None = None
) -> list[float]:
    """Compute day-of-week mean forecast to capture clinic schedule seasonality."""
    df = series_df.sort_values("day_index").copy()
    df["clean"] = _prepare_clean_series(df)
    df["weekday"] = df["day_index"] % 7
    overall = float(df["clean"].dropna().tail(28).mean()) if df["clean"].notna().any() else 0.0
    wd_means = df.dropna(subset=["clean"]).groupby("weekday")["clean"].mean().to_dict()

    start_day = (last_day_index if last_day_index is not None else int(df["day_index"].max())) + 1
    return [round(max(0.0, float(wd_means.get((start_day + offset) % 7, overall))), 2) for offset in range(horizon)]


def _build_pooled_features(df: pd.DataFrame) -> pd.DataFrame:
    """Build lagged and rolling dispensing features across all facility-medicine pairs."""
    frames: list[pd.DataFrame] = []
    for (_fid, _mid), grp in df.groupby(["facility_id", "medicine_id"]):
        g = grp.sort_values("day_index").copy()
        g["clean"] = _prepare_clean_series(g)
        g["weekday"] = g["day_index"] % 7
        g["lag_1"] = g["clean"].shift(1)
        g["lag_2"] = g["clean"].shift(2)
        g["lag_3"] = g["clean"].shift(3)
        g["lag_7"] = g["clean"].shift(7)
        g["roll_7"] = g["clean"].shift(1).rolling(7, min_periods=1).mean()
        g["roll_14"] = g["clean"].shift(1).rolling(14, min_periods=1).mean()
        frames.append(g)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _iterative_gbm_predict(
    model: HistGradientBoostingRegressor,
    clean_series: pd.Series,
    fid: int,
    mid: int,
    last_day: int,
    horizon: int,
) -> list[float]:
    """Iteratively forecast `horizon` days ahead using autoregressive lag buffers."""
    buf = list(clean_series.ffill().fillna(0.0).tail(14).values)
    preds: list[float] = []
    for step in range(1, horizon + 1):
        d_idx = last_day + step
        row = {
            "facility_id": fid,
            "medicine_id": mid,
            "weekday": d_idx % 7,
            "lag_1": buf[-1] if len(buf) >= 1 else 0.0,
            "lag_2": buf[-2] if len(buf) >= 2 else 0.0,
            "lag_3": buf[-3] if len(buf) >= 3 else 0.0,
            "lag_7": buf[-7] if len(buf) >= 7 else float(np.mean(buf)),
            "roll_7": float(np.mean(buf[-7:])),
            "roll_14": float(np.mean(buf[-14:])),
        }
        pred = round(max(0.0, float(model.predict(pd.DataFrame([row])[FEATURE_COLS])[0])), 2)
        preds.append(pred)
        buf.append(pred)
    return preds


def pooled_gbm_forecast(
    history_df: pd.DataFrame,
    horizon: int = 14,
) -> dict[tuple[int, int], ForecastResult]:
    """Train one pooled gradient-boosted model across all facility-medicine series.

    Pooling shares statistical strength across short or sparse facility series,
    falling back to trailing average when history is insufficient.
    """
    settings = get_settings()
    feat_df = _build_pooled_features(history_df)
    train_df = feat_df.dropna(subset=["clean", "lag_1", "roll_7"]).copy()

    model: HistGradientBoostingRegressor | None = None
    if len(train_df) >= settings.min_pooled_train_rows:
        model = HistGradientBoostingRegressor(max_iter=80, max_depth=4, learning_rate=0.08, random_state=42)
        model.fit(train_df[FEATURE_COLS], train_df["clean"])

    results: dict[tuple[int, int], ForecastResult] = {}
    for (fid_raw, mid_raw), grp in history_df.groupby(["facility_id", "medicine_id"]):
        fid, mid = int(fid_raw), int(mid_raw)
        g = grp.sort_values("day_index").copy()
        clean_series = _prepare_clean_series(g)
        recent_missing = float(g["missing_report"].tail(14).mean()) if len(g) > 0 else 1.0
        low_conf = (
            recent_missing > settings.missing_report_low_conf_threshold
            or clean_series.dropna().shape[0] < settings.min_history_days_for_gbm
        )
        confidence = "low" if low_conf else "high"

        if model is None or clean_series.dropna().shape[0] < settings.min_history_days_for_gbm:
            preds = trailing_average_forecast(g, horizon=horizon)
            model_name = "trailing_average_14d"
        else:
            preds = _iterative_gbm_predict(model, clean_series, fid, mid, int(g["day_index"].max()), horizon)
            model_name = "pooled_gbm"

        results[(fid, mid)] = ForecastResult(
            facility_id=fid,
            medicine_id=mid,
            model_name=model_name,
            daily_forecast=preds,
            confidence=confidence,
            missing_ratio=round(recent_missing, 3),
        )
    return results


def _evaluate_cutoff_slice(
    train_slice: pd.DataFrame,
    test_slice: pd.DataFrame,
    cutoff: int,
    horizon_days: int,
    errors: dict[str, list[float]],
    missed: dict[str, int],
    false_alerts: dict[str, int],
    warnings: dict[str, list[int]],
) -> None:
    """Evaluate all three forecast models on a single rolling-origin cutoff window."""
    gbm_preds = pooled_gbm_forecast(train_slice, horizon=horizon_days)
    for (fid_raw, mid_raw), test_grp in test_slice.groupby(["facility_id", "medicine_id"]):
        fid, mid = int(fid_raw), int(mid_raw)
        train_grp = train_slice[(train_slice["facility_id"] == fid) & (train_slice["medicine_id"] == mid)]
        if len(train_grp) < 7:
            continue

        test_sorted = test_grp.sort_values("day_index")
        actual_vals = test_sorted["actual_demand"].astype(float).values
        actual_stockout = bool(test_sorted["stockout_flag"].any())
        opening_stock = int(train_grp.sort_values("day_index")["on_hand_eod"].iloc[-1])

        preds_map = {
            "trailing_average_14d": trailing_average_forecast(train_grp, horizon=horizon_days),
            "weekday_baseline": weekday_baseline_forecast(train_grp, horizon=horizon_days, last_day_index=cutoff),
            "pooled_gbm": gbm_preds[(fid, mid)].daily_forecast,
        }
        for m_name, p_vals in preds_map.items():
            n = min(len(actual_vals), len(p_vals))
            for i in range(n):
                errors[m_name].append(float(p_vals[i]) - float(actual_vals[i]))
            pred_shortage_days = np.where(np.cumsum(p_vals[:n]) > opening_stock)[0]
            pred_stockout = len(pred_shortage_days) > 0
            if actual_stockout and not pred_stockout:
                missed[m_name] += 1
            elif not actual_stockout and pred_stockout:
                false_alerts[m_name] += 1
            elif actual_stockout and pred_stockout:
                warnings[m_name].append(int(pred_shortage_days[0]) + 1)


def rolling_origin_backtest(
    history_df: pd.DataFrame,
    horizon_days: int = 7,
    cutoffs: list[int] | None = None,
) -> list[BacktestMetrics]:
    """Run rolling-origin validation comparing baselines against pooled GBM."""
    max_day = int(history_df["day_index"].max())
    if cutoffs is None:
        cutoffs = [d for d in [90, 110, 130, 150] if d + horizon_days <= max_day]
    if not cutoffs:
        cutoffs = [max(14, max_day - horizon_days)]

    models = ["trailing_average_14d", "weekday_baseline", "pooled_gbm"]
    errors: dict[str, list[float]] = {m: [] for m in models}
    missed: dict[str, int] = {m: 0 for m in models}
    false_alerts: dict[str, int] = {m: 0 for m in models}
    warnings: dict[str, list[int]] = {m: [] for m in models}

    for cutoff in cutoffs:
        train_slice = history_df[history_df["day_index"] <= cutoff].copy()
        test_slice = history_df[
            (history_df["day_index"] > cutoff) & (history_df["day_index"] <= cutoff + horizon_days)
        ].copy()
        _evaluate_cutoff_slice(train_slice, test_slice, cutoff, horizon_days, errors, missed, false_alerts, warnings)

    output: list[BacktestMetrics] = []
    for m_name in models:
        errs = np.array(errors[m_name], dtype=float) if errors[m_name] else np.array([0.0])
        mae = round(float(np.mean(np.abs(errs))), 3)
        rmse = round(float(np.sqrt(np.mean(errs**2))), 3)
        avg_warn = round(float(np.mean(warnings[m_name])), 2) if warnings[m_name] else float(horizon_days)
        output.append(
            BacktestMetrics(
                model_name=m_name,
                horizon_days=horizon_days,
                mae_units=mae,
                rmse_units=rmse,
                missed_stockouts=missed[m_name],
                false_alerts=false_alerts[m_name],
                avg_warning_days=avg_warn,
            )
        )
    return output
