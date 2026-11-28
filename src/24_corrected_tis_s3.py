#!/usr/bin/env python3
"""Recompute RC and a panel-aware TIS for one month per year from S3.

The legacy TIS detector hard-codes the ten 2011 websites and requires five
high-correlation sites. After the FCC changed its website panel, fewer than
five old sites survive, so TIS is forced to zero. This script keeps the RC
definition unchanged but scores TIS against each unit's available site panel:
at least five sites with >=30 paired observations, and at least half of those
sites showing r > 0.6. For 10 sites this reproduces the paper's 5-of-10 rule.

Usage:
  python3 src/24_corrected_tis_s3.py [YEAR ...]
  (no args = validated 2011-2022 plus raw 2023-06)
"""
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

import boto3
import numpy as np
import pandas as pd
from botocore.config import Config

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(BASE_DIR, ".env")
SRC_DIR = os.path.join(BASE_DIR, "src")
BUCKET = "mba-data"
FCC_PREFIX = "fcc-mba"
OUT_DIR = os.path.join(BASE_DIR, "output", "corrected_tis")
PER_UNIT_DIR = os.path.join(OUT_DIR, "per_unit")
SUMMARY_CSV = os.path.join(OUT_DIR, "monthly_corrected.csv")
PANEL_CSV = os.path.join(OUT_DIR, "site_panels.csv")

TIS_R_THRESH = 0.6
TIS_MIN_SERIES = 30
TIS_MIN_SITES = 5
TIS_FIXED_WEBSITES = {
    "cnn.com", "youtube.com", "msn.com", "amazon.com", "yahoo.com",
    "ebay.com", "wikipedia.org", "facebook.com", "google.com", "netflix.com",
}
TECH_MAP = {"uverse": "dsl", "ipbb": "dsl"}
KEEP_TECH = ["cable", "dsl", "fiber"]

VALIDATED = {
    2011: {"coll": 2011, "month": 3, "month_dir": "validated-march",
           "tarball": "validated-march-data-2011.tar.gz",
           "profile": "unit_metadata.csv", "engine": None},
    2012: {"coll": 2012, "month": 4, "month_dir": "april",
           "tarball": "data-validated--2012-apr.tar.gz",
           "profile": "FCC_UnitProfile_Sept12.xls", "engine": "xlrd"},
    2013: {"coll": 2012, "month": 9, "month_dir": "sept",
           "tarball": "data-validated-2012-sept.tar.gz",
           "profile": "FCC_UnitProfile_Sept12.xls", "engine": "xlrd"},
    2014: {"coll": 2013, "month": 9, "month_dir": "sept",
           "tarball": "data-validated-2013-sept.tar.gz",
           "profile": "FCC_Unit_Profile_20140207.xlsx", "engine": "openpyxl"},
    2015: {"coll": 2014, "month": 9, "month_dir": "sept",
           "tarball": "data-validated-2014-sept.tar.gz",
           "profile": "FCC_UnitProfile_Sept14.xls", "engine": "openpyxl"},
    2016: {"coll": 2015, "month": 9, "month_dir": "sept",
           "tarball": "validated-data-sept2015.tar.gz",
           "profile": "Unit-Profile-sept2015.xlsx", "engine": "openpyxl"},
    2017: {"coll": 2016, "month": 9, "month_dir": "sept",
           "tarball": "validated-data-sept2016.tar.gz",
           "profile": "Unit-Profile-sept2016.xlsx", "engine": "openpyxl"},
    2018: {"coll": 2017, "month": 9, "month_dir": "sept",
           "tarball": "validated-data-sept2017.tar.gz",
           "profile": "Unit-Profile-sept2017.xlsx", "engine": "openpyxl"},
    2019: {"coll": 2018, "month": 9, "month_dir": "sept",
           "tarball": "validated-data-sept2018.tar.gz",
           "profile": "Unit-Profile-sept2018.xlsx", "engine": "openpyxl"},
    2020: {"coll": 2019, "month": 9, "month_dir": "sept",
           "tarball": "validated-data-sept2019.tar.gz",
           "profile": "Unit-Profile-sept2019.xlsx", "engine": "openpyxl"},
    2021: {"coll": 2020, "month": 9, "month_dir": "sept",
           "tarball": "validated-data-sept2020.tar.gz",
           "profile": "unit-profile-sept2020.xlsx", "engine": "openpyxl"},
    2022: {"coll": 2021, "month": 9, "month_dir": "sept",
           "tarball": "validated-data-sept2021.tar.gz",
           "profile": "unit-profile-sept2021.xlsx", "engine": "openpyxl"},
}

