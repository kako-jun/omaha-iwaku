"""年ごとの選定銘柄（B 段通過）の再現、直近時点の該当銘柄、公開できる価格系列（Issue #66）。

定義・注意の正本は docs/picks-us.md。後からの再現であり、事前登録の検証とは別の追加データ。
事前登録の凍結コード（prereg_a_stage / prereg_price_coverage / prereg_simulation）は変更せず、関数を呼ぶ。

- 2011〜2021 年: 検証と同じ方法（Yahoo の価格。値はキャッシュだけに置き、data/ に書かない）
- 2022 年以降と直近: SEC Fails-to-Deliver（FTD）の価格で PER を判定する
- data/ に書く株価は FTD の値だけ

使い方（--cache-root の下に raw/ftd・raw/meta/tickers.json・fsdsf/ が要る）:
  uv run --with numpy python3 scripts/build_picks_us.py prepare          # ネットワーク無し
  uv run --with numpy python3 scripts/build_picks_us.py fetch-recent     # SEC
  uv run --with numpy python3 scripts/build_picks_us.py fetch-verify     # SEC と Yahoo
  uv run --with numpy python3 scripts/build_picks_us.py compute          # ネットワーク無し
  uv run --with numpy python3 scripts/build_picks_us.py fetch-splits     # SEC（compute が書いた一覧）→ compute をもう一度
SEC への User-Agent は ~/.config/omaha-iwaku/sec-user-agent から読む。表示・保存せず、sec.gov 以外に送らない。
"""
import argparse
import bisect
import csv
import glob
import gzip
import io
import json
import math
import os
import re
import shutil
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, timedelta
from fractions import Fraction

import prereg_a_stage as pas
import prereg_price_coverage as pc
import prereg_simulation as psim

ROOT = pas.ROOT
DATA = os.path.join(ROOT, "data")
DEFAULT_CACHE_ROOT = os.path.join(ROOT, ".cache", "sec")
PREREG_COHORTS = os.path.join(DATA, "prereg_simulation_cohorts.csv")
# 借入のタグが一部しか取れない会社の、10-K の貸借対照表で確かめた総額（期ごと。提出日以降の回にだけ使う）
DEBT_CHECKED = os.path.join(DATA, "us_debt_checked.csv")
CHECKED_TAG = "balance_sheet_checked"
# 2011〜2021 年に載せる会社は「直した計算」（recalc_us.py、Issue #69）の選定
RECALC_PICKS = os.path.join(DATA, "recalc_us_picks.csv")
RECALC_COHORTS = os.path.join(DATA, "recalc_us_cohorts.csv")
RECALC_STAGE = "4_by_reason"
UA_FILE = os.path.expanduser("~/.config/omaha-iwaku/sec-user-agent")
SEC_INTERVAL = 1.1                  # 秒。毎秒 1 回以下
VERIFY_YEARS = list(pas.COHORT_YEARS)
FTD_YEARS = list(range(2022, 2027))
DEFAULT_AS_OF = "2026-12-08"
FSDS_END = date(2026, 9, 30)
RECENT_MIN_ASSETS = 1_000_000_000
RETURN_TOL = 0.0005
APRIL_WINDOW = 15                   # FTD の価格を採る日数（4 月末・四半期末）
LATEST_WINDOW = 60
STEP_HI, STEP_LO = 1.35, 0.74       # 分割の疑いがある段差
BIG_HI, BIG_LO = 2.0, 0.5           # 裏付けが無ければ「保留」にする段差
SPLIT_RATIOS = [1.5, 2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 50]
SPLIT_RATIOS += [1 / r for r in SPLIT_RATIOS]
SPLIT_TAG = "StockholdersEquityNoteStockSplitConversionRatio1"
SHARES_TAG = "EntityCommonStockSharesOutstanding"
CONCEPT_URL = "https://data.sec.gov/api/xbrl/companyconcept/CIK%010d/%s/%s.json"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json"
BENCH = "SPY"

# ---------- 目で確かめた上書き（根拠と一覧の説明は docs/picks-us.md「手で確かめた上書き」） ----------
# 記号の再利用で別の会社・別の事業の値が混じる区間は使わない: (cik, 記号, この日から, この日まで, 理由)。None は無限
SYMBOL_EXCLUDE = [
    (1373670, "BIOF", None, None, "2014-10 より前は BioFuel Energy（別の事業）、2026-11 は Blue Biofuels（別会社）"),
    (1593538, "NAVI", None, date(2014, 3, 31), "NaviSite（別会社）"),
    (1531152, "BJ", None, date(2018, 6, 27), "非上場化前の旧 BJ's Wholesale Club（別の登録者）"),
    (813828, "PARA", date(2025, 9, 1), None, "Parabolic Technologies（別会社）"),
    (1428875, "SERV", date(2023, 1, 1), None, "Serve Robotics（別会社）"),
]
# 段差の自動判定が拾えない分割: (cik, 分割後の値になる最初の日, 比（新株/旧株）, 根拠)
SPLIT_OVERRIDES = [
    (913760, date(2023, 11, 27), 1.5, "SEC: 分割比のタグ、後の提出で EPS が 1/1.5"),
    (913760, date(2026, 3, 23), 1.5, "SEC: 分割比のタグ、後の提出で EPS が割り直し"),
    (14693, date(2018, 3, 1), 1.25, "SEC: 後の提出で EPS が約 1/1.25"),
    (1012019, date(2026, 9, 1), 1.5, "SEC: 後の提出で EPS が 1/1.5"),
    (878927, date(2012, 9, 10), 1.5, "SEC: 分割比のタグ、後の提出で EPS が 1/1.5"),
    (1179929, date(2011, 5, 23), 1.5, "SEC: 2011Q1 の EPS が後の提出では分割後の値。FTD の段差"),
    (1299709, date(2015, 11, 18), 4.0, "SEC: 分割比のタグ、後の提出で EPS が 1/4"),
    (842162, date(2011, 3, 22), 2.0, "FTD の段差（この日に半値）と SEC の 2010 年 EPS（分割後の値）"),
    (1315399, date(2012, 5, 4), 1.1, "SEC: 後の提出で EPS が約 1/1.1（10% の株式配当）"),
    (1315399, date(2013, 5, 3), 1.1, "同上"),
    (1315399, date(2017, 5, 3), 1.1, "同上"),
    (1315399, date(2020, 2, 14), 1.1, "同上"),
]
# 会社分離。株価の下がりは値下がりではないので、前後の価格を比べない（segment を分ける）: (cik, 分離後の最初の日, 分けた会社)
SPINOFF_CUTS = [
    (3453, date(2012, 7, 2), "Alexander & Baldwin"),
    (10456, date(2015, 7, 1), "Baxalta"),
    (101829, date(2020, 4, 3), "Carrier・Otis"),
    (108516, date(2023, 12, 1), "Worthington Steel"),
    (29905, date(2014, 3, 3), "Knowles"),
    (29905, date(2018, 5, 9), "Apergy"),
    (1163165, date(2012, 5, 1), "Phillips 66"),
    (106040, date(2025, 2, 24), "Sandisk"),
    (1034670, date(2018, 7, 2), "Veoneer"),
    (1486957, date(2015, 7, 1), "Babcock & Wilcox"),
    (66740, date(2024, 4, 1), "Solventum"),
    (1000228, date(2019, 2, 8), "Covetrus"),
    (920148, date(2023, 7, 3), "Fortrea"),
    (8670, date(2014, 10, 1), "CDK Global"),
    (908255, date(2023, 7, 5), "PHINIA"),
    (1519751, date(2022, 12, 15), "MasterBrand"),
]
# 裏付けの無い大きな段差のうち、実際の値動き（分割・分離ではない）と確かめたもの: (cik, 段差の後の日の年月)
REAL_MOVES = {
    (45012, "2020-03"), (821189, "2020-03"), (797468, "2020-03"), (1090012, "2020-03"), (73756, "2020-03"),
    (73756, "2020-12"), (1124198, "2020-03"), (1584207, "2020-03"), (1212545, "2023-03"), (1157408, "2025-10"),
    (1529864, "2015-12"), (1464343, "2019-09"),
}
OVERRIDE_NEAR_DAYS = 100            # 上書きした分割の前後で、自動判定の分割・保留を置き換える幅
# 事前登録の構成に入っていたが、取り直した価格では中央値の境で外れる会社: {年: [cik]}
PREREG_RESTORE = {2012: [48465]}    # Hormel Foods

