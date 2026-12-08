"""scripts/edinet_fetch.py（Issue #47）。架空の CSV・書類一覧と urlopen のモックだけを使う。"""
import email.message
import http.client
import io
import json
import os
import traceback
import urllib.error
import urllib.request
import zipfile
from datetime import date

import pytest

import edinet_fetch as ef
import japan_screen as js

KEY = "SECRETkey0123456789abcdef"
AS_OF = date(2026, 12, 1)
NOW = "CurrentYearInstant"
SOLO = "_NonConsolidatedMember"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("ネットワークに出ようとした")
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(ef.time, "sleep", lambda s: None)


def igp(name):
    return "jpigp_cor:%sIFRS" % name


def pfs(name):
    return "jppfs_cor:%s" % name


def crp(name):
    return "jpcrp_cor:%sSummaryOfBusinessResults" % name


def debt_facts(items, ctx=NOW):
    return {(el, ctx): ("JPY", str(v)) for el, v in items.items()}


# ---------- 有利子負債: 部分取得と二重加算 ----------

@pytest.mark.parametrize("items", [
    {igp("BorrowingsCL"): 100},
    {igp("BorrowingsNCL"): 100},
    {igp("BondsPayableNCL"): 100, igp("BondsAndBorrowingsNCL"): 300},
    {igp("InterestBearingLiabilitiesCL"): 100},
    {igp("CurrentPortionOfLongTermBorrowingsCL"): 100},
    {igp("BorrowingsLiabilities"): 100},
    {igp("BondsPayableLiabilities"): 100},
    {igp("BorrowingsCL"): 10, igp("CurrentPortionOfLongTermBorrowingsCL"): 5, igp("BorrowingsNCL"): 100},
    {igp("BorrowingsLiabilities"): 500, igp("BorrowingsCL"): 10, igp("BorrowingsNCL"): 20},
])
@pytest.mark.parametrize("standard", ["IFRS", "JMIS", ""])
def test_ifrs_partial_debt_is_missing(items, standard):
    assert ef.pick_debt(debt_facts(items), NOW, standard) == (None, [])


@pytest.mark.parametrize("items, total", [
    ({igp("BorrowingsCL"): 10, igp("BorrowingsNCL"): 20}, 30),
    # 合算の科目と内訳が併存しても足し合わせない
    ({igp("BondsAndBorrowingsCL"): 15, igp("BorrowingsCL"): 10, igp("BondsPayableCL"): 5,
      igp("BorrowingsNCL"): 20}, 35),
    ({igp("InterestBearingLiabilitiesCL"): 40, igp("BondsAndBorrowingsCL"): 30,
      igp("InterestBearingLiabilitiesNCL"): 60, igp("BondsAndBorrowingsNCL"): 50}, 100),
    ({igp("InterestBearingLiabilitiesLiabilities"): 100, igp("BorrowingsCL"): 40, igp("BorrowingsNCL"): 60}, 100),
    ({igp("BorrowingsLiabilities"): 30, igp("BondsPayableLiabilities"): 70,
      igp("BorrowingsCL"): 10, igp("BorrowingsNCL"): 20}, 100),
])
def test_ifrs_total_and_parts_are_not_double_counted(items, total):
    value, tags = ef.pick_debt(debt_facts(items), NOW, "IFRS")
    assert value == total and len(tags) == len(set(tags))


@pytest.mark.parametrize("items", [
    {pfs("ShortTermLoansPayable"): 10},
    {pfs("ShortTermLoansPayable"): 10, pfs("CurrentPortionOfLongTermLoansPayable"): 5,
     pfs("CommercialPapersLiabilities"): 1, pfs("CurrentPortionOfBonds"): 2},
    {},
])
@pytest.mark.parametrize("standard", ["Japan GAAP", ""])
def test_jgaap_without_noncurrent_item_is_missing(items, standard):
    assert ef.pick_debt(debt_facts(items), NOW, standard) == (None, [])


def test_jgaap_sums_current_and_noncurrent_once():
    items = {pfs("ShortTermLoansPayable"): 10, pfs("LongTermLoansPayable"): 20, pfs("BondsPayable"): 30}
    assert ef.pick_debt(debt_facts(items), NOW, "Japan GAAP")[0] == 60


def test_us_gaap_debt_is_always_missing():
    items = {pfs("LongTermLoansPayable"): 20, igp("InterestBearingLiabilitiesLiabilities"): 30}
    assert ef.pick_debt(debt_facts(items), NOW, "US GAAP") == (None, [])