RAW_2023 = {"year": 2023, "month": 6, "filename": "data-raw-2023-jun.tar.gz",
            "key": "fcc-mba/2023/raw/data-raw-2023-jun.tar.gz",
            "profile": "fcc-mba/2022/profile/unit-profile-sept2022.xlsx",
            "engine": "openpyxl"}


def load_env():
    env = {}
    with open(ENV_PATH) as fh:
        for line in fh:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k] = v
    return env


def s3_client(env):
    endpoint = (env.get("AWS_ENDPOINT_URL") or env.get("S3_ENDPOINT_URL")
                or env.get("AWS_ENDPOINT_URL_S3"))
    return boto3.client(
        "s3",
        aws_access_key_id=env["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=env["AWS_SECRET_ACCESS_KEY"],
        endpoint_url=endpoint,
        config=Config(signature_version="s3v4"),
    )


def extract_tcp_web(tarpath, raw_dir):
    found = {}
    with tarfile.open(tarpath, "r:gz") as tar:
        for m in tar:
            base = os.path.basename(m.name)
            if not base.endswith(".csv"):
                continue
            if base.startswith("curr_httpgetmt") and "httpgetmt6" not in base:
                found.setdefault("tcp", m.name)
            elif base.startswith("curr_webget") and "webget6" not in base:
                found.setdefault("web", m.name)
    missing = [k for k in ("tcp", "web") if k not in found]
    if missing:
        raise FileNotFoundError(f"missing in tarball: {missing}")

    os.makedirs(raw_dir, exist_ok=True)
    for kind, target in [("tcp", "curr_httpgetmt.csv"), ("web", "curr_webget.csv")]:
        out = os.path.join(raw_dir, target)
        with tarfile.open(tarpath, "r:gz") as tar:
            src = tar.extractfile(found[kind])
            kept = False
            with open(out, "wb") as dst:
                for line in src:
                    if line.startswith(b"unit_id,"):
                        if kept:
                            continue
                        kept = True
                    dst.write(line)
        print(f"  extracted {found[kind]} -> {out} ({os.path.getsize(out):,} bytes)")


def prepare_profile(s3, profile_key, profile_engine, raw_dir):
    if profile_engine is None:
        dst = os.path.join(raw_dir, "unit_metadata.csv")
        s3.download_file(BUCKET, profile_key, dst)
        return "unit_metadata.csv"
    tmp = os.path.join(tempfile.gettempdir(), os.path.basename(profile_key))
    s3.download_file(BUCKET, profile_key, tmp)
    try:
        df = pd.read_excel(tmp, engine=profile_engine)
    except Exception:
        df = None
        for alt in ("xlrd", "openpyxl", "calamine"):
            if alt == profile_engine:
                continue
            try:
                df = pd.read_excel(tmp, engine=alt)
                break
            except Exception:
                continue
        if df is None:
            raise RuntimeError(f"could not read profile {profile_key}")
    os.remove(tmp)
    os.makedirs(raw_dir, exist_ok=True)
    out = os.path.join(raw_dir, "unit_profile.csv")
    df.to_csv(out, index=False)
    print(f"  staged profile {os.path.basename(profile_key)} -> {out} ({len(df)} rows)")
    return "unit_profile.csv"


def run_step(step, env, logf):
    proc = subprocess.run([sys.executable, os.path.join(SRC_DIR, step)],
                          env=env, capture_output=True, text=True)
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-6:]
    for line in tail:
        print(f"    {line}")
    logf.write(proc.stdout + proc.stderr)
    logf.flush()
    if proc.returncode != 0:
        raise RuntimeError(f"{step} failed (rc={proc.returncode})")


def pearson_r(x, y):
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    x = x - x.mean()
    y = y - y.mean()
    denom = np.sqrt((x @ x) * (y @ y))
    if denom <= 0:
        return np.nan
    return float((x @ y) / denom)


def partial_corr(tp, inv, hour):
    H = pd.get_dummies(hour).to_numpy(float)
    if H.shape[1] < 2:
        return np.nan
    H = H - H.mean(axis=0)
    rx = tp - H @ np.linalg.lstsq(H, tp, rcond=None)[0]
    ry = inv - H @ np.linalg.lstsq(H, inv, rcond=None)[0]
    return pearson_r(rx, ry)


