"""年ごとの選定銘柄（B 段通過＝(i) 版のポートフォリオ構成銘柄）の再現と、直近時点の該当銘柄（Issue #66）。

事前登録の凍結コード（prereg_a_stage / prereg_price_coverage / prereg_simulation）は変更せず、その関数を呼ぶ。
定義・注意の正本は docs/picks-us.md。後からの再現であり、事前登録の検証とは別の追加データ。

使い方（--cache-root は既定 .cache/picks66。事前登録のキャッシュ .cache/prereg などは触らない）:
  uv run --with numpy python3 scripts/build_picks_us.py fetch-fin      # SEC FSDS と full-index
  uv run --with numpy python3 scripts/build_picks_us.py fetch-market   # ティッカー表・社名・EPS・日足
  uv run --with numpy python3 scripts/build_picks_us.py fetch-recent   # FSDS 公開後に提出された 10-K（直近時点用）
  uv run --with numpy python3 scripts/build_picks_us.py compute        # ネットワーク無し
取得は取得済みのファイルを上書きしない。403 が返ったら再試行せず中止する。
株価と銘柄別リターンは data/ に書かない（銘柄別リターンは --cache-root の内部確認用ファイルだけ）。
"""
import argparse
import csv
import json
import os
import statistics
import subprocess
import sys
import time
from datetime import date, timedelta

import prereg_a_stage as pas
import prereg_price_coverage as pc
import prereg_simulation as psim

ROOT = pas.ROOT
DATA = os.path.join(ROOT, "data")
DEFAULT_CACHE_ROOT = os.path.join(ROOT, ".cache", "picks66")
PREREG_COHORTS = os.path.join(DATA, "prereg_simulation_cohorts.csv")
YEARS = list(range(2011, 2027))
PREREG_YEARS = set(pas.COHORT_YEARS)
LAST_FSDS = (2026, 3)
DEFAULT_AS_OF = "2026-12-08"        # 取得時点で終わっていた直近の米国の取引日
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json"
RECENT_MIN_ASSETS = 1_000_000_000   # 直近の追加取得の対象（過去の総資産の最大がこれ以上の CIK。母集団の下限は 20 億ドル）
RETURN_TOL = 0.0005                 # port_return の一致とみなす差（0.05 ポイント）

PICK_FIELDS = [
    "kind", "cohort_year", "as_of", "formation_date", "in_prereg_test", "ticker", "cik", "company_name",
    "ref_fy_end", "financial_debt_rule_skipped",
    "roe", "roe_quantile", "roe_median_pop",
    "debt_to_equity", "debt_to_equity_median", "debt_tag",
    "ni_years", "ni_loss_years", "ni_cv", "ni_cv_median",
    "per", "per_median", "n_population",
]
HISTORY_FIELDS = ["kind", "cohort_year", "as_of", "cik", "ticker", "fy_end", "net_income_usd", "equity_usd",
                  "debt_usd", "roe", "debt_to_equity"]
PER_FIELDS = ["cik", "ticker", "kind", "cohort_year", "formation_date", "per", "per_median", "selected"]
COVERAGE_FIELDS = [
    "kind", "cohort_year", "as_of", "formation_date", "n_population", "n_population_with_ticker", "n_pool",
    "n_a_pass", "n_a_priced", "n_unjudged", "unjudged_rate", "n_a_no_ticker", "n_a_not_fetched",
    "n_a_series_fail", "n_a_check_fail", "n_debt_missing_fail", "debt_missing_share",
    "n_tickered_no_submissions", "n_tickered_no_eps", "n_picks",
]
CHECK_FIELDS = ["cohort_year", "window_years", "n_portfolio_prereg", "n_portfolio_repro", "n_match",
                "port_return_prereg", "port_return_repro", "return_diff", "return_match",
                "n_population_prereg", "n_population_repro", "n_a_pass_prereg", "n_a_pass_repro",
                "n_pool_prereg", "n_pool_repro", "per_median_prereg", "per_median_repro"]


# ---------- 純粋関数 ----------