NAME_STOP = set("INC CORP CO COM COMPANY THE LTD LLC PLC HOLDINGS HOLDING GROUP NEW CL A B C SHS STK COMMON STOCK "
                "OF AND CORPORATION INCORPORATED INTERNATIONAL FINANCIAL BANCORP TRUST DE".split())

NAME_FORM = set("THE INC INCORPORATED CORP CORPORATION CO COMPANY LTD LLC PLC".split())

PICK_FIELDS = [
    "kind", "cohort_year", "as_of", "formation_date", "in_prereg_test", "per_basis", "ticker", "cik", "company_name",
    "ref_fy_end", "financial_debt_rule_skipped",
    "roe", "roe_quantile", "roe_median_pop",
    "debt_to_equity", "debt_to_equity_median", "debt_tag",
    "ni_years", "ni_loss_years", "ni_cv", "ni_cv_median",
    "per_ftd", "per_median", "ftd_symbol", "ftd_price_date", "ftd_price", "n_population",
]
HISTORY_FIELDS = ["kind", "cohort_year", "as_of", "cik", "fy_end", "net_income_usd", "equity_usd",
                  "debt_usd", "roe", "debt_to_equity", "debt_tag"]
PER_FIELDS = ["cik", "kind", "cohort_year", "per_ftd", "ftd_price_date", "per_median", "per_median_basis", "selected"]
PRICE_FIELDS = ["cik", "point", "point_date", "price_date", "ftd_symbol", "close", "close_split_adjusted",
                "spy_close", "segment"]
TRACK_FIELDS = ["cik", "company_name", "first_selected", "ftd_symbols", "first_price_date", "last_price_date",
                "last_close", "price_stopped", "splits_applied", "hold_dates", "n_quarters", "n_quarters_priced"]
COVERAGE_FIELDS = [
    "kind", "cohort_year", "as_of", "formation_date", "per_basis", "n_population", "n_pool", "n_a_pass",
    "n_a_priced", "n_unjudged", "unjudged_rate", "n_a_no_ticker", "n_a_no_price", "n_a_check_fail",
    "n_a_split_unknown", "n_a_no_eps", "n_debt_missing_fail", "debt_missing_share", "n_picks",
]
CHECK_FIELDS = ["cohort_year", "window_years", "n_portfolio_prereg", "n_portfolio_repro", "n_match",
                "port_return_prereg", "port_return_repro", "return_diff", "return_match",
                "n_population_prereg", "n_population_repro", "n_a_pass_prereg", "n_a_pass_repro",
                "n_pool_prereg", "n_pool_repro", "per_median_prereg", "per_median_repro"]


# ---------- 純粋関数 ----------

def norm_symbol(s):
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def name_words(s):
    return re.findall(r"[A-Z0-9]+", s.upper().replace("'", "").replace(".", ""))


def name_tokens(s):
    return [t for t in name_words(s) if t not in NAME_STOP]


def name_ok(a, b):
    """SEC の社名 a と FTD の銘柄説明 b が同じ会社らしいか。FTD の説明は略語が多いので前方一致を許す。"""
    x, y = name_tokens(a), name_tokens(b)
    if not x:   # 社名の全単語が除外語（The Bancorp）。冠詞と会社の種類だけを除いた社名が、説明の先頭に単語単位で来るか
        whole = [w for w in name_words(a) if w not in NAME_FORM]
        return bool(whole) and [w for w in name_words(b) if w != "THE"][:len(whole)] == whole
    if not y:
        return False
    j, k = "".join(x), "".join(y)
    short, long_ = sorted((j, k), key=len)
    if len(short) >= 2 and long_.startswith(short):
        return True
    if len(x[0]) >= 3 and x[0] == y[0]:
        return True
    return j[:4] == k[:4] or any(len(t) >= 4 and any(u[:4] == t[:4] for u in y) for t in x)


def month_end_round(d):
    """FSDS の ddate と同じく、日付を最も近い月末に丸める（15 日以前は前月末）。"""
    if d.day <= 15:
        return d.replace(day=1) - timedelta(days=1)
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def prev_weekday(d):
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def last_on_or_before(dates, upto, window):
    i = bisect.bisect_right(dates, upto) - 1
    if i < 0 or (upto - dates[i]).days > window:
        return None
    return dates[i]


def companyfacts_records(facts, after, upto):
    """companyfacts から、提出日が (after, upto] の 10-K 系の値を pas の records 形式にする。"""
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


def companyfacts_eps(facts, after, upto):
    """同じく希薄化後 EPS を [(期末 int, 提出日 int, 値)] で。"""
    out = []
    tag = (((facts or {}).get("facts") or {}).get("us-gaap") or {}).get("EarningsPerShareDiluted") or {}
    for f in (tag.get("units") or {}).get("USD/shares") or []:
        if f.get("form") not in pas.FORMS:
            continue
        try:
            filed, end = date.fromisoformat(f["filed"]), date.fromisoformat(f["end"])
            start = date.fromisoformat(f["start"])
        except (KeyError, ValueError, TypeError):
            continue
        if after < filed <= upto and 330 <= (end - start).days <= 400 and f.get("val") is not None:
            out.append((pas.to_int(month_end_round(end)), pas.to_int(filed), float(f["val"])))
    return out