def score_units(aligned, meta, rc):
    aligned = aligned[aligned["load_time_ms"] > 0]
    site_rows = []
    for (uid, url), sd in aligned.groupby(["unit_id", "url"], sort=False, observed=True):
        if len(sd) < TIS_MIN_SERIES:
            continue
        tp = sd["throughput_mbps"].to_numpy(float)
        inv = (1.0 / sd["load_time_ms"].to_numpy(float))
        if np.unique(tp).size < 2 or np.unique(inv).size < 2:
            continue
        hour = sd["dtime"].dt.hour.to_numpy(int)
        site_rows.append({
            "unit_id": uid, "url": str(url), "n": len(sd),
            "r": pearson_r(tp, inv), "r_hour": partial_corr(tp, inv, hour),
        })

    sites = pd.DataFrame(site_rows, columns=["unit_id", "url", "n", "r", "r_hour"])
    units = pd.DataFrame({"unit_id": aligned["unit_id"].unique()})
    if len(sites):
        sites["high"] = sites["r"] > TIS_R_THRESH
        sites["high_hour"] = sites["r_hour"] > TIS_R_THRESH
        sites["fixed"] = sites["url"].isin(TIS_FIXED_WEBSITES)
        agg = sites.groupby("unit_id").agg(
            n_sites=("url", "size"),
            high_count=("high", "sum"),
            high_count_hour_adj=("high_hour", "sum"),
            mean_r=("r", "mean"),
        ).reset_index()
        fixed = (sites[sites["fixed"]].groupby("unit_id")
                 .agg(n_sites_fixed=("url", "size"),
                      high_count_fixed=("high", "sum")).reset_index())
        panel = (sites.groupby("url")
                 .agg(n_pairs=("n", "sum"), n_units=("unit_id", "nunique"))
                 .reset_index())
    else:
        agg = pd.DataFrame(columns=["unit_id", "n_sites", "high_count",
                                    "high_count_hour_adj", "mean_r"])
        fixed = pd.DataFrame(columns=["unit_id", "n_sites_fixed", "high_count_fixed"])
        panel = pd.DataFrame(columns=["url", "n_pairs", "n_units"])

    df = (units.merge(agg, on="unit_id", how="left")
          .merge(fixed, on="unit_id", how="left"))
    for col in ("n_sites", "high_count", "high_count_hour_adj",
                "n_sites_fixed", "high_count_fixed"):
        df[col] = df[col].fillna(0).astype(int)
    df["mean_r"] = df["mean_r"].astype(float)
    df["threshold"] = np.ceil(0.5 * df["n_sites"]).astype(int)
    df["tis_evaluable"] = df["n_sites"] >= TIS_MIN_SITES
    df["tis"] = df["tis_evaluable"] & (df["high_count"] >= df["threshold"])
    df["tis_hour_adj"] = df["tis_evaluable"] & (df["high_count_hour_adj"] >= df["threshold"])
    df["tis_fixed"] = df["high_count_fixed"] >= 5

    meta = meta[["unit_id", "isp", "technology", "speed_tier"]].drop_duplicates("unit_id")
    rc = rc[["unit_id", "rc", "rc_fraction"]].drop_duplicates("unit_id")
    df = df.merge(meta, on="unit_id", how="left").merge(rc, on="unit_id", how="left")
    df["rc"] = df["rc"].fillna(False).astype(bool)
    return df, panel

def site_panel(aligned, year, month):
    panel = (aligned[aligned["load_time_ms"] > 0]
             .assign(url=lambda d: d["url"].astype(str))
             .groupby("url")
             .agg(n_pairs=("unit_id", "size"), n_units=("unit_id", "nunique"))
             .reset_index())
    panel["year"] = year
    panel["month"] = month
    return panel