def month_end_round(d):
    """FSDS の ddate と同じく、日付を最も近い月末に丸める（15 日以前は前月末）。"""
    if d.day <= 15:
        return d.replace(day=1) - timedelta(days=1)
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def companyfacts_records(facts, after, upto):
    """companyfacts の応答から、提出日が (after, upto] の 10-K 系の値を pas の records 形式にする。
    通期の純利益は期間 330〜400 日を qtrs=4、時点の値は qtrs=0。期末は FSDS に合わせて月末に丸める。"""
    out = []
    gaap = ((facts or {}).get("facts") or {}).get("us-gaap") or {}
    for tag in sorted(pas.KEEP_TAGS):
        for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []:
            if f.get("form") not in pas.FORMS:
                continue
            try:
                filed, end = date.fromisoformat(f["filed"]), date.fromisoformat(f["end"])
                start = date.fromisoformat(f["start"]) if f.get("start") else None
            except (KeyError, ValueError, TypeError):
                continue
            if not (after < filed <= upto) or f.get("val") is None:
                continue
            if pas.NUM_QTRS[tag] == "4":
                if start is None or not 330 <= (end - start).days <= 400:
                    continue
            elif start is not None:
                continue
            out.append((pas.to_int(filed), f.get("accn", ""), tag, pas.to_int(month_end_round(end)),
                        pas.NUM_QTRS[tag], float(f["val"])))
    return sorted(out)


def latest_context(index_series, as_of):
    """直近時点の ctx。価格の日付は as_of 以前で最後の取引日。評価窓はまだ無い。"""
    i = pc.last_bar_index(index_series["dates"], as_of)
    return {"year": as_of.year, "F_fin": as_of, "F_eff": index_series["dates"][i], "buy_idx": None,
            "E": {h: pas.add_months(as_of, 12 * h) for h in psim.HORIZONS},
            "reached": {h: False for h in psim.HORIZONS}, "a_ret": {h: None for h in psim.HORIZONS}}


def b_stage(pop, a_pass, results):
    """prereg_simulation.simulate_cohort の B 段と同じ式。戻り値 (PER の中央値, B 段通過の CIK 昇順)。"""
    pool = sorted(c for c in pop if c in results and results[c]["priced"])
    per_med = psim.median_fraction([results[c]["per"] for c in pool if results[c]["per"] is not None])
    b = [c for c in sorted(a_pass)
         if c in results and results[c]["priced"] and results[c]["per"] is not None
         and per_med is not None and results[c]["per"] <= per_med]
    return per_med, b


def pick_metrics(snaps, res, cik):
    """A 段の判定に使った値と分布の中央値・分位（pas.a_stage と同じ式）。res のキーが母集団。"""
    pop = {c: snaps[c] for c in res}
    roe_sorted = sorted(pas.winsorize(s["ni"] / s["equity"]) for s in pop.values())
    n = len(roe_sorted)
    ratios = [s["debt"] / s["equity"] for c, s in pop.items() if not res[c]["fin"] and s["debt"] is not None]
    cvs = [v for v in (pas.ni_cv(s["hist"]) for s in pop.values()) if v is not None]
    s = pop[cik]
    return {
        "ref_fy_end": s["end"].isoformat(),
        "financial_debt_rule_skipped": int(res[cik]["fin"]),
        "roe": s["ni"] / s["equity"],
        "roe_quantile": pas.midrank_T(roe_sorted, pas.winsorize(s["ni"] / s["equity"])) / (2 * n),
        "roe_median_pop": statistics.median(roe_sorted),
        "debt_to_equity": "" if s["debt"] is None else s["debt"] / s["equity"],
        "debt_to_equity_median": statistics.median(ratios) if ratios else "",
        "debt_tag": s["debt_tag"] or "",
        "ni_years": len(s["hist"]),
        "ni_loss_years": sum(1 for x in s["hist"] if x < 0),
        "ni_cv": pas.ni_cv(s["hist"]),
        "ni_cv_median": statistics.median(cvs),
        "n_population": len(pop),
    }