def pick_filed_eps(rows, ref_end, F):
    """参照決算期の EPS のうち、F までに提出された最新。(値, 提出日) または (None, None)。"""
    e, Fi = pas.to_int(ref_end), pas.to_int(F)
    best = max(((filed, v) for end, filed, v in rows if end == e and filed <= Fi), default=None)
    return (None, None) if best is None else (best[1], pas.int_to_date(best[0]))


def is_step(p0, p1):
    q = p0 / p1
    return q > STEP_HI or q < STEP_LO


def drop_excursions(obs):
    """段差が 14 日以内に元の水準へ戻るなら、その間の値を捨てる（分割の週に前後の水準が行き来する）。obs: [(日付, 終値)]。"""
    out = obs[:1]
    j = 1
    while j < len(obs):
        if is_step(out[-1][1], obs[j][1]):
            k = j + 1
            while k < len(obs) and (obs[k][0] - obs[j][0]).days <= 14 and is_step(out[-1][1], obs[k][1]):
                k += 1
            if k < len(obs) and (obs[k][0] - obs[j][0]).days <= 14:
                j = k
                continue
        out.append(obs[j])
        j += 1
    return out


def price_steps(obs):
    """obs: [(日付, 終値)] 昇順。分割の疑いがある段差 [(d0, d1, 前/後)]。"""
    return [(d0, d1, p0 / p1) for (d0, p0), (d1, p1) in zip(obs, obs[1:]) if is_step(p0, p1)]


def snap_ratio(v, tol):
    """よくある分割比に近ければその比、でなければ None。"""
    m = min(SPLIT_RATIOS, key=lambda r: abs(math.log(v / r)))
    return m if abs(v / m - 1) <= tol else None


def xbrl_ratios(step, split_facts, share_facts, eps_rows=()):
    """段差の近くで XBRL が示す分割比の候補。split_facts: [(期末, 値)]、share_facts: [(日付, 株数)]、
    eps_rows: [(期末 int, 提出日 int, EPS)]（同じ年度の EPS が後の 10-K で割り直されていれば分割の裏付け）。"""
    d0, d1, _q = step
    out = []
    for end, v in split_facts:   # よくある比だけ（合併の交換比率などを除く）
        if v > 0 and d0 - timedelta(days=100) <= end <= d1 + timedelta(days=400):
            m = snap_ratio(v, 0.02)
            if m is not None:
                out += [m, 1 / m]
    sh = sorted(share_facts)
    for (e0, n0), (e1, n1) in zip(sh, sh[1:]):
        # 表紙の株数は四半期ごと。間が空いた組は合併などの増減が混じるので使わない
        if e0 < d1 and e1 > d0 and (e1 - e0).days <= 200 and n0 > 0 and n1 > 0:
            m = snap_ratio(n1 / n0, 0.1)
            if m is not None:
                out.append(m)
    by_period = {}
    for end, filed, v in eps_rows:
        by_period.setdefault(end, []).append((filed, v))
    for rows in by_period.values():
        rows.sort()
        for (f0, v0), (f1, v1) in zip(rows, rows[1:]):
            if v0 * v1 > 0 and abs(v1) >= 0.1 and pas.int_to_date(f0) < d1 and pas.int_to_date(f1) > d0:
                m = snap_ratio(v0 / v1, 0.03)
                if m is not None:
                    out.append(m)
    return out


def market_adjusted(step, market):
    """段差から市場全体（SPY）の値動きを除いた比。market: {日付: 値}。"""
    d0, d1, q = step
    days = sorted(market)
    a, b = (days[max(bisect.bisect_right(days, d) - 1, 0)] for d in (d0, d1)) if days else (None, None)
    return q if a is None else q * market[b] / market[a]


def classify_steps(steps, split_facts, share_facts, eps_rows=(), market=None):
    """裏付けのある分割 [(d0, d1, 比)] と、裏付けの無い大きな段差 [(d0, d1)]。
    比は XBRL で裏付けられ、段差と同じ向きで近いものだけ（併合は誤りやすいので厳しくする）。同じ出来事は 400 日に 1 回。"""
    cands = []
    rel = [market_adjusted(s, market or {}) for s in steps]
    for i, step in enumerate(steps):
        q = rel[i]
        for r in xbrl_ratios(step, split_facts, share_facts, eps_rows):
            lo, hi = (0.75, 1.34) if r > 1 else (0.85, 1.18)
            if (r > 1) == (q > 1) and lo <= q / r <= hi and abs(math.log(q / r)) < abs(math.log(q)):
                cands.append((abs(math.log(q / r)), i, r))
    chosen = {}
    for _err, i, r in sorted(cands):
        if i in chosen:
            continue
        if any((abs(v / r - 1) < 0.02 or abs(v * r - 1) < 0.02) and abs((steps[j][1] - steps[i][1]).days) < 400
               for j, v in chosen.items()):
            continue
        chosen[i] = r
    splits = [(steps[i][0], steps[i][1], r) for i, r in sorted(chosen.items())]
    holds = [(s[0], s[1]) for i, s in enumerate(steps) if i not in chosen
             and ((s[2] >= BIG_HI and rel[i] >= BIG_HI) or (s[2] <= BIG_LO and rel[i] <= BIG_LO))]
    return splits, holds


def override_steps(cik, splits, holds):
    """自動判定の (分割, 保留) に、確かめた分割と実際の値動きを反映する。"""
    fixed = [(d - timedelta(days=1), d, r) for c, d, r, _why in SPLIT_OVERRIDES if c == cik]

    def replaced(d1):
        return any(abs((d1 - d).days) <= OVERRIDE_NEAR_DAYS for _d0, d, _r in fixed)
    splits = sorted([s for s in splits if not replaced(s[1])] + fixed, key=lambda s: s[1])
    holds = [h for h in holds if not replaced(h[1]) and (cik, h[1].strftime("%Y-%m")) not in REAL_MOVES]
    return splits, holds


def segment_breaks(cik, holds):
    """価格を比べてはいけない境目 [(前の日, 後の日)]。保留と会社分離。会社分離は PER の判定には使わない。"""
    cuts = [(d - timedelta(days=1), d) for c, d, _why in SPINOFF_CUTS if c == cik]
    return sorted(cuts + [h for h in holds if all(abs((h[1] - d).days) > 14 for _d0, d in cuts)], key=lambda h: h[1])


def symbol_excluded(cik, symbol, d):
    return any(c == cik and s == symbol and (lo is None or d >= lo) and (hi is None or d <= hi)
               for c, s, lo, hi, _why in SYMBOL_EXCLUDE)


def adjusted_close(price, d, splits):
    """d より後の分割の比で割り、最新の株数の基準にそろえる。"""
    for _d0, d1, r in splits:
        if d1 > d:
            price /= r
    return price


def eps_basis(eps, filed, price_date, splits, holds):
    """提出後〜価格日の分割で EPS を価格の基準にそろえる。提出日が段差をまたぐ・裏付けの無い段差があれば None。
    （提出前の分割は 10-K の EPS が反映済み。）"""
    for _d0, d1 in holds:
        if filed < d1 <= price_date:
            return None
    for d0, d1, r in splits:
        if d1 > price_date or d1 <= filed:
            continue
        if d0 < filed:
            return None
        eps /= r
    return eps