def summarize(df, year, month, dataset):
    df = df.copy()
    df["tech_norm"] = (df["technology"].astype(str).str.strip().str.lower()
                       .map(TECH_MAP).fillna(df["technology"].astype(str).str.strip().str.lower()))
    rows = []
    groups = {"overall": df}
    for tech in KEEP_TECH:
        groups[tech] = df[df["tech_norm"] == tech]
    for tech, sub in groups.items():
        ev = sub[sub["tis_evaluable"]]
        n = len(sub)
        n_ev = len(ev)
        n_rc = int(sub["rc"].sum())
        n_tis = int(ev["tis"].sum())
        n_tis_fixed = int(sub["tis_fixed"].sum())
        n_tis_hour = int(ev["tis_hour_adj"].sum())
        n_both = int((ev["rc"] & ev["tis"]).sum())
        rows.append({
            "data_year": year, "data_month": month, "dataset": dataset,
            "technology": tech, "n_units": n, "n_tis_evaluable": n_ev,
            "rc": n_rc, "tis": n_tis, "tis_fixed": n_tis_fixed,
            "tis_hour_adj": n_tis_hour, "both": n_both,
            "rc_pct": round(100 * n_rc / n, 3) if n else 0.0,
            "tis_pct": round(100 * n_tis / n_ev, 3) if n_ev else 0.0,
            "tis_fixed_pct": round(100 * n_tis_fixed / n, 3) if n else 0.0,
            "tis_hour_adj_pct": round(100 * n_tis_hour / n_ev, 3) if n_ev else 0.0,
            "both_pct": round(100 * n_both / n_ev, 3) if n_ev else 0.0,
            "both_of_rc_pct": round(100 * n_both / n_rc, 3) if n_rc else 0.0,
            "mean_n_sites": round(float(ev["n_sites"].mean()), 2) if n_ev else 0.0,
            "mean_high_count": round(float(ev["high_count"].mean()), 3) if n_ev else 0.0,
        })
    return rows


def append_rows(rows, path, keys):
    new = pd.DataFrame(rows)
    if os.path.isfile(path):
        old = pd.read_csv(path)
        old = old[~old.set_index(keys).index.isin(new.set_index(keys).index)]
        new = pd.concat([old, new], ignore_index=True)
    new = new.sort_values(keys).reset_index(drop=True)
    new.to_csv(path, index=False)


def process_validated(year, s3, logf):
    info = VALIDATED[year]
    month = info["month"]
    raw_dir = os.path.join(BASE_DIR, "data", "raw", str(year), info["month_dir"])
    proc_dir = os.path.join(BASE_DIR, "data", "processed", str(year))
    tarpath = os.path.join(tempfile.gettempdir(), info["tarball"])
    tarball_key = f"{FCC_PREFIX}/{info['coll']}/validated/{info['tarball']}"
    profile_key = f"{FCC_PREFIX}/{info['coll']}/profile/{info['profile']}"
    try:
        os.makedirs(raw_dir, exist_ok=True)
        os.makedirs(proc_dir, exist_ok=True)
        print(f"=== {year}-{month:02d} validated ===")
        print(f"  downloading {tarball_key}")
        s3.download_file(BUCKET, tarball_key, tarpath)
        extract_tcp_web(tarpath, raw_dir)
        os.remove(tarpath)
        override = prepare_profile(s3, profile_key, info["engine"], raw_dir)

        env = {**os.environ, "YEAR": str(year), "DATASET": "validated",
               "META_SOURCE_OVERRIDE": override, "SKIP_PLAN_CHANGE_FILTER": "0"}
        run_step("02_load_and_filter.py", env, logf)
        for f in ("curr_httpgetmt.csv", "curr_webget.csv"):
            p = os.path.join(raw_dir, f)
            if os.path.isfile(p):
                os.remove(p)
        run_step("03_detect_speed_tier.py", env, logf)
        run_step("04_align_time_series.py", env, logf)
        for f in ("tcp.parquet", "web.parquet"):
            p = os.path.join(proc_dir, f)
            if os.path.isfile(p):
                os.remove(p)
        run_step("05_compute_rc.py", env, logf)
        return finish_year(year, month, "validated", proc_dir)
    finally:
        shutil.rmtree(raw_dir, ignore_errors=True)
        shutil.rmtree(proc_dir, ignore_errors=True)
        if os.path.isfile(tarpath):
            os.remove(tarpath)
        print("  cleaned local data")


