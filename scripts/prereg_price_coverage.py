"""事前登録（docs/simulation-preregistration.md）フェーズ1: 形成日に株価が取れた割合（未判定率）と途中終了率の実測。

A 段通過銘柄（scripts/prereg_a_stage.py の判定）について、SEC のティッカー対応・Yahoo の日足・§8 の検査で
「形成日に価格が取れたか」「評価日（5 年後・10 年後）前に系列が終わるか」を数え、
data/prereg_price_coverage.csv に出す。**リターン・成績は計算しない**。B 段（PER）も通さない。
定義の正本は docs/simulation-preregistration.md、手順・限界は docs/prereg-price-coverage.md。

使い方（A 段のキャッシュ .cache/prereg/ が先に要る: scripts/prereg_a_stage.py fetch）:
  uv run python3 scripts/prereg_price_coverage.py fetch-tickers      # SEC company_tickers_exchange.json
  uv run python3 scripts/prereg_price_coverage.py fetch-submissions  # 社名・旧社名（A 段通過かつティッカー対応ありの CIK）
  uv run python3 scripts/prereg_price_coverage.py fetch-eps          # EarningsPerShareDiluted（同上）
  uv run python3 scripts/prereg_price_coverage.py fetch-prices       # Yahoo の日足（同上と既知の再利用例）
  uv run python3 scripts/prereg_price_coverage.py compute            # ネットワーク無しで集計（CSV を再生成）
Yahoo は非公式 API。取得データは .cache/ に置きコミットしない（集計結果だけをリポに入れる）。
SEC は User-Agent 必須・10 req/s 以内（本スクリプトは逐次 + 間隔）。Yahoo は 0.3 秒以上の間隔。
計算（純粋関数）と副作用（取得・読み書き）は分け、副作用は fetch_* / load_* / main に寄せる。
"""
import argparse
import csv
import gzip
import json
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone

import prereg_a_stage as pas

ROOT = pas.ROOT
DEFAULT_PREREG_CACHE = pas.DEFAULT_CACHE
DEFAULT_CACHE = os.path.join(ROOT, ".cache", "pricecov")
DEFAULT_PRICES = os.path.join(ROOT, ".cache", "prices")
DEFAULT_OUT = os.path.join(ROOT, "data", "prereg_price_coverage.csv")
DEFAULT_REUSE_OUT = os.path.join(ROOT, "data", "prereg_price_coverage_reuse.csv")
SEC_UA = "omaha-iwaku research"
YAHOO_UA = "Mozilla/5.0"
TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK%010d.json"
EPS_URL = "https://data.sec.gov/api/xbrl/companyconcept/CIK%010d/us-gaap/EarningsPerShareDiluted.json"
YAHOO_URL = ("https://query1.finance.yahoo.com/v8/finance/chart/%s"
             "?period1=0&period2=%d&interval=1d&events=div,splits&includeAdjustedClose=true")
SEC_SLEEP = 0.15
YAHOO_SLEEP = 0.4

# §8 一般語のリスト（事前に決めた。これ以外は除かない）
GENERIC_WORDS = {w.upper() for w in (
    "Financial Holdings Group Corp Corporation Inc Incorporated Company Co Ltd Limited The International "
    "Bancorp Bank Trust Partners Industries Enterprises Systems Technologies").split()}
NAME_MATCH_MIN = 0.6          # §8 (3)
FORM_BAR_MAX_GAP_DAYS = 10    # 形成日の直前にこの日数以内の足があること（長期の取引停止・欠落を「価格なし」とする）
END_GRACE_DAYS = 10           # 評価日のこの日数前より前に最終の足があれば「途中で終わった」
HORIZONS = (5, 10)
EPS_END_TOL_DAYS = 16