def segment_of(d, holds):
    """境目（保留・会社分離）をいくつ越えた後か。違う番号の価格どうしは比べない。"""
    return sum(1 for _d0, d1 in holds if d1 <= d)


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
        debt, how = pas.pick_debt(vals, e)
        if how and how.endswith("(partial)"):
            debt = None                       # 一部のタグの値は総額ではないので出さない
        ok = eq is not None and eq > 0
        out.append({"fy_end": pas.int_to_date(e).isoformat(), "net_income_usd": int(ni[e]),
                    "equity_usd": "" if eq is None else int(eq), "debt_usd": "" if debt is None else int(debt),
                    "roe": ni[e] / eq if ok else "",
                    "debt_to_equity": debt / eq if ok and debt is not None else "",
                    "debt_tag": how or ""})
    return out


def restore_rows(rows, rets, a_ret):
    """(i) 版の社数と成績を、戻した会社を含む構成で計算し直す。rets: 構成の各社の {窓: (成績, 途中終了)}。"""
    out = []
    for r in rows:
        if r["version"] == "i" and r["status"] == "ok":
            h = r["window_years"]
            entries = [x[h] for x in rets]
            r = dict(r, n_portfolio=len(entries), n_b_pass=len(entries),
                     port_return=psim.portfolio_return(entries, "i", a_ret[h], 0))
        out.append(r)
    return out


def prereg_median(year):
    """事前登録の結果にある、その年の PER の中央値。"""
    with open(PREREG_COHORTS, encoding="utf-8") as f:
        return next(Fraction(r["per_median"]) for r in csv.DictReader(f)
                    if int(r["cohort_year"]) == year and r["version"] == "i" and r["status"] == "ok")


def load_checked_debt(path=DEBT_CHECKED):
    """{(cik, 期末 ISO): (有利子負債の総額（ドル）, その 10-K の提出日)}。"""
    with open(path, encoding="utf-8") as f:
        return {(int(r["cik"]), r["fy_end"]): (float(r["debt_usd"]), date.fromisoformat(r["filed"]))
                for r in csv.DictReader(f)}


def checked_total(checked, cik, fy_end, F):
    """判定日 F までに提出された書類で確かめた総額。無ければ None。"""
    total, filed = checked.get((cik, fy_end), (None, None))
    return total if total is not None and filed <= F else None


def apply_checked_debt(snaps, checked, F):
    """参照決算期の総額が確かめてある会社の借入を置き換える（A 段はこのあと判定し直す）。"""
    out = dict(snaps)
    for c, s in snaps.items():
        total = checked_total(checked, c, s["end"].isoformat(), F)
        if total is not None:
            out[c] = dict(s, debt=total, debt_tag=CHECKED_TAG)
    return out


def total_debt_snaps(snaps, checked, F):
    """一部のタグだけの借入は使わない（確かめた総額があればそれ）。"""
    out = {}
    for c, s in snaps.items():
        if str(s.get("debt_tag") or "").endswith("(partial)"):
            s = dict(s, debt=None, debt_tag=None)
        out[c] = s
    return apply_checked_debt(out, checked, F)