def history_rows(records, F):
    """判定の窓（直近 5 期）の推移。形成日までに提出された値だけを使う。"""
    vals = pas.resolve(records, pas.to_int(F))
    ni = pas.pick_ni(vals)
    if not ni:
        return []
    last = pas.int_to_date(max(ni))
    out = []
    for e in sorted(ni):
        if (last - pas.int_to_date(e)).days > pas.HIST_DAYS:
            continue
        eq, _ = pas.pick_instant(vals, pas.EQ_TAGS, e)
        debt, _ = pas.pick_debt(vals, e)
        ok = eq is not None and eq > 0
        out.append({"fy_end": pas.int_to_date(e).isoformat(), "net_income_usd": int(ni[e]),
                    "equity_usd": "" if eq is None else int(eq), "debt_usd": "" if debt is None else int(debt),
                    "roe": ni[e] / eq if ok else "",
                    "debt_to_equity": debt / eq if ok and debt is not None else ""})
    return out


def check_rows(sim_rows, prereg_rows):
    """再現の (i) 版の行と、事前登録の結果 CSV の (i) 版 ok 行の突き合わせ。"""
    mine = {(r["cohort_year"], r["window_years"]): r for r in sim_rows if r["version"] == "i"}
    out = []
    for p in prereg_rows:
        if p["version"] != "i" or p["status"] != "ok":
            continue
        key = (int(p["cohort_year"]), int(p["window_years"]))
        m = mine.get(key, {})
        got_n = m.get("n_portfolio", "")
        got_r = m.get("port_return")
        diff = "" if got_r is None else got_r - float(p["port_return"])
        out.append({"cohort_year": key[0], "window_years": key[1],
                    "n_portfolio_prereg": int(p["n_portfolio"]), "n_portfolio_repro": got_n,
                    "n_match": int(got_n == int(p["n_portfolio"])),
                    "port_return_prereg": float(p["port_return"]),
                    "port_return_repro": "" if got_r is None else got_r, "return_diff": diff,
                    "return_match": int(diff != "" and abs(diff) <= RETURN_TOL),
                    "n_population_prereg": int(p["n_population"]), "n_population_repro": m.get("n_population", ""),
                    "n_a_pass_prereg": int(p["n_a_pass"]), "n_a_pass_repro": m.get("n_a_pass", ""),
                    "n_pool_prereg": int(p["n_pool"]), "n_pool_repro": m.get("n_pool", ""),
                    "per_median_prereg": float(p["per_median"]), "per_median_repro": m.get("per_median", "")})
    return out


def fmt(v, key=""):
    from fractions import Fraction
    if isinstance(v, Fraction):
        v = float(v)
    if isinstance(v, float):
        if key in ("per", "per_median"):
            return "%.2f" % v
        if key.startswith(("port_return", "return_diff", "per_median_")):
            return "%.8f" % v
        return "%.4f" % v
    return "" if v is None else v


# ---------- 副作用 ----------

def dirs(root):
    return {k: os.path.join(root, k) for k in ("prereg", "pricecov", "prices", "recent")}


def sec_download(url, dest):
    """SEC から 1 件取得。200 なら dest に置いて True、404 は False。403 は直ちに中止。429・5xx は待って 3 回まで。"""
    for k in range(3):
        time.sleep(pc.SEC_SLEEP)
        part = dest + ".part"
        r = subprocess.run(["curl", "-sS", "--max-time", "600", "-A", pas.UA, "-o", part, "-w", "%{http_code}", url],
                           capture_output=True, text=True)
        code = r.stdout.strip()
        if code == "403":
            raise SystemExit("SEC が 403 を返した。再試行せず中止: " + url)
        if r.returncode == 0 and code == "200":
            os.replace(part, dest)
            return True
        if os.path.exists(part):
            os.remove(part)
        if code == "404":
            return False
        time.sleep(10 * (k + 1))
    print("FAILED", url, code, flush=True)
    return False


def sec_json(url, path):
    if os.path.exists(path):
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".dl"
    if sec_download(url, tmp):
        with open(tmp, encoding="utf-8") as f:
            pc.save_json(path, json.load(f))
        os.remove(tmp)


def stamp(root, key, value):
    p = os.path.join(root, "meta.json")
    m = pc.load_json(p) or {}
    m.setdefault(key, value)
    pc.save_json(p, m)


def write_tsv(path, rows):
    with open(path + ".part", "w", encoding="utf-8") as f:
        for r in rows:
            f.write("\t".join(r) + "\n")
    os.replace(path + ".part", path)


