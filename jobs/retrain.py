"""
jobs/retrain.py: rebuild every model from the labelled data, exactly like notebook 05 (v3.ipynb).

    python jobs/retrain.py                     # train into models_v3_candidate/, compare, do NOT replace anything
    python jobs/retrain.py --promote           # ...and if the safety checks pass, copy the new files into models_v3/
    python jobs/retrain.py --prices path.csv   # train on another cleaned price file (same columns as prices_clean.csv)

Read this first (also shown on the Model Lab page):
  * A snapshot taken today can only be labelled "became zombie" after 6 months, so training uses ONLY months that
    already have an outcome. Our labelled data ends in February 2018, so re-running on the same file gives
    the SAME model (we check this: same numbers). That is the reproducibility test, not a bug.
  * Live CoinGecko data is NOT mixed into training. It would need an 8-year gap filled with zeros (every old coin
    would look dead) and today's top coins are survivors, which would bias the labels.
    The weekly refresh job (jobs/refresh_data.py) scores live coins separately instead.
  * To really change the model, add more LABELLED history (a cleaned file with the same columns) and pass --prices.

Safety checks before --promote replaces models_v3/:
  the new forest must score within 0.05 of the old one on the 2017 test, and 2% to 30% of coins must be "At risk".
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]          # lets "python jobs/retrain.py" find jobs/, src/ and api/
for _p in (str(_ROOT), str(_ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import time  # noqa: E402
import warnings  # noqa: E402
from datetime import date, datetime  # noqa: E402

import joblib  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import sklearn  # noqa: E402

from jobs.common import MODELS, ROOT, log_job  # noqa: E402  (also puts src/ on the path)

import features as F  # noqa: E402
from features import FEATURES, TARGET  # noqa: E402
from sklearn.cluster import KMeans  # noqa: E402
from sklearn.decomposition import PCA  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score  # noqa: E402
from sklearn.neighbors import KNeighborsClassifier  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

warnings.filterwarnings("ignore")

FOLDS = {
    "F1: 2016 H1": (pd.Timestamp("2015-06-01"), pd.Timestamp("2016-01-01"), pd.Timestamp("2016-06-01")),
    "F2: 2016 H2": (pd.Timestamp("2015-12-01"), pd.Timestamp("2016-07-01"), pd.Timestamp("2016-12-01")),
    "F3: 2017":    (pd.Timestamp("2016-06-01"), pd.Timestamp("2017-01-01"), None),
}
NAMES = {"rf": "Random forest (16 features)", "hgb": "Gradient boosting (16 features)",
         "blend": "Blend: forest + boosting (16 features)"}
PATTERN_FEATS = ["volume_vs_peak", "min_ratio_6m", "volume_trend_30d", "volume_trend_90d",
                 "drawdown_from_ath", "volatility_30d", "months_since_peak"]
OUTPUT_FILES = ["risk_models.pkl", "calibrator.pkl", "scaler_v3.pkl", "knn_v3.pkl", "kmeans_v3.pkl", "pca_v3.pkl",
                "score_reference.npy", "config_v3.json", "metrics_v3.json", "neighbor_pool_v3.csv", "galaxy_v3.csv",
                "coin_latest_v3.csv", "volume_monthly.csv", "requirements_v3.txt",
                "rolling_comparison.png", "feature_importance_v3.png"]


# ------------------------------------------------------------------ helpers (same as the notebook)
def fit_prep(X):
    lo, hi = X.quantile(0.01), X.quantile(0.99)
    return lo, hi, StandardScaler().fit(X.clip(lo, hi, axis=1))


def apply_prep(X, prep):
    lo, hi, sc = prep
    return sc.transform(X.clip(lo, hi, axis=1))


def topk_metrics(df, score, frac=0.10):
    d = df[["month", TARGET]].copy()
    d["s"] = np.asarray(score)
    flagged = tp = 0
    for _, g in d.groupby("month"):
        k = max(1, int(np.ceil(frac * len(g))))
        top = g.sort_values("s", ascending=False).head(k)
        flagged += k
        tp += int(top[TARGET].sum())
    base, prec = d[TARGET].mean(), tp / flagged
    return dict(precision_top10=round(prec, 4), lift_top10=round(prec / base, 2) if base > 0 else np.nan)


def full_eval(df, score):
    y = df[TARGET].values
    out = dict(roc_auc=round(float(roc_auc_score(y, score)), 4), pr_auc=round(float(average_precision_score(y, score)), 4))
    out.update(topk_metrics(df, score))
    return out


def make_model(family, p):
    if family == "lr":
        return LogisticRegression(C=p["C"], max_iter=3000)
    if family == "rf":
        return RandomForestClassifier(n_estimators=300, max_depth=p["max_depth"], min_samples_leaf=p["min_samples_leaf"],
                                      n_jobs=-1, random_state=0)
    return HistGradientBoostingClassifier(learning_rate=0.05, max_depth=p["max_depth"], max_iter=p["max_iter"],
                                          min_samples_leaf=50, l2_regularization=1.0, random_state=0)


def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p)).reshape(-1, 1)


def fit_platt(raw, y):
    return LogisticRegression(C=1e6, max_iter=1000).fit(logit(raw), y)


def apply_platt(cal, raw):
    return cal.predict_proba(logit(raw))[:, 1]


def choose_threshold(p, y, target, min_flag_frac=0.03):
    for t in np.arange(0.05, 0.96, 0.01):
        flag = p >= t
        if flag.sum() >= min_flag_frac * len(p) and y[flag].mean() >= target:
            return float(round(t, 2)), True
    return float(np.quantile(p, 0.90 if target >= 0.40 else 0.75)), False


def report(p, y, t):
    flag = p >= t
    return dict(cutoff=round(float(t), 3), flagged_share=round(float(flag.mean()), 3),
                precision=round(float(y[flag].mean()), 3) if flag.any() else None,
                recall=round(float(y[flag].sum() / max(y.sum(), 1)), 3))


def name_clusters(prof):
    """Name the 3 death patterns from their numbers, not from their (arbitrary) index."""
    names = {}
    pump = prof["months_since_peak"].idxmin()                    # peak only a few months ago, volume still high
    names[pump] = "Pump then crash"
    rest = [i for i in prof.index if i != pump]
    bounce = prof.loc[rest, "volatility_30d"].idxmax()           # jumpiest of the two collapsed groups
    names[bounce] = "Dead-cat bounce"
    for i in rest:
        if i != bounce:
            names[i] = "Steady fade"
    return names


# ------------------------------------------------------------------ the training run
def train(prices_path, out_dir, log=print):
    t0 = time.time()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    log(f"[1/7] reading {prices_path}")
    prices = pd.read_csv(prices_path, parse_dates=["date"])
    monthly, first_date = F.build_monthly(prices)
    global_last = monthly["month"].max()
    panel = F.build_panel(monthly, global_last)
    full = F.add_features(panel, first_date)
    snap = F.make_snapshots(full)
    latest = F.latest_rows(full)
    log(f"      last month {global_last.date()} | {len(snap):,} labelled snapshots ({snap[TARGET].mean():.1%} zombies) | {len(latest)} coins")

    def split(fold):
        tr_end, te_start, te_end = FOLDS[fold]
        tr = snap[snap["month"] <= tr_end].reset_index(drop=True)
        te = snap[snap["month"] >= te_start]
        if te_end is not None:
            te = te[te["month"] <= te_end]
        return tr, te.reset_index(drop=True)

    log("[2/7] choosing settings on a validation slice")
    tr3, te3 = split("F3: 2017")
    train_end3 = FOLDS["F3: 2017"][0]
    val_start = train_end3 - pd.DateOffset(months=5)
    subtrain_end = val_start - pd.DateOffset(months=7)
    subtrain, val = tr3[tr3["month"] <= subtrain_end], tr3[tr3["month"] >= val_start]
    prep_s = fit_prep(subtrain[FEATURES])
    Xs, Xv = apply_prep(subtrain[FEATURES], prep_s), apply_prep(val[FEATURES], prep_s)
    ys, yv = subtrain[TARGET].values, val[TARGET].values
    grids = {"lr": [dict(C=c) for c in (0.01, 0.1, 1)],
             "rf": [dict(max_depth=d, min_samples_leaf=l) for d in (None, 8) for l in (20, 50, 100)],
             "hgb": [dict(max_depth=d, max_iter=i) for d in (3, 5) for i in (150, 300)]}
    rows, val_pred = [], {}
    for fam, plist in grids.items():
        for i, prm in enumerate(plist):
            m = make_model(fam, prm).fit(Xs, ys)
            pv = m.predict_proba(Xv)[:, 1]
            val_pred[(fam, i)] = pv
            rows.append(dict(family=fam, idx=i, val_pr_auc=round(average_precision_score(yv, pv), 4)))
    sel = pd.DataFrame(rows)
    # kind="stable": on an exact tie the FIRST setting in the grid wins, so the choice never depends on the pandas version
    best = {fam: sel[sel.family == fam].sort_values("val_pr_auc", ascending=False, kind="stable").iloc[0] for fam in grids}
    BEST = {fam: grids[fam][int(best[fam]["idx"])] for fam in grids}
    blend_val = (val_pred[("rf", int(best["rf"]["idx"]))] + val_pred[("hgb", int(best["hgb"]["idx"]))]) / 2
    val_scores = {"lr": best["lr"]["val_pr_auc"], "rf": best["rf"]["val_pr_auc"], "hgb": best["hgb"]["val_pr_auc"],
                  "blend": round(average_precision_score(yv, blend_val), 4)}
    FAMILY = max(["rf", "hgb", "blend"], key=lambda k: val_scores[k])
    log(f"      chosen family: {FAMILY} | settings {BEST}")

    log("[3/7] three rolling tests")

    def build_models(tr):
        prep7, prep16 = fit_prep(tr[F.ORIGINAL7]), fit_prep(tr[FEATURES])
        X7, X16, y = apply_prep(tr[F.ORIGINAL7], prep7), apply_prep(tr[FEATURES], prep16), tr[TARGET].values
        m = {"Old: logistic regression (7 features)": ("7", LogisticRegression(C=1, max_iter=3000).fit(X7, y)),
             "Old: KNN k=101 (7 features)": ("7", KNeighborsClassifier(n_neighbors=101).fit(X7, y)),
             "Logistic regression (16 features)": ("16", make_model("lr", BEST["lr"]).fit(X16, y)),
             "Random forest (16 features)": ("16", make_model("rf", BEST["rf"]).fit(X16, y)),
             "Gradient boosting (16 features)": ("16", make_model("hgb", BEST["hgb"]).fit(X16, y))}
        return prep7, prep16, m

    rows, fold_scores = [], {}
    for f in FOLDS:
        tr, te = split(f)
        prep7, prep16, models = build_models(tr)
        X7, X16 = apply_prep(te[F.ORIGINAL7], prep7), apply_prep(te[FEATURES], prep16)
        sc = {name: m.predict_proba(X7 if kind == "7" else X16)[:, 1] for name, (kind, m) in models.items()}
        sc[NAMES["blend"]] = (sc[NAMES["rf"]] + sc[NAMES["hgb"]]) / 2
        fold_scores[f] = {"test": te, "scores": sc}
        for name, s in sc.items():
            rows.append(dict(fold=f, model=name, **full_eval(te, s)))
        log(f"      {f} done")
    rolling = pd.DataFrame(rows)
    summary = rolling.groupby("model")[["roc_auc", "pr_auc", "precision_top10", "lift_top10"]].mean().round(3)
    summary["worst_fold_precision_top10"] = rolling.groupby("model")["precision_top10"].min().round(3)
    summary = summary.sort_values("precision_top10", ascending=False)

    log("[4/7] calibration and cut-offs")
    name = NAMES[FAMILY]
    raw2, y2 = fold_scores["F2: 2016 H2"]["scores"][name], fold_scores["F2: 2016 H2"]["test"][TARGET].values
    raw3, y3 = fold_scores["F3: 2017"]["scores"][name], fold_scores["F3: 2017"]["test"][TARGET].values
    cal_check = fit_platt(raw2, y2)
    cal3 = apply_platt(cal_check, raw3)
    cal2 = apply_platt(cal_check, raw2)
    t_risk2, _ = choose_threshold(cal2, y2, 0.40)
    t_decl2, _ = choose_threshold(cal2, y2, 0.25)
    t_decl2 = min(t_decl2, t_risk2)
    chk = pd.DataFrame({"At risk (>= cut-off)": report(cal3, y3, t_risk2),
                        "Declining or worse": report(cal3, y3, t_decl2)}).T

    raw_pool, y_pool = np.concatenate([raw2, raw3]), np.concatenate([y2, y3])
    calibrator = fit_platt(raw_pool, y_pool)
    cal_pool = apply_platt(calibrator, raw_pool)
    AT_RISK_P, _ = choose_threshold(cal_pool, y_pool, 0.40)
    DECLINING_P, _ = choose_threshold(cal_pool, y_pool, 0.25)
    DECLINING_P = min(DECLINING_P, AT_RISK_P)

    log("[5/7] final models on all labelled data and today's verdict for every coin")
    all_snap = snap.reset_index(drop=True)
    prep = fit_prep(all_snap[FEATURES])
    lo, hi, scaler = prep
    Xall, yall = apply_prep(all_snap[FEATURES], prep), all_snap[TARGET].values
    final_models = []
    if FAMILY in ("rf", "blend"):
        final_models.append(make_model("rf", BEST["rf"]).fit(Xall, yall))
    if FAMILY in ("hgb", "blend"):
        final_models.append(make_model("hgb", BEST["hgb"]).fit(Xall, yall))
    score = lambda X: np.mean([m.predict_proba(X)[:, 1] for m in final_models], axis=0)  # noqa: E731

    Xl = apply_prep(latest[FEATURES], prep)
    lat_p = apply_platt(calibrator, score(Xl))
    latest["zombie_probability"] = lat_p.round(4)
    ref_sorted = np.sort(lat_p)
    latest["risk_score"] = (np.searchsorted(ref_sorted, lat_p, side="right") / len(ref_sorted) * 100).round().astype(int)
    latest["status"] = ["At risk" if (z or p >= AT_RISK_P) else "Declining" if p >= DECLINING_P else "Healthy"
                        for p, z in zip(lat_p, latest["zombie_now"])]

    log("[6/7] neighbours, death patterns, galaxy")
    rf_imp = make_model("rf", BEST["rf"]).fit(Xall, yall)
    imp = pd.Series(rf_imp.feature_importances_, index=FEATURES).sort_values(ascending=False)
    NEIGHBOR_FEATS = list(imp.head(8).index)
    nidx = [FEATURES.index(c) for c in NEIGHBOR_FEATS]
    knn = KNeighborsClassifier(n_neighbors=8).fit(Xall[:, nidx], yall)
    pool = all_snap[["market", "month", TARGET]].copy()

    pidx = [FEATURES.index(c) for c in PATTERN_FEATS]
    zmask = yall == 1
    kmeans = KMeans(n_clusters=3, n_init=10, random_state=0).fit(Xall[zmask][:, pidx])
    z = all_snap[zmask].copy()
    z["cluster"] = kmeans.labels_
    prof = z.groupby("cluster")[PATTERN_FEATS].mean()
    cluster_names = name_clusters(prof)

    pca = PCA(n_components=3, random_state=0).fit(Xall)
    xyz = pca.transform(Xl)
    galaxy = pd.DataFrame({"coin": latest["market"], "x": xyz[:, 0].round(4), "y": xyz[:, 1].round(4),
                           "z": xyz[:, 2].round(4), "status": latest["status"], "risk_score": latest["risk_score"]})

    log("[7/7] saving to " + str(out_dir))
    joblib.dump(final_models, out_dir / "risk_models.pkl")
    joblib.dump(calibrator, out_dir / "calibrator.pkl")
    joblib.dump(scaler, out_dir / "scaler_v3.pkl")
    joblib.dump(knn, out_dir / "knn_v3.pkl")
    joblib.dump(kmeans, out_dir / "kmeans_v3.pkl")
    joblib.dump(pca, out_dir / "pca_v3.pkl")
    np.save(out_dir / "score_reference.npy", ref_sorted)
    cfg = {"features": FEATURES, "clip_low": lo.to_dict(), "clip_high": hi.to_dict(),
           "model_family": FAMILY, "model_params": {k: v for k, v in BEST.items()},
           "at_risk_probability": AT_RISK_P, "declining_probability": DECLINING_P,
           "neighbor_features": NEIGHBOR_FEATS, "pattern_features": PATTERN_FEATS,
           "cluster_names": {str(k): v for k, v in cluster_names.items()},
           "status_rule": "At risk: already zombie or calibrated chance >= at_risk_probability; Declining: >= declining_probability; else Healthy",
           "horizon_months": 6, "zombie_rule": "monthly average volume <= 1% of own running peak for 3 consecutive months",
           "trained_through": str(all_snap["month"].max().date()), "sklearn_version": sklearn.__version__}
    json.dump(cfg, open(out_dir / "config_v3.json", "w"), indent=2, default=str)
    pool.to_csv(out_dir / "neighbor_pool_v3.csv", index=False)
    galaxy.to_csv(out_dir / "galaxy_v3.csv", index=False)
    latest.to_csv(out_dir / "coin_latest_v3.csv", index=False)
    monthly[["market", "month", "vol"]].to_csv(out_dir / "volume_monthly.csv", index=False)
    metrics = {"rolling_tests_average": summary.to_dict(orient="index"),
               "rolling_tests_by_fold": rolling.to_dict(orient="records"),
               "validation_pr_auc": val_scores, "chosen": FAMILY, "best_settings": BEST,
               "calibration_check_on_F3": {"actual_rate": round(float(y3.mean()), 4), "avg_before": round(float(raw3.mean()), 4),
                                           "avg_after": round(float(cal3.mean()), 4)},
               "cutoff_check_on_F3": chk.to_dict(orient="index"),
               "final_cutoffs": {"at_risk": AT_RISK_P, "declining": DECLINING_P},
               "status_counts": latest["status"].value_counts().to_dict(),
               "last_trained": date.today().isoformat()}
    json.dump(metrics, open(out_dir / "metrics_v3.json", "w"), indent=2, default=str)
    import numpy, pandas, joblib as jl
    (out_dir / "requirements_v3.txt").write_text(
        f"numpy=={numpy.__version__}\npandas=={pandas.__version__}\nscikit-learn=={sklearn.__version__}\njoblib=={jl.__version__}\n")

    try:
        charts(out_dir, rolling, summary, tr3, te3, BEST)
    except ImportError:
        log("      matplotlib is not installed: the two chart images were NOT refreshed (pip install matplotlib)")

    log(f"done in {time.time() - t0:.0f} s | statuses {metrics['status_counts']}")
    return metrics, cfg


def charts(out_dir, rolling, summary, tr3, te3, BEST):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.inspection import permutation_importance

    piv = rolling.pivot(index="model", columns="fold", values="precision_top10").loc[summary.index]
    ax = piv.plot(kind="barh", figsize=(9, 4.5), width=0.8)
    ax.set_xlabel("share of the flagged 10% that really became zombies")
    ax.set_title("Precision in the top 10%, by test period")
    ax.invert_yaxis()
    plt.tight_layout()
    plt.savefig(out_dir / "rolling_comparison.png", dpi=150)
    plt.close()

    prep_t = fit_prep(tr3[FEATURES])
    m_t = make_model("rf", BEST["rf"]).fit(apply_prep(tr3[FEATURES], prep_t), tr3[TARGET].values)
    pi = permutation_importance(m_t, apply_prep(te3[FEATURES], prep_t), te3[TARGET].values,
                                scoring="average_precision", n_repeats=5, random_state=0)
    pimp = pd.Series(pi.importances_mean, index=FEATURES).sort_values()
    pimp.plot(kind="barh", figsize=(7, 5), title="Permutation importance (drop in PR-AUC when shuffled)")
    plt.tight_layout()
    plt.savefig(out_dir / "feature_importance_v3.png", dpi=150)
    plt.close()


# ------------------------------------------------------------------ safety checks and promotion
def safety_checks(new, latest_csv, old_metrics_path):
    problems = []

    def f3_rf(m):
        for r in m["rolling_tests_by_fold"]:
            if r["fold"].startswith("F3") and r["model"].startswith("Random forest"):
                return r["precision_top10"]
        return None

    n_new = f3_rf(new)
    try:
        n_old = f3_rf(json.load(open(old_metrics_path)))
    except (OSError, ValueError):
        n_old = None
    if n_new is None:
        problems.append("the 2017 test result for the random forest is missing")
    elif n_old is not None and n_new < n_old - 0.05:
        problems.append(f"2017 precision dropped from {n_old:.3f} to {n_new:.3f}")
    latest = pd.read_csv(latest_csv)
    share = (latest["status"] == "At risk").mean()
    if len(latest) < 500:
        problems.append(f"only {len(latest)} coins have a verdict")
    if not 0.02 <= share <= 0.30:
        problems.append(f"{share:.0%} of coins are 'At risk' (expected 2% to 30%)")
    return problems


def promote(out_dir, models_dir, backup=True):
    out_dir, models_dir = Path(out_dir), Path(models_dir)
    if backup:
        b = ROOT / "models_backup" / datetime.now().strftime("%Y%m%d_%H%M%S")
        b.mkdir(parents=True, exist_ok=True)
        for f in OUTPUT_FILES:
            if (models_dir / f).exists():
                shutil.copy2(models_dir / f, b / f)
    for f in OUTPUT_FILES:
        if (out_dir / f).exists():
            shutil.copy2(out_dir / f, models_dir / f)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Retrain Coin Checkup models (same recipe as notebook 05).")
    ap.add_argument("--prices", default=None, help="cleaned daily price file (default data/processed/prices_clean.csv[.gz])")
    ap.add_argument("--out", default=str(ROOT / "models_v3_candidate"), help="where the new files are written first")
    ap.add_argument("--promote", action="store_true", help="copy the new files into models_v3/ if the safety checks pass")
    ap.add_argument("--no-backup", action="store_true")
    a = ap.parse_args(argv)

    prices = a.prices
    if prices is None:
        for cand in ("prices_clean.csv", "prices_clean.csv.gz"):
            if (ROOT / "data" / "processed" / cand).exists():
                prices = ROOT / "data" / "processed" / cand
                break
    if prices is None or not Path(prices).exists():
        print("Cannot find data/processed/prices_clean.csv (or .csv.gz). Put the processed data in place first.")
        return 1

    metrics, _ = train(prices, a.out)
    problems = safety_checks(metrics, Path(a.out) / "coin_latest_v3.csv", MODELS / "metrics_v3.json")
    if problems:
        print("SAFETY CHECKS FAILED, models_v3/ was not changed:\n  - " + "\n  - ".join(problems))
        log_job("retrain", False, "safety checks failed: " + "; ".join(problems))
        return 2
    print("safety checks passed")
    if a.promote:
        promote(a.out, MODELS, backup=not a.no_backup)
        log_job("retrain", True, f"promoted new models, trained through {json.load(open(Path(a.out) / 'config_v3.json'))['trained_through']}, "
                                 f"statuses {metrics['status_counts']}")
        print(f"promoted into {MODELS}. Restart the API (or call POST /admin/reload) to use them.")
    else:
        log_job("retrain", True, "trained a candidate (not promoted)")
        print(f"candidate saved in {a.out}. Add --promote to replace models_v3/.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
