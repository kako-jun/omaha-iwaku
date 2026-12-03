"""複数クラス銘柄の系列選び（--series-rule、Issue #16）と inventory-multiclass のテスト。架空データ・ネットワーク無し。"""
import csv
import json
from datetime import date, timedelta

import pytest

import prereg_price_coverage as pc
import prereg_simulation as sim


def test_group_tickers_default_unchanged_and_exchange_optional():
    rows = [[1, "A", "AAA", "OTC"], [1, "A", "AAB", "Nasdaq"], [2, "B", "BBB", None]]
    assert pc.group_tickers(rows) == {1: {"name": "A", "tickers": ["AAA", "AAB"]}, 2: {"name": "B", "tickers": ["BBB"]}}
    g = pc.group_tickers(rows, with_exchange=True)
    assert g[1]["exchanges"] == {"AAA": "OTC", "AAB": "Nasdaq"} and g[2]["exchanges"] == {"BBB": None}


@pytest.mark.parametrize("ex,expected", [("NYSE", True), ("Nasdaq", True), ("CBOE", True), ("nasdaq", True),
                                         ("TXSE", True), ("txse", True), ("NYSE American", False), ("BATS", False), ("OTC", False), ("", False), (None, False), ("Pink", False)])
def test_is_listed(ex, expected):
    assert pc.is_listed(ex) is expected


def test_listed_exchanges_fixed_to_observed_values():
    assert pc.LISTED_EXCHANGES == ("NYSE", "NASDAQ", "CBOE", "TXSE")


def test_listed_equity_choice():
    f = pc.choose_listed_equity
    eq = lambda *ok: (lambda t: t in ok)
    allq = lambda t: True
    assert f(["AAA", "BBB"], {"AAA": "OTC", "BBB": "OTC"}, allq) == "AAA"                # 上場なし → 従来
    assert f(["FISI", "FIISO"], {"FISI": "Nasdaq", "FIISO": "OTC"}, allq) == "FISI"
    assert f(["AAA", "ZZZ"], {"AAA": "OTC", "ZZZ": "NYSE"}, allq) == "ZZZ"                # 上場＋OTC → 上場優先
    assert f(["CCC", "BBB"], {"CCC": "NYSE", "BBB": "Nasdaq"}, allq) == "BBB"            # 上場複数 → 辞書順
    assert f(["AAA", "BBB"], {"AAA": None, "BBB": "CBOE"}, allq) == "BBB"                # 空欄は後回し
    assert f(["AAA", "BBB"], {"AAA": None, "BBB": ""}, allq) == "AAA"                    # 全部空欄 → 従来
    assert f(["AAA", "BBB"], None, allq) == "AAA" and f([], {}, allq) is None
    # EQUITY の条件: 上場でも EQUITY でなければ飛ばす（AMJB = NYSE の ETN → JPM）
    ex = {"AMJB": "NYSE", "JPM": "NYSE"}
    assert f(["AMJB", "JPM"], ex, eq("JPM")) == "JPM"
    assert f(["AMJB", "JPM"], ex, eq("AMJB", "JPM")) == "AMJB"                           # どちらも EQUITY なら辞書順
    assert f(["AAA", "ZZZ"], {"AAA": "OTC", "ZZZ": "NYSE"}, eq("AAA")) == "AAA"          # 上場が EQUITY でない → 全体の辞書順（orig）
    assert f(["BBB", "AAA"], {"AAA": "NYSE", "BBB": "NYSE"}, eq()) == "AAA"              # EQUITY が 1 つも無い → orig
    assert f(["AAA", "BBB"], {"AAA": "NYSE", "BBB": "NYSE"}, None) == "AAA"              # is_equity 無し = どれも EQUITY と確認できない → orig
    assert f(["AAA", "BBB"], {"AAA": "OTC", "BBB": "NYSE"}, eq("AAA")) == "AAA"          # OTC の EQUITY は数えない（orig に落ちた結果が AAA）


def test_candidate_tickers():
    e = {"tickers": ["C", "B", "A"], "exchanges": {"A": "OTC", "B": "TXSE", "C": "nyse"}}
    assert pc.candidate_tickers(e) == ["B", "C"] and pc.candidate_tickers({"tickers": ["A"]}) == []