# ---------- 単位・CSV の列 ----------

def tsv(rows, header=("要素ID", "コンテキストID", "ユニットID", "値")):
    return "".join("\t".join(r) + "\r\n" for r in [header] + list(rows))


@pytest.mark.parametrize("drop", ["要素ID", "コンテキストID", "ユニットID", "値"])
def test_missing_column_is_parse_failure(drop):
    header = tuple(h for h in ("要素ID", "コンテキストID", "ユニットID", "値") if h != drop)
    with pytest.raises(ValueError):
        ef.parse_csv(tsv([("a", "b", "c")], header))


@pytest.mark.parametrize("unit, text, want", [
    ("USD", "100", None), ("", "100", None), ("JPY", "－", None), ("JPY", "", None),
    ("JPY", "nan", None), ("JPY", "inf", None), ("JPY", "-5", -5.0),
])
def test_to_number(unit, text, want):
    assert ef.to_number(unit, text, "JPY") == want


# ---------- 連結と個別 ----------

def mixed_facts(flag):
    """連結は総資産だけ、個別はすべて揃っている。"""
    f = {(crp("TotalAssets"), NOW): ("JPY", "1000")}
    for el, v in [(crp("TotalAssets"), 9), (pfs("ShareholdersEquity"), 8), (pfs("LongTermLoansPayable"), 7)]:
        f[(el, NOW + SOLO)] = ("JPY", str(v))
    for p in ["CurrentYear"] + ["Prior%dYear" % i for i in range(1, 5)]:
        f[(crp("NetIncomeLoss"), p + "Duration" + SOLO)] = ("JPY", "5")
    f[(crp("PriceEarningsRatio"), "CurrentYearDuration" + SOLO)] = ("pure", "3")
    if flag is not None:
        f[(ef.DEI_CONSOLIDATED, "FilingDateInstant")] = ("", flag)
    return f


@pytest.mark.parametrize("flag", ["true", None])
def test_consolidated_is_never_filled_from_solo(flag):
    r = ef.extract(mixed_facts(flag))
    assert r["consolidated"] is True and r["total_assets"] == 1000
    assert r["equity"] is None and r["debt"] is None and r["per"] is None
    assert r["net_income"] == [None] * 5


def test_solo_company_does_not_take_consolidated_values():
    r = ef.extract(mixed_facts("false"))
    assert r["consolidated"] is False and r["total_assets"] == 9 and r["net_income"] == [5.0] * 5


# ---------- 書類一覧: 取下げ・訂正・不開示 ----------

def entry(doc, kind="120", **kw):
    e = {"docID": doc, "edinetCode": "E1", "ordinanceCode": "010", "docTypeCode": kind,
         "formCode": "030000" if kind == "120" else "030001", "periodEnd": "2026-03-31",
         "submitDateTime": "2026-06-20 10:00", "periodStart": "2025-04-01", "secCode": "12340", "filerName": "架空株式会社",
         "csvFlag": "1", "withdrawalStatus": "0", "disclosureStatus": "0", "parentDocID": None}
    if kind == "130":
        e["submitDateTime"] = "2026-07-01 10:00"
    e.update(kw)
    return e


def test_withdrawn_report_is_not_used():
    for rows in ([entry("A", withdrawalStatus="2")],
                 [entry("A"), {"docID": "W", "parentDocID": "A", "withdrawalStatus": "1"}]):
        assert ef.select_reports(rows) == {}


@pytest.mark.parametrize("status", ["1", "2"])
def test_hidden_report_is_marked_until_released(status):
    old = entry("OLD", periodStart="2024-04-01", periodEnd="2025-03-31", submitDateTime="2025-06-20 10:00")
    rows = [old, entry("A"), entry("A", disclosureStatus=status)]
    sel = ef.select_reports(rows)["E1"]
    assert sel["doc"]["docID"] == "A" and sel["hidden"] and ef.wanted_docs({"E1": sel}) == []
    released = ef.select_reports(rows + [entry("A", disclosureStatus="3")])["E1"]
    assert released["doc"]["docID"] == "A" and not released["hidden"]


def test_withdrawn_amendment_is_not_applied():
    rows = [entry("A"), entry("B", "130", parentDocID="A", withdrawalStatus="2")]
    assert ef.select_reports(rows)["E1"]["amendments"] == []