# 既知のティッカー再利用の例（#8 の着手前調査）。(ラベル, CIK, Yahoo のティッカー, 再利用か)
KNOWN_CASES = [
    ("USG", 757011, "USG", True), ("SHLD", 1310067, "SHLD", True), ("EMC", 790070, "EMC", True),
    ("WB", 36995, "WB", True), ("DYN", 1379895, "DYN", True), ("BBT", 92230, "BBT", True),
    ("GM(旧CIK)", 40730, "GM", True),
    ("AAPL", 320193, "AAPL", False), ("MSFT", 789019, "MSFT", False),
    ("JNJ", 200406, "JNJ", False), ("WM", 823768, "WM", False),
]
KNOWN_FORMATION_DATES = [date(2006, 4, 30), date(2011, 4, 30)]   # 2006 は着手前調査の窓（コホート外）

OUT_FIELDS = [
    "cohort_year", "formation_date", "n_population", "n_population_with_ticker", "n_a_pass",
    "n_a_no_ticker", "n_a_with_ticker", "n_a_multi_ticker", "n_yahoo_series", "n_yahoo_fail",
    "n_fail_not_equity", "n_fail_start_after_formation", "n_fail_name_mismatch",
    "n_first_fail_not_equity", "n_first_fail_start_after_formation", "n_first_fail_name_mismatch",
    "n_no_bar_near_formation", "n_priced", "n_unjudged", "unjudged_rate", "n_continues_after_formation",
    "n_priced_eps_positive",
    "h5_reached", "n_ended_early_5y", "ended_early_rate_5y",
    "h10_reached", "n_ended_early_10y", "ended_early_rate_10y",
]
DETAIL_FIELDS = ["cohort_year", "cik", "ticker", "n_tickers", "yahoo", "reason", "name_rate", "eps"]
REUSE_FIELDS = ["label", "formation_date", "is_reuse_case", "ticker", "instrument_type", "series_start",
                "cond1_equity", "cond2_start_le_formation", "cond3_name_match_rate", "cond3_name_ok",
                "detected", "expected_detected", "as_expected"]


# ---------- 純粋関数 ----------

def name_words(name):
    """§8: 大文字化・記号の除去（. ' , は削除、他の記号は空白）して語に分ける。"""
    s = re.sub(r"[.',]", "", (name or "").upper())
    return re.sub(r"[^A-Z0-9]+", " ", s).split()


def name_match_rate(sec_names, yahoo_name):
    """§8 (3) の一致率。SEC 側の名前（現社名・旧社名・ティッカー表の社名）ごとに、一般語を除いた語のうち
    Yahoo の社名の語に含まれる割合を取り、その最大を返す。一般語を除いて空になる名前は全語で数える。
    Yahoo 側の名前が無ければ 0。"""
    ywords = set(name_words(yahoo_name))
    best = 0.0
    for n in sec_names:
        words = set(name_words(n))
        core = words - GENERIC_WORDS
        base = core if core else words
        if not base:
            continue
        best = max(best, len(base & ywords) / len(base))
    return best