def load_recalc():
    """直した計算の {年: 選んだ CIK の集合} と {年: 5 年の行（母数と PER の中央値）}。"""
    picks = {}
    with open(RECALC_PICKS, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            picks.setdefault(int(r["cohort_year"]), set()).add(int(r["cik"]))
    with open(RECALC_COHORTS, encoding="utf-8") as f:
        cohorts = {int(r["cohort_year"]): r for r in csv.DictReader(f)
                   if r["stage"] == RECALC_STAGE and r["window_years"] == "5"}
    for y, r in cohorts.items():
        if len(picks.get(y, ())) != int(r["n_b_pass"]):
            raise SystemExit("直した計算の選定と社数が合わない: %s" % y)
    return picks, cohorts


def checked_history(rows, cik, checked, F):
    """推移の借入。確かめた会社は総額の期だけを出す（一部のタグの値と混ぜない）。"""
    if not any(c == cik for c, _end in checked):
        return rows
    for h in rows:
        total = checked_total(checked, cik, h["fy_end"], F)
        eq = h["equity_usd"]
        if total is None:
            h.update(debt_usd="", debt_to_equity="")
        else:
            h.update(debt_usd=int(total), debt_to_equity=total / eq if eq != "" and eq > 0 else "",
                     debt_tag=CHECKED_TAG)
    return rows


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


def quarter_points(first_year, last):
    out = []
    for y in range(first_year, last.year + 1):
        for q, (m, d) in enumerate(((3, 31), (6, 30), (9, 30), (12, 31)), 1):
            if date(y, m, d) <= last:
                out.append(("%dQ%d" % (y, q), date(y, m, d)))
    return out


def fmt(v, key=""):
    if isinstance(v, Fraction):
        v = float(v)
    if isinstance(v, float):
        if key in ("per_ftd", "per_median", "close", "ftd_price"):
            return "%.2f" % v
        if key.startswith(("port_return", "return_diff", "per_median_")):
            return "%.8f" % v
        return "%.4f" % v
    return "" if v is None else v


# ---------- 副作用: SEC ----------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Sec:
    """sec.gov だけに、毎秒 1 回以下で要求する。403・429 は直ちに中止。User-Agent は表示も保存もしない。"""

    def __init__(self, ua_file=UA_FILE):
        with open(ua_file, encoding="utf-8") as f:
            self._ua = f.read().strip()
        self._op = urllib.request.build_opener(_NoRedirect)
        self._last = 0.0

    def get(self, url):
        """本文の bytes。404 は None。"""
        u = urllib.parse.urlsplit(url)
        if u.scheme != "https" or u.hostname not in ("www.sec.gov", "data.sec.gov"):
            raise SystemExit("SEC 以外には送らない: " + url)
        for attempt in range(3):
            time.sleep(max(0.0, SEC_INTERVAL - (time.monotonic() - self._last)))
            self._last = time.monotonic()
            try:
                req = urllib.request.Request(url, headers={"User-Agent": self._ua, "Accept-Encoding": "gzip"})
                with self._op.open(req, timeout=120) as r:
                    body = r.read()
                    return gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                if e.code < 500:
                    raise SystemExit("SEC が %d を返した。中止: %s" % (e.code, url)) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                pass
            time.sleep(10 * (attempt + 1))
        raise SystemExit("SEC から取れない（通信失敗）。中止: " + url)

    def json_to(self, url, path):
        """取得済みなら何もしない。404 は {"_http": 404} を置く。"""
        if os.path.exists(path):
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        body = self.get(url)
        pc.save_json(path, {"_http": 404} if body is None else json.loads(body))


# ---------- 副作用: 読み書き ----------

def dirs(root):
    return {k: os.path.join(root, k) for k in ("raw", "fsdsf", "work", "prereg", "pricecov", "prices", "recent")}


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


def prepare(root):
    """fsdsf/（全 form の sub と追加タグ）を、凍結コードが読む形（10-K 系の sub 8 列と num）にする。"""
    d = dirs(root)
    os.makedirs(d["prereg"], exist_ok=True)
    os.makedirs(d["pricecov"], exist_ok=True)
    for p in sorted(glob.glob(os.path.join(d["fsdsf"], "sub_*.tsv"))):
        with open(p, encoding="utf-8") as f:
            rows = [x[:8] for x in (line.rstrip("\n").split("\t") for line in f) if x[5] in pas.FORMS]
        write_tsv(os.path.join(d["prereg"], os.path.basename(p)), rows)
        num = os.path.basename(p).replace("sub_", "num_")
        dest = os.path.join(d["prereg"], num)
        if not os.path.exists(dest):
            os.link(os.path.join(d["fsdsf"], num), dest)
    tk = os.path.join(d["pricecov"], "tickers.json")
    if not os.path.exists(tk):
        shutil.copyfile(os.path.join(d["raw"], "meta", "tickers.json"), tk)


def load_extra(root):
    """EPS・社名・提出ファイル名の接頭辞（当時のティッカーの手がかり）を fsdsf/ から。"""
    d = dirs(root)["fsdsf"]
    meta, names, insts, eps = {}, {}, {}, {}
    for p in sorted(glob.glob(os.path.join(d, "sub_*.tsv"))):
        with open(p, encoding="utf-8") as f:
            for line in f:
                a, cik, _sic, _co, _st, form, _per, filed, name, inst = line.rstrip("\n").split("\t")
                if form not in pas.FORMS:
                    continue
                cik, filed = int(cik), int(filed)
                meta[a] = (cik, filed)
                names.setdefault(cik, []).append((filed, name))
                m = re.match(r"([a-z]{1,5})-?(?:20\d{6})", inst or "")
                if m:
                    insts.setdefault(cik, []).append((filed, m.group(1).upper()))
    for p in sorted(glob.glob(os.path.join(d, "ext_*.tsv"))):
        with open(p, encoding="utf-8") as f:
            for line in f:
                a, tag, dd, _q, val, _seg = line.rstrip("\n").split("\t")
                if tag == "EarningsPerShareDiluted" and a in meta:
                    eps.setdefault(meta[a][0], []).append((int(dd), meta[a][1], float(val)))
    for v in list(names.values()) + list(insts.values()):
        v.sort()
    return names, insts, eps


class Ftd:
    def __init__(self, directory):
        self.px, self.desc = {}, {}
        files = sorted(glob.glob(os.path.join(directory, "*.zip")))
        if not files:
            raise SystemExit("FTD のファイルが無い: " + directory)
        for p in files:
            with zipfile.ZipFile(p) as z:
                for n in z.namelist():
                    for line in io.TextIOWrapper(z.open(n), encoding="latin-1"):
                        x = line.rstrip("\r\n").split("|")
                        if len(x) < 6 or not x[0].isdigit():
                            continue
                        try:
                            price = float(x[-1])
                        except ValueError:
                            continue
                        s = norm_symbol(x[2])
                        if not s or price <= 0:
                            continue
                        d = prev_weekday(pas.to_date(x[0]))   # PRICE は受渡日の前日の終値
                        self.px.setdefault(s, {})[d] = price
                        self.desc.setdefault(s, {})[d] = sys.intern(x[4])
        self.n_files = len(files)
        self.latest = max(max(v) for v in self.px.values())


class Companies:
    """CIK ごとの FTD の価格系列（社名が合う日だけ）。先の候補の記号を優先する。"""

    def __init__(self, ftd, ticker_map, names, insts):
        self.ftd, self.ticker_map, self.names, self.insts = ftd, ticker_map, names, insts
        self._memo, self._ok = {}, {}

    def title(self, cik):
        if cik in self.ticker_map:
            return self.ticker_map[cik]["name"]
        return self.names[cik][-1][1] if cik in self.names else ""

    def symbols(self, cik):
        out = [norm_symbol(t) for t in self.ticker_map.get(cik, {}).get("tickers", [])]
        out += [s for _f, s in reversed(self.insts.get(cik, []))]
        return list(dict.fromkeys(out))

    def _rows(self, cik, symbol, names):
        """その記号の、社名が合う日の {日付: (終値, 記号)}。"""
        out = {}
        for d, p in self.ftd.px.get(symbol, {}).items():
            desc = self.ftd.desc[symbol][d]
            key = (cik, desc)
            if key not in self._ok:
                self._ok[key] = any(name_ok(n, desc) for n in names)
            if self._ok[key] and not symbol_excluded(cik, symbol, d):
                out[d] = (p, symbol)
        return out

    def series(self, cik):
        """{日付: (終値, 記号)}。現行の主なティッカーを軸にし、改称前の記号はその期間より前だけに使う
        （現行の記号の値が無い会社は、前後とも使う）。
        他の現行ティッカー（別の種類の株・優先株・社債）は、主な記号に値があれば混ぜない。"""
        if cik in self._memo:
            return self._memo[cik]
        names = {n for _f, n in self.names.get(cik, [])}
        names.add(self.title(cik))
        current = [norm_symbol(t) for t in self.ticker_map.get(cik, {}).get("tickers", [])]
        out = {}
        for s in current:
            out = self._rows(cik, s, names)
            if out:
                break
        from_current = bool(out)
        for _filed, s in reversed(self.insts.get(cik, [])):
            if s in current:
                continue
            rows = self._rows(cik, s, names)
            if not out:
                out = rows
                continue
            lo, hi = min(out), max(out)
            # 現行の記号がある会社の昔の記号は、改称前だけに使う（後の行は記号の再利用で別会社になる）
            out.update({d: v for d, v in rows.items() if d < lo or (d > hi and not from_current)})
        kept = drop_excursions([(d, out[d][0]) for d in sorted(out)])
        self._memo[cik] = {d: out[d] for d, _p in kept}
        return self._memo[cik]


def concept_path(root, tag, cik):
    return os.path.join(dirs(root)["work"], "c_%s_%d.json" % (tag, cik))


def load_concept(root, cik):
    """(分割比の事実, 株数の事実, 未取得があるか)。"""
    out, missing = [], False
    for tag in (SPLIT_TAG, SHARES_TAG):
        j = pc.load_json(concept_path(root, tag, cik))
        if j is None:
            missing = True
        rows = []
        for u in ((j or {}).get("units") or {}).values():
            for x in u:
                try:
                    rows.append((date.fromisoformat(x["end"]), float(x["val"])))
                except (KeyError, ValueError, TypeError):
                    continue
        out.append(sorted(set(rows)))
    return out[0], out[1], missing


class Steps:
    """CIK ごとの分割と保留。XBRL が未取得で段差がある CIK は need に積む。"""

    def __init__(self, root, companies, eps_rows):
        self.root, self.companies, self.eps_rows = root, companies, eps_rows
        self.need, self._memo = set(), {}

    def get(self, cik):
        if cik not in self._memo:
            s = self.companies.series(cik)
            steps = price_steps([(d, s[d][0]) for d in sorted(s)])
            splits, holds = [], []
            if steps:
                sp, sh, missing = load_concept(self.root, cik)
                if missing:
                    self.need.add(cik)
                splits, holds = classify_steps(steps, sp, sh, self.eps_rows.get(cik, []),
                                               self.companies.ftd.px.get(BENCH, {}))
            self._memo[cik] = override_steps(cik, splits, holds)
        return self._memo[cik]


def ftd_judge(cik, ref_end, F, window, companies, steps, eps_rows):
    """FTD の価格で PER。戻り値 dict: priced / reason / per（Fraction|None）/ symbol / price_date / price。"""
    out = {"priced": False, "reason": "", "per": None, "symbol": "", "price_date": None, "price": None}
    if not companies.symbols(cik):
        out["reason"] = "no_ticker"
        return out
    s = companies.series(cik)
    d = last_on_or_before(sorted(s), F, window)
    if d is None:
        out["reason"] = "no_price"
        return out
    price, sym = s[d]
    out.update(priced=True, symbol=sym, price_date=d, price=price)
    eps, filed = pick_filed_eps(eps_rows.get(cik, []), ref_end, F)
    if eps is None:
        out["reason"] = "no_eps"
        return out
    if eps <= 0:
        return out
    splits, holds = steps.get(cik)
    adj = eps_basis(eps, filed, d, splits, holds)
    if adj is None:
        out.update(priced=False, reason="split_unknown")
        return out
    if round(adj, 6) > 0:
        out["per"] = Fraction(str(price)) / Fraction(str(round(adj, 6)))
    return out


def snapshots(records, subs_by_cik, F):
    snaps = {}
    for cik, recs in records.items():
        s = pas.company_snapshot(recs, F, subs_by_cik.get(cik, []))
        if s is not None:
            snaps[cik] = s
    row, res = pas.a_stage(snaps)
    return snaps, row, res


def recent_ciks(root):
    d = dirs(root)["recent"]
    return sorted(int(os.path.basename(p)[3:13]) for p in glob.glob(os.path.join(d, "CIK*.json")))


def fetch_recent(root, as_of):
    """FSDS（2026Q3 まで）より後に 10-K を出した大きい会社の companyfacts。"""
    d = dirs(root)
    sec = Sec()
    os.makedirs(d["recent"], exist_ok=True)
    idx = os.path.join(d["recent"], "fullindex_%dq4.tsv" % FSDS_END.year)
    if not os.path.exists(idx):
        body = sec.get(pas.FULLINDEX_URL % (FSDS_END.year, 4))
        if body is None:
            raise SystemExit("full-index が無い")
        tmp = idx + ".gz"
        with open(tmp, "wb") as f:
            f.write(body if body[:2] == b"\x1f\x8b" else gzip.compress(body))
        write_tsv(idx, pas.filter_fullindex(tmp))
        os.remove(tmp)
    records, _subs, _fi = pas.load_cache(d["prereg"])
    with open(idx, encoding="utf-8") as f:
        ciks = {int(x[0]) for x in (line.rstrip("\n").split("\t") for line in f)
                if pas.to_int(FSDS_END) < int(x[1]) <= pas.to_int(as_of)}
    big = sorted(c for c in ciks
                 if any(r[2] == pas.ASSET_TAG and r[5] >= RECENT_MIN_ASSETS for r in records.get(c, [])))
    print("recent filers", len(ciks), "large", len(big), flush=True)
    for c in big:
        sec.json_to(COMPANYFACTS_URL % c, os.path.join(d["recent"], "CIK%010d.json" % c))
    stamp(root, "recent_fetched", date.today().isoformat())


def fetch_verify(root):
    """2011〜2021 の検証と同じ入力（社名・EPS は SEC、日足は Yahoo）。取得済みは取り直さない。"""
    d = dirs(root)
    ticker_map = pc.load_ticker_map(d["pricecov"])
    records, subs_by_cik, _fi = pas.load_cache(d["prereg"])
    ciks = set()
    for y in VERIFY_YEARS:
        ciks |= set(snapshots(records, subs_by_cik, pas.formation_date(y))[2])
    del records
    ciks = sorted(c for c in ciks if c in ticker_map)
    tickers = [psim.INDEX_TICKER] + sorted({pc.choose_ticker(ticker_map[c]["tickers"]) for c in ciks})
    print("universe CIKs", len(ciks), "tickers", len(tickers), flush=True)
    stamp(root, "market_fetched", date.today().isoformat())
    sec = Sec()
    for sub, url in (("submissions", pc.SUBMISSIONS_URL), ("eps", pc.EPS_URL)):
        for i, c in enumerate(ciks):
            sec.json_to(url % c, os.path.join(d["pricecov"], sub, "CIK%010d.json" % c))
            if i % 200 == 0:
                print(sub, i, "/", len(ciks), flush=True)
    os.makedirs(d["prices"], exist_ok=True)
    failed = []
    for i, t in enumerate(tickers):
        p = psim.price_path(d["prices"], t)
        if not os.path.exists(p):   # Yahoo には汎用の User-Agent だけを送る
            code, body = pc.fetch_json(pc.YAHOO_URL % (t, int(time.time()) + 86400), pc.YAHOO_UA, 1.0)
            if code in (200, 404) and body is not None:
                pc.save_json(p, {"_http": code, "body": body})
            else:
                failed.append(t)
                print("FAILED", t, code, flush=True)
        if i % 100 == 0:
            print("prices", i, "/", len(tickers), flush=True)
    print("price failures", len(failed), flush=True)


def fetch_splits(root):
    with open(os.path.join(root, "need_concepts.json"), encoding="utf-8") as f:
        need = json.load(f)
    sec = Sec()
    print("concepts for", len(need), "CIKs", flush=True)
    for i, c in enumerate(need):
        sec.json_to(CONCEPT_URL % (c, "us-gaap", SPLIT_TAG), concept_path(root, SPLIT_TAG, c))
        sec.json_to(CONCEPT_URL % (c, "dei", SHARES_TAG), concept_path(root, SHARES_TAG, c))
        if i % 100 == 0:
            print("concepts", i, "/", len(need), flush=True)


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: fmt(r.get(k, ""), k) for k in fields})