@pytest.mark.parametrize("status", ["1", "2"])
def test_hidden_amendment_marks_company_until_released(status):
    rows = [entry("A"), entry("B", "130", parentDocID="A", disclosureStatus=status)]
    sel = ef.select_reports(rows)["E1"]
    assert sel["amendments"] == [] and sel["unresolved"] == ["B"]
    released = ef.select_reports(rows + [entry("B", "130", parentDocID="A", disclosureStatus="3")])["E1"]
    assert [e["docID"] for e in released["amendments"]] == ["B"] and released["unresolved"] == []


def test_amendment_of_amendment_applies_in_order():
    rows = [entry("A"), entry("C", "130", parentDocID="B", submitDateTime="2026-08-01 10:00"),
            entry("B", "130", parentDocID="A")]
    sel = ef.select_reports(rows)["E1"]
    assert [a["docID"] for a in sel["amendments"]] == ["B", "C"] and sel["unresolved"] == []


@pytest.mark.parametrize("rows", [
    [entry("B", "130", parentDocID="ZZZ")],
    [entry("B", "130", parentDocID=None, periodEnd=None)],
    [entry("B", "130", parentDocID="C"), entry("C", "130", parentDocID="B")],
    # 取り下げられた訂正を親にする訂正
    [entry("B", "130", parentDocID="A", withdrawalStatus="2"), entry("C", "130", parentDocID="B")],
])
def test_untraceable_amendment_is_marked(rows):
    sel = ef.select_reports([entry("A")] + rows)["E1"]
    assert sel["unresolved"] and sel["amendments"] == []


# ---------- レコード作成（ZIP から） ----------

def zip_bytes(members):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return b.getvalue()


def doc_zip(rows, header=("要素ID", "コンテキストID", "ユニットID", "値")):
    return zip_bytes({"XBRL_TO_CSV/jpcrp030000-asr.csv": tsv(rows, header).encode("utf-16")})


def full_rows(ni="30", per="5", debt="10"):
    rows = [(ef.DEI_CONSOLIDATED, "FilingDateInstant", "", "true"),
            (ef.DEI_STANDARD, "FilingDateInstant", "", "Japan GAAP"),
            (crp("TotalAssets"), NOW, "JPY", "400000000000"),
            (pfs("ShareholdersEquity"), NOW, "JPY", "100"),
            (pfs("LongTermLoansPayable"), NOW, "JPY", debt),
            (crp("PriceEarningsRatio"), "CurrentYearDuration", "pure", per)]
    for p in ["CurrentYear"] + ["Prior%dYear" % i for i in range(1, 5)]:
        rows.append((crp("NetIncomeLoss"), p + "Duration", "JPY", ni))
    return rows


def codelist_zip():
    rows = "".join("E%d,化学,上場,%04d0\r\n" % (i, 1000 + i) for i in range(1, 11))
    text = "ダウンロード実行日\r\nＥＤＩＮＥＴコード,提出者業種,上場区分,証券コード\r\n" + rows
    return zip_bytes({"EdinetcodeDlInfo.csv": text.encode("cp932")})


def put(cache, doc, data):
    ef.write_atomic(ef.csv_path(str(cache), doc), data)


def build(cache, sel):
    codes = {"E1": {"industry": "化学", "listed": True, "sec_code": "12340"}}
    starts = {date(y + 1, 3, 31): date(y, 4, 1) for y in range(2021, 2025)}
    return ef.build_record(sel, codes, {"E1": starts}, str(cache), AS_OF)


def sel_for(*amendments, unresolved=()):
    return {"doc": entry("A"), "hidden": False, "amendments": list(amendments), "unresolved": list(unresolved)}


def screen_with_peers(r):
    peer = {"schema": 1, "as_of": AS_OF.isoformat(), "industry": "化学", "period_end": "2026-03-31",
            "submitted": "2026-06-20 10:00", "total_assets": 4e11, "equity": 100.0, "net_income": [1.0] * 5,
            "debt": 200.0, "per": 40.0, "sec_code": "99990", "listed": True, "period_days": [365] * 5}
    rows, s = js.screen([r] + [dict(peer, edinet_code="P%d" % i) for i in range(30)], AS_OF)
    return {x["edinet_code"]: x for x in rows}["E1"], s


def test_record_from_zip_passes_screen(tmp_path):
    put(tmp_path, "A", doc_zip(full_rows()))
    row, s = screen_with_peers(build(tmp_path, sel_for()))
    assert s["complete"] and row["passed"] is True