def test_choose_by_rule():
    e = {"name": "X", "tickers": ["BBB", "AAA"], "exchanges": {"AAA": "OTC", "BBB": "NYSE"}}
    assert pc.choose_by_rule(e, "orig") == "AAA" == pc.choose_ticker(e["tickers"])
    assert pc.choose_by_rule(e, "listed_equity", lambda t: True) == "BBB"
    assert pc.choose_by_rule(e, "listed_equity") == "AAA"                                # キャッシュ無し → EQUITY と確認できない
    assert pc.choose_by_rule({"name": "X", "tickers": ["BBB", "AAA"]}, "listed_equity", lambda t: True) == "AAA"
    with pytest.raises(ValueError):
        pc.choose_by_rule(e, "x")


def test_rule_suffix_and_default_names():
    assert sim.rule_suffix("orig") == "" and sim.rule_suffix("listed_equity") == "_listed_equity"
    assert sim.fetch_missing_total({"sim_fetch_missing": {"a": 1, "b": 2}}) == 3
    assert sim.fetch_missing_total({"sim_fetch_missing": {"a": 1}}, "listed_equity") is None
    assert sim.fetch_missing_total({"sim_fetch_missing_listed_equity": {"a": 0}}, "listed_equity") == 0


def _series(start, n, c0, c1, itype="EQUITY"):
    dates = [start + timedelta(days=i) for i in range(n)]
    close = [c0] + [c1] * (n - 1)
    return {"meta": {"instrumentType": itype}, "dates": dates, "close": close, "adj": list(close)}


def test_inventory_rows_missing_tolerant():
    tm = pc.group_tickers([[1, "A", "AAA", "OTC"], [1, "A", "ABB", "Nasdaq"], [2, "B", "BBB", "NYSE"],
                           [3, "C", "CCC", "NYSE"], [3, "C", "CCD", "OTC"]], with_exchange=True)
    sets = {2010: {"pop": {1: date(2009, 12, 31), 2: date(2009, 12, 31)}, "a_pass": set()},
            2011: {"pop": {3: date(2010, 12, 31)}, "a_pass": set()}}
    have = {"ABB": _series(date(2010, 1, 4), 3, 10.0, 12.0), "CCC": _series(date(2010, 1, 4), 3, 1.0, 2.0, "ETF"), "CCD": {"meta": {}, "dates": [], "close": [], "adj": []}}
    eq = lambda tk: ((have.get(tk) or {}).get("meta") or {}).get("instrumentType") == "EQUITY"
    rows = sim.inventory_rows(sets, tm, have.get, eq)
    assert [(r["cik"], r["ticker"]) for r in rows] == [(1, "AAA"), (1, "ABB"), (3, "CCC"), (3, "CCD")]   # 単一ティッカーの CIK 2 は出ない
    aaa, abb, ccc, ccd = rows
    assert aaa["n_days"] == "" and aaa["instrument_type"] == "" and aaa["first_close"] == ""              # キャッシュ無し → 空欄
    assert aaa["chosen_orig"] == 1 and aaa["chosen_listed_equity"] == 0
    assert abb["chosen_orig"] == 0 and abb["chosen_listed_equity"] == 1 and abb["is_listed"] == 1
    assert (abb["instrument_type"], abb["first_date"], abb["n_days"], abb["first_close"], abb["last_close"]) == \
        ("EQUITY", "2010-01-04", 3, 10.0, 12.0)
    assert ccc["chosen_orig"] == 1 and ccc["chosen_listed_equity"] == 1       # NYSE だが ETF（EQUITY でない）→ 該当なし → orig に落ちて CCC
    assert ccd["chosen_listed_equity"] == 0 and ccc["instrument_type"] == "ETF"
    assert ccd["n_days"] == "" and ccd["first_date"] == ""                                                # 空の系列でも落ちない


def test_main_inventory_writes_csv(tmp_path, monkeypatch, capsys):
    tm = pc.group_tickers([[1, "A", "AAA", "OTC"], [1, "A", "ABB", "Nasdaq"]], with_exchange=True)
    sets = {2010: {"pop": {1: date(2009, 12, 31)}, "a_pass": set()}}
    monkeypatch.setattr(pc, "load_ticker_map", lambda cache, with_exchange=False: tm)
    monkeypatch.setattr(pc, "load_cohort_sets", lambda p: sets)
    out = tmp_path / "sub" / "inv.csv"
    assert sim.main(["inventory-multiclass", "--prices", str(tmp_path / "none"), "--inventory-out", str(out)]) == 0
    rows = list(csv.DictReader(open(out, encoding="utf-8")))
    assert [r["ticker"] for r in rows] == ["AAA", "ABB"] and rows[0]["n_days"] == ""
    assert "AAA" in capsys.readouterr().out