def process_raw_2023(s3, logf):
    year, month = RAW_2023["year"], RAW_2023["month"]
    raw_dir = os.path.join(BASE_DIR, "data", "raw", f"raw-{year}-{month:02d}")
    proc_dir = os.path.join(BASE_DIR, "data", "processed", f"raw-{year}-{month:02d}")
    raw_bk = os.path.join(BASE_DIR, "data", "raw_bk", f"raw-{year}-{month:02d}")
    tarpath = os.path.join(raw_bk, RAW_2023["filename"])
    try:
        os.makedirs(raw_bk, exist_ok=True)
        os.makedirs(raw_dir, exist_ok=True)
        os.makedirs(proc_dir, exist_ok=True)
        print(f"=== {year}-{month:02d} raw ===")
        print(f"  downloading {RAW_2023['key']}")
        s3.download_file(BUCKET, RAW_2023["key"], tarpath)
        override = prepare_profile(s3, RAW_2023["profile"], RAW_2023["engine"], raw_dir)

        env = {**os.environ, "YEAR": str(year), "MONTH": str(month), "DATASET": "raw",
               "META_SOURCE_OVERRIDE": override, "SKIP_PLAN_CHANGE_FILTER": "0"}
        run_step("01b_load_raw.py", env, logf)
        run_step("02_raw_meta.py", env, logf)
        run_step("03_detect_speed_tier.py", env, logf)
        run_step("04_align_time_series.py", env, logf)
        for f in ("tcp.parquet", "web.parquet"):
            p = os.path.join(proc_dir, f)
            if os.path.isfile(p):
                os.remove(p)
        run_step("05_compute_rc.py", env, logf)
        return finish_year(year, month, "raw", proc_dir)
    finally:
        shutil.rmtree(raw_dir, ignore_errors=True)
        shutil.rmtree(proc_dir, ignore_errors=True)
        shutil.rmtree(raw_bk, ignore_errors=True)
        if os.path.isfile(tarpath):
            os.remove(tarpath)
        print("  cleaned local data")


def finish_year(year, month, dataset, proc_dir):
    aligned = pd.read_parquet(os.path.join(proc_dir, "aligned.parquet"),
                              columns=["unit_id", "dtime", "url", "load_time_ms",
                                       "throughput_mbps"])
    meta = pd.read_parquet(os.path.join(proc_dir, "meta_valid.parquet"))
    rc = pd.read_parquet(os.path.join(proc_dir, "rc.parquet"))
    print(f"  aligned pairs: {len(aligned):,}; units: {aligned['unit_id'].nunique():,}")

    per_unit, panel = score_units(aligned, meta, rc)
    per_unit.insert(0, "data_year", year)
    per_unit.insert(1, "data_month", month)
    per_unit.insert(2, "dataset", dataset)
    out = os.path.join(PER_UNIT_DIR, f"{dataset}_{year}_{month:02d}.parquet")
    per_unit.to_parquet(out, index=False)
    print(f"  wrote {out}: {len(per_unit):,} units")

    panel.insert(0, "year", year)
    panel.insert(1, "month", month)
    panel.insert(0, "dataset", dataset)
    append_rows(panel.to_dict("records"), PANEL_CSV,
                ["dataset", "year", "month", "url"])

    rows = summarize(per_unit, year, month, dataset)
    append_rows(rows, SUMMARY_CSV,
                ["data_year", "data_month", "dataset", "technology"])
    for r in rows:
        print(f"  {r['technology']:>8}: n={r['n_units']} ev={r['n_tis_evaluable']} "
              f"rc={r['rc']} tis={r['tis']} fixed={r['tis_fixed']} "
              f"hour_adj={r['tis_hour_adj']}")
    return True


def main():
    args = [int(a) for a in sys.argv[1:]]
    years = args or sorted(VALIDATED) + [2023]
    os.makedirs(PER_UNIT_DIR, exist_ok=True)
    env = load_env()
    s3 = s3_client(env)
    ok = fail = 0
    for year in years:
        logpath = os.path.join(BASE_DIR, "data", "logs", f"corrected_tis_{year}.log")
        os.makedirs(os.path.dirname(logpath), exist_ok=True)
        with open(logpath, "a") as logf:
            logf.write(f"\n=== {year} start {pd.Timestamp.now()} ===\n")
            try:
                if year == 2023:
                    done = process_raw_2023(s3, logf)
                elif year in VALIDATED:
                    done = process_validated(year, s3, logf)
                else:
                    print(f"SKIP unknown year {year}")
                    continue
                if done:
                    ok += 1
                logf.write(f"=== {year} done {pd.Timestamp.now()} ===\n")
            except Exception as e:
                fail += 1
                print(f"  ERROR {year}: {e}")
                logf.write(f"=== {year} FAILED: {e}\n")
    print(f"\nDone: {ok} OK, {fail} failed.")


if __name__ == "__main__":
    main()