@pytest.mark.parametrize("amend", [
    b"<html>error</html>",
    zip_bytes({"XBRL_TO_CSV/jpaud.csv": b"x"}),
    doc_zip([("a", "b", "1")], ("要素ID", "コンテキストID", "値")),
])
def test_unreadable_amendment_blocks_passing(tmp_path, amend):
    put(tmp_path, "A", doc_zip(full_rows()))
    put(tmp_path, "B", amend)
    r = build(tmp_path, sel_for(entry("B", "130", parentDocID="A")))
    assert r["unapplied_amendment_ids"] == ["B"] and r["extract_error"] == ""
    row, _ = screen_with_peers(r)
    assert row["passed"] is False


@pytest.mark.parametrize("sel", [
    sel_for(entry("B", "130", parentDocID="A", csvFlag="0")),
    sel_for(unresolved=["Z"]),
])
def test_amendment_without_csv_or_parent_blocks_passing(tmp_path, sel):
    put(tmp_path, "A", doc_zip(full_rows()))
    row, _ = screen_with_peers(build(tmp_path, sel))
    assert row["passed"] is False


def test_amendment_values_override_and_can_fail_the_company(tmp_path):
    put(tmp_path, "A", doc_zip(full_rows()))
    put(tmp_path, "B", doc_zip([(crp("NetIncomeLoss"), "Prior2YearDuration", "JPY", "-1")]))
    r = build(tmp_path, sel_for(entry("B", "130", parentDocID="A")))
    assert r["amended_doc_ids"] == ["B"] and r["net_income"][2] == -1
    assert screen_with_peers(r)[0]["passed"] is False


def test_amendment_not_downloaded_makes_run_incomplete(tmp_path):
    put(tmp_path, "A", doc_zip(full_rows()))
    r = build(tmp_path, sel_for(entry("B", "130", parentDocID="A")))
    assert r["extract_error"] == "csv_not_downloaded"


def test_csv_without_unit_column_is_parse_failure(tmp_path):
    put(tmp_path, "A", doc_zip([("a", "b", "1")], ("要素ID", "コンテキストID", "値")))
    assert build(tmp_path, sel_for())["extract_error"] == "csv_parse_failed"


@pytest.mark.parametrize("data", [
    b"", b"not a zip", doc_zip(full_rows())[:60],
    zip_bytes({"XBRL_TO_CSV/jpcrp1.csv": b"\xff\xfe\x00"}),
])
def test_broken_zip_marks_one_company_only(tmp_path, data):
    put(tmp_path, "A", data)
    assert build(tmp_path, sel_for())["extract_error"] == "csv_parse_failed"


def corrupt_directory_offset(data):
    """末尾レコードの「中央ディレクトリの位置」を大きくする（読むと負の位置への seek になる）。"""
    b = bytearray(data)
    i = b.rindex(b"PK\x05\x06")
    b[i + 16:i + 20] = (int.from_bytes(b[i + 16:i + 20], "little") + 5000).to_bytes(4, "little")
    return bytes(b)


def corrupt_method_to_bzip2(data):
    b = bytearray(data)
    b[b.index(b"PK\x03\x04") + 8] = 12
    b[b.index(b"PK\x01\x02") + 10] = 12
    return bytes(b)


def test_corrupt_zip_offset_is_just_invalid():
    assert ef.is_valid_zip(io.BytesIO(corrupt_directory_offset(doc_zip(full_rows())))) is False


def test_corrupt_zip_method_marks_one_company_only(tmp_path):
    put(tmp_path, "A", corrupt_method_to_bzip2(doc_zip(full_rows())))
    assert build(tmp_path, sel_for())["extract_error"] == "csv_parse_failed"


# ---------- HTTP と秘密情報 ----------

class Resp:
    def __init__(self, body, ctype):
        self.body, self.headers = body, {"Content-Type": ctype}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body


def serve(monkeypatch, handler):
    calls = []

    def fake(req, timeout=None):
        calls.append(req.full_url)
        return handler(req.full_url)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return calls


def http_error(code):
    def handler(url):
        raise urllib.error.HTTPError(url, code, "denied " + url, email.message.Message(), io.BytesIO(url.encode()))
    return handler


def json_resp(obj):
    return lambda url: Resp(json.dumps(obj).encode(), "application/json; charset=utf-8")


def raising(exc):
    def handler(url):
        raise exc(url)
    return handler


