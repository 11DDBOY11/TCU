from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor


@dataclass
class ForecastResult:
    facility_id: int
    medicine_id: int
    model_name: str
    daily_forecast: List[float]
    confidence: str
    missing_ratio: float


@dataclass
class BacktestMetrics:
    model_name: str
    horizon_days: int
    mae_units: float
    rmse_units: float
    missed_stockouts: int
    false_alerts: int
    avg_warning_days: float


def _prepare_clean_series(df: pd.DataFrame) -> pd.Series:
    """
    Prepare observed dispensing for forecasting.
    - Missing reports (missing_report=True or NaN) remain NaN (unknown).
    - Zero dispensing during a stockout (stockout_flag=True and observed==0) is treated
      as censored/unmet demand rather than true zero demand, and imputed with recent
      non-stockout mean if available.
    - actual_demand is NEVER read here.
    """
    s = df["observed_dispensing"].astype(float).copy()
    missing_mask = df["missing_report"].fillna(False).astype(bool) | s.isna()
    s[missing_mask] = np.nan

    censored_mask = (df["stockout_flag"].fillna(False).astype(bool)) & (s == 0.0)
    non_censored = s[~censored_mask & ~missing_mask]
    fallback_mean = float(non_censored.tail(14).mean()) if len(non_censored) > 0 else 0.0

    # Replace censored stockout zeros with rolling non-censored mean
    if censored_mask.any():
        s_temp = s.copy()
        s_temp[censored_mask] = np.nan
        rolling_est = s_temp.rolling(window=14, min_periods=1).mean().ffill().fillna(fallback_mean)
        s[censored_mask] = rolling_est[censored_mask]

    return s


def trailing_average_forecast(
    series_df: pd.DataFrame, horizon: int = 14, window: int = 14
) -> List[float]:
    clean = _prepare_clean_series(series_df).dropna()
    if len(clean) == 0:
        return [0.0] * horizon
    avg = float(clean.tail(window).mean())
    return [round(max(0.0, avg), 2)] * horizon


def weekday_baseline_forecast(
    series_df: pd.DataFrame, horizon: int = 14, last_day_index: Optional[int] = None
) -> List[float]:
    df = series_df.sort_values("day_index").copy()
    df["clean"] = _prepare_clean_series(df)
    df["weekday"] = df["day_index"] % 7
    overall = float(df["clean"].dropna().tail(28).mean()) if df["clean"].notna().any() else 0.0
    wd_means = df.dropna(subset=["clean"]).groupby("weekday")["clean"].mean().to_dict()

    start_day = (last_day_index if last_day_index is not None else int(df["day_index"].max())) + 1
    preds = []
    for offset in range(horizon):
        wd = (start_day + offset) % 7
        preds.append(round(max(0.0, float(wd_means.get(wd, overall))), 2))
    return preds


def _build_pooled_features(df: pd.DataFrame) -> pd.DataFrame:
    """Build lagged & rolling features per (facility_id, medicine_id) without leaking actual_demand."""
    frames = []
    for (fid, mid), grp in df.groupby(["facility_id", "medicine_id"]):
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
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


FEATURE_COLS = ["facility_id", "medicine_id", "weekday", "lag_1", "lag_2", "lag_3", "lag_7", "roll_7", "roll_14"]


def pooled_gbm_forecast(
    history_df: pd.DataFrame,
    horizon: int = 14,
) -> Dict[Tuple[int, int], ForecastResult]:
    """
    Train a pooled HistGradientBoostingRegressor across all facility-medicine series
    and iteratively forecast `horizon` days ahead.
    """
    feat_df = _build_pooled_features(history_df)
    train_df = feat_df.dropna(subset=["clean", "lag_1", "roll_7"]).copy()

    use_gbm = len(train_df) >= 30
    model = None
    if use_gbm:
        model = HistGradientBoostingRegressor(
            max_iter=80,
            max_depth=4,
            learning_rate=0.08,
            random_state=42,
        )
        model.fit(train_df[FEATURE_COLS], train_df["clean"])

    results: Dict[Tuple[int, int], ForecastResult] = {}
    for (fid, mid), grp in history_df.groupby(["facility_id", "medicine_id"]):
        g = grp.sort_values("day_index").copy()
        clean_series = _prepare_clean_series(g)
        recent_missing = float(g["missing_report"].tail(14).mean()) if len(g) > 0 else 1.0
        confidence = "low" if (recent_missing > 0.25 or clean_series.dropna().shape[0] < 7) else "high"

        if not use_gbm or model is None or clean_series.dropna().shape[0] < 7:
            preds = trailing_average_forecast(g, horizon=horizon)
            results[(int(fid), int(mid))] = ForecastResult(
                facility_id=int(fid),
                medicine_id=int(mid),
                model_name="trailing_average_14d",
                daily_forecast=preds,
                confidence=confidence,
                missing_ratio=round(recent_missing, 3),
            )
            continue

        buf = list(clean_series.ffill().fillna(0.0).tail(14).values)
        last_day = int(g["day_index"].max())
        preds: List[float] = []
        for step in range(1, horizon + 1):
            d_idx = last_day + step
            row = {
                "facility_id": int(fid),
                "medicine_id": int(mid),
                "weekday": d_idx % 7,
                "lag_1": buf[-1] if len(buf) >= 1 else 0.0,
                "lag_2": buf[-2] if len(buf) >= 2 else 0.0,
                "lag_3": buf[-3] if len(buf) >= 3 else 0.0,
                "lag_7": buf[-7] if len(buf) >= 7 else float(np.mean(buf)),
                "roll_7": float(np.mean(buf[-7:])),
                "roll_14": float(np.mean(buf[-14:])),
            }
            pred = float(model.predict(pd.DataFrame([row])[FEATURE_COLS])[0])
            pred = round(max(0.0, pred), 2)
            preds.append(pred)
            buf.append(pred)

        results[(int(fid), int(mid))] = ForecastResult(
            facility_id=int(fid),
            medicine_id=int(mid),
            model_name="pooled_gbm",
            daily_forecast=preds,
            confidence=confidence,
            missing_ratio=round(recent_missing, 3),
        )

    return results