def compute(root, as_of, out_dir):
    import recalc_us as rc                    # recalc_us はこのモジュールを使うので、ここで読む
    d = dirs(root)
    meta = pc.load_json(os.path.join(root, "meta.json")) or {}
    data_end = date.fromisoformat(meta["market_fetched"])
    ticker_map = pc.load_ticker_map(d["pricecov"])
    index_series, why = pc.load_series(d["prices"], psim.INDEX_TICKER)
    if index_series is None:
        raise SystemExit("指数の系列が無い: " + why)
    names, insts, eps_rows = load_extra(root)
    ftd = Ftd(os.path.join(d["raw"], "ftd"))
    companies = Companies(ftd, ticker_map, names, insts)
    records, subs_by_cik, _fi = pas.load_cache(d["prereg"])
    latest_records, latest_eps, n_recent = dict(records), dict(eps_rows), 0
    for c in recent_ciks(root):
        facts = pc.load_json(os.path.join(d["recent"], "CIK%010d.json" % c))
        add = companyfacts_records(facts, FSDS_END, as_of)
        if add:
            latest_records[c] = sorted(records.get(c, []) + add)
            latest_eps[c] = eps_rows.get(c, []) + companyfacts_eps(facts, FSDS_END, as_of)
            n_recent += 1
    steps = Steps(root, companies, latest_eps)
    # 上場を終えた会社・後継に移った会社（data/recalc_events.csv）は、載せる価格の系列だけを直す。
    # 2022 年以降と直近の判定は companies のまま
    events = rc.load_events()
    traced = Companies(ftd, ticker_map, names, insts)
    rc.chain_overrides(traced, ftd, events)
    traced_steps = rc.SpinSteps(root, traced, latest_eps)
    traced_steps.events = events
    recalc_picks, recalc_cohorts = load_recalc()

    def source(c):
        return (traced, traced_steps) if c in events else (companies, steps)

    tg = [("april", y, pas.formation_date(y)) for y in VERIFY_YEARS + FTD_YEARS] + [("latest", "", as_of)]
    load = psim.load_stock_factory(ticker_map, d["pricecov"], d["prices"])
    verify_ctx = {y: psim.trading_calendar_context(index_series, y, data_end) for y in VERIFY_YEARS}
    fin = [snapshots(latest_records if k == "latest" else records, subs_by_cik, F) for k, _y, F in tg]
    checked = load_checked_debt()
    for i, (k, y, F) in enumerate(tg):
        if k == "april" and y in VERIFY_YEARS:
            continue                          # 事前登録の再現（下の突き合わせ）は当時の集計のまま
        snaps = apply_checked_debt(fin[i][0], checked, F)
        fin[i] = (snaps, *pas.a_stage(snaps))

    verify_results = {y: {} for y in VERIFY_YEARS}
    pops = {y: {c: fin[i][0][c]["end"] for c in fin[i][2]} for i, (k, y, _F) in enumerate(tg)
            if k == "april" and y in VERIFY_YEARS}
    for cik in sorted({c for p in pops.values() for c in p if c in ticker_map}):
        series, splits, sec_names, facts, flags = load(cik)
        for y, p in pops.items():
            if cik in p:
                verify_results[y][cik] = psim.evaluate_stock(series, splits, sec_names, facts, p[cik],
                                                             verify_ctx[y], flags)

    picks, hist, cover, sim_rows, internal, judged = [], [], [], [], [], []
    for i, (kind, year, F) in enumerate(tg):
        snaps, arow, res = fin[i]
        pop = {c: snaps[c]["end"] for c in res}
        a_pass = {c for c, r in res.items() if r["a_ok"]}
        verify = kind == "april" and year in VERIFY_YEARS
        window = LATEST_WINDOW if kind == "latest" else APRIL_WINDOW
        eps_src = latest_eps if kind == "latest" else eps_rows
        basis = "backtest" if verify else "ftd"
        base = {"kind": kind, "cohort_year": year, "as_of": F.isoformat(), "per_basis": basis}
        row = dict(base, n_population=len(pop), n_a_pass=len(a_pass),
                   n_debt_missing_fail=arow["n_debt_missing_fail"], debt_missing_share=arow["debt_missing_share"])
        if verify:
            results = verify_results[year]
            per_med, b = b_stage(pop, a_pass, results)
            rows = psim.simulate_cohort(year, pop, a_pass, results, ticker_map, verify_ctx[year], n_draws=1)
            first = rows[0]
            if first["n_b_pass"] != len(b) or first["per_median"] != per_med:
                raise SystemExit("B 段が凍結コードと一致しない: %s" % year)
            restored = [c for c in PREREG_RESTORE.get(year, []) if c not in b]
            if restored:
                b = sorted(b + restored)
                per_med = prereg_median(year)
                rows = restore_rows(rows, [results[c]["ret"] for c in b], verify_ctx[year]["a_ret"])
            sim_rows.extend(rows)
            formation = verify_ctx[year]["F_eff"]
            eps_ok = sum(1 for c in a_pass if c in results and results[c]["priced"] and results[c]["eps_pos"])
            row.update({k: first[k] for k in ("n_pool", "n_a_priced", "n_unjudged", "unjudged_rate",
                                              "n_a_no_ticker", "n_a_check_fail")},
                       n_a_no_price=first["n_a_not_fetched"] + first["n_a_series_fail"],
                       n_a_split_unknown=0, n_a_no_eps=first["n_a_priced"] - eps_ok)
            for c in b:
                for h, v in sorted(results[c]["ret"].items()):
                    if v is not None:
                        internal.append({"cohort_year": year, "cik": c, "window_years": h,
                                         "return": v[0], "ended_early": int(v[1])})
            # 載せるのは直した計算の選定。指標と中央値も借入の総額で判定し直した値にする
            snaps = total_debt_snaps(snaps, checked, F)
            _arow, res = pas.a_stage(snaps)
            pop = {c: snaps[c]["end"] for c in res}
            a_pass = {c for c, r in res.items() if r["a_ok"]}
            r5 = recalc_cohorts[year]
            b, per_med = sorted(recalc_picks[year]), Fraction(r5["per_median"])
            if not set(b) <= a_pass:
                raise SystemExit("直した計算の選定が A 段と合わない: %s" % year)
            row = dict(base, n_population=len(pop), n_pool=int(r5["n_pool"]), n_a_pass=int(r5["n_a_pass"]),
                       n_a_priced=int(r5["n_a_pass"]) - int(r5["n_unjudged"]), n_unjudged=int(r5["n_unjudged"]),
                       unjudged_rate=int(r5["n_unjudged"]) / int(r5["n_a_pass"]))
        else:
            results = {c: ftd_judge(c, pop[c], F, window, companies, steps, eps_src) for c in pop}
            per_med, b = b_stage(pop, a_pass, results)
            formation = last_on_or_before(sorted(ftd.px[BENCH]), F, window)
            n_priced = sum(1 for c in a_pass if results[c]["priced"])
            reasons = [results[c]["reason"] for c in a_pass]
            row.update(n_pool=sum(1 for r in results.values() if r["priced"]), n_a_priced=n_priced,
                       n_unjudged=len(a_pass) - n_priced, unjudged_rate=(len(a_pass) - n_priced) / len(a_pass),
                       n_a_no_ticker=reasons.count("no_ticker"), n_a_no_price=reasons.count("no_price"),
                       n_a_check_fail=0, n_a_split_unknown=reasons.count("split_unknown"),
                       n_a_no_eps=reasons.count("no_eps"))
        base["formation_date"] = formation.isoformat()
        cover.append(dict(row, formation_date=formation.isoformat(), n_picks=len(b)))
        judged.append({"kind": kind, "year": year, "F": F, "window": window, "per_median": per_med,
                       "selected": set(b), "pop": pop, "eps": eps_src, "basis": basis})
        src = latest_records if kind == "latest" else records
        for c in b:
            co, st = source(c) if verify else (companies, steps)
            ref = ftd_judge(c, pop[c], F, window, co, st, eps_src)
            metrics = pick_metrics(snaps, res, c)
            picks.append(dict(
                base, **metrics, cik=c, company_name=companies.title(c),
                in_prereg_test=int(verify),
                ticker=(pc.choose_ticker(ticker_map[c]["tickers"]) if verify and c in ticker_map else ref["symbol"]),
                per_ftd=None if ref["per"] is None else float(ref["per"]), per_median=float(per_med),
                ftd_symbol=ref["symbol"], ftd_price_date=ref["price_date"], ftd_price=ref["price"]))
            rows_c = checked_history(history_rows(src[c], F), c, checked, F)
            hist.extend(dict(h, kind=kind, cohort_year=year, as_of=F.isoformat(), cik=c) for h in rows_c)

    chosen = sorted(set().union(*(j["selected"] for j in judged)))
    per_rows, price_rows, track_rows = [], [], []
    spy = ftd.px[BENCH]
    quarters = quarter_points(2011, ftd.latest)
    for c in chosen:
        co, st = source(c)
        for j in judged:
            if c not in j["pop"]:
                continue
            r = ftd_judge(c, j["pop"][c], j["F"], j["window"], co, st, j["eps"])
            if r["per"] is None and c not in j["selected"]:
                continue
            per_rows.append({"cik": c, "kind": j["kind"], "cohort_year": j["year"],
                             "per_ftd": None if r["per"] is None else float(r["per"]),
                             "ftd_price_date": r["price_date"], "per_median": float(j["per_median"]),
                             "per_median_basis": j["basis"], "selected": int(c in j["selected"])})
        s = co.series(c)
        splits, holds = st.get(c)
        breaks = segment_breaks(c, holds)
        spin = (events.get(c) or {}).get("spin")
        if spin and all(abs((d1 - spin[0]).days) > 14 for _d0, d1 in breaks):
            breaks = sorted(breaks + [(spin[0] - timedelta(days=1), spin[0])], key=lambda h: h[1])
        common = sorted(set(s) & set(spy))
        points = [(label, q, APRIL_WINDOW) for label, q in quarters]
        points += [("%d-04" % j["year"], j["F"], APRIL_WINDOW) for j in judged
                   if j["kind"] == "april" and c in j["selected"]]
        points.append(("latest", as_of, LATEST_WINDOW))
        n_priced = 0
        for label, q, window in sorted(points, key=lambda x: (x[1], x[0])):
            dd = last_on_or_before(common, q, window)
            if dd is None:
                continue
            n_priced += "Q" in label
            price_rows.append({"cik": c, "point": label, "point_date": q, "price_date": dd, "ftd_symbol": s[dd][1],
                               "close": s[dd][0], "close_split_adjusted": adjusted_close(s[dd][0], dd, splits),
                               "spy_close": "%.2f" % spy[dd], "segment": segment_of(dd, breaks)})
        first_sel = min(j["F"] for j in judged if c in j["selected"])
        dates = sorted(s)
        track_rows.append({
            "cik": c, "company_name": companies.title(c), "first_selected": first_sel,
            "ftd_symbols": " ".join(sorted({v[1] for v in s.values()})),
            "first_price_date": dates[0] if dates else "", "last_price_date": dates[-1] if dates else "",
            "last_close": "%.2f" % s[dates[-1]][0] if dates else "",
            "price_stopped": int(not dates or (ftd.latest - dates[-1]).days > LATEST_WINDOW),
            "splits_applied": " ".join("%s:%.4g" % (d1.isoformat(), r) for _d0, d1, r in splits),
            "hold_dates": " ".join(d1.isoformat() for _d0, d1 in breaks),
            "n_quarters": len(quarters), "n_quarters_priced": n_priced})

    with open(PREREG_COHORTS, encoding="utf-8") as f:
        checks = check_rows(sim_rows, list(csv.DictReader(f)))
    with open(os.path.join(root, "need_concepts.json"), "w", encoding="utf-8") as f:
        json.dump(sorted(steps.need | traced_steps.need), f)
    os.makedirs(out_dir, exist_ok=True)
    for name, fields, rows in (("picks_us.csv", PICK_FIELDS, picks), ("picks_us_history.csv", HISTORY_FIELDS, hist),
                               ("picks_us_per.csv", PER_FIELDS, per_rows),
                               ("picks_us_prices.csv", PRICE_FIELDS, price_rows),
                               ("picks_us_tracking.csv", TRACK_FIELDS, track_rows),
                               ("picks_us_coverage.csv", COVERAGE_FIELDS, cover),
                               ("picks_us_check.csv", CHECK_FIELDS, checks)):
        write_csv(os.path.join(out_dir, name), fields, rows)
    with open(os.path.join(out_dir, "picks_us.meta.json"), "w", encoding="utf-8") as f:
        json.dump({"as_of": as_of.isoformat(), "yahoo_fetched": meta.get("market_fetched"),
                   "ftd_files": ftd.n_files, "ftd_latest_price_date": ftd.latest.isoformat(),
                   "fsds_end": FSDS_END.isoformat(), "n_recent_filers_merged": n_recent,
                   "series_rule": "orig"}, f, sort_keys=True)
        f.write("\n")
    write_csv(os.path.join(root, "internal_stock_returns.csv"),
              ["cohort_year", "cik", "window_years", "return", "ended_early"], internal)
    print("picks", len(picks), "companies", len(chosen), "checks", len(checks),
          "n_match", sum(r["n_match"] for r in checks), "return_match", sum(r["return_match"] for r in checks),
          "need_concepts", len(steps.need | traced_steps.need))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prepare", "fetch-recent", "fetch-verify", "fetch-splits", "compute"])
    ap.add_argument("--cache-root", default=DEFAULT_CACHE_ROOT)
    ap.add_argument("--as-of", default=DEFAULT_AS_OF)
    ap.add_argument("--out-dir", default=DATA)
    a = ap.parse_args(argv)
    as_of = date.fromisoformat(a.as_of)
    if a.cmd == "prepare":
        prepare(a.cache_root)
    elif a.cmd == "fetch-recent":
        fetch_recent(a.cache_root, as_of)
    elif a.cmd == "fetch-verify":
        fetch_verify(a.cache_root)
    elif a.cmd == "fetch-splits":
        fetch_splits(a.cache_root)
    else:
        compute(a.cache_root, as_of, a.out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