FAILURES = {
    "http401": http_error(401),
    "http403": http_error(403),
    "http429": http_error(429),
    "http500": http_error(500),
    "url_error": raising(urllib.error.URLError),
    "invalid_url": raising(http.client.InvalidURL),
    "timeout": raising(TimeoutError),
    "value_error": raising(ValueError),
    "json401": json_resp({"StatusCode": 401, "message": KEY}),
    "json_meta_500": json_resp({"metadata": {"status": "500", "message": KEY}}),
    "json_list": json_resp([KEY]),
    "bad_json": lambda url: Resp(url.encode(), "application/json"),
    "html": lambda url: Resp(("<html>%s</html>" % url).encode(), "text/html"),
    "wrong_shape": json_resp({"metadata": {"status": "200"}, "results": [KEY]}),
}


@pytest.mark.parametrize("name", FAILURES)
@pytest.mark.parametrize("call", [lambda c: c.document_list(AS_OF), lambda c: c.document_csv("S100AAAA")])
def test_no_failure_path_leaks_key(monkeypatch, capsys, name, call):
    serve(monkeypatch, FAILURES[name])
    with pytest.raises(ef.EdinetError) as e:
        call(ef.Client(KEY))
    text = "".join(traceback.format_exception(type(e.value), e.value, e.value.__traceback__))
    out = capsys.readouterr()
    for s in (str(e.value), repr(e.value), text, out.out, out.err):
        assert KEY not in s and "Subscription-Key=" not in s


@pytest.mark.parametrize("name, tries", [
    ("http401", 1), ("http403", 1), ("json401", 1),
    ("http429", 4), ("http500", 4), ("url_error", 4), ("timeout", 4), ("json_meta_500", 4),
])
def test_retry_policy(monkeypatch, name, tries):
    calls = serve(monkeypatch, FAILURES[name])
    with pytest.raises(ef.EdinetError):
        ef.Client(KEY).document_list(AS_OF)
    assert len(calls) == tries


def test_retry_recovers_after_429(monkeypatch):
    seq = [http_error(429), http_error(503), json_resp({"metadata": {"status": "200"}, "results": []})]
    calls = serve(monkeypatch, lambda url: seq.pop(0)(url))
    assert ef.Client(KEY).document_list(AS_OF) == [] and len(calls) == 3


def api(csv_handler, entries):
    def handler(url):
        if url == ef.CODELIST_URL:
            return Resp(codelist_zip(), "application/zip")
        if "documents.json" in url:
            day = url.split("date=")[1][:10]
            rows = entries if day == "2026-06-20" else []
            body = {"metadata": {"status": "200", "parameter": {"Subscription-Key": KEY}}, "results": rows}
            return Resp(json.dumps(body).encode(), "application/json")
        return csv_handler(url)
    return handler


def companies(n):
    return [entry("S%03d" % i, edinetCode="E%d" % i) for i in range(n)]


def files_under(path):
    return [os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs]


def assert_no_key_in(path):
    for p in files_under(path):
        with open(p, "rb") as f:
            raw = f.read()
        assert KEY.encode() not in raw, p
        if raw[:2] == b"PK":
            with zipfile.ZipFile(p) as z:
                for n in z.namelist():
                    assert KEY.encode() not in z.read(n)


@pytest.mark.parametrize("name", FAILURES)
def test_cli_fetch_failure_leaves_no_key_in_output_or_cache(monkeypatch, tmp_path, capsys, name):
    serve(monkeypatch, api(FAILURES[name], companies(2)))
    monkeypatch.setattr(ef, "load_key", lambda: KEY)
    assert ef.main(["fetch", "--as-of", AS_OF.isoformat(), "--cache", str(tmp_path)]) == 1
    out = capsys.readouterr()
    assert KEY not in out.out + out.err and "Subscription-Key=" not in out.out + out.err
    assert_no_key_in(tmp_path)
    assert not os.path.exists(ef.csv_path(str(tmp_path), "S000"))


def test_fetch_then_extract_with_one_bad_response(monkeypatch, tmp_path, capsys):
    def csv_handler(url):
        if "/S001?" in url:
            return Resp(b"<html>maintenance</html>", "text/html")
        return Resp(doc_zip(full_rows()), "application/octet-stream")
    serve(monkeypatch, api(csv_handler, companies(3)))
    assert ef.fetch(ef.Client(KEY), str(tmp_path), AS_OF) == ["S001"]
    records = {r["edinet_code"]: r for r in ef.build_records(str(tmp_path), AS_OF)}
    assert records["E1"]["extract_error"] == "csv_not_downloaded"
    assert records["E0"]["extract_error"] == records["E2"]["extract_error"] == ""
    assert_no_key_in(tmp_path)