def parse_series(body):
    """Yahoo chart の応答（dict）から系列を取り出す。取れなければ (None, 理由)。
    戻り値の系列: {"meta": {...}, "dates": [date], "close": [float|None], "adj": [float|None]}。"""
    chart = (body or {}).get("chart") or {}
    results = chart.get("result")
    if not results:
        err = chart.get("error") or {}
        return None, "no_result:" + str(err.get("code") or "empty")
    r = results[0]
    ts = r.get("timestamp") or []
    if not ts:
        return None, "no_timestamps"
    meta = r.get("meta") or {}
    off = meta.get("gmtoffset") or 0
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    adj = ((r.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose")
    closes = q.get("close") or []
    dates = [(datetime.fromtimestamp(t + off, tz=timezone.utc)).date() for t in ts]
    return {"meta": meta, "dates": dates, "close": closes, "adj": adj or [None] * len(dates)}, ""


def last_bar_index(dates, d):
    """d 以前で最後の足の添字。無ければ -1（dates は昇順）。"""
    lo, hi = 0, len(dates)
    while lo < hi:
        mid = (lo + hi) // 2
        if dates[mid] <= d:
            lo = mid + 1
        else:
            hi = mid
    return lo - 1


def check_series(series, sec_names, F):
    """§8 の 3 条件と、形成日の足の有無。戻り値 dict:
    equity / start_ok / name_rate / name_ok / bar_ok（形成日の直前 10 日以内に終値のある足）/ next_bar（形成日より後の足）。"""
    meta = series["meta"]
    dates = series["dates"]
    yname = meta.get("longName") or meta.get("shortName") or ""
    rate = name_match_rate(sec_names, yname)
    i = last_bar_index(dates, F)
    bar_ok = (i >= 0 and (F - dates[i]).days <= FORM_BAR_MAX_GAP_DAYS
              and i < len(series["close"]) and series["close"][i] is not None)   # close が短ければ「終値なし」
    return {
        "equity": meta.get("instrumentType") == "EQUITY",
        "start_ok": dates[0] <= F,
        "name_rate": rate,
        "name_ok": rate >= NAME_MATCH_MIN,
        "bar_ok": bar_ok,
        "next_bar": i + 1 < len(dates),
        "form_close": series["close"][i] if bar_ok else None,
    }


def classify(chk):
    """未判定の理由（最初に落ちた条件。§8 の (1)(2)(3)、形成日の足の順）。通れば ""。"""
    if not chk["equity"]:
        return "not_equity"
    if not chk["start_ok"]:
        return "start_after_formation"
    if not chk["name_ok"]:
        return "name_mismatch"
    if not chk["bar_ok"]:
        return "no_bar_near_formation"
    return ""


def ended_early(series, F, years, data_end):
    """評価日（形成日の years 年後。経過日・暦で数える）より前に系列が終わったか。
    評価日が data_end より後なら None（horizon_not_reached）。"""
    E = pas.add_months(F, 12 * years)
    if E > data_end:
        return None
    return series["dates"][-1] < E - timedelta(days=END_GRACE_DAYS)


def choose_ticker(tickers):
    """§2.2: 複数クラスはティッカーの辞書順で最初（クラス別の発行済株式数は次元つきで A 段のキャッシュに無く、
    時価総額が取れないときの規則）。"""
    return sorted(tickers)[0] if tickers else None


# 取引所上場とみなす SEC の exchange 値（比較は大文字化）。company_tickers_exchange.json の実値（取得日 2026-12-03:
# Nasdaq・NYSE・OTC・None・CBOE・TXSE）から、成績を見る前に確定。OTC・空欄は含めない。
# 複数クラス銘柄の系列選び listed_equity（Issue #16・docs/prereg-simulation.md）で使う。
LISTED_EXCHANGES = ("NYSE", "NASDAQ", "CBOE", "TXSE")


def is_listed(exchange):
    return isinstance(exchange, str) and exchange.strip().upper() in LISTED_EXCHANGES


def candidate_tickers(entry):
    """listed_equity の候補: 取引所上場のティッカー（辞書順）。無ければ []。"""
    return sorted(t for t in entry["tickers"] if is_listed((entry.get("exchanges") or {}).get(t)))


def choose_listed_equity(tickers, exchanges, is_equity):
    """取引所上場（LISTED_EXCHANGES）で、かつ is_equity(ticker) が真のものを辞書順で最初。該当が無ければ従来（全体で辞書順の最初）。
    is_equity: ティッカー → bool（Yahoo の価格キャッシュの instrumentType == EQUITY）。キャッシュが無いものは False
    （EQUITY と確認できない）。None なら全部 False。"""
    if not tickers:
        return None
    ok = [t for t in sorted(tickers) if is_listed((exchanges or {}).get(t)) and is_equity and is_equity(t)]
    return ok[0] if ok else choose_ticker(tickers)


def choose_by_rule(entry, rule="orig", is_equity=None):
    """ticker_map の 1 要素から、系列選びの規則 rule（orig / listed_equity）でティッカーを選ぶ。"""
    if rule == "listed_equity":
        return choose_listed_equity(entry["tickers"], entry.get("exchanges"), is_equity)
    if rule == "orig":
        return choose_ticker(entry["tickers"])
    raise ValueError("unknown series rule: %r" % (rule,))


def group_tickers(rows, with_exchange=False):
    """company_tickers_exchange の data 行 [[cik, name, ticker, exchange], ...] から {cik: {"name", "tickers"}}。
    with_exchange=True のときだけ "exchanges": {ticker: exchange} も持つ（既定の戻り値は不変）。"""
    out = {}
    for cik, name, ticker, ex in rows:
        d = out.setdefault(int(cik), {"name": name, "tickers": []})
        if ticker not in d["tickers"]:
            d["tickers"].append(ticker)
        if with_exchange:
            d.setdefault("exchanges", {}).setdefault(ticker, ex)
    return out


def sec_name_list(sub, ticker_title):
    """submissions（dict または None）と company_tickers の社名から、照合に使う SEC 側の名前一覧。"""
    names = []
    if ticker_title:
        names.append(ticker_title)
    if sub:
        names.append(sub.get("name") or "")
        names.extend(f.get("name") or "" for f in (sub.get("formerNames") or []))
    return [n for n in names if n]


def pick_eps(facts, end, F):
    """companyconcept の USD/shares の事実から、参照決算期 end（±16 日）の通期（330〜400 日）・10-K 系・filed ≤ F の
    最新提出の EPS。無ければ None。"""
    best = None
    for f in facts:
        if f.get("form") not in pas.FORMS:
            continue
        try:
            fe = date.fromisoformat(f["end"])
            fs = date.fromisoformat(f["start"])
            filed = date.fromisoformat(f["filed"])
        except (KeyError, ValueError, TypeError):   # 欠損・不正・None・数値の日付は飛ばす
            continue
        if filed > F or abs((fe - end).days) > EPS_END_TOL_DAYS or not (330 <= (fe - fs).days <= 400):
            continue
        if best is None or filed >= best[0]:
            best = (filed, f["val"])
    return None if best is None else best[1]


def cohort_sets(records, subs_by_cik):
    """コホートごとの {year: {"pop": {cik: 参照決算期末}, "a_pass": set(cik)}}（A 段の関数をそのまま使う）。"""
    out = {}
    for year in pas.COHORT_YEARS:
        F = pas.formation_date(year)
        snaps = {}
        for cik, recs in records.items():
            s = pas.company_snapshot(recs, F, subs_by_cik.get(cik, []))
            if s is not None:
                snaps[cik] = s
        row, res = pas.a_stage(snaps)
        out[year] = {"pop": {c: snaps[c]["end"] for c in res},
                     "a_pass": {c for c, r in res.items() if r["a_ok"]},
                     "n_a_pass": row["n_a_pass"]}
    return out


def summarize_cohort(year, sets, ticker_map, evaluated, data_end):
    """1 コホートの集計行。evaluated: {cik: dict(series=…|None, fail="yahoo_fail 理由"|"", chk=…|None, eps=値|None,
    ended={5: bool|None, 10: …})}（A 段通過かつティッカー対応ありの CIK）。ticker_map: {cik: {"name","tickers"}}。"""
    F = pas.formation_date(year)
    pop = sets["pop"]
    a = sets["a_pass"]
    with_t = [c for c in a if c in ticker_map]
    row = {"cohort_year": year, "formation_date": F.isoformat(), "n_population": len(pop),
           "n_population_with_ticker": sum(1 for c in pop if c in ticker_map), "n_a_pass": len(a),
           "n_a_no_ticker": len(a) - len(with_t), "n_a_with_ticker": len(with_t),
           "n_a_multi_ticker": sum(1 for c in with_t if len(ticker_map[c]["tickers"]) > 1)}
    got = [evaluated[c] for c in with_t if evaluated[c]["series"] is not None]
    row["n_yahoo_series"] = len(got)
    row["n_yahoo_fail"] = len(with_t) - len(got)
    row["n_fail_not_equity"] = sum(1 for e in got if not e["chk"]["equity"])
    row["n_fail_start_after_formation"] = sum(1 for e in got if not e["chk"]["start_ok"])
    row["n_fail_name_mismatch"] = sum(1 for e in got if not e["chk"]["name_ok"])
    reasons = [classify(e["chk"]) for e in got]
    row["n_first_fail_not_equity"] = reasons.count("not_equity")
    row["n_first_fail_start_after_formation"] = reasons.count("start_after_formation")
    row["n_first_fail_name_mismatch"] = reasons.count("name_mismatch")
    row["n_no_bar_near_formation"] = reasons.count("no_bar_near_formation")
    priced = [e for e, r in zip(got, reasons) if r == ""]
    row["n_priced"] = len(priced)
    row["n_unjudged"] = len(a) - len(priced)
    row["unjudged_rate"] = (row["n_unjudged"] / len(a)) if a else ""
    row["n_continues_after_formation"] = sum(1 for e in priced if e["chk"]["next_bar"])
    row["n_priced_eps_positive"] = sum(1 for e in priced if e["eps"] is not None and e["eps"] > 0)
    for h in HORIZONS:
        flags = [e["ended"][h] for e in priced]
        reached = pas.add_months(F, 12 * h) <= data_end
        row["h%d_reached" % h] = 1 if reached else 0
        if reached and priced:
            n_end = sum(1 for x in flags if x)
            row["n_ended_early_%dy" % h] = n_end
            row["ended_early_rate_%dy" % h] = n_end / len(priced)
        else:
            row["n_ended_early_%dy" % h] = ""
            row["ended_early_rate_%dy" % h] = ""
    return row


def reuse_row(label, F, is_reuse, ticker, series, sec_names):
    """既知の再利用例 1 件の検査結果。series が None なら Yahoo で取れなかった（検知扱い: 「価格が取れない」）。"""
    base = {"label": label, "formation_date": F.isoformat(), "is_reuse_case": int(is_reuse), "ticker": ticker,
            "expected_detected": int(is_reuse)}
    if series is None:
        base.update({"instrument_type": "", "series_start": "", "cond1_equity": "", "cond2_start_le_formation": "",
                     "cond3_name_match_rate": "", "cond3_name_ok": "", "detected": 1})
    else:
        chk = check_series(series, sec_names, F)
        base.update({"instrument_type": series["meta"].get("instrumentType", ""),
                     "series_start": series["dates"][0].isoformat(),
                     "cond1_equity": int(chk["equity"]), "cond2_start_le_formation": int(chk["start_ok"]),
                     "cond3_name_match_rate": chk["name_rate"], "cond3_name_ok": int(chk["name_ok"]),
                     "detected": int(not (chk["equity"] and chk["start_ok"] and chk["name_ok"]))})
    base["as_expected"] = int(base["detected"] == base["expected_detected"])
    return base


def fmt(v):
    if isinstance(v, float):
        return "%.4f" % v
    return v


# ---------- 副作用（取得・読み書き） ----------

def http_get(url, ua, dest_gz=None):
    """curl で取得し (HTTP 状態, 本文テキスト) を返す。状態 0 は通信失敗。"""
    r = subprocess.run(["curl", "-sS", "--max-time", "60", "-A", ua, "-w", "\n%{http_code}", url],
                       capture_output=True)
    out = r.stdout.decode("utf-8", errors="replace")
    body, _, code = out.rpartition("\n")
    return (int(code) if code.isdigit() else 0), body


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    opener = gzip.open if path.endswith(".gz") else open
    with opener(tmp, "wt", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def load_json(path):
    if not os.path.exists(path):
        return None
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def fetch_json(url, ua, sleep, tries=4):
    """JSON を取得。(http 状態, 解析した本文 or None)。429・通信失敗は待って再試行し、尽きたら (状態, None)。"""
    code, body = 0, ""
    for k in range(tries):
        time.sleep(sleep)
        code, body = http_get(url, ua)
        if code in (200, 404):
            break
        time.sleep(5 * 3 ** k)
    try:
        return code, json.loads(body)
    except ValueError:
        return code, None


def safe_name(ticker):
    return re.sub(r"[^A-Za-z0-9._-]", "_", ticker)


def load_ticker_map(cache, with_exchange=False):
    d = load_json(os.path.join(cache, "tickers.json"))
    return group_tickers(d["data"], with_exchange) if d else {}


def load_cohort_sets(prereg_cache):
    records, subs_by_cik, _fi = pas.load_cache(prereg_cache)
    return cohort_sets(records, subs_by_cik)


def target_ciks(sets, ticker_map):
    """価格を取る CIK: 11 コホートの A 段通過の和集合のうち、ティッカー対応があるもの。"""
    u = set()
    for s in sets.values():
        u |= s["a_pass"]
    return sorted(c for c in u if c in ticker_map)


def fetch_tickers(cache):
    code, d = fetch_json(TICKERS_URL, SEC_UA, SEC_SLEEP)
    if code != 200 or not d:
        raise SystemExit("company_tickers_exchange の取得に失敗: %s" % code)
    save_json(os.path.join(cache, "tickers.json"), d)
    meta = load_json(os.path.join(cache, "meta.json")) or {}
    meta["tickers_fetched"] = date.today().isoformat()
    meta["n_ticker_rows"] = len(d["data"])
    save_json(os.path.join(cache, "meta.json"), meta)
    print("tickers", len(d["data"]), flush=True)


def fetch_sec_per_cik(ciks, url_fmt, subdir, cache):
    for i, cik in enumerate(ciks):
        p = os.path.join(cache, subdir, "CIK%010d.json" % cik)
        if os.path.exists(p):
            continue
        code, d = fetch_json(url_fmt % cik, SEC_UA, SEC_SLEEP)
        if code == 200 and d is not None:
            save_json(p, d)
        elif code == 404:
            save_json(p, {"_http": 404})
        else:
            print("FAILED", subdir, cik, code, flush=True)
        if i % 100 == 0:
            print(subdir, i, "/", len(ciks), flush=True)


def fetch_prices(tickers, prices_dir):
    for i, t in enumerate(tickers):
        p = os.path.join(prices_dir, safe_name(t) + ".json.gz")
        if os.path.exists(p):
            continue
        # range=max は月足に落ちるので、period1=0（全期間）+ interval=1d を明示する
        code, d = fetch_json(YAHOO_URL % (t, int(time.time()) + 86400), YAHOO_UA, YAHOO_SLEEP)
        if code in (200, 404) and d is not None:
            save_json(p, {"_http": code, "body": d})
        else:
            print("FAILED", t, code, flush=True)
        if i % 50 == 0:
            print("prices", i, "/", len(tickers), flush=True)


def load_series(prices_dir, ticker):
    """キャッシュから系列を読む。(series|None, 失敗理由)。ファイルが無いときは (None, "not_fetched")。"""
    d = load_json(os.path.join(prices_dir, safe_name(ticker) + ".json.gz"))
    if d is None:
        return None, "not_fetched"
    return parse_series(d.get("body"))


def evaluate_cik(cik, ticker_map, cache, prices_dir, year, data_end):
    F = pas.formation_date(year)
    t = ticker_map[cik]
    ticker = choose_ticker(t["tickers"])
    series, why = load_series(prices_dir, ticker)
    sub = load_json(os.path.join(cache, "submissions", "CIK%010d.json" % cik))
    out = {"ticker": ticker, "series": series, "fail": why, "chk": None, "eps": None, "ended": {}}
    if series is None:
        return out
    out["chk"] = check_series(series, sec_name_list(sub, t["name"]), F)
    out["ended"] = {h: ended_early(series, F, h, data_end) for h in HORIZONS}
    return out


def attach_eps(ev, cik, cache, F, ref_end):
    d = load_json(os.path.join(cache, "eps", "CIK%010d.json" % cik))
    facts = ((d or {}).get("units") or {}).get("USD/shares") or []
    ev["eps"] = pick_eps(facts, ref_end, F)


def run_compute(a):
    meta = load_json(os.path.join(a.cache, "meta.json")) or {}
    if "prices_fetched" not in meta:
        raise SystemExit("prices_fetched が meta.json に無い。fetch-prices を先に実行する")
    data_end = date.fromisoformat(meta["prices_fetched"])
    ticker_map = load_ticker_map(a.cache)
    sets = load_cohort_sets(a.prereg_cache)
    rows = []
    detail = []
    for year in pas.COHORT_YEARS:
        F = pas.formation_date(year)
        s = sets[year]
        ev = {}
        for cik in sorted(c for c in s["a_pass"] if c in ticker_map):
            e = evaluate_cik(cik, ticker_map, a.cache, a.prices, year, data_end)
            attach_eps(e, cik, a.cache, F, s["pop"][cik])
            ev[cik] = e
            detail.append({"cohort_year": year, "cik": cik, "ticker": e["ticker"],
                           "n_tickers": len(ticker_map[cik]["tickers"]),
                           "yahoo": "ok" if e["series"] else e["fail"],
                           "reason": classify(e["chk"]) if e["chk"] else "",
                           "name_rate": e["chk"]["name_rate"] if e["chk"] else "",
                           "eps": "" if e["eps"] is None else e["eps"]})
        rows.append(summarize_cohort(year, s, ticker_map, ev, data_end))
        print(year, rows[-1]["n_a_pass"], rows[-1]["n_priced"], file=sys.stderr, flush=True)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUT_FIELDS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: fmt(r.get(k, "")) for k in OUT_FIELDS})
    # 既知の再利用例（コホート外の 2006 年を含む）
    reuse = []
    for label, cik, ticker, is_reuse in KNOWN_CASES:
        series, _ = load_series(a.prices, ticker)
        sub = load_json(os.path.join(a.cache, "submissions", "CIK%010d.json" % cik))
        names = sec_name_list(sub, ticker_map.get(cik, {}).get("name"))
        for F in KNOWN_FORMATION_DATES:
            reuse.append(reuse_row(label, F, is_reuse, ticker, series, names))
    with open(a.reuse_out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=REUSE_FIELDS, lineterminator="\n")
        w.writeheader()
        for r in reuse:
            w.writerow({k: fmt(r.get(k, "")) for k in REUSE_FIELDS})
    dp = os.path.join(a.cache, "detail.csv")   # CIK ごとの内訳（.cache のみ。コミットしない）
    with open(dp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=DETAIL_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(detail)
    print("wrote", a.out, a.reuse_out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch-tickers", "fetch-submissions", "fetch-eps", "fetch-prices", "compute"])
    ap.add_argument("--cache", default=DEFAULT_CACHE)
    ap.add_argument("--prereg-cache", default=DEFAULT_PREREG_CACHE)
    ap.add_argument("--prices", default=DEFAULT_PRICES)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--reuse-out", default=DEFAULT_REUSE_OUT)
    a = ap.parse_args(argv)
    if a.cmd == "fetch-tickers":
        fetch_tickers(a.cache)
        return 0
    if a.cmd == "compute":
        return run_compute(a)
    ticker_map = load_ticker_map(a.cache)
    ciks = target_ciks(load_cohort_sets(a.prereg_cache), ticker_map)
    known = [c for _l, c, _t, _r in KNOWN_CASES]
    if a.cmd == "fetch-submissions":
        fetch_sec_per_cik(sorted(set(ciks) | set(known)), SUBMISSIONS_URL, "submissions", a.cache)
    elif a.cmd == "fetch-eps":
        fetch_sec_per_cik(ciks, EPS_URL, "eps", a.cache)
    elif a.cmd == "fetch-prices":
        meta = load_json(os.path.join(a.cache, "meta.json")) or {}
        meta.setdefault("prices_fetched", date.today().isoformat())   # データの終端 = 取得開始日（§5）
        save_json(os.path.join(a.cache, "meta.json"), meta)
        tickers = sorted({choose_ticker(ticker_map[c]["tickers"]) for c in ciks}
                         | {t for _l, _c, t, _r in KNOWN_CASES})
        fetch_prices(tickers, a.prices)
    return 0


if __name__ == "__main__":
    sys.exit(main())
