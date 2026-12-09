"""日本株の過去検証の純粋関数（Issue #54）。"""
from datetime import date

import japan_backtest as jb
import japan_backtest_fetch as bf


def test_table_months_japanese_era_and_western():
    assert jb.table_months("決算年月平成29年３月平成30年３月平成31年３月令和２年３月令和３年３月売上高") == [
        2017 * 12 + 3, 2018 * 12 + 3, 2019 * 12 + 3, 2020 * 12 + 3, 2021 * 12 + 3]
    assert jb.table_months("決算年月 2016年12月 2017年12月 売上高") == [2016 * 12 + 12, 2017 * 12 + 12]
    assert jb.table_months("売上高") == []


def test_fill_period_days_uses_gap_and_keeps_known():
    months = [2013 * 12 + 3, 2014 * 12 + 3, 2015 * 12 + 3, 2016 * 12 + 3, 2017 * 12 + 3]
    assert jb.fill_period_days([365, None, None, None, None], months) == [365] * 5
    irregular = [2014 * 12 + 3, 2014 * 12 + 12]
    assert jb.fill_period_days([None, None, None, None, None], irregular)[0] == int(9 * 30.4)


def test_index_value_takes_last_number_of_total_return_topix():
    sequential = "株主総利回り(％)90.1101.2(比較指標：配当込みTOPIX)(％)(115.9)(110.0)最高株価(円)"
    assert jb.index_value(sequential) == 110.0
    interleaved = "株主総利回り(比較指標：配当込みＴＯＰＩＸ)(％)(％)90.1(115.9)101.2(1,010.5)最高株価"
    assert jb.index_value(interleaved) == 1010.5
    bare = "株主総利回り（％）90.1101.2（比較指標：配当込みTOPIX）（％）115.9110.0最高株価"
    assert jb.index_value(bare) == 110.0


def test_index_value_rejects_other_indices():
    for label in ("TOPIX", "日経平均株価", "TOPIX業種別指数 機械・配当込"):
        assert jb.index_value("株主総利回り90.1(比較指標：%s)(115.9)最高株価" % label) is None


def test_common_value_prefers_mode():
    assert jb.common_value([142.0, 142.0, 142.1, 99.0])[0] == 142.0


def test_end_report_is_fifth_later_period():
    ends = [date(y, 3, 31) for y in range(2017, 2024)]
    assert jb.end_report(ends, date(2018, 3, 31)) == date(2023, 3, 31)
    assert jb.end_report(ends[:-1], date(2018, 3, 31)) is None
    gap = [e for e in ends if e.year != 2020] + [date(2024, 3, 31)]
    assert jb.end_report(gap, date(2018, 3, 31)) is None


def test_start_date_is_first_period_end_on_or_after_base():
    ends = [date(2017, 12, 31), date(2018, 12, 31)]
    assert jb.start_date(ends, date(2018, 3, 31), date(2017, 12, 31)) == (date(2018, 12, 31), True)
    assert jb.start_date([date(2017, 3, 31)], date(2018, 3, 31), date(2017, 3, 31)) == (date(2018, 3, 31), False)


def test_not_reached_only_for_companies_still_filing():
    ends = [date(y, 12, 31) for y in range(2020, 2026)]
    assert jb.not_reached(ends, date(2021, 12, 31))
    assert not jb.not_reached(ends[:3], date(2021, 12, 31))
    assert not jb.not_reached(ends, date(2020, 3, 31))


def test_split_factor_and_delisted_return():
    assert jb.split_factor("2020-04-01:2;2022-10-01:3", date(2019, 3, 31), date(2021, 3, 31)) == 2.0
    assert abs(jb.delisted_return(100.0, 10.0, 130.0) - 0.4) < 1e-9


def test_summarize_three_variants():
    picks = [{"status": "end_report", "return": 0.5, "index_return": 0.3, "excess": 0.2},
             {"status": "cash", "return": 0.1, "index_return": 0.3, "excess": -0.2},
             {"status": "unresolved", "return": "", "index_return": 0.3, "excess": ""},
             {"status": "not_reached", "return": "", "index_return": "", "excess": ""}]
    got = jb.summarize(picks)
    assert got["evaluated"] == 2 and got["unresolved"] == 1 and got["not_reached"] == 1
    assert got["excess"] == 0.0 and got["win"] is False
    assert round(got["excess_unresolved_total_loss"], 4) == round((0.2 - 0.2 - 1.3) / 3, 4)
    assert got["excess_unresolved_index"] == 0.0
    assert got["excess_survivors"] == 0.2


def test_quantile_midrank():
    assert jb.quantile(2, [1, 2, 3, 4]) == 0.375


def test_cover_docs_latest_up_to_cutoff():
    def rep(doc, end):
        return {"docID": doc, "edinetCode": "E1", "ordinanceCode": "010", "docTypeCode": "120",
                "formCode": "030000", "csvFlag": "1", "periodEnd": end, "submitDateTime": end}
    assert bf.cover_docs([rep("a", "2019-03-31"), rep("b", "2021-03-31"), rep("c", "2022-03-31")]) == {"E1": "b"}