@pytest.mark.parametrize("code", [401, 403])
def test_auth_error_on_list_stops_at_once(monkeypatch, tmp_path, code):
    calls = serve(monkeypatch, http_error(code))
    with pytest.raises(ef.EdinetError):
        ef.fetch(ef.Client(KEY), str(tmp_path), AS_OF)
    assert len(calls) == 1 and files_under(tmp_path) == []


@pytest.mark.parametrize("code", [401, 403])
def test_auth_error_on_csv_stops_at_once(monkeypatch, tmp_path, code):
    calls = serve(monkeypatch, api(http_error(code), companies(10)))
    with pytest.raises(ef.EdinetError):
        ef.fetch(ef.Client(KEY), str(tmp_path), AS_OF)
    assert sum("/documents/" in u for u in calls) == 1


@pytest.mark.parametrize("content", ["", "abc def", "key\nsecond", KEY + "&x=1"])
def test_malformed_key_file_is_not_echoed(tmp_path, content):
    p = tmp_path / "k"
    p.write_text(content, encoding="utf-8")
    with pytest.raises(ef.EdinetError) as e:
        ef.load_key(str(p))
    assert not content or content not in str(e.value)


def test_broken_codelist_does_not_overwrite_good_one(tmp_path):
    ef.write_atomic(str(tmp_path / "Edinetcode.zip"), codelist_zip())
    before = (tmp_path / "Edinetcode.zip").read_bytes()

    class C:
        def codelist(self):
            return b"<html></html>"
    ef.update_codelist(C(), str(tmp_path))
    assert (tmp_path / "Edinetcode.zip").read_bytes() == before


def test_period_days_follows_the_chain_and_stops_at_a_gap():
    def report(start, end):
        return entry("D" + end, periodStart=start, periodEnd=end)
    rows = [report("2024-04-01", "2025-03-31"), report("2023-01-01", "2024-03-31")]   # 15 か月の変則期
    days = ef.period_days(entry("A"), ef.report_periods(rows)["E1"])
    assert days == [365, 365, 456, None, None]


def test_codelist_listing_needs_both_status_and_code():
    text = ("x\r\nＥＤＩＮＥＴコード,提出者業種,上場区分,証券コード\r\n"
            "E1,化学,上場,10000\r\nE2,化学,非上場,10010\r\nE3,化学,上場,\r\n")
    codes = ef.parse_codelist(zip_bytes({"EdinetcodeDlInfo.csv": text.encode("cp932")}))
    assert [codes[c]["listed"] for c in ("E1", "E2", "E3")] == [True, False, False]


def debt_of(standard, **values):
    prefix = "jppfs_cor:" if standard == "Japan GAAP" else "jpigp_cor:"
    return ef.pick_debt({(prefix + k, NOW): ("JPY", str(v)) for k, v in values.items()}, NOW, standard)[0]


@pytest.mark.parametrize("element", [e.split(":")[1] for e in ef.DEBT_JGAAP_UNCLEAR])
def test_unclear_jgaap_item_makes_debt_missing(element):
    assert debt_of("Japan GAAP", LongTermLoansPayable=5, **{element: 1}) is None


def test_affiliate_loans_are_added():
    assert debt_of("Japan GAAP", ShortTermLoansPayableToSubsidiariesAndAffiliates=1,
                   LongTermLoansPayableToSubsidiariesAndAffiliates=2,
                   CurrentPortionOfLongTermLoansPayableToSubsidiariesAndAffiliates=3) == 6


@pytest.mark.parametrize("values", [
    {"BorrowingsCLIFRS": 5, "BorrowingsNCLIFRS": 5, "LongTermDebtNCLIFRS": 9},
    {"InterestBearingLiabilitiesLiabilitiesIFRS": 4, "BorrowingsCLIFRS": 5},
    {"InterestBearingLiabilitiesLiabilitiesIFRS": 8, "BorrowingsCLIFRS": 9, "BorrowingsNCLIFRS": 1},
])
def test_unclear_or_inconsistent_ifrs_debt_is_missing(values):
    assert debt_of("IFRS", **values) is None


def test_other_financial_liabilities_is_not_double_counted_nor_added_to_debt():
    facts = {("jpigp_cor:OtherFinancialLiabilities%sIFRS" % k, NOW): ("JPY", v)
             for k, v in (("CL", "3"), ("NCL", "4"), ("Liabilities", "7"))}
    assert ef.pick_other_financial_liabilities(facts, NOW, "IFRS") == 7
    assert ef.pick_other_financial_liabilities(facts, NOW, "Japan GAAP") is None
    assert ef.pick_debt(facts, NOW, "IFRS")[0] is None