def _write_price(prices, ticker, itype, long_name):
    import gzip
    body = {"chart": {"result": [{"meta": {"longName": long_name, "instrumentType": itype, "gmtoffset": 0}, "timestamp": [1262649600],
                                  "indicators": {"quote": [{"close": [10.0]}], "adjclose": [{"adjclose": [10.0]}]}}]}}
    with gzip.open(prices / (ticker + ".json.gz"), "wt") as f:
        json.dump({"_http": 200, "body": body}, f)


def test_cached_instrument_type_and_equity_checker(tmp_path):
    prices = tmp_path / "prices"
    prices.mkdir()
    _write_price(prices, "EQ", "EQUITY", "n")
    _write_price(prices, "ETN", "ETF", "n")
    with open(prices / "BAD.json.gz", "wb") as f:       # 壊れた形（本文が空）でも落ちない
        import gzip
        f.write(gzip.compress(b'{"body": null}'))
    chk = sim.equity_checker(str(prices))
    assert chk("EQ") and not chk("ETN") and not chk("BAD") and not chk("NOFILE")      # キャッシュ無しは EQUITY と確認できない
    assert sim.cached_instrument_type(str(prices), "NOFILE") is None


def test_load_stock_factory_rule_selects_series(tmp_path):
    prices = tmp_path / "prices"
    prices.mkdir()
    tm = pc.group_tickers([[1, "A", "AAA", "OTC"], [1, "A", "ZZZ", "NYSE"], [2, "B", "BBB", "NYSE"], [2, "B", "BCC", "NYSE"]],
                          with_exchange=True)
    _write_price(prices, "AAA", "EQUITY", "NAME AAA")
    _write_price(prices, "ZZZ", "EQUITY", "NAME ZZZ")
    _write_price(prices, "BBB", "ETF", "NAME BBB")        # 上場だが EQUITY でない
    _write_price(prices, "BCC", "EQUITY", "NAME BCC")
    got = lambda rule, cik: sim.load_stock_factory(tm, str(tmp_path), str(prices), rule)(cik)[0]["meta"]["longName"]
    assert got("orig", 1) == "NAME AAA" and got("listed_equity", 1) == "NAME ZZZ"
    assert got("orig", 2) == "NAME BBB" and got("listed_equity", 2) == "NAME BCC"
    (prices / "BCC.json.gz").unlink()                      # 候補のキャッシュが無い → EQUITY と確認できない → orig に落ちる
    assert got("listed_equity", 2) == "NAME BBB"


def test_fetch_ticker_set():
    tm = pc.group_tickers([[1, "A", "AAA", "OTC"], [1, "A", "ZZZ", "NYSE"], [1, "A", "ZZY", "Nasdaq"], [2, "B", "BBB", "NYSE"],
                           [3, "C", "CCC", "OTC"], [3, "C", "CCD", "OTC"]], with_exchange=True)
    assert sim.fetch_ticker_set(tm, [1, 2, 3], "orig") == {"AAA", "BBB", "CCC"}
    # 複数ティッカーの CIK の上場ティッカー全部＋現行の選び（fallback 用）。単一ティッカーの CIK は増えない
    assert sim.fetch_ticker_set(tm, [1, 2, 3], "listed_equity") == {"AAA", "ZZZ", "ZZY", "BBB", "CCC"}
    with pytest.raises(ValueError):
        sim.fetch_ticker_set(tm, [1], "x")


# ---------- compute の統合（小さな架空キャッシュ。tests/test_prereg_simulation.py の部品を使う） ----------

def _small(tmp_path, multiclass=False):
    import test_prereg_simulation as t
    pre, cov, prices = t._write_small_cache(tmp_path)
    meta = json.loads((cov / "meta.json").read_text())
    meta["sim_fetch_missing_listed_equity"] = {"submissions": 0, "eps": 0, "prices": 0}
    (cov / "meta.json").write_text(json.dumps(meta))
    if multiclass:      # CIK 1 に、辞書順で先の OTC ティッカー T0（系列なし）を足す
        rows = json.loads((cov / "tickers.json").read_text())["data"] + [[1, "Acme Corp", "T0", "OTC"]]
        (cov / "tickers.json").write_text(json.dumps({"data": rows}))
    return t, pre, cov, prices