def fetch_fin(root):
    cache = dirs(root)["prereg"]
    tmp = os.path.join(cache, "tmp")
    os.makedirs(tmp, exist_ok=True)
    stamp(root, "fin_fetched", date.today().isoformat())
    for y, q in pas.quarters(pas.FIRST_QUARTER, (LAST_FSDS[0], 4)):
        name = "%dq%d" % (y, q)
        num_p = os.path.join(cache, "num_%s.tsv" % name)
        if (y, q) <= LAST_FSDS and not os.path.exists(num_p):
            z = os.path.join(tmp, name + ".zip")
            if not sec_download(pas.FSDS_URL % name, z):
                raise SystemExit("FSDS が取れない: " + name)
            subs, rows = pas.filter_fsds_zip(z)
            write_tsv(os.path.join(cache, "sub_%s.tsv" % name), [(a,) + v for a, v in sorted(subs.items())])
            write_tsv(num_p, rows)
            os.remove(z)
            print(name, "sub", len(subs), "num", len(rows), flush=True)
        idx_p = os.path.join(cache, "fullindex_%s.tsv" % name)
        if not os.path.exists(idx_p):
            g = os.path.join(tmp, "form_%s.gz" % name)
            if sec_download(pas.FULLINDEX_URL % (y, q), g):
                write_tsv(idx_p, pas.filter_fullindex(g))
                os.remove(g)


def targets(as_of):
    """[(kind, cohort_year|"", F)]"""
    return [("april", y, pas.formation_date(y)) for y in YEARS] + [("latest", "", as_of)]


def snapshots(records, subs_by_cik, F):
    snaps = {}
    for cik, recs in records.items():
        s = pas.company_snapshot(recs, F, subs_by_cik.get(cik, []))
        if s is not None:
            snaps[cik] = s
    row, res = pas.a_stage(snaps)
    return snaps, row, res


def merge_recent(records, root, as_of):
    """直近時点用に、FSDS の後に提出された値を足した records の写し。"""
    after = date(LAST_FSDS[0], 3 * LAST_FSDS[1], 30)
    d = dirs(root)["recent"]
    out = dict(records)
    n = 0
    for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not fn.endswith(".json"):
            continue
        cik = int(fn[3:13])
        add = companyfacts_records(pc.load_json(os.path.join(d, fn)), after, as_of)
        if add:
            out[cik] = sorted(records.get(cik, []) + add)
            n += 1
    return out, n


def load_fin(root, as_of):
    records, subs_by_cik, _fi = pas.load_cache(dirs(root)["prereg"])
    latest, n_recent = merge_recent(records, root, as_of)
    return records, latest, subs_by_cik, n_recent


def fetch_market(root, as_of):
    d = dirs(root)
    if not os.path.exists(os.path.join(d["pricecov"], "tickers.json")):
        tmp = os.path.join(root, "tickers.dl")
        if not sec_download(pc.TICKERS_URL, tmp):
            raise SystemExit("ティッカー表が取れない")
        with open(tmp, encoding="utf-8") as f:
            pc.save_json(os.path.join(d["pricecov"], "tickers.json"), json.load(f))
        os.remove(tmp)
    stamp(root, "market_fetched", date.today().isoformat())
    ticker_map = pc.load_ticker_map(d["pricecov"])
    records, latest, subs_by_cik, _n = load_fin(root, as_of)
    ciks = set()
    for kind, _y, F in targets(as_of):
        _s, _row, res = snapshots(latest if kind == "latest" else records, subs_by_cik, F)
        ciks |= set(res)
    ciks = sorted(c for c in ciks if c in ticker_map)
    tickers = [psim.INDEX_TICKER] + sorted({pc.choose_ticker(ticker_map[c]["tickers"]) for c in ciks})
    print("universe CIKs", len(ciks), "tickers", len(tickers), flush=True)
    os.makedirs(d["prices"], exist_ok=True)
    for i, t in enumerate(tickers):
        p = psim.price_path(d["prices"], t)
        if not os.path.exists(p):
            code, body = pc.fetch_json(pc.YAHOO_URL % (t, int(time.time()) + 86400), pc.YAHOO_UA, pc.YAHOO_SLEEP,
                                       tries=1)
            if code == 403:
                raise SystemExit("Yahoo が 403 を返した。中止")
            if code not in (200, 404) or body is None:   # 一時的な失敗は待って取り直す
                time.sleep(20)
                code, body = pc.fetch_json(pc.YAHOO_URL % (t, int(time.time()) + 86400), pc.YAHOO_UA,
                                           pc.YAHOO_SLEEP)
            if code in (200, 404) and body is not None:
                pc.save_json(p, {"_http": code, "body": body})
            else:
                print("FAILED", t, code, flush=True)
        if i % 100 == 0:
            print("prices", i, "/", len(tickers), flush=True)
    for sub, url in (("submissions", pc.SUBMISSIONS_URL), ("eps", pc.EPS_URL)):
        for i, c in enumerate(ciks):
            p = os.path.join(d["pricecov"], sub, "CIK%010d.json" % c)
            if not os.path.exists(p):
                sec_json(url % c, p)
                if not os.path.exists(p):   # 404
                    pc.save_json(p, {"_http": 404})
            if i % 200 == 0:
                print(sub, i, "/", len(ciks), flush=True)


