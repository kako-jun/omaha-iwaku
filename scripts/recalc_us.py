"""直した計算（Issue #69）。手法の正本は docs/recalc-method.md、結果は docs/recalc-results.md。

事前登録の凍結コードと build_picks_us.py は変更せず、関数を呼ぶ。キャッシュは --cache-root（build_picks_us と同じ）で、
追加の取得物は <cache-root>/recalc69/ に置く。取得済みは取り直さない（途中から再開できる）。

  uv run --with numpy python3 scripts/recalc_us.py fetch-ftd       # SEC
  uv run --with numpy python3 scripts/recalc_us.py fetch-filings   # SEC
  uv run --with numpy python3 scripts/recalc_us.py compute         # ネットワーク無し。足りない取得物の一覧も書く
  uv run --with numpy python3 scripts/recalc_us.py fetch-extra     # SEC（compute が書いた一覧）→ compute をもう一度
  uv run --with numpy python3 scripts/recalc_us.py extra           # 追加の版 → fetch-extra → extra をもう一度
Yahoo 由来の会社ごとの値はキャッシュにだけ書く。
"""
import argparse
import bisect
import csv
import glob
import io
import json
import os
import sys
import zipfile
from datetime import date, timedelta

import build_picks_us as b
import prereg_a_stage as pas
import prereg_price_coverage as pc
import prereg_simulation as psim

EVENTS = os.path.join(b.DATA, "recalc_events.csv")
OUT_COHORTS = os.path.join(b.DATA, "recalc_us_cohorts.csv")
OUT_SUMMARY = os.path.join(b.DATA, "recalc_us_summary.csv")
OUT_COUNTS = os.path.join(b.DATA, "recalc_us_exits.csv")
FTD_URLS = ("https://www.sec.gov/files/data/fails-deliver-data/cnsfails%s.zip",
            "https://www.sec.gov/files/data/frequently-requested-foia-document-fails-deliver-data/cnsfails%s.zip")
DIV_TAGS = ("CommonStockDividendsPerShareDeclared", "CommonStockDividendsPerShareCashPaid")
SUBMISSIONS_OLD = "https://data.sec.gov/submissions/"
BUY_DAYS = 15            # 形成日の前後で価格を採る日数
GAP_DAYS = 45            # 評価日の前にこれより長く価格が無ければ「途切れた」
MATCH_TOL = 0.05         # Yahoo と FTD が同じ証券とみなす価格の差
ACQ_FORMS = ("DEFM14A", "DEFM14C", "SC TO-T", "SC 14D9", "SC 13E3", "PREM14A", "S-4")
CATEGORIES = ("bankrupt", "acquired", "continued", "not_traded", "otc", "unknown")

# (名前, 系列の規則, 借入を総額にする, 株価を埋める, 退出の扱い, 感度)
STAGES = [
    ("0r_reproduced", "orig", False, False, None, ""),
    ("1_listed_equity", "listed_equity", False, False, None, ""),
    ("2_total_debt", "listed_equity", True, False, None, ""),
    ("3_filled_last_price", "listed_equity", True, True, "last", ""),
    ("4_by_reason", "listed_equity", True, True, "reason", ""),
    ("4s_proceeds_to_index", "listed_equity", True, True, "reason", "to_index"),
    ("4s_unknown_zero", "listed_equity", True, True, "reason", "unknown_zero"),
    ("4s_no_ftd_dividend", "listed_equity", True, True, "reason", "no_dividend"),
]
COHORT_FIELDS = ["stage", "cohort_year", "window_years", "status", "n_a_pass", "n_unjudged", "n_pool", "per_median",
                 "n_b_pass", "n_b_filled", "n_b_exit", "n_b_exit_bankrupt", "n_b_exit_acquired",
                 "n_b_exit_unverified", "n_b_gap", "port_return", "a_return", "excess", "win", "T", "quantile"]
SUMMARY_FIELDS = ["stage", "version", "window_years", "n_valid", "n_wins", "median_excess", "median_T", "state"]
COUNT_FIELDS = ["scope", "category", "n_companies", "n_company_years", "n_value_verified"]


# ---------- 純粋関数 ----------

def total_debt_snaps(snaps, checked, F):
    """一部のタグだけの借入は使わない（確かめた総額があればそれ）。"""
    out = {}
    for c, s in snaps.items():
        if str(s.get("debt_tag") or "").endswith("(partial)"):
            s = dict(s, debt=None, debt_tag=None)
        out[c] = s
    return b.apply_checked_debt(out, checked, F)


def dividend_rates(facts):
    """[(期末, 年率)]。通期の値（無ければ四半期の 4 倍）。同じ期間は最初の提出値（当時の株数の基準）。"""
    annual, quarter = {}, {}
    for f in facts:
        try:
            start, end = date.fromisoformat(f["start"]), date.fromisoformat(f["end"])
            val, filed = float(f["val"]), f["filed"]
        except (KeyError, ValueError, TypeError):
            continue
        days = (end - start).days
        dest = annual if 330 <= days <= 400 else quarter if 75 <= days <= 105 else None
        if dest is not None and val >= 0 and (end not in dest or filed < dest[end][0]):
            dest[end] = (filed, val)
    out = {e: v for e, (_f, v) in annual.items()}
    for e, (_f, v) in quarter.items():
        if not any(abs((e - a).days) < 330 for a in annual):
            out[e] = v * 4
    return sorted(out.items())