def test_compute_listed_equity_same_as_orig_without_multiclass(tmp_path):
    t, pre, cov, prices = _small(tmp_path)
    p1, o1, v1 = t._run_compute(tmp_path, pre, cov, prices, "orig")
    out = tmp_path / "ef.csv"
    p2, o2, v2 = t._run_compute(tmp_path, pre, cov, prices, "ef", "--series-rule", "listed_equity")
    assert p1.returncode == 0 and p2.returncode == 0, p1.stderr + p2.stderr
    assert o1.read_bytes() == o2.read_bytes() and v1.read_bytes() == v2.read_bytes()
    assert json.loads((tmp_path / "c_ef.csv.meta.json").read_text())["series_rule"] == "listed_equity"
    assert "series_rule" not in json.loads((tmp_path / "c_orig.csv.meta.json").read_text())   # 既定の meta は不変
    assert (cov / "sim_no_market_data_listed_equity.csv").exists()


def test_compute_listed_equity_changes_series_when_multiclass(tmp_path):
    t, pre, cov, prices = _small(tmp_path, multiclass=True)
    p1, o1, _ = t._run_compute(tmp_path, pre, cov, prices, "orig")
    p2, o2, _ = t._run_compute(tmp_path, pre, cov, prices, "ef", "--series-rule", "listed_equity")
    assert p1.returncode == 0 and p2.returncode == 0, p1.stderr + p2.stderr
    # orig は T0（系列なし）を選ぶので CIK 1 が価格なしになり、listed_equity（T1）と結果が変わる
    assert o1.read_bytes() != o2.read_bytes()


def test_compute_listed_equity_never_overwrites_main_outputs(tmp_path):
    t, pre, cov, prices = _small(tmp_path)
    import os
    main_out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "prereg_simulation_cohorts.csv")
    p, _o, _v = t._run_compute(tmp_path, pre, cov, prices, "x", "--series-rule", "listed_equity", "--out", main_out)
    assert p.returncode != 0 and "主結果" in (p.stderr + p.stdout)


def test_default_output_names_actually_written(tmp_path, monkeypatch):
    """既定名（DEFAULT_OUT 等）で実際に出る: orig は主結果の名前、listed_equity は接尾辞つき。出力先は tmp に差し替える。"""
    t, pre, cov, prices = _small(tmp_path)
    od = tmp_path / "o"
    od.mkdir()
    monkeypatch.setattr(sim, "DEFAULT_OUT", str(od / "prereg_simulation_cohorts.csv"))
    monkeypatch.setattr(sim, "DEFAULT_VERDICT", str(od / "prereg_simulation_verdict.csv"))
    base = ["compute", "--cache", str(cov), "--prereg-cache", str(pre), "--prices", str(prices)]
    assert sim.main(base) == 0
    assert sorted(x.name for x in od.iterdir()) == ["prereg_simulation_cohorts.csv", "prereg_simulation_cohorts.csv.meta.json",
                                                    "prereg_simulation_verdict.csv"]
    assert sim.main(base + ["--series-rule", "listed_equity"]) == 0
    names = {x.name for x in od.iterdir()}
    assert {"prereg_simulation_cohorts_listed_equity.csv", "prereg_simulation_verdict_listed_equity.csv",
            "prereg_simulation_cohorts_listed_equity.csv.meta.json"} <= names


def test_guard_uses_realpath_and_rejects_orig_into_listed_equity_name(tmp_path):
    import os
    t, pre, cov, prices = _small(tmp_path)
    main_out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "prereg_simulation_cohorts.csv")
    link = tmp_path / "link.csv"
    os.symlink(main_out, link)                      # symlink 経由でも主結果を指すものは拒否
    p, _o, _v = t._run_compute(tmp_path, pre, cov, prices, "x", "--series-rule", "listed_equity", "--out", str(link))
    assert p.returncode != 0 and "主結果" in (p.stderr + p.stdout)
    p, _o, _v = t._run_compute(tmp_path, pre, cov, prices, "y", "--out", str(tmp_path / "c_listed_equity.csv"))
    assert p.returncode != 0 and "listed_equity.csv" in (p.stderr + p.stdout)     # orig で改訂版の名前は拒否
    assert not (tmp_path / "c_listed_equity.csv").exists()