@pytest.mark.parametrize("element", ["LongTermAccountsPayableRailwayEquipmentNCLRWY",
                                     "LongTermAccountsPayableToJapanRailwayConstructionTransportAndTechnologyAgencyNCLRWY"])
def test_railway_payables_make_debt_missing(element):
    assert debt_of("Japan GAAP", LongTermLoansPayable=5, **{element: 1}) is None


def test_codelist_date():
    data = zip_bytes({"EdinetcodeDlInfo.csv": "ダウンロード実行日,2026年12月08日現在,件数,1件\r\n".encode("cp932")})
    assert ef.codelist_date(data) == "2026-12-08"
    assert ef.codelist_date(codelist_zip()) == ""


@pytest.mark.parametrize("desc, history, expected", [
    ("", [entry("OLD", periodEnd="2024-03-31")], []),                    # 親は古い期の有報
    ("訂正有価証券報告書－第71期(2023/04/01－2024/03/31)", [], []),        # 親が一覧に無いが概要で別の期
    ("訂正有価証券報告書－第73期(2025/04/01－2026/03/31)", [], ["B"]),     # 対象の期
    ("訂正有価証券報告書", [], ["B"]),                                      # 分からない
])
def test_amendment_without_period_end(desc, history, expected):
    amend = entry("B", "130", parentDocID="OLD", periodEnd=None, docDescription=desc)
    sel = ef.select_reports([entry("A"), amend], history)["E1"]
    assert sel["unresolved"] == expected and sel["amendments"] == []


# ---------- 固定負債の科目が無い日本基準の会社（附属明細表で確かめる） ----------

NOTHING_BONDS = "【社債明細表】該当事項はありません。"
HEAD = "【借入金等明細表】区分当期首残高(百万円)当期末残高(百万円)平均利率(％)返済期限"


def with_schedules(items, borrowings, bonds=NOTHING_BONDS, solo=False):
    ctx = NOW + ("_NonConsolidatedMember" if solo else "")
    facts = debt_facts(items, ctx)
    for els, text in ((ef.BORROWING_SCHEDULE, borrowings), (ef.BOND_SCHEDULE, bonds)):
        if text is not None:
            facts[(els[int(solo)], "CurrentYearDuration")] = ("", text)
    return facts, ctx


def jgaap_debt(items, borrowings, **kw):
    facts, ctx = with_schedules(items, borrowings, **kw)
    return ef.pick_debt(facts, ctx, "Japan GAAP")[0]


@pytest.mark.parametrize("items, schedule, want", [
    # 流動分だけで尽きる
    ({pfs("ShortTermLoansPayable"): 10}, HEAD + "短期借入金2,0201,2220.94－合計2,0201,222－－", 10),
    ({pfs("CurrentPortionOfLongTermLoansPayable"): 7},
     HEAD + "１年以内に返済予定の長期借入金1,1747448.3－長期借入金(１年以内に返済予定のものを除く。)782－－－", 7),
    # 無借金（リースと預り金は数えない）
    ({}, "【借入金等明細表】　該当事項はありません。", 0),
    ({}, HEAD + "短期借入金3,591－－－長期借入金(１年以内に返済予定のものを除く。)----リース債務190191--合計3,781191－－(注)長期借入金の返済予定", 0),
    # 明細表に残高があるのに科目が取れていない
    ({}, HEAD + "短期借入金－43,8367.25－", None),
    ({pfs("ShortTermLoansPayable"): 10},
     HEAD + "短期借入金1,1871,8802.02－長期借入金（１年以内に返済予定のものを除く。）－2970.602027年", None),
    ({}, HEAD + "長期借入金(１年以内に返済予定のものを除く。)19890.87", None),
    ({}, HEAD + "その他有利子負債コマーシャル・ペーパー（１年以内返済予定）－19,9881.05－", 19_988e6),   # 科目に無い CP は明細表の残高を数える
    # 確かめられない
    ({}, None, None),
    ({}, "借入金の金額が負債及び純資産の合計額の100分の1以下のため記載を省略しております。", None),
])
def test_jgaap_current_only_and_no_debt(items, schedule, want):
    assert jgaap_debt(items, schedule) == want


