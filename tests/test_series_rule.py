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


def test_exchange_first_choice():
    f = pc.choose_ticker_exchange_first
    assert f(["AAA", "BBB"], {"AAA": "OTC", "BBB": "OTC"}) == "AAA"            # OTC のみ → 従来
    assert f(["FISI", "FIISO"], {"FISI": "Nasdaq", "FIISO": "OTC"}) == "FISI"
    assert f(["AAA", "ZZZ"], {"AAA": "OTC", "ZZZ": "NYSE"}) == "ZZZ"            # 取引所あり＋OTC → 取引所優先
    assert f(["CCC", "BBB"], {"CCC": "NYSE", "BBB": "Nasdaq"}) == "BBB"        # 取引所複数 → 辞書順
    assert f(["AAA", "BBB"], {"AAA": None, "BBB": "CBOE"}) == "BBB"            # 空欄は後回し
    assert f(["AAA", "BBB"], {"AAA": None, "BBB": ""}) == "AAA"                # 全部空欄 → 従来
    assert f(["AAA", "BBB"], None) == "AAA" and f([], {}) is None


def test_choose_by_rule_orig_ignores_exchange():
    e = {"name": "X", "tickers": ["BBB", "AAA"], "exchanges": {"AAA": "OTC", "BBB": "NYSE"}}
    assert pc.choose_by_rule(e, "orig") == "AAA" == pc.choose_ticker(e["tickers"])
    assert pc.choose_by_rule(e, "exchange_first") == "BBB"
    assert pc.choose_by_rule({"name": "X", "tickers": ["BBB", "AAA"]}, "exchange_first") == "AAA"   # 取引所情報なし
    with pytest.raises(ValueError):
        pc.choose_by_rule(e, "x")


def test_rule_suffix_and_default_names():
    assert sim.rule_suffix("orig") == "" and sim.rule_suffix("exchange_first") == "_exchange_first"
    assert sim.fetch_missing_total({"sim_fetch_missing": {"a": 1, "b": 2}}) == 3
    assert sim.fetch_missing_total({"sim_fetch_missing": {"a": 1}}, "exchange_first") is None
    assert sim.fetch_missing_total({"sim_fetch_missing_exchange_first": {"a": 0}}, "exchange_first") == 0


def _series(start, n, c0, c1, itype="EQUITY"):
    dates = [start + timedelta(days=i) for i in range(n)]
    close = [c0] + [c1] * (n - 1)
    return {"meta": {"instrumentType": itype}, "dates": dates, "close": close, "adj": list(close)}


def test_inventory_rows_missing_tolerant():
    tm = pc.group_tickers([[1, "A", "AAA", "OTC"], [1, "A", "ABB", "Nasdaq"], [2, "B", "BBB", "NYSE"],
                           [3, "C", "CCC", "NYSE"], [3, "C", "CCD", "OTC"]], with_exchange=True)
    sets = {2010: {"pop": {1: date(2009, 12, 31), 2: date(2009, 12, 31)}, "a_pass": set()},
            2011: {"pop": {3: date(2010, 12, 31)}, "a_pass": set()}}
    have = {"ABB": _series(date(2010, 1, 4), 3, 10.0, 12.0), "CCD": {"meta": {}, "dates": [], "close": [], "adj": []}}
    rows = sim.inventory_rows(sets, tm, have.get)
    assert [(r["cik"], r["ticker"]) for r in rows] == [(1, "AAA"), (1, "ABB"), (3, "CCC"), (3, "CCD")]   # 単一ティッカーの CIK 2 は出ない
    aaa, abb, ccc, ccd = rows
    assert aaa["n_days"] == "" and aaa["instrument_type"] == "" and aaa["first_close"] == ""              # キャッシュ無し → 空欄
    assert aaa["chosen_orig"] == 1 and aaa["chosen_exchange_first"] == 0
    assert abb["chosen_orig"] == 0 and abb["chosen_exchange_first"] == 1 and abb["is_listed"] == 1
    assert (abb["instrument_type"], abb["first_date"], abb["n_days"], abb["first_close"], abb["last_close"]) == \
        ("EQUITY", "2010-01-04", 3, 10.0, 12.0)
    assert ccc["chosen_orig"] == 1 and ccc["chosen_exchange_first"] == 1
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


def test_load_stock_factory_rule_selects_series(tmp_path):
    import gzip
    prices = tmp_path / "prices"
    prices.mkdir()
    seen = []
    tm = pc.group_tickers([[1, "A", "AAA", "OTC"], [1, "A", "ZZZ", "NYSE"]], with_exchange=True)
    for tk in ("AAA", "ZZZ"):
        with gzip.open(prices / (tk + ".json.gz"), "wt") as f:
            json.dump({"body": {"chart": {"result": None, "error": {"code": tk}}}}, f)
    for rule, want in (("orig", "AAA"), ("exchange_first", "ZZZ")):
        sim.load_stock_factory(tm, str(tmp_path), str(prices), rule)
        series, _, _, _, flags = sim.load_stock_factory(tm, str(tmp_path), str(prices), rule)(1)
        assert series is None and flags["series_why"] == "no_result:" + want


# ---------- compute の統合（小さな架空キャッシュ。tests/test_prereg_simulation.py の部品を使う） ----------