def test_exchange_summary_and_inventory_header(tmp_path, monkeypatch, capsys):
    tm = pc.group_tickers([[1, "A", "AAA", "OTC"], [1, "A", "ABB", "Nasdaq"], [2, "B", "BBB", None], [3, "C", "CCC", "Weird"]],
                          with_exchange=True)
    assert sim.exchange_summary(tm) == [("", 1, False), ("Nasdaq", 1, True), ("OTC", 1, False), ("Weird", 1, False)]
    sets = {2010: {"pop": {1: date(2009, 12, 31)}, "a_pass": set()}}
    monkeypatch.setattr(pc, "load_ticker_map", lambda cache, with_exchange=False: tm)
    monkeypatch.setattr(pc, "load_cohort_sets", lambda p: sets)
    assert sim.main(["inventory-multiclass", "--prices", str(tmp_path), "--inventory-out", str(tmp_path / "i.csv")]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("# exchange values") and "'Weird' 1 not-listed" in out[4] and "'Nasdaq' 1 listed" in out[2]
    assert any(l.startswith("# LISTED_EXCHANGES not seen") and "'NYSE'" in l for l in out)
    assert next(l for l in out if not l.startswith("#")).startswith("cik,name")        # CSV は # 行のあと


def _upd(args):
    cache, i = args
    sim.update_meta(cache, lambda m: m.__setitem__("k%d" % i, i))


def test_update_meta_keeps_concurrent_updates(tmp_path):
    import multiprocessing as mp
    (tmp_path / "meta.json").write_text(json.dumps({"keep": 1}))
    with mp.get_context("fork").Pool(8) as pool:
        pool.map(_upd, [(str(tmp_path), i) for i in range(32)])
    m = json.loads((tmp_path / "meta.json").read_text())
    assert m == dict({"keep": 1}, **{"k%d" % i: i for i in range(32)})
    sim.update_meta(str(tmp_path), lambda m: m.setdefault("keep", 99))
    assert json.loads((tmp_path / "meta.json").read_text())["keep"] == 1


def test_update_meta_waits_for_lock(tmp_path):
    """ロック保持中は別スレッドの更新が待たされる（ロックを外すとここで落ちる）。"""
    import threading
    import time
    done = threading.Event()
    th = threading.Thread(target=lambda: (sim.update_meta(str(tmp_path), lambda m: m.__setitem__("x", 1)), done.set()))
    with sim.meta_lock(str(tmp_path)):
        th.start()
        assert not done.wait(0.4)
    assert done.wait(5)
    th.join()
    assert json.loads((tmp_path / "meta.json").read_text()) == {"x": 1}


def test_inventory_choice_matches_compute_when_series_empty_but_meta_equity(tmp_path):
    """系列が取れない（timestamp が空）が meta は EQUITY の候補は、compute でも inventory でも EQUITY 候補として同じに選ばれる。"""
    import gzip
    prices = tmp_path / "prices"
    prices.mkdir()
    tm = pc.group_tickers([[1, "A", "AAA", "OTC"], [1, "A", "BBB", "NYSE"], [1, "A", "CCC", "NYSE"]], with_exchange=True)
    for tk, body in (("AAA", None), ("BBB", {"chart": {"result": [{"meta": {"instrumentType": "EQUITY"}, "timestamp": [],
                                                                    "indicators": {"quote": [{"close": []}], "adjclose": [{"adjclose": []}]}}]}}),
                     ("CCC", None)):
        _write_price(prices, tk, "EQUITY", "n") if body is None else None
        if body is not None:
            with gzip.open(prices / (tk + ".json.gz"), "wt") as f:
                json.dump({"_http": 200, "body": body}, f)
    chk = sim.equity_checker(str(prices))
    chosen_compute = pc.choose_by_rule(tm[1], "listed_equity", chk)
    sets = {2010: {"pop": {1: date(2009, 12, 31)}, "a_pass": set()}}

    def load_series(tk):
        d = pc.load_json(sim.price_path(str(prices), tk))
        return pc.parse_series(d["body"])[0]
    assert load_series("BBB") is None                          # 系列としては取れない
    rows = sim.inventory_rows(sets, tm, load_series, chk)
    assert chosen_compute == "BBB"                              # 飛ばさない（meta が EQUITY なら候補）
    assert [r["ticker"] for r in rows if r["chosen_listed_equity"]] == [chosen_compute]