def test_bond_schedule_with_balance_needs_bond_item():
    table = "【社債明細表】銘柄当期首残高当期末残高当社第3回無担保社債10,00010,000"
    none = "【借入金等明細表】該当事項はありません。"
    assert jgaap_debt({}, none, bonds=table) is None
    assert jgaap_debt({pfs("CurrentPortionOfBonds"): 5}, none, bonds=table) == 5


def test_extension_debt_item_blocks_confirmation():
    ext = "jpcrp030000-asr_E00000-000:NonRecourseBorrowingsNCL"
    assert jgaap_debt({ext: 3}, "該当事項はありません。") is None


def test_solo_company_uses_solo_schedules():
    facts, ctx = with_schedules({}, "該当事項はありません。", solo=True)
    assert ef.pick_debt(facts, ctx, "Japan GAAP") == (0.0, [])


def test_debt_basis():
    assert ef.debt_basis(None, []) == ""
    assert ef.debt_basis(0.0, []) == "no_debt"
    assert ef.debt_basis(1.0, [pfs("ShortTermLoansPayable")]) == "current_only"
    assert ef.debt_basis(1.0, [pfs("LongTermLoansPayable")]) == "balance_sheet"


def test_checked_debt_file_is_keyed_by_documents(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("doc_id,amended_doc_ids,debt_jpy\nA,,5\nB,B1 B2,7\n", encoding="utf-8")
    assert ef.load_checked_debt(str(p)) == {("A", ()): 5.0, ("B", ("B1", "B2")): 7.0}
    assert ef.load_checked_debt()   # コミットしている表が読める


# ---------- 附属明細表: 注の切り方と「その他有利子負債」 ----------

TOTAL = "合計100200――"


def test_note_mark_in_header_does_not_hide_rows():
    text = HEAD.replace("平均利率(％)", "平均利率(％)(注)１") + "長期借入金100200 1.0－" + TOTAL + "(注)１ 加重平均です。"
    assert not ef.borrowings_confirmed(text, [])


def test_notes_are_cut_only_after_total_row():
    text = HEAD + "短期借入金(注)２1002001.0－" + TOTAL + " (注)２ 長期借入金の返済予定は次のとおりです。長期借入金5060"
    assert ef.borrowings_confirmed(text, ["jppfs_cor:ShortTermLoansPayable"])


@pytest.mark.parametrize("rows, want", [
    ("その他有利子負債輸入支払手形68,01282,2681.5－", 82_268e6),
    ("その他有利子負債コマーシャル・ペーパー(１年以内返済予定)－19,9881.05－", 19_988e6),
    ("その他有利子負債コマーシャル・ペーパー(１年以内返済予定)87,000－－－", 0.0),
    ("その他有利子負債長期預り保証金5,5315,7050.5－従業員預り金5,8045,5520.5－", 0.0),
    ("その他有利子負債未払金（割賦）20,94719,6210.81－長期未払金（割賦）39,26536,1730.952027年～2031年",
     55_794e6),
    ("その他有利子負債設備未払金10352.03－", None),          # 区切りが決まらない
    ("その他有利子負債支払手形及び買掛金　コマーシャル・ペーパー 74,46792,000 72,358102,000 4.1821.091", None),
])
def test_other_interest_bearing(rows, want):
    assert ef.other_interest_bearing(HEAD + "短期借入金1002001.0－" + rows + TOTAL, []) == want


def test_commercial_paper_in_balance_sheet_is_not_added_twice():
    text = HEAD + "その他有利子負債コマーシャル・ペーパー18,00018,0001.0－" + TOTAL
    assert ef.other_interest_bearing(text, ["jppfs_cor:CommercialPapersLiabilities"]) == 0.0


@pytest.mark.parametrize("noncurrent", [True, False])
def test_schedule_balance_is_added_to_debt(noncurrent):
    items = {pfs("ShortTermLoansPayable"): 100}
    rows = "短期借入金1002001.0－"
    if noncurrent:
        items[pfs("LongTermLoansPayable")] = 50
    facts, ctx = with_schedules(items, HEAD + rows + "その他有利子負債輸入支払手形1,0002,0001.5－" + TOTAL)
    value, tags = ef.pick_debt(facts, ctx, "Japan GAAP")
    assert value == sum(items.values()) + 2_000e6
    assert ef.debt_basis(value, tags) == "with_schedule"


def test_unreadable_schedule_balance_makes_debt_missing():
    facts, ctx = with_schedules({pfs("LongTermLoansPayable"): 50},
                                HEAD + "その他有利子負債設備未払金10352.03－" + TOTAL)
    assert ef.pick_debt(facts, ctx, "Japan GAAP")[0] is None