def _small(tmp_path, multiclass=False):
    import test_prereg_simulation as t
    pre, cov, prices = t._write_small_cache(tmp_path)
    meta = json.loads((cov / "meta.json").read_text())
    meta["sim_fetch_missing_exchange_first"] = {"submissions": 0, "eps": 0, "prices": 0}
    (cov / "meta.json").write_text(json.dumps(meta))
    if multiclass:      # CIK 1 に、辞書順で先の OTC ティッカー T0（系列なし）を足す
        rows = json.loads((cov / "tickers.json").read_text())["data"] + [[1, "Acme Corp", "T0", "OTC"]]
        (cov / "tickers.json").write_text(json.dumps({"data": rows}))
    return t, pre, cov, prices


def test_compute_exchange_first_same_as_orig_without_multiclass(tmp_path):
    t, pre, cov, prices = _small(tmp_path)
    p1, o1, v1 = t._run_compute(tmp_path, pre, cov, prices, "orig")
    out = tmp_path / "ef.csv"
    p2, o2, v2 = t._run_compute(tmp_path, pre, cov, prices, "ef", "--series-rule", "exchange_first")
    assert p1.returncode == 0 and p2.returncode == 0, p1.stderr + p2.stderr
    assert o1.read_bytes() == o2.read_bytes() and v1.read_bytes() == v2.read_bytes()
    assert json.loads((tmp_path / "c_ef.csv.meta.json").read_text())["series_rule"] == "exchange_first"
    assert "series_rule" not in json.loads((tmp_path / "c_orig.csv.meta.json").read_text())   # 既定の meta は不変
    assert (cov / "sim_no_market_data_exchange_first.csv").exists()


def test_compute_exchange_first_changes_series_when_multiclass(tmp_path):
    t, pre, cov, prices = _small(tmp_path, multiclass=True)
    p1, o1, _ = t._run_compute(tmp_path, pre, cov, prices, "orig")
    p2, o2, _ = t._run_compute(tmp_path, pre, cov, prices, "ef", "--series-rule", "exchange_first")
    assert p1.returncode == 0 and p2.returncode == 0, p1.stderr + p2.stderr
    # orig は T0（系列なし）を選ぶので CIK 1 が価格なしになり、exchange_first（T1）と結果が変わる
    assert o1.read_bytes() != o2.read_bytes()


def test_compute_exchange_first_never_overwrites_main_outputs(tmp_path):
    t, pre, cov, prices = _small(tmp_path)
    import os
    main_out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "prereg_simulation_cohorts.csv")
    p, _o, _v = t._run_compute(tmp_path, pre, cov, prices, "x", "--series-rule", "exchange_first", "--out", main_out)
    assert p.returncode != 0 and "主結果" in (p.stderr + p.stdout)


def test_default_output_names_actually_written(tmp_path, monkeypatch):
    """既定名（DEFAULT_OUT 等）で実際に出る: orig は主結果の名前、exchange_first は接尾辞つき。出力先は tmp に差し替える。"""
    t, pre, cov, prices = _small(tmp_path)
    od = tmp_path / "o"
    od.mkdir()
    monkeypatch.setattr(sim, "DEFAULT_OUT", str(od / "prereg_simulation_cohorts.csv"))
    monkeypatch.setattr(sim, "DEFAULT_VERDICT", str(od / "prereg_simulation_verdict.csv"))
    base = ["compute", "--cache", str(cov), "--prereg-cache", str(pre), "--prices", str(prices)]
    assert sim.main(base) == 0
    assert sorted(x.name for x in od.iterdir()) == ["prereg_simulation_cohorts.csv", "prereg_simulation_cohorts.csv.meta.json",
                                                    "prereg_simulation_verdict.csv"]
    assert sim.main(base + ["--series-rule", "exchange_first"]) == 0
    names = {x.name for x in od.iterdir()}
    assert {"prereg_simulation_cohorts_exchange_first.csv", "prereg_simulation_verdict_exchange_first.csv",
            "prereg_simulation_cohorts_exchange_first.csv.meta.json"} <= names


def test_guard_uses_realpath_and_rejects_orig_into_exchange_first_name(tmp_path):
    import os
    t, pre, cov, prices = _small(tmp_path)
    main_out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "prereg_simulation_cohorts.csv")
    link = tmp_path / "link.csv"
    os.symlink(main_out, link)                      # symlink 経由でも主結果を指すものは拒否
    p, _o, _v = t._run_compute(tmp_path, pre, cov, prices, "x", "--series-rule", "exchange_first", "--out", str(link))
    assert p.returncode != 0 and "主結果" in (p.stderr + p.stdout)
    p, _o, _v = t._run_compute(tmp_path, pre, cov, prices, "y", "--out", str(tmp_path / "c_exchange_first.csv"))
    assert p.returncode != 0 and "exchange_first.csv" in (p.stderr + p.stdout)     # orig で改訂版の名前は拒否
    assert not (tmp_path / "c_exchange_first.csv").exists()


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


def test_update_meta_keeps_concurrent_updates(tmp_path):
    from multiprocessing.pool import ThreadPool
    (tmp_path / "meta.json").write_text(json.dumps({"keep": 1}))
    ThreadPool(8).map(lambda i: sim.update_meta(str(tmp_path), lambda m: m.__setitem__("k%d" % i, i)), range(8))
    m = json.loads((tmp_path / "meta.json").read_text())
    assert m == dict({"keep": 1}, **{"k%d" % i: i for i in range(8)})
    sim.update_meta(str(tmp_path), lambda m: m.setdefault("keep", 99))
    assert json.loads((tmp_path / "meta.json").read_text())["keep"] == 1