def rate_at(rates, d):
    """d を含む会計年度の年率。まだ出ていない年度は直近の値（400 日まで）。"""
    for end, v in rates:
        if d <= end < d + timedelta(days=366):
            return v
    past = [v for end, v in rates if d - timedelta(days=400) <= end < d]
    return past[-1] if past else 0.0


def reinvest_factor(rates, prices, dates, start, stop):
    """(start, stop] の四半期末ごとに年率の 1/4 をその時の価格で再投資した株数の倍率。"""
    f = 1.0
    y, m = start.year, ((start.month - 1) // 3) * 3 + 3
    while True:
        q = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
        if q > stop:
            return f
        if q > start:
            i = bisect.bisect_right(dates, q) - 1
            if i >= 0 and (q - dates[i]).days <= 100:
                dq = rate_at(rates, q) / 4.0
                if dq < prices[dates[i]] * 0.25:          # 桁違いの値は使わない
                    f *= 1.0 + dq / prices[dates[i]]
        m += 3
        if m > 12:
            y, m = y + 1, 3


def fdate(key):
    """開始の指定。int は事前登録の年（4 月末）、date はその日。"""
    return pas.formation_date(key) if isinstance(key, int) else key


def calendar_context(index, F_fin, data_end):
    """psim.trading_calendar_context と同じ計算を、任意の開始日で。"""
    dates = index["dates"]
    i = pc.last_bar_index(dates, F_fin)
    ctx = {"F_fin": F_fin, "F_eff": dates[i], "E": {}, "reached": {}, "a_ret": {}, "buy_idx": i + 1}
    buy = psim.adj_forward(index, i + 1)
    for h in psim.HORIZONS:
        E = pas.add_months(ctx["F_eff"], 12 * h)
        ctx["E"][h] = E
        ctx["reached"][h] = E <= data_end and dates[-1] >= E - timedelta(days=pc.END_GRACE_DAYS)
        ctx["a_ret"][h] = None
        if ctx["reached"][h] and buy is not None:
            sell = psim.adj_back(index, pc.last_bar_index(dates, E))
            ctx["a_ret"][h] = sell / buy - 1.0
    return ctx


def series_cutoff(filings):
    """この日より後の同じ記号の値は別の会社とみなす日。買収の完了（8-K の 2.01・3.01・5.01）の 10 日後と、
    最後の定期報告（10-K・10-Q）の 150 日後の早い方。定期報告が無ければ None。filings: filing_rows の形。"""
    periodic = [d for d, f, *_ in filings if f.startswith(("10-K", "10-Q"))]
    cuts = [max(periodic) + timedelta(days=150)] if periodic else []
    for d, form, items, *_ in filings:
        if form.startswith("8-K") and {"2.01", "3.01", "5.01"} <= set(items.split(",")):
            cuts.append(d + timedelta(days=10))
            break
    return min(cuts) if cuts else None


def drop_spin_splits(splits, spin_dates):
    """確かめた会社分離の値下がりを分割と読んだものを捨てる（分けた会社の価値を二重に数えない）。"""
    return [s for s in splits if all(abs((s[1] - d).days) > 14 for d in spin_dates)]


def merge_rates(declared, paid):
    """期間ごとに宣言を使い、宣言の無い期間は支払いで補う。"""
    out = dict(paid)
    out.update(dict(declared))
    return sorted(out.items())


def index_value(index, d):
    i = pc.last_bar_index(index["dates"], d)
    return psim.adj_back(index, i)


def ftd_return(raw, splits, rates, F, E, event, mode, variant, index, acq_value, spin=None, gap_kind=None):
    """FTD の価格と配当の 1 社 1 窓の成績。raw: {日付: 終値}。event: dict|None（category, date）。
    戻り値 dict（ret, exit, verified, gap）。買値が無ければ None。"""
    dates = sorted(raw)
    after = [d for d in dates if F < d <= F + timedelta(days=BUY_DAYS)]
    before = [d for d in dates if F - timedelta(days=BUY_DAYS) <= d <= F]
    if not after and not before:
        return None
    buy = after[0] if after else before[-1]
    adj = {d: b.adjusted_close(raw[d], d, splits) for d in dates}
    out = {"ret": None, "exit": "", "verified": False, "gap": False}
    ev = event if event and event["date"] is not None and event["date"] <= E else None
    stop = max(ev["date"], buy) if ev else E
    i = bisect.bisect_right(dates, stop) - 1
    last = dates[max(i, bisect.bisect_left(dates, buy))]
    value = adj[last]
    if ev:
        out["exit"] = ev["category"]
        if mode == "reason":
            if ev["category"] == "bankrupt":
                value, out["verified"] = 0.0, True
            elif ev["category"] == "acquired" and acq_value is not None:
                value, out["verified"] = b.adjusted_close(acq_value, stop, splits), True
    elif (E - last).days > GAP_DAYS:
        out["gap"], out["exit"], stop = True, gap_kind(last) if gap_kind else "unknown", last
    if mode == "reason" and variant == "unknown_zero" and out["exit"] and not out["verified"] \
            and out["exit"] in ("unknown", "otc"):
        value = 0.0
    def factor(until):
        return 1.0 if variant == "no_dividend" else reinvest_factor(rates, raw, dates, buy, until)
    growth = value / adj[buy] * factor(stop)
    if spin and buy < spin[0] <= stop:                       # 分けた会社の株は受け取った時の価値（現金）で足す
        growth += b.adjusted_close(spin[1], spin[0], splits) / adj[buy] * factor(spin[0])
    if variant == "to_index" and out["exit"]:
        growth *= index_value(index, E) / index_value(index, stop)
    out["ret"] = growth - 1.0
    return out


def summarize(rows, stage, version, h):
    ents = [(r["excess"], r["T"]) for r in rows
            if r["stage"] == stage and r["version"] == version and r["window_years"] == h and r["status"] == "ok"]
    v = psim.window_verdict(ents, h)
    return {"stage": stage, "version": version, "window_years": h, "n_valid": v["n_valid"], "n_wins": v["n_wins"],
            "median_excess": v["median_excess"], "median_T": v["median_T"], "state": v["state"]}


def load_events(path=EVENTS):
    """{cik: dict}。日付は date、数値は float（空は None）。"""
    if not os.path.exists(path):
        return {}
    out = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["category"] not in CATEGORIES:
                raise SystemExit("区分が不正: " + r["category"])
            out[int(r["cik"])] = {
                "category": r["category"],
                "date": date.fromisoformat(r["event_date"]) if r["event_date"] else None,
                "yahoo": r["yahoo_ticker"], "ftd_symbols": r["ftd_symbols"].split(),
                "cash": float(r["cash_per_share"]) if r["cash_per_share"] else None,
                "ratio": float(r["stock_ratio"]) if r["stock_ratio"] else None,
                "acquirer": r["stock_symbol"], "spin": None,
                "div_cik": int(r["dividend_cik"]) if r.get("dividend_cik") else None}
            if r.get("spinoff_date"):
                out[int(r["cik"])]["spin"] = (date.fromisoformat(r["spinoff_date"]), float(r["spinoff_ratio"]),
                                              r["spinoff_symbol"])
    return out


# ---------- 副作用: 取得 ----------

def xdir(root, *p):
    return os.path.join(root, "recalc69", *p)


def fetch_ftd(root):
    out = xdir(root, "ftd")
    os.makedirs(out, exist_ok=True)
    raw = os.path.join(root, "raw", "ftd")
    for n in os.listdir(raw):
        if not os.path.exists(os.path.join(out, n)):
            os.link(os.path.join(raw, n), os.path.join(out, n))
    sec = b.Sec()
    for y in range(2011, 2027):
        for m in range(1, 13):
            for half in "ab":
                k = "%d%02d%s" % (y, m, half)
                dest = os.path.join(out, k + ".zip")
                if not "201103b" <= k <= "202611a" or os.path.exists(dest):
                    continue
                body = None
                for url in FTD_URLS:
                    body = sec.get(url % k)
                    if body and body[:2] == b"PK":
                        break
                if body and body[:2] == b"PK":
                    with open(dest + ".part", "wb") as f:
                        f.write(body)
                    os.replace(dest + ".part", dest)
                else:
                    print("FTD 無し", k, flush=True)


def filing_rows(root, cik):
    """提出書類の一覧 [(提出日, form, items, accession, 本文名)]（昇順）。"""
    j = pc.load_json(xdir(root, "submissions", "CIK%010d.json" % cik)) or {}
    fil = j.get("filings") or {}
    blocks = [fil.get("recent") or {}]
    for f in fil.get("files") or []:
        blocks.append(pc.load_json(xdir(root, "submissions", f["name"])) or {})
    out = []
    for x in blocks:
        n = len(x.get("filingDate") or [])
        for i in range(n):
            out.append((date.fromisoformat(x["filingDate"][i]), x["form"][i], (x.get("items") or [""] * n)[i],
                        x["accessionNumber"][i], (x.get("primaryDocument") or [""] * n)[i]))
    return sorted(out)


def fetch_submissions(root, ciks, sec):
    for i, c in enumerate(ciks):
        p = xdir(root, "submissions", "CIK%010d.json" % c)
        old = os.path.join(root, "pricecov", "submissions", "CIK%010d.json" % c)
        if not os.path.exists(p):
            if os.path.exists(old):
                os.makedirs(os.path.dirname(p), exist_ok=True)
                os.link(old, p)
            else:
                sec.json_to(pc.SUBMISSIONS_URL % c, p)
        for f in ((pc.load_json(p) or {}).get("filings") or {}).get("files") or []:
            if f.get("filingTo", "9999") >= "2011-01-01":
                sec.json_to(SUBMISSIONS_OLD + f["name"], xdir(root, "submissions", f["name"]))
        if i % 100 == 0:
            print("submissions", i, "/", len(ciks), flush=True)


def fetch_yahoo(root, tickers):
    prices = os.path.join(root, "prices")
    for t in sorted(set(tickers)):
        p = psim.price_path(prices, t)
        if os.path.exists(p):
            continue
        import time
        code, body = pc.fetch_json(pc.YAHOO_URL % (t, int(time.time()) + 86400), pc.YAHOO_UA, 1.0)
        if code in (200, 404) and body is not None:
            pc.save_json(p, {"_http": code, "body": body})
        else:
            print("FAILED", t, code, flush=True)


def fetch_filings(root):
    """株価が事前登録の方法で取れなかった母集団の会社の提出一覧と、listed_equity の候補の価格。"""
    w = World(root, light=True)
    ciks = set()
    for y in pas.COHORT_YEARS:
        ciks |= set(w.pop(y, False)[0])
    w._prepare_base(ciks)
    ciks = set()
    for y in pas.COHORT_YEARS:
        res = w.base_results(y, "orig", w.pop(y, False)[0])
        ciks |= {c for c in w.pop(y, False)[0] if not (c in res and res[c]["priced"])}
    fetch_yahoo(root, psim.fetch_ticker_set(w.tm, psim.universe_ciks(
        {y: {"pop": w.pop(y, False)[0]} for y in pas.COHORT_YEARS}, w.tm), "listed_equity"))
    fetch_submissions(root, sorted(ciks), b.Sec())


def fetch_extra(root):
    with open(xdir(root, "need.json"), encoding="utf-8") as f:
        need = json.load(f)
    sec = b.Sec()
    fetch_submissions(root, need["submissions"], sec)
    for i, c in enumerate(need["dividends"]):
        for tag in DIV_TAGS:
            sec.json_to(b.CONCEPT_URL % (c, "us-gaap", tag), xdir(root, "div", "%s_%d.json" % (tag, c)))
        if i % 100 == 0:
            print("dividends", i, "/", len(need["dividends"]), flush=True)
    for c in need["concepts"]:
        sec.json_to(b.CONCEPT_URL % (c, "us-gaap", b.SPLIT_TAG), b.concept_path(root, b.SPLIT_TAG, c))
        sec.json_to(b.CONCEPT_URL % (c, "dei", b.SHARES_TAG), b.concept_path(root, b.SHARES_TAG, c))
    for c in need["eps"]:
        sec.json_to(pc.EPS_URL % c, os.path.join(root, "pricecov", "eps", "CIK%010d.json" % c))
    fetch_yahoo(root, need["yahoo"])


# ---------- 計算 ----------

class SpinSteps(b.Steps):
    events = {}

    def get(self, cik):
        splits, holds = super().get(cik)
        spins = [d for c, d, _why in b.SPINOFF_CUTS if c == cik]
        spin = (self.events.get(cik) or {}).get("spin")
        if spin:
            spins.append(spin[0])
        return drop_spin_splits(splits, spins), holds


class FtdSubset(b.Ftd):
    """b.Ftd と同じ読み方で、使う記号だけを持つ（全期間の全銘柄はメモリに載らない）。"""

    def __init__(self, directory, symbols):
        self.px, self.desc = {}, {}
        files = sorted(glob.glob(os.path.join(directory, "*.zip")))
        if not files:
            raise SystemExit("FTD のファイルが無い: " + directory)
        days = {}
        for p in files:
            with zipfile.ZipFile(p) as z:
                for n in z.namelist():
                    for line in io.TextIOWrapper(z.open(n), encoding="latin-1"):
                        x = line.rstrip("\r\n").split("|")
                        if len(x) < 6 or not x[0].isdigit():
                            continue
                        s = b.norm_symbol(x[2])
                        if s not in symbols:
                            continue
                        try:
                            price = float(x[-1])
                        except ValueError:
                            continue
                        if price <= 0:
                            continue
                        if x[0] not in days:
                            days[x[0]] = b.prev_weekday(pas.to_date(x[0]))
                        d = days[x[0]]
                        self.px.setdefault(s, {})[d] = price
                        self.desc.setdefault(s, {})[d] = sys.intern(x[4])
        self.n_files = len(files)
        self.latest = max(max(v) for v in self.px.values())


class World:
    def __init__(self, root, light=False, keys=None):
        self.root = root
        self.keys = list(keys or pas.COHORT_YEARS)
        d = b.dirs(root)
        self.prices = d["prices"]
        self.tm = pc.load_ticker_map(d["pricecov"], with_exchange=True)
        self.records, self.subs, _ = pas.load_cache(d["prereg"])
        meta = pc.load_json(os.path.join(root, "meta.json"))
        self.data_end = date.fromisoformat(meta["market_fetched"])
        self.index, why = pc.load_series(d["prices"], psim.INDEX_TICKER)
        if self.index is None:
            raise SystemExit("指数の系列が無い: " + why)
        self.checked = b.load_checked_debt()
        self.loaders = {r: psim.load_stock_factory(self.tm, d["pricecov"], d["prices"], r) for r in psim.SERIES_RULES}
        self._snap, self._pop, self._base, self._rates = {}, {}, {}, {}
        self._yahoo = {}
        self.is_equity = psim.equity_checker(d["prices"])
        self.need = {k: set() for k in ("submissions", "dividends", "concepts", "eps", "yahoo")}
        if light:
            return
        self.events = load_events()
        names, insts, self.eps = b.load_extra(root)
        ciks = set()
        for y in self.keys:
            ciks |= set(self.pop(y, False)[0])
        self.co = b.Companies(None, self.tm, names, insts)
        symbols = {b.BENCH} | {x for c in ciks for x in self.co.symbols(c)}
        for ev in self.events.values():
            symbols |= set(ev["ftd_symbols"]) | {b.norm_symbol(ev["acquirer"])}
            if ev["spin"]:
                symbols.add(b.norm_symbol(ev["spin"][2]))
        self.ftd = self.co.ftd = FtdSubset(xdir(root, "ftd"), symbols)
        self._prepare_base(ciks)
        self._filings = {}
        self._chain_overrides()
        self._cut_gone(ciks)
        self.steps = SpinSteps(root, self.co, self.eps)
        self.steps.events = self.events

    def _chain_overrides(self):
        """後継の記号を、自社の系列の後ろ（無ければ全期間）につなぐ。消えた日より後は使わない。"""
        for c, ev in self.events.items():
            s = dict(self.co.series(c))
            names = {n for _f, n in self.co.names.get(c, [])} | {self.co.title(c)}
            for sym in ev["ftd_symbols"]:
                last = max(s) if s else None
                for d, p in self.ftd.px.get(sym, {}).items():
                    if (last is None or d > last) and any(b.name_ok(n, self.ftd.desc[sym][d]) for n in names):
                        s[d] = (p, sym)
            if ev["category"] in ("acquired", "bankrupt") and ev["date"]:
                s = {d: v for d, v in s.items() if d <= ev["date"]}
            self.co._memo[c] = s

    def _cut_gone(self, ciks):
        """手で確かめた表に無く、今の記号も無い会社の系列を、消えた日で打ち切る。"""
        for c in sorted(ciks):
            if c in self.tm or c in self.events or not self.co.symbols(c):
                continue
            cut = series_cutoff(self.filings(c))
            if cut is not None:
                self.co._memo[c] = {d: v for d, v in self.co.series(c).items() if d <= cut}

    def pop(self, year, total_debt):
        """(母集団 {cik: 参照決算期末}, A 段通過の集合)。"""
        key = (year, total_debt)
        if key not in self._pop:
            F = fdate(year)
            if year not in self._snap:
                self._snap[year] = b.snapshots(self.records, self.subs, F)[0]
            snaps = self._snap[year]
            if total_debt:
                snaps = total_debt_snaps(snaps, self.checked, F)
            _row, res = pas.a_stage(snaps)
            self._pop[key] = ({c: snaps[c]["end"] for c in res}, {c for c, r in res.items() if r["a_ok"]})
        return self._pop[key]

    def ctx(self, year):
        return calendar_context(self.index, fdate(year), self.data_end)

    def _prepare_base(self, ciks):
        """事前登録の方法の評価を、系列を 1 社ずつ読んで済ませる（系列は持ち続けない）。"""
        ctxs = {y: self.ctx(y) for y in self.keys}
        pops = {y: self.pop(y, False)[0] for y in self.keys}
        for c in sorted(ciks):
            if c not in self.tm:
                continue
            chosen = {r: pc.choose_by_rule(self.tm[c], r, self.is_equity) for r in psim.SERIES_RULES}
            for rule in psim.SERIES_RULES:
                if rule != "orig" and chosen[rule] == chosen["orig"]:
                    for y in pops:
                        if c in pops[y]:
                            self._base[(y, rule, c)] = self._base[(y, "orig", c)]
                    continue
                series, splits, names, facts, flags = self.loaders[rule](c)
                for y in pops:
                    if c in pops[y]:
                        self._base[(y, rule, c)] = psim.evaluate_stock(series, splits, names, facts, pops[y][c],
                                                                       ctxs[y], flags)

    def base_results(self, year, rule, pop):
        return {c: self._base[(year, rule, c)] for c in pop if (year, rule, c) in self._base}

    def filings(self, cik):
        if cik not in self._filings:
            if not os.path.exists(xdir(self.root, "submissions", "CIK%010d.json" % cik)):
                self.need["submissions"].add(cik)
            self._filings[cik] = filing_rows(self.root, cik)
        return self._filings[cik]

    def rates(self, cik):
        if cik in self._rates:
            return self._rates[cik]
        out = self._own_rates(cik)
        succ = (self.events.get(cik) or {}).get("div_cik")       # 後継の登録者の配当を後ろにつなぐ
        if succ:
            out = out + [(e, v) for e, v in self._own_rates(succ) if not out or e > out[-1][0]]
        self._rates[cik] = out
        return out

    def _own_rates(self, cik):
        by_tag = []
        for tag in DIV_TAGS:
            j = pc.load_json(xdir(self.root, "div", "%s_%d.json" % (tag, cik)))
            if j is None:
                self.need["dividends"].add(cik)
            by_tag.append(dividend_rates(((j or {}).get("units") or {}).get("USD/shares") or []))
        return merge_rates(*by_tag)

    def same_security(self, series, splits, cik, F):
        """Yahoo の系列と FTD の価格が F の前後で一致するか（社名が合う FTD の行だけ）。"""
        diffs = []
        for d, (p, _sym) in self.co.series(cik).items():          # 当時の記号の、社名が合う行
            if F - timedelta(days=BUY_DAYS) <= d <= F:
                i = pc.last_bar_index(series["dates"], d)
                if i >= 0 and series["dates"][i] == d and series["close"][i]:
                    close = float(psim.unadjusted_close(series["close"][i], d, splits))
                    diffs.append(abs(p / close - 1))
        return bool(diffs) and sorted(diffs)[len(diffs) // 2] <= MATCH_TOL

    def yahoo(self, ticker):
        if ticker not in self._yahoo:
            d = pc.load_json(psim.price_path(self.prices, ticker))
            if d is None:
                self.need["yahoo"].add(ticker)
                return None, []
            series, _why = pc.parse_series(d.get("body"))
            splits = psim.parse_splits(d.get("body"), series["meta"].get("gmtoffset") or 0) if series else []
            self._yahoo[ticker] = (series, splits)
        return self._yahoo[ticker]

    def yahoo_by_check(self, cik, end, year, res):
        """社名照合だけで落ちた会社、持株会社化などで後継の記号を持つ会社を、価格の一致を確かめて Yahoo で評価する。"""
        ev = self.events.get(cik)
        ticker = ev["yahoo"] if ev and ev["yahoo"] else None
        if ticker is None:
            if not res or res["reason"] != "check_fail:name_mismatch":
                return None
            ticker = pc.choose_by_rule(self.tm[cik], "listed_equity", self.is_equity)
        series, splits = self.yahoo(ticker)
        if series is None:
            return None
        ctx = self.ctx(year)
        if not self.same_security(series, splits, cik, ctx["F_eff"]):
            return None
        epsj = pc.load_json(os.path.join(self.root, "pricecov", "eps", "CIK%010d.json" % cik))
        if epsj is None:
            self.need["eps"].add(cik)
        facts = ((epsj or {}).get("units") or {}).get("USD/shares") or []
        meta = series["meta"]
        out = psim.evaluate_stock(series, splits, [meta.get("longName") or meta.get("shortName") or ""],
                                  facts, end, ctx, {})
        return out if out["priced"] else None

    def event_for(self, cik, F, E):
        """退出の出来事。手で確かめた表を優先し、無い会社は 8-K 1.03 だけを倒産とする。"""
        ev = self.events.get(cik)
        if ev:
            if ev["category"] in ("acquired", "bankrupt") and ev["date"] and ev["date"] > F:
                return ev
            return None
        for d, form, items, _a, _doc in self.filings(cik):
            if F < d <= E and form.startswith("8-K") and "1.03" in items.split(","):
                return {"category": "bankrupt", "date": d, "cash": None, "ratio": None, "acquirer": ""}
        return None

    def auto_category(self, cik, last):
        """手で確かめていない会社の、途切れの区分（報告の件数用）。"""
        for d, form, items, _a, _doc in self.filings(cik):
            if last - timedelta(days=60) <= d <= last + timedelta(days=270):
                if form in ACQ_FORMS[:5] or (form.startswith("8-K") and {"2.01", "5.01"} & set(items.split(","))
                                             and "3.01" in items):
                    return "acquired"
        return "unknown"

    def acquisition_value(self, ev):
        """1 株あたりの対価（現金＋株式×完了日の相手の価格）。確かめられなければ None。"""
        if not ev or ev["category"] != "acquired" or (ev["cash"] is None and ev["ratio"] is None):
            return None
        value = ev["cash"] or 0.0
        if ev["ratio"]:
            sym = b.norm_symbol(ev["acquirer"])
            px = self.ftd.px.get(sym, {})
            d = b.last_on_or_before(sorted(px), ev["date"], 10)
            if d is None:
                return None
            value += ev["ratio"] * px[d]
        return value

    def spin_value(self, cik):
        """(分離の日, 親 1 株あたりの価値)。書類で比を確かめた分離だけ。"""
        spin = (self.events.get(cik) or {}).get("spin")
        if not spin:
            return None
        px = self.ftd.px.get(b.norm_symbol(spin[2]), {})
        after = sorted(d for d in px if spin[0] < d <= spin[0] + timedelta(days=BUY_DAYS))
        return (spin[0], spin[1] * px[after[0]]) if after else None

    def results(self, year, rule, pop, fill, mode, variant):
        """simulate_cohort に渡す results と、会社ごとの内訳。"""
        ctx = self.ctx(year)
        F = fdate(year)
        res = self.base_results(year, rule, pop)
        info = {}
        if not fill:
            return res, info
        for c, end in pop.items():
            if c in res and res[c]["priced"]:
                continue
            ev = self.events.get(c)
            if ev and ev["category"] == "not_traded":
                continue
            alt = self.yahoo_by_check(c, end, year, res.get(c))
            if alt is not None:
                res[c] = alt
                info[c] = {"source": "yahoo_checked"}
                continue
            j = b.ftd_judge(c, end, F, BUY_DAYS, self.co, self.steps, self.eps)
            if not j["priced"]:
                continue
            series = self.co.series(c)
            raw = {d: v[0] for d, v in series.items()}
            splits, _holds = self.steps.get(c)
            rates = self.rates(c)
            ret, meta, ok = {}, {"source": "ftd", "h": {}}, True
            for h in psim.HORIZONS:
                if not ctx["reached"][h]:
                    continue
                E = ctx["E"][h]
                event = self.event_for(c, ctx["F_eff"], E)
                r = ftd_return(raw, splits, rates, ctx["F_eff"], E, event, mode, variant, self.index,
                               self.acquisition_value(event), self.spin_value(c),
                               None if ev else lambda last, c=c: self.auto_category(c, last))
                if r is None:
                    ok = False
                    break
                ret[h] = (r["ret"], False)
                meta["h"][h] = r
            if ok:
                res[c] = {"priced": True, "reason": "", "per": j["per"], "eps_pos": j["per"] is not None, "ret": ret,
                          "sub_missing": False, "eps_missing": False}
                info[c] = meta
        return res, info


def run_stage(w, stage, years):
    name, rule, total, fill, mode, variant = stage
    rows, detail = [], []
    for y in years:
        pop, a_pass = w.pop(y, total)
        if fill:
            drop = {c for c, ev in w.events.items() if ev["category"] == "not_traded"}
            pop = {c: v for c, v in pop.items() if c not in drop}
            a_pass = a_pass - drop
        res, info = w.results(y, rule, pop, fill, mode, variant)
        sim = psim.simulate_cohort(y, pop, a_pass, res, w.tm, w.ctx(y))
        _med, picks = b.b_stage(pop, a_pass, res)
        for r in sim:
            h = r["window_years"]
            r = dict(r, stage=name)
            if r["version"] == "i":
                meta = [info[c]["h"][h] for c in picks if c in info and h in info[c].get("h", {})]
                r.update(n_b_filled=sum(1 for c in picks if c in info),
                         n_b_exit=sum(1 for m in meta if m["exit"]),
                         n_b_exit_bankrupt=sum(1 for m in meta if m["exit"] == "bankrupt"),
                         n_b_exit_acquired=sum(1 for m in meta if m["exit"] == "acquired"),
                         n_b_exit_unverified=sum(1 for m in meta if m["exit"] and not m["verified"]),
                         n_b_gap=sum(1 for m in meta if m["gap"]))
            rows.append(r)
        for c in picks:
            for h, v in res[c]["ret"].items():
                m = info.get(c, {}).get("h", {}).get(h, {})
                detail.append({"stage": name, "cohort_year": y, "window_years": h, "cik": c,
                               "name": w.co.title(c), "source": info.get(c, {}).get("source", "yahoo"),
                               "ret": None if v is None else v[0], "exit": m.get("exit", ""),
                               "verified": int(m.get("verified", False))})
    return rows, detail


def write(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        wr.writeheader()
        for r in rows:
            wr.writerow({k: psim.fmt(r.get(k, "")) for k in fields})


def exit_counts(w, years):
    """いずれかの年の A 段通過で事前登録の方法では株価が無かった会社を、区分ごとに数える。"""
    cy, scope_a, scope_pool = {}, set(), set()
    for y in years:
        pop, a_pass = w.pop(y, True)
        res = w.base_results(y, "listed_equity", pop)
        for c in a_pass:
            if not (c in res and res[c]["priced"]):
                scope_a.add(c)
                cy[c] = cy.get(c, 0) + 1
    out = []
    for cat in CATEGORIES + ("not_listed_in_table",):
        if cat == "not_listed_in_table":
            ciks = [c for c in scope_a if c not in w.events]
        else:
            ciks = [c for c in scope_a if c in w.events and w.events[c]["category"] == cat]
        out.append({"scope": "a_pass_unpriced", "category": cat, "n_companies": len(ciks),
                    "n_company_years": sum(cy[c] for c in ciks),
                    "n_value_verified": sum(1 for c in ciks if w.events.get(c, {}).get("category") == "bankrupt"
                                            or w.acquisition_value(w.events.get(c)) is not None)})
    return out, sorted(scope_a)


def quarter_starts(first, last):
    out = []
    for y in range(first.year, last.year + 1):
        out += [d for d in (date(y, 1, 31), date(y, 4, 30), date(y, 7, 31), date(y, 10, 31)) if first <= d <= last]
    return out


def extra(root, out_dir):
    """追加の版: 四半期ごとの開始（5・10 年）と、2022 年以降の開始（1・3 年）。順位（無作為抽出）は出さない。"""
    sets = [("quarterly", (5, 10), quarter_starts(date(2011, 4, 30), date(2021, 10, 31))),
            ("recent", (1, 3), quarter_starts(date(2022, 1, 31), date(2025, 10, 31)))]
    rows, need = [], {}
    keep = psim.HORIZONS
    try:
        for name, horizons, keys in sets:
            psim.HORIZONS = horizons
            w = World(root, keys=keys)
            for stage in (STAGES[0], STAGES[4]):
                _n, rule, total, fill, mode, variant = stage
                for k in keys:
                    pop, a_pass = w.pop(k, total)
                    if fill:
                        drop = {c for c, ev in w.events.items() if ev["category"] == "not_traded"}
                        pop = {c: v for c, v in pop.items() if c not in drop}
                        a_pass = a_pass - drop
                    res, info = w.results(k, rule, pop, fill, mode, variant)
                    _med, picks = b.b_stage(pop, a_pass, res)
                    ctx = w.ctx(k)
                    for h in horizons:
                        got = [res[c]["ret"][h][0] for c in picks if res[c]["ret"].get(h) is not None]
                        if not ctx["reached"][h] or not got:
                            continue
                        port = psim.mean_exact(got)
                        rows.append({"set": name, "stage": stage[0], "start": k.isoformat(), "window_years": h,
                                     "n_b_pass": len(picks), "n_no_return": len(picks) - len(got),
                                     "n_unjudged": sum(1 for c in a_pass if not (c in res and res[c]["priced"])),
                                     "n_b_unverified": sum(1 for c in picks if c in info and
                                                           info[c].get("h", {}).get(h, {}).get("exit") and
                                                           not info[c]["h"][h]["verified"]),
                                     "port_return": port, "a_return": ctx["a_ret"][h],
                                     "excess": port - ctx["a_ret"][h]})
                print(name, stage[0], "done", flush=True)
            w.need["concepts"] |= w.steps.need
            for k2, v in w.need.items():
                need.setdefault(k2, set()).update(v)
            del w
    finally:
        psim.HORIZONS = keep
    with open(xdir(root, "need.json"), "w", encoding="utf-8") as f:
        json.dump({k: sorted(v) for k, v in need.items()}, f)
    summary = []
    for name, horizons, _keys in sets:
        for stage in (STAGES[0], STAGES[4]):
            for h in horizons:
                ex = [r["excess"] for r in rows
                      if r["set"] == name and r["stage"] == stage[0] and r["window_years"] == h]
                if ex:
                    summary.append({"set": name, "stage": stage[0], "window_years": h, "n_starts": len(ex),
                                    "n_wins": sum(1 for x in ex if x > 0),
                                    "median_excess": psim.median_fraction(ex)})
    os.makedirs(out_dir, exist_ok=True)
    write(os.path.join(out_dir, "recalc_us_extra.csv"),
          ["set", "stage", "start", "window_years", "n_b_pass", "n_no_return", "n_unjudged", "n_b_unverified",
           "port_return", "a_return", "excess"], rows)
    write(os.path.join(out_dir, "recalc_us_extra_summary.csv"),
          ["set", "stage", "window_years", "n_starts", "n_wins", "median_excess"], summary)
    print("need", {k: len(v) for k, v in need.items()})


def compute(root, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    w = World(root)
    years = list(pas.COHORT_YEARS)
    rows, detail = [], []
    for stage in STAGES:
        r, d = run_stage(w, stage, years)
        rows += r
        detail += d
        print(stage[0], "done", flush=True)
    summary = [summarize(rows, s[0], v, h) for s in STAGES for v in psim.VERSIONS for h in psim.HORIZONS]
    counts, scope_a = exit_counts(w, years)
    w.need["concepts"] |= w.steps.need
    with open(xdir(root, "need.json"), "w", encoding="utf-8") as f:
        json.dump({k: sorted(v) for k, v in w.need.items()}, f)
    with open(xdir(root, "a_unpriced.json"), "w", encoding="utf-8") as f:
        json.dump(scope_a, f)
    write(os.path.join(out_dir, os.path.basename(OUT_COHORTS)), COHORT_FIELDS,
          [r for r in rows if r["version"] == "i"])
    write(os.path.join(out_dir, os.path.basename(OUT_SUMMARY)), SUMMARY_FIELDS, summary)
    write(os.path.join(out_dir, os.path.basename(OUT_COUNTS)), COUNT_FIELDS, counts)
    write(xdir(root, "detail.csv"),
          ["stage", "cohort_year", "window_years", "cik", "name", "source", "ret", "exit", "verified"], detail)
    print("need", {k: len(v) for k, v in w.need.items()})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch-ftd", "fetch-filings", "fetch-extra", "compute", "extra"])
    ap.add_argument("--cache-root", default=b.DEFAULT_CACHE_ROOT)
    ap.add_argument("--out-dir", default=b.DATA)
    a = ap.parse_args(argv)
    if a.cmd == "compute":
        compute(a.cache_root, a.out_dir)
    elif a.cmd == "extra":
        extra(a.cache_root, a.out_dir)
    else:
        {"fetch-ftd": fetch_ftd, "fetch-filings": fetch_filings, "fetch-extra": fetch_extra}[a.cmd](a.cache_root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