def fetch_recent(root, as_of):
    d = dirs(root)
    records, subs_by_cik, _fi = pas.load_cache(d["prereg"])
    after = pas.to_int(date(LAST_FSDS[0], 3 * LAST_FSDS[1], 30))
    ciks = set()
    for fn in os.listdir(d["prereg"]):
        if not fn.startswith("fullindex_"):
            continue
        with open(os.path.join(d["prereg"], fn), encoding="utf-8") as f:
            for line in f:
                cik, filed, _form = line.rstrip("\n").split("\t")
                if after < int(filed) <= pas.to_int(as_of):
                    ciks.add(int(cik))
    big = sorted(c for c in ciks
                 if any(r[2] == pas.ASSET_TAG and r[5] >= RECENT_MIN_ASSETS for r in records.get(c, [])))
    print("recent filers", len(ciks), "large", len(big), flush=True)
    for c in big:
        sec_json(COMPANYFACTS_URL % c, os.path.join(d["recent"], "CIK%010d.json" % c))
    missing = [c for c in big if not os.path.exists(os.path.join(d["recent"], "CIK%010d.json" % c))]
    print("recent missing", len(missing), missing[:20], flush=True)


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: fmt(r.get(k, ""), k) for k in fields})


def compute(root, as_of, out_dir):
    d = dirs(root)
    ticker_map = pc.load_ticker_map(d["pricecov"])
    index_series, why = pc.load_series(d["prices"], psim.INDEX_TICKER)
    if index_series is None:
        raise SystemExit("指数の系列が無い: " + why)
    meta = pc.load_json(os.path.join(root, "meta.json")) or {}
    data_end = date.fromisoformat(meta["market_fetched"])
    records, latest, subs_by_cik, n_recent = load_fin(root, as_of)
    tg = targets(as_of)
    fin = [snapshots(latest if k == "latest" else records, subs_by_cik, F) for k, _y, F in tg]
    ctxs = [latest_context(index_series, as_of) if k == "latest"
            else psim.trading_calendar_context(index_series, y, data_end) for k, y, _F in tg]
    pops = [{c: snaps[c]["end"] for c in res} for snaps, _row, res in fin]
    need = sorted({c for p in pops for c in p if c in ticker_map})
    load = psim.load_stock_factory(ticker_map, d["pricecov"], d["prices"])
    results = [{} for _ in tg]
    for cik in need:
        series, splits, names, facts, flags = load(cik)
        for i, p in enumerate(pops):
            if cik in p:
                results[i][cik] = psim.evaluate_stock(series, splits, names, facts, p[cik], ctxs[i], flags)

    def ticker(c):
        return pc.choose_ticker(ticker_map[c]["tickers"])

    picks, hist, cover, sim_rows, internal, selected, per_meds = [], [], [], [], [], [], []
    for i, (kind, year, F) in enumerate(tg):
        snaps, arow, res = fin[i]
        a_pass = {c for c, r in res.items() if r["a_ok"]}
        per_med, b = b_stage(pops[i], a_pass, results[i])
        selected.append(set(b))
        per_meds.append(per_med)
        rows = psim.simulate_cohort(ctxs[i]["year"], pops[i], a_pass, results[i], ticker_map, ctxs[i], n_draws=1)
        first = rows[0]
        if first["n_b_pass"] != len(b) or first["per_median"] != ("" if per_med is None else per_med):
            raise SystemExit("B 段が凍結コードと一致しない: %s %s" % (kind, year))
        if kind == "april":
            sim_rows.extend(rows)
        base = {"kind": kind, "cohort_year": year, "as_of": F.isoformat(),
                "formation_date": ctxs[i]["F_eff"].isoformat()}
        cover.append(dict(base, **{k: first[k] for k in COVERAGE_FIELDS if k in first and k not in base},
                          n_population_with_ticker=sum(1 for c in pops[i] if c in ticker_map),
                          n_debt_missing_fail=arow["n_debt_missing_fail"],
                          debt_missing_share=arow["debt_missing_share"], n_picks=len(b)))
        for c in b:
            picks.append(dict(base, **pick_metrics(snaps, res, c), ticker=ticker(c), cik=c,
                              company_name=ticker_map[c]["name"], per=float(results[i][c]["per"]),
                              per_median=float(per_med), in_prereg_test=int(kind == "april" and year in PREREG_YEARS)))
            src = latest if kind == "latest" else records
            hist.extend(dict(h, kind=kind, cohort_year=year, as_of=F.isoformat(), cik=c, ticker=ticker(c))
                        for h in history_rows(src[c], F))
            for h, v in sorted(results[i][c]["ret"].items()):
                if v is not None:
                    internal.append({"cohort_year": year, "cik": c, "ticker": ticker(c), "window_years": h,
                                     "return": v[0], "ended_early": int(v[1])})
    per_rows = []
    for c in sorted(set().union(*selected)):
        for i, (kind, year, _F) in enumerate(tg):
            r = results[i].get(c)
            if r and r["priced"] and r["per"] is not None:
                per_rows.append({"cik": c, "ticker": ticker(c), "kind": kind, "cohort_year": year,
                                 "formation_date": ctxs[i]["F_eff"].isoformat(), "per": float(r["per"]),
                                 "per_median": float(per_meds[i]), "selected": int(c in selected[i])})
    with open(PREREG_COHORTS, encoding="utf-8") as f:
        checks = check_rows(sim_rows, list(csv.DictReader(f)))
    os.makedirs(out_dir, exist_ok=True)
    write_csv(os.path.join(out_dir, "picks_us.csv"), PICK_FIELDS, picks)
    write_csv(os.path.join(out_dir, "picks_us_history.csv"), HISTORY_FIELDS, hist)
    write_csv(os.path.join(out_dir, "picks_us_per.csv"), PER_FIELDS, per_rows)
    write_csv(os.path.join(out_dir, "picks_us_coverage.csv"), COVERAGE_FIELDS, cover)
    write_csv(os.path.join(out_dir, "picks_us_check.csv"), CHECK_FIELDS, checks)
    with open(os.path.join(out_dir, "picks_us.meta.json"), "w", encoding="utf-8") as f:
        json.dump({"as_of": as_of.isoformat(), "fin_fetched": meta.get("fin_fetched"),
                   "market_fetched": meta.get("market_fetched"), "last_fsds": "%dq%d" % LAST_FSDS,
                   "n_recent_filers_merged": n_recent, "series_rule": "orig"}, f, sort_keys=True)
        f.write("\n")
    write_csv(os.path.join(root, "internal_stock_returns.csv"),
              ["cohort_year", "cik", "ticker", "window_years", "return", "ended_early"], internal)
    print("picks", len(picks), "checks", len(checks), "n_match", sum(r["n_match"] for r in checks),
          "return_match", sum(r["return_match"] for r in checks))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch-fin", "fetch-market", "fetch-recent", "compute"])
    ap.add_argument("--cache-root", default=DEFAULT_CACHE_ROOT)
    ap.add_argument("--as-of", default=DEFAULT_AS_OF)
    ap.add_argument("--out-dir", default=DATA)
    a = ap.parse_args(argv)
    as_of = date.fromisoformat(a.as_of)
    if a.cmd == "fetch-fin":
        fetch_fin(a.cache_root)
    elif a.cmd == "fetch-market":
        fetch_market(a.cache_root, as_of)
    elif a.cmd == "fetch-recent":
        fetch_recent(a.cache_root, as_of)
    else:
        compute(a.cache_root, as_of, a.out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