def rolling_origin_backtest(
    history_df: pd.DataFrame,
    horizon_days: int = 7,
    cutoffs: Optional[List[int]] = None,
) -> List[BacktestMetrics]:
    """
    Rolling-origin validation at specified day cutoffs.
    Evaluates Trailing Average, Weekday Baseline, and Pooled GBM against
    subsequent uncensored demand/stockout events.
    """
    max_day = int(history_df["day_index"].max())
    if cutoffs is None:
        cutoffs = [d for d in [90, 110, 130, 150] if d + horizon_days <= max_day]
    if not cutoffs:
        cutoffs = [max(14, max_day - horizon_days)]

    models = ["trailing_average_14d", "weekday_baseline", "pooled_gbm"]
    errors: Dict[str, List[float]] = {m: [] for m in models}
    missed: Dict[str, int] = {m: 0 for m in models}
    false_alerts: Dict[str, int] = {m: 0 for m in models}
    warnings: Dict[str, List[int]] = {m: [] for m in models}

    for cutoff in cutoffs:
        train_slice = history_df[history_df["day_index"] <= cutoff].copy()
        test_slice = history_df[
            (history_df["day_index"] > cutoff) & (history_df["day_index"] <= cutoff + horizon_days)
        ].copy()

        gbm_preds = pooled_gbm_forecast(train_slice, horizon=horizon_days)

        for (fid, mid), test_grp in test_slice.groupby(["facility_id", "medicine_id"]):
            train_grp = train_slice[
                (train_slice["facility_id"] == fid) & (train_slice["medicine_id"] == mid)
            ]
            if len(train_grp) < 7:
                continue

            test_sorted = test_grp.sort_values("day_index")
            actual_vals = test_sorted["actual_demand"].astype(float).values
            actual_stockout = bool(test_sorted["stockout_flag"].any())
            opening_stock = int(train_grp.sort_values("day_index")["on_hand_eod"].iloc[-1])

            preds_map = {
                "trailing_average_14d": trailing_average_forecast(train_grp, horizon=horizon_days),
                "weekday_baseline": weekday_baseline_forecast(
                    train_grp, horizon=horizon_days, last_day_index=cutoff
                ),
                "pooled_gbm": gbm_preds[(int(fid), int(mid))].daily_forecast,
            }

            for m_name, p_vals in preds_map.items():
                n = min(len(actual_vals), len(p_vals))
                for i in range(n):
                    errors[m_name].append(float(p_vals[i]) - float(actual_vals[i]))

                # Operational stockout alert check: does cumulative forecast exceed opening stock?
                cum_p = np.cumsum(p_vals[:n])
                pred_shortage_days = np.where(cum_p > opening_stock)[0]
                pred_stockout = len(pred_shortage_days) > 0

                if actual_stockout and not pred_stockout:
                    missed[m_name] += 1
                elif not actual_stockout and pred_stockout:
                    false_alerts[m_name] += 1
                elif actual_stockout and pred_stockout:
                    warnings[m_name].append(int(pred_shortage_days[0]) + 1)

    output: List[BacktestMetrics] = []
    for m_name in models:
        errs = np.array(errors[m_name], dtype=float) if errors[m_name] else np.array([0.0])
        mae = round(float(np.mean(np.abs(errs))), 3)
        rmse = round(float(np.sqrt(np.mean(errs ** 2))), 3)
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
