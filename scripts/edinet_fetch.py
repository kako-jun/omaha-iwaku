"""EDINET API v2 から有価証券報告書の CSV を取り、日本株の正規化レコードを作る（Issue #47）。

書類一覧 API → 書類取得 API（type=5 の CSV）→ レコード（形式の正本は docs/japan-screen.md）。
リクエスト・応答の扱いは「EDINET API 仕様書（Version 2）」（ESE140206.pdf）による。

実データでの確認（2026-12-09、19 社分）と、まだ確かめていないことは docs/japan-screen.md §7 が正本。
米国基準・JMIS の会社、個別だけの会社、金融業の CSV はまだ見ていない。

APIキーは ~/.config/omaha-iwaku/edinet.key から読む。ログ・例外・キャッシュに出さない。取得物は .cache/ のみ。

使い方:
  uv run python3 scripts/edinet_fetch.py fetch   [--as-of YYYY-MM-DD] [--limit N]   # 要ネットワーク・APIキー
  uv run python3 scripts/edinet_fetch.py extract [--as-of YYYY-MM-DD]              # ネットワーク無し
"""
import argparse
import csv
import io
import json
import lzma
import math
import os
import re
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from datetime import date, datetime, timedelta, timezone

import prereg_a_stage as pas

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CACHE = os.path.join(ROOT, ".cache", "edinet")
KEY_PATH = "~/.config/omaha-iwaku/edinet.key"
API_BASE = "https://api.edinet-fsa.go.jp/api/v2"
# EDINET コードリストは API に無いコンテンツなので、閲覧サイトの配布ファイルを取る（利用規約 2.2 の例外）
CODELIST_URL = "https://disclosure2dl.edinet-fsa.go.jp/searchdocument/codelist/Edinetcode.zip"
UA = "omaha-iwaku research"
DEFAULT_INTERVAL = 2.0     # 秒。仕様書に上限の数値は無い（短時間の大量アクセスは禁止・429 あり）
MIN_INTERVAL = 1.0
SCHEMA = 1
HISTORY_MONTHS = 48   # 直近 5 期の期の長さを確かめるために、書類一覧をさらにさかのぼる月数
JST = timezone(timedelta(hours=9))   # EDINET の日付は日本時間
CSV_FIELD_LIMIT = 100_000_000   # 注記の本文（TextBlock）は csv の既定の上限 128KB を超える

# 内国会社の有価証券報告書（府令 010、第三号様式・第三号の二様式）。外国会社・投資信託などは入れない
ORDINANCE = "010"
REPORT_TYPE, REPORT_FORMS = "120", {"030000", "032000"}
AMEND_TYPE, AMEND_FORMS = "130", {"030001", "032001"}

# ---------- 要素名（実データで確かめたのは一部。docs/japan-screen.md §7） ----------
_CRP = "jpcrp_cor:%sSummaryOfBusinessResults"
_PFS = "jppfs_cor:%s"
_IGP = "jpigp_cor:%s"

TOTAL_ASSETS = [_CRP % "TotalAssetsIFRS", _CRP % "TotalAssetsJMIS", _CRP % "TotalAssetsUSGAAP",
                _CRP % "TotalAssets", _PFS % "Assets", _IGP % "AssetsIFRS"]
# 期ごとに上から探す。IFRS 移行会社は新しい期が IFRS、古い期が日本基準になるので、期ごとに選ぶ
NET_INCOME = [_CRP % "ProfitLossAttributableToOwnersOfParentIFRS", _CRP % "ProfitLossIFRS",
              _CRP % "ProfitLossAttributableToOwnersOfParentJMIS",
              _CRP % "NetIncomeLossAttributableToOwnersOfParentUSGAAP",
              _CRP % "ProfitLossAttributableToOwnersOfParent", _CRP % "NetIncomeLoss"]
PER = [_CRP % "PriceEarningsRatioIFRS", _CRP % "PriceEarningsRatioJMIS", _CRP % "PriceEarningsRatioUSGAAP",
       _CRP % "PriceEarningsRatio"]
# 親会社の持分（非支配持分を含まない）
EQUITY_PARENT = [_IGP % "EquityAttributableToOwnersOfParentIFRS", _CRP % "EquityAttributableToOwnersOfParentIFRS",
                 _CRP % "EquityAttributableToOwnersOfParentJMIS", _CRP % "EquityAttributableToOwnersOfParentUSGAAP"]
EQUITY_JGAAP = _PFS % "ShareholdersEquity"                    # 株主資本
EQUITY_JGAAP_OCI = _PFS % "ValuationAndTranslationAdjustments"  # その他の包括利益累計額／評価・換算差額等
# 親会社の持分が取れないときの代用（非支配持分などを含む）
EQUITY_NET_ASSETS = [_CRP % "EquityIncludingPortionAttributableToNonControllingInterestUSGAAP", _CRP % "NetAssets",
                     _PFS % "NetAssets"]
# 有利子負債（借入金・社債・CP。リース債務・営業債務は含めない）
DEBT_JGAAP = [_PFS % t for t in (
    "ShortTermLoansPayable", "CurrentPortionOfLongTermLoansPayable", "LongTermLoansPayable",
    "CommercialPapersLiabilities", "ShortTermBondsPayable", "CurrentPortionOfBonds", "BondsPayable",
    "ConvertibleBonds", "CurrentPortionOfConvertibleBonds", "ConvertibleBondTypeBondsWithSubscriptionRightsToShares",
    "BondsWithSubscriptionRightsToSharesNCL", "CurrentPortionOfBondsWithSubscriptionRightsToShares",
    "ShortTermLoansPayableToSubsidiariesAndAffiliates", "LongTermLoansPayableToSubsidiariesAndAffiliates",
    "CurrentPortionOfLongTermLoansPayableToSubsidiariesAndAffiliates",
    "CurrentPortionOfLongTermLoansPayableToSubsidiariesAndAffiliatesCLELC",
    "ShortTermLoansPayableToShareholdersDirectorsOrEmployees",
    "LongTermLoansPayableToShareholdersDirectorsOrEmployees",
    "LongTermLoansPayableToRoadBuildingNCLHWY", "OtherLongTermLoansPayableNCLHWY",
    "RoadBuildingBondsPayableNCLHWY", "OtherBondsPayableNCLHWY")]
# 借入以外が混ざる、またはほかの科目との重なりが分からない科目。あれば有利子負債は欠損
DEBT_JGAAP_UNCLEAR = [_PFS % t for t in (
    "CurrentPortionOfNoncurrentLiabilitiesCLELE", "CurrentPortionOfNoncurrentLiabilitiesCLGAS",
    "CurrentPortionOfNoncurrentLiabilitiesCLELC",
    "ShortTermDebtToSubsidiariesAndAffiliatesCLELE", "ShortTermDebtToSubsidiariesAndAffiliatesCLGAS",
    "LongTermDebtToSubsidiariesAndAffiliatesNCLELE", "LongTermDebtToSubsidiariesAndAffiliatesNCLGAS",
    "LongTermAccountsPayableRailwayEquipmentNCLRWY",
    "LongTermAccountsPayableToJapanRailwayConstructionTransportAndTechnologyAgencyNCLRWY")]
DEBT_IFRS_UNCLEAR = [_IGP % "LongTermDebtNCLIFRS"]
# 日本基準の固定負債の科目。1 つも取れなければ、借入金等明細表と社債明細表で確かめる（確かめられなければ欠損）
DEBT_JGAAP_NONCURRENT = {_PFS % t for t in (
    "LongTermLoansPayable", "BondsPayable", "ConvertibleBonds",
    "ConvertibleBondTypeBondsWithSubscriptionRightsToShares", "BondsWithSubscriptionRightsToSharesNCL",
    "LongTermLoansPayableToSubsidiariesAndAffiliates", "LongTermLoansPayableToShareholdersDirectorsOrEmployees",
    "LongTermLoansPayableToRoadBuildingNCLHWY", "OtherLongTermLoansPayableNCLHWY",
    "RoadBuildingBondsPayableNCLHWY", "OtherBondsPayableNCLHWY")}
# IFRS は区分（流動 CL・非流動 NCL・区分なし Liabilities）の合算の科目と内訳から合計を作る（規則は docs/japan-screen.md）
IFRS_DEBT_SIDES = ["CL", "NCL"]
IFRS_DEBT_TOTALS = ["InterestBearingLiabilities%sIFRS", "BondsAndBorrowings%sIFRS"]
IFRS_DEBT_PARTS = ["BondsPayable%sIFRS", "Borrowings%sIFRS"]
IFRS_DEBT_CL_EXTRA = "CurrentPortionOfLongTermBorrowingsCLIFRS"

# 日本基準で固定負債の科目が無いときの確認に使う附属明細表（連結, 個別）
_SCHEDULE = "jpcrp_cor:Annexed%sTextBlock"
BORROWING_SCHEDULE = (_SCHEDULE % "ConsolidatedDetailedScheduleOfBorrowings",
                      _SCHEDULE % "DetailedScheduleOfBorrowingsFinancialStatements")
BOND_SCHEDULE = (_SCHEDULE % "ConsolidatedDetailedScheduleOfCorporateBonds",
                 _SCHEDULE % "DetailedScheduleOfCorporateBondsFinancialStatements")
_DASH = "[－―—–‐−-]"    # カタカナの長音は含めない。表の欄に使われた「ー」は長音と区別して読み替える
# 表の 1 行の「当期首残高・当期末残高」で、当期末が無し（―）のもの。ここに合わない行は残高ありとみなす
ZERO_END = re.compile(r"\s*(?:[0-9]{1,3}(?:,[0-9]{3})*|%s)\s*%s" % (_DASH, _DASH))
NOTHING = re.compile(r"該当(?:する)?(?:事項)?は?(?:ありません|なし|ございません)")
# コマーシャル・ペーパーは other_interest_bearing が見る
ROW_LABEL = re.compile(r"(短期借入金|返済予定の長期借入金|返済の長期借入金|借入金|社債)"
                       r"(\s*[（(][^（()）]*[)）])?")
# 明細表の行 → その残高を持つはずの貸借対照表の科目
ROW_TAGS = {
    "短期借入金": ("ShortTermLoansPayable", "ShortTermLoansPayableToSubsidiariesAndAffiliates",
              "ShortTermLoansPayableToShareholdersDirectorsOrEmployees"),
    "返済予定の長期借入金": ("CurrentPortionOfLongTermLoansPayable",
                    "CurrentPortionOfLongTermLoansPayableToSubsidiariesAndAffiliates"),
    "社債": ("CurrentPortionOfBonds", "ShortTermBondsPayable", "CurrentPortionOfConvertibleBonds",
           "CurrentPortionOfBondsWithSubscriptionRightsToShares"),
}
# 表の合計行（注はこれより後だけを切る）と、小計・合計行（「その他有利子負債」の行はここまで）
TOTAL_ROW = re.compile(r"(?:合\s*計|(?<![会小設集累推])計)\s*(?=[0-9０-９△▲]|%s)" % _DASH)
SUM_ROW = re.compile(r"(?:小\s*計|合\s*計|(?<![会設集累推])計)\s*(?=[0-9０-９△▲]|%s)" % _DASH)
NOTE_MARK = re.compile(r"[（(]\s*注\s*[0-9０-９、，．.]*\s*[)）](?:\s*[0-9０-９](?![0-9０-９,]))?")
OTHER_HEAD = re.compile(r"その他の?有利子負債")
# 見出しが無くても「その他の有利子の残高」として読む行
OTHER_ITEM = re.compile(r"手形|未払|買掛|ユーザンス|流動化|ペーパー")
# 数えない行: リースと、預り金・保証金などの預かった資金（利率があっても借入に含めない。全社共通）
NOT_DEBT_ROW = re.compile(r"リース|預り|預かり|預金|保証金|担保金|協力金")
SCHEDULE_UNITS = {"千円": 1e3, "百万円": 1e6, "億円": 1e8}
SCHEDULE_TAG = "schedule:other_interest_bearing"
# 会社独自の要素のうち、借入・社債らしい負債（これがあると合計を確かめられない）
EXTENSION_DEBT = re.compile(r"Borrowing|LoansPayable|Bonds|Debt|InterestBearing|CommercialPaper")
EXTENSION_NOT_DEBT = re.compile(r"Receivable|Asset|DebtInstrument|DebtSecurit|Doubtful|Allowance")
# 注記の本文にしか内訳が無く、目で確かめた有利子負債（docs/japan-screen.md）。
# 有報と適用した訂正の書類管理番号が、確かめたものと同じときだけ使う
DEBT_CHECKED = os.path.join(ROOT, "data", "japan_debt_checked.csv")

DEI_CONSOLIDATED = "jpdei_cor:WhetherConsolidatedFinancialStatementsArePreparedDEI"
DEI_STANDARD = "jpdei_cor:AccountingStandardsDEI"


class EdinetError(Exception):
    """利用者に見せる文言だけを持つ（URL・キーを含めない）。"""


class EdinetAuthError(EdinetError):
    """401・403。続けて叩いても通らないので、取得全体を止める。"""


# 壊れた ZIP を読むと出る例外。壊れ方によって OSError・ValueError などにもなる
ZIP_ERRORS = (OSError, ValueError, EOFError, RuntimeError, NotImplementedError, struct.error,
              zipfile.BadZipFile, zlib.error, lzma.LZMAError)


# ---------- 純粋関数: 書類一覧 ----------

def select_reports(entries, history=()):
    """書類一覧の行（全日分を日付順に連結）から、会社ごとの最新の有価証券報告書と訂正を選ぶ。
    戻り値: {edinetCode: {"doc": 行, "hidden": 真偽, "amendments": [行（提出順）], "unresolved": [書類管理番号]}}。
    取下げの書類は使わない。最新の有価証券報告書が不開示なら、前の期に切り替えず hidden にする。不開示の書類の値は使わない。unresolved は適用できない訂正（不開示、または親をたどれない）で、印を付ける。
    history は過去分の書類一覧で、訂正の親をたどるためだけに使う（古い期の訂正を、対象の有報の訂正と取り違えない）。"""
    dropped, hidden = set(), set()
    for e in entries:
        if e.get("withdrawalStatus") == "2":
            dropped.add(e.get("docID"))
        if e.get("withdrawalStatus") == "1" and e.get("parentDocID"):
            dropped.add(e["parentDocID"])
        if e.get("disclosureStatus") in ("1", "2"):
            hidden.add(e.get("docID"))
        elif e.get("disclosureStatus") == "3":      # 不開示の解除
            hidden.discard(e.get("docID"))
    docs = {}
    for e in entries:
        doc_id = e.get("docID")
        # 閲覧期間満了や取下げの行は項目が null になる
        if not doc_id or not e.get("edinetCode") or e.get("ordinanceCode") != ORDINANCE:
            continue
        if doc_id in dropped or e.get("withdrawalStatus") == "1":
            continue
        docs[doc_id] = e
    best = {}
    for e in docs.values():
        if e.get("docTypeCode") != REPORT_TYPE or e.get("formCode") not in REPORT_FORMS:
            continue
        key = (e.get("periodEnd") or "", e.get("submitDateTime") or "", e["docID"])
        cur = best.get(e["edinetCode"])
        if cur is None or key > cur[0]:
            best[e["edinetCode"]] = (key, e)
    out = {code: {"doc": e, "hidden": e["docID"] in hidden, "amendments": [], "unresolved": []}
           for code, (_, e) in best.items()}
    chain = {e["docID"]: e for e in history if e.get("docID") and e.get("docTypeCode") in (REPORT_TYPE, AMEND_TYPE)}
    chain.update(docs)
    for e in sorted(docs.values(), key=lambda x: (x.get("submitDateTime") or "", x["docID"])):
        if e.get("docTypeCode") != AMEND_TYPE or e.get("formCode") not in AMEND_FORMS:
            continue
        sel = out.get(e["edinetCode"])
        if not sel:
            continue
        root = amendment_root(e, chain)
        end = sel["doc"].get("periodEnd")
        # 実データの訂正は periodEnd が空。親が一覧に無ければ、書類概要の「(期首－期末)」で期を見分ける
        other_end = (chain[root].get("periodEnd") if root else "") or amended_period_end(e)
        unlinked = root != sel["doc"]["docID"] and (not other_end or other_end == end)
        if root != sel["doc"]["docID"] and not unlinked:
            continue
        if unlinked or e["docID"] in hidden:
            sel["unresolved"].append(e["docID"])
        else:
            sel["amendments"].append(e)
    return out


def amended_period_end(entry):
    """訂正の対象の期末。periodEnd が無ければ書類概要の末尾の「－YYYY/MM/DD)」から。分からなければ空。"""
    if entry.get("periodEnd"):
        return entry["periodEnd"]
    m = re.search(r"[－\-～~]\s*(\d{4})/(\d{2})/(\d{2})\s*[)）]\s*$", entry.get("docDescription") or "")
    return "-".join(m.groups()) if m else ""


def amendment_root(entry, docs):
    """訂正の親をたどって（訂正の訂正も）、元の有価証券報告書の書類管理番号を返す。たどれなければ None。"""
    seen = set()
    while entry.get("docTypeCode") == AMEND_TYPE:
        if entry["docID"] in seen:
            return None
        seen.add(entry["docID"])
        entry = docs.get(entry.get("parentDocID"))
        if entry is None:
            return None
    return entry["docID"] if entry.get("docTypeCode") == REPORT_TYPE else None


def parse_day(text):
    try:
        return date.fromisoformat(text or "")
    except (ValueError, TypeError):
        return None


def report_periods(entries):
    """過去の分を含む書類一覧から {edinetCode: {期末: 期首}}。同じ期末に違う期首があれば None（分からない）。"""
    dropped = {e.get("docID") for e in entries if e.get("withdrawalStatus") == "2"}
    dropped |= {e.get("parentDocID") for e in entries if e.get("withdrawalStatus") == "1"}
    out = {}
    for e in entries:
        if (e.get("ordinanceCode") != ORDINANCE or e.get("docTypeCode") != REPORT_TYPE
                or e.get("formCode") not in REPORT_FORMS or e.get("docID") in dropped):
            continue
        start, end = parse_day(e.get("periodStart")), parse_day(e.get("periodEnd"))
        if start is None or end is None or not e.get("edinetCode"):
            continue
        known = out.setdefault(e["edinetCode"], {})
        known[end] = start if known.get(end, start) == start else None
    return out


def period_days(doc, periods):
    """当期から 4 期前までの期の日数（両端を含む）。期首の前日を期末とする有報が無い期から先は None。"""
    start, end = parse_day(doc.get("periodStart")), parse_day(doc.get("periodEnd"))
    out = []
    while len(out) < 5 and start is not None and end is not None and start <= end:
        out.append((end - start).days + 1)
        end = start - timedelta(days=1)
        start = periods.get(end)
    return out + [None] * (5 - len(out))


# ---------- 純粋関数: CSV と抽出 ----------

def decode_csv(raw):
    """実データは UTF-16（BOM 付き）。BOM が無ければ UTF-8 として読む。"""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def parse_csv(text):
    """実データはタブ区切りで「要素ID・コンテキストID・ユニットID・値」などの列がある。
    {(要素ID, コンテキストID): (ユニットID, 値の文字列)}。必須の列（単位を含む）が無ければ ValueError。"""
    csv.field_size_limit(CSV_FIELD_LIMIT)
    rows = csv.reader(io.StringIO(text, newline=""), delimiter="\t")
    header = next(rows, [])
    ix = {h.strip(): i for i, h in enumerate(header)}
    missing = [c for c in ("要素ID", "コンテキストID", "ユニットID", "値") if c not in ix]
    if missing:
        raise ValueError("CSV に想定の列が無い: %s" % ", ".join(missing))
    need = max(ix["要素ID"], ix["コンテキストID"], ix["ユニットID"], ix["値"])
    facts = {}
    for r in rows:
        if len(r) <= need:
            continue
        facts[(r[ix["要素ID"]].strip(), r[ix["コンテキストID"]].strip())] = (r[ix["ユニットID"]].strip(), r[ix["値"]].strip())
    return facts


def read_zip_facts(path):
    """type=5 の ZIP の XBRL_TO_CSV/ にある提出本文書（jpcrp*.csv。監査報告書 jpaud は読まない）。展開せずに読む。"""
    facts = {}
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.startswith("XBRL_TO_CSV/")
                 and os.path.basename(n).startswith("jpcrp") and n.endswith(".csv")]
        if not names:
            raise ValueError("ZIP に提出本文書の CSV が無い")
        for n in sorted(names):
            facts.update(parse_csv(decode_csv(z.read(n))))
    return facts


def to_number(unit, text, want_unit):
    """数値にできないもの（空・「－」など）と、単位が違う・無いもの（外貨建てなど）は None。"""
    if unit != want_unit:
        return None
    try:
        v = float(text)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def context(period, kind, consolidated):
    """period: 0 が当期、1〜4 が前期以前。kind: "Duration" | "Instant"。"""
    base = ("CurrentYear" if period == 0 else "Prior%dYear" % period) + kind
    return base if consolidated else base + "_NonConsolidatedMember"


def first_value(facts, elements, ctx, unit="JPY"):
    """優先順に探して (値, 要素ID)。無ければ (None, "")。"""
    for el in elements:
        if (el, ctx) in facts:
            v = to_number(*facts[(el, ctx)], unit)
            if v is not None:
                return v, el
    return None, ""


def pick_equity(facts, ctx):
    """(親会社の持分, 取り方)。取り方: parent / shareholders_plus_oci / net_assets / ""。"""
    v, _ = first_value(facts, EQUITY_PARENT, ctx)
    if v is not None:
        return v, "parent"
    se, _ = first_value(facts, [EQUITY_JGAAP], ctx)
    if se is not None:
        oci, _ = first_value(facts, [EQUITY_JGAAP_OCI], ctx)
        return se + (oci or 0.0), "shareholders_plus_oci"
    v, _ = first_value(facts, EQUITY_NET_ASSETS, ctx)
    if v is not None:
        return v, "net_assets"
    return None, ""


def found_values(facts, elements, ctx):
    """取れた要素を全部 [(値, 要素ID)] で返す。"""
    return [x for x in (first_value(facts, [el], ctx) for el in elements) if x[0] is not None]


def added(found):
    return sum(v for v, _ in found), [el for _, el in found]


def ifrs_side(facts, ctx, side):
    """流動（CL）か非流動（NCL）の合計 (値, 要素ID のリスト)。作れなければ None。"""
    candidates = [(v, [el]) for v, el in found_values(facts, [_IGP % (t % side) for t in IFRS_DEBT_TOTALS], ctx)]
    parts = found_values(facts, [_IGP % (t % side) for t in IFRS_DEBT_PARTS], ctx)
    extra = found_values(facts, [_IGP % IFRS_DEBT_CL_EXTRA], ctx) if side == "CL" else []
    # 「借入金」が「1年内返済予定の長期借入金」を含むかは未確認。両方あるときは内訳を足さない
    overlap = extra and any(el == _IGP % "BorrowingsCLIFRS" for _, el in parts)
    if (parts or extra) and not overlap:
        candidates.append(added(parts + extra))
    return max(candidates, key=lambda c: c[0]) if candidates else None


def ifrs_debt(facts, ctx):
    """(値または None, 要素ID のリスト, IFRS の負債の要素が 1 つでもあったか)。"""
    sides = [ifrs_side(facts, ctx, s) for s in IFRS_DEBT_SIDES]
    whole = [(v, [el]) for v, el in
             found_values(facts, [_IGP % (t % "Liabilities") for t in IFRS_DEBT_TOTALS], ctx)]
    lone = found_values(facts, [_IGP % (t % "Liabilities") for t in IFRS_DEBT_PARTS], ctx)
    if len(lone) == len(IFRS_DEBT_PARTS):
        whole.append(added(lone))
    candidates = list(whole)
    if all(sides):   # 片側だけでは合計とみなさない
        candidates.append((sides[0][0] + sides[1][0], sides[0][1] + sides[1][1]))
    any_found = bool(whole or lone or any(sides) or found_values(facts, [_IGP % IFRS_DEBT_CL_EXTRA], ctx)
                     or found_values(facts, [_IGP % "BorrowingsCLIFRS"], ctx))
    # 区分なしの合計より片側が大きいのは、どちらかの意味を取り違えている
    inconsistent = whole and any(s and s[0] > max(v for v, _ in whole) for s in sides)
    if not candidates or inconsistent:
        return None, [], any_found
    value, tags = max(candidates, key=lambda c: c[0])
    if value < added(lone)[0]:   # 区分なしの内訳より小さい合計は、拾い漏れがある
        return None, [], any_found
    return value, tags, any_found


def schedule_text(facts, elements):
    """附属明細表の本文（当期）。無ければ None。連結と個別は呼ぶ側が要素で選ぶ。"""
    for (el, ctx), (_unit, text) in facts.items():
        if el == elements and ctx.startswith("CurrentYearDuration"):
            return text
    return None


def clean_schedule(text):
    """見出しの【】を除き、カタカナに続かない「ー」を欄の「－」にする。"""
    return re.sub(r"(?<![ァ-ヴー])ー", "－", re.sub(r"【[^】]*】", "", text))


def schedule_table(text):
    """附属明細表の表の部分。注は合計行より後だけを切る（見出しや行の「（注）」で後ろを捨てない）。"""
    body = clean_schedule(text)
    total = TOTAL_ROW.search(body)
    if total:
        note = re.compile(r"[（(]\s*注").search(body, total.end())
        if note:
            body = body[:note.start()]
    return NOTE_MARK.sub("", body)


def row_ends(run):
    """「当期首残高・当期末残高・利率・返済期限」の数字の並びの読み方 {(当期末の文字列, 利率があるか)}。
    桁区切りが無く区切り位置が決まらないと、複数になる。
    利率は 20% 未満の前提を置かず 2 桁まで許すが、1 桁の読み方があればそちらを採る。"""
    cell = r"(?:%s|0|[1-9][0-9]{0,2}(?:,[0-9]{3})*)" % _DASH
    if re.match(r"[1-9][0-9]{0,2}(?:,[0-9]{3})*%s" % _DASH, run):
        return {("－", False)}      # 数が 1 つだけで欄の「－」が続く = 当期末は残高なし
    out = set()
    n = len(run)
    for i in range(1, n + 1):
        if not re.fullmatch(cell, run[:i]):
            continue
        for j in range(i + 1, n + 1):
            if not re.fullmatch(cell, run[i:j]):
                continue
            for k in range(j, n + 1):
                rate = run[j:k]
                if rate and not re.fullmatch(r"%s|(?:[1-9][0-9]|[0-9])\.[0-9]+" % _DASH, rate):
                    continue
                if re.fullmatch(r"%s*" % _DASH, run[k:]):
                    out.add((run[i:j], rate if "." in rate else ""))
    if any(r.index(".") == 1 for _e, r in out if r):
        out = {(e, r) for e, r in out if not r or r.index(".") == 1}
    return {(e, bool(r)) for e, r in out}


def schedule_rows(table):
    """表を [(行の名前, 数字の並び, 名前の始まりの位置)] にする。日付と「1年」などの数字は残高と区別する。"""
    s = re.sub(r"(?:自|至)?\s*(?:20[0-9]{2}\s*年|(?:令和|平成)[0-9０-９]+年|(?<![0-9,.])20[0-9]{2}\.(?=[0-9０-９]{1,2}[.～〜~]))"
               r"\s*(?:[0-9０-９]{1,2}\s*(?:月|\.)\s*)?(?:[0-9０-９]{1,2}\s*日?)?\s*[～〜~]?", "", table)
    s = re.sub(r"年\s*(?=[0-9]+\.[0-9])|[%％]", "", s)
    s = re.sub(r"[0-9]+(?=\s*(?:年|ヶ月|か月|カ月|月|日))", lambda m: "０" * len(m.group(0)), s)
    runs = list(re.finditer(r"(?:[0-9]|%s)(?:[0-9,.\s]|%s)*" % (_DASH, _DASH), s))
    out, prev = [], 0
    for i, m in enumerate(runs):
        name = s[prev:m.start()].strip()
        if not name and i + 1 < len(runs):      # 値の後ろに名前が来る表
            name = s[m.end():runs[i + 1].start()].strip()
        out.append((name, re.sub(r"\s", "", m.group(0)), prev))
        prev = m.end()
    return out


def other_interest_bearing(text, tags):
    """明細表の「その他有利子負債」などの当期末残高（円）のうち、借入に数える分。読み取れなければ None。
    数える: 利率のある残高（輸入手形・未払金など）と、貸借対照表の科目に無い CP。数えない: NOT_DEBT_ROW。"""
    if text is None or "当期末残高" not in text:
        return 0.0
    unit = re.search(r"[（(]\s*(?:単位\s*[：:]?\s*)?(千円|百万円|億円)\s*[)）]", text)
    table = schedule_table(text)
    end = SUM_ROW.search(table)
    if end:
        table = table[:end.start()]
    table = table.split("返済期限", 1)[-1]        # 列の見出しは行に数えない
    head = OTHER_HEAD.search(table)
    cp_in_balance_sheet = any(t.endswith(":CommercialPapersLiabilities") for t in tags)
    total = 0.0
    for name, run, start in schedule_rows(table):
        label = OTHER_HEAD.sub("", name)
        cp = "ペーパー" in label
        if not (cp or OTHER_ITEM.search(label) or (head and start >= head.start())):
            continue
        mixed = cp and re.search(r"手形|買掛|未払|預り|保証金", label)      # 複数の行の名前がまとまっている
        if mixed and cp_in_balance_sheet and not re.search(r"手形|買掛|未払", label):
            continue                                   # CP は科目で数え済み、残りは預かった資金
        if not mixed:
            if NOT_DEBT_ROW.search(label) or (cp and cp_in_balance_sheet):
                continue
            if re.search(r"借入金|社債", label) and "流動化" not in label:
                continue
        ends = row_ends(run)
        if ends and all(re.fullmatch(r"%s|0" % _DASH, e) for e, _r in ends):
            continue
        if mixed or len({e for e, _r in ends}) != 1:
            return None
        value, rated = next(iter(ends))[0], any(r for _e, r in ends)
        if re.fullmatch(r"%s|0" % _DASH, value) or not (rated or cp):
            continue
        if unit is None:
            return None
        total += float(value.replace(",", "")) * SCHEDULE_UNITS[unit.group(1)]
    return total


def borrowings_confirmed(text, tags):
    """借入金等明細表の当期末の借入・社債が、貸借対照表で取れた科目（tags）だけで尽きるか。
    表が無い（記載の省略など）・読めない行がある場合は False。"""
    if text is None:
        return False
    body = clean_schedule(text)
    if "当期末残高" not in body:
        return bool(NOTHING.search(body))
    body = schedule_table(text)
    names = {t.split(":")[-1] for t in tags}
    for m in ROW_LABEL.finditer(body):
        label, paren = m.group(1), m.group(2) or ""
        if ZERO_END.match(body, m.end()):
            continue
        key = "返済予定の長期借入金" if label.startswith("返済") else label
        if label == "借入金" or "除く" in paren or not names & set(ROW_TAGS.get(key, ())):
            return False
    return True


def bonds_confirmed(text, tags):
    """社債明細表が「該当なし」か無い。表があるときは、貸借対照表で社債の科目が取れていること。"""
    if text is None or ("当期末残高" not in text and NOTHING.search(text)):
        return True
    return any("Bond" in t for t in tags)


def has_extension_debt(facts, ctx):
    """会社独自の要素に、残高のある借入・社債らしい科目があるか。"""
    for (el, c), (unit, text) in facts.items():
        prefix, _, name = el.partition(":")
        if (c == ctx and prefix.startswith("jpcrp0") and "SummaryOfBusinessResults" not in name
                and EXTENSION_DEBT.search(name) and not EXTENSION_NOT_DEBT.search(name)
                and to_number(unit, text, "JPY")):
            return True
    return False


def schedule_index(ctx):
    return 1 if ctx.endswith("_NonConsolidatedMember") else 0


def pick_debt_without_noncurrent(facts, ctx, found):
    """日本基準で固定負債の科目が無い会社。附属明細表と矛盾しなければ、流動分の合計（無借金なら 0）。"""
    i = schedule_index(ctx)
    value, tags = added(found)
    if (has_extension_debt(facts, ctx)
            or not borrowings_confirmed(schedule_text(facts, BORROWING_SCHEDULE[i]), tags)
            or not bonds_confirmed(schedule_text(facts, BOND_SCHEDULE[i]), tags)):
        return None, []
    return float(value), tags


def debt_basis(value, tags):
    """有利子負債の根拠: balance_sheet / current_only / with_schedule / no_debt / ""（判定できない）。"""
    if value is None:
        return ""
    if value == 0:
        return "no_debt"
    if SCHEDULE_TAG in tags:
        return "with_schedule"
    if all(t.startswith("jppfs_cor:") for t in tags) and not set(tags) & DEBT_JGAAP_NONCURRENT:
        return "current_only"
    return "balance_sheet"


def load_checked_debt(path=DEBT_CHECKED):
    """{(有報の書類管理番号, 適用した訂正の番号の組): 目で確かめた有利子負債（円）}。"""
    with open(path, encoding="utf-8") as f:
        return {(r["doc_id"], tuple(r["amended_doc_ids"].split())): float(r["debt_jpy"]) for r in csv.DictReader(f)}


def pick_debt(facts, ctx, standard):
    """(有利子負債, 使った要素ID)。合計と言えるものが作れなければ (None, [])。
    日本基準は、附属明細表の「その他有利子負債」の利率のある残高も足す（読み取れなければ欠損）。
    0 とするのは、日本基準で附属明細表から借入・社債が無いと確かめられたときだけ。米国基準は常に欠損。"""
    if standard == "US GAAP":
        return None, []
    unclear = {"Japan GAAP": DEBT_JGAAP_UNCLEAR, "IFRS": DEBT_IFRS_UNCLEAR, "JMIS": DEBT_IFRS_UNCLEAR,
               "": DEBT_JGAAP_UNCLEAR + DEBT_IFRS_UNCLEAR}[standard]
    if found_values(facts, unclear, ctx):
        return None, []
    if standard in ("IFRS", "JMIS", ""):
        value, tags, any_found = ifrs_debt(facts, ctx)
        if standard or any_found:
            return value, tags
    found = found_values(facts, DEBT_JGAAP, ctx)
    noncurrent = any(el in DEBT_JGAAP_NONCURRENT for _, el in found)
    if standard != "Japan GAAP":
        return added(found) if noncurrent else (None, [])
    value, tags = added(found) if noncurrent else pick_debt_without_noncurrent(facts, ctx, found)
    if value is None:
        return None, []
    other = other_interest_bearing(schedule_text(facts, BORROWING_SCHEDULE[schedule_index(ctx)]), tags)
    if other is None:
        return None, []
    return (value + other, tags + [SCHEDULE_TAG]) if other else (value, tags)


def pick_other_financial_liabilities(facts, ctx, standard):
    """IFRS の「その他の金融負債」の額（無ければ None）。有利子負債には足さず、目視確認の印にだけ使う。
    流動＋非流動と区分なしは同じものを指しうるので、足さずに大きい方を取る。"""
    if standard not in ("IFRS", "JMIS", ""):
        return None
    split = found_values(facts, [_IGP % ("OtherFinancialLiabilities%sIFRS" % s) for s in IFRS_DEBT_SIDES], ctx)
    whole = found_values(facts, [_IGP % "OtherFinancialLiabilitiesLiabilitiesIFRS"], ctx)
    amounts = [added(x)[0] for x in (split, whole) if x]
    return max(amounts) if amounts else None


def is_consolidated(facts):
    flag = facts.get((DEI_CONSOLIDATED, "FilingDateInstant"))
    if flag and flag[1].lower() in ("true", "false"):
        return flag[1].lower() == "true"
    return first_value(facts, TOTAL_ASSETS, context(0, "Instant", True))[0] is not None


def extract(facts):
    """CSV の事実から、財務の部分のレコードを作る。連結がある会社は連結だけを使い、個別と混ぜない。"""
    cons = is_consolidated(facts)
    standard = facts.get((DEI_STANDARD, "FilingDateInstant"), ("", ""))[1]
    if standard not in ("Japan GAAP", "IFRS", "US GAAP", "JMIS"):
        standard = ""
    now_i, now_d = context(0, "Instant", cons), context(0, "Duration", cons)
    income = [first_value(facts, NET_INCOME, context(p, "Duration", cons)) for p in range(5)]
    equity, basis = pick_equity(facts, now_i)
    debt, debt_tags = pick_debt(facts, now_i, standard)
    return {"accounting_standard": standard, "consolidated": cons,
            "total_assets": first_value(facts, TOTAL_ASSETS, now_i)[0],
            "equity": equity, "equity_basis": basis,
            "net_income": [v for v, _ in income], "net_income_tags": [el for _, el in income],
            "debt": debt, "debt_tags": debt_tags, "debt_basis": debt_basis(debt, debt_tags),
            "other_financial_liabilities": pick_other_financial_liabilities(facts, now_i, standard),
            "per": first_value(facts, PER, now_d, unit="pure")[0]}


def parse_codelist(raw_zip):
    """EDINET コードリスト（CP932。1 行目はダウンロード日、2 行目が列名）
    → {EDINET コード: {"industry": 提出者業種, "listed": 上場区分が「上場」で証券コードがあるか, "sec_code": 証券コード}}。"""
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv"))
        rows = csv.reader(io.StringIO(z.read(name).decode("cp932"), newline=""))
        next(rows)
        header = next(rows)
        code, industry, listing, sec = (header.index(c) for c in
                                        ("ＥＤＩＮＥＴコード", "提出者業種", "上場区分", "証券コード"))
        return {r[code]: {"industry": r[industry], "sec_code": r[sec].strip(),
                          "listed": r[listing] == "上場" and bool(r[sec].strip())}
                for r in rows if len(r) > max(code, industry, listing, sec)}


def codelist_date(raw_zip):
    """コードリストの 1 行目の「ダウンロード実行日」（YYYY-MM-DD）。読めなければ空。"""
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv"))
        first = z.read(name).split(b"\n", 1)[0].decode("cp932", errors="replace")
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", first)
    return "%s-%02d-%02d" % (m[1], int(m[2]), int(m[3])) if m else ""


def is_entry_list(rows):
    return isinstance(rows, list) and all(isinstance(r, dict) for r in rows)


def is_valid_zip(source):
    """ZIP として開けて、中身の検査値が合うか。source はパスかファイル風のオブジェクト。"""
    try:
        with zipfile.ZipFile(source) as z:
            return z.testzip() is None
    except ZIP_ERRORS:
        return False


def valid_codelist(raw):
    try:
        return bool(parse_codelist(raw))
    except ZIP_ERRORS + (StopIteration, csv.Error):
        return False


# ---------- 副作用: 取得 ----------

def load_key(path=KEY_PATH):
    p = os.path.expanduser(path)
    try:
        with open(p, encoding="utf-8") as f:
            key = f.read().strip()
    except FileNotFoundError:
        raise EdinetError("EDINET の APIキーがありません。%s にキーだけを書いたファイルを置いてください"
                          "（発行は EDINET API 仕様書の「API キーの発行」）。" % path) from None
    # 空白や記号が混じると、URL を含む例外が出うるので先に弾く（キーの中身は表示しない）
    if not re.fullmatch(r"[0-9A-Za-z_-]+", key):
        raise EdinetError("%s の中身が APIキーの形ではありません（空、または空白・記号を含む）。" % path)
    return key


class Client:
    """間隔を空けて GET する。例外の文言に URL を入れない（URL にキーが入る）。"""

    def __init__(self, key, interval=DEFAULT_INTERVAL, retries=3):
        self._key = key
        self.interval = max(MIN_INTERVAL, interval)
        self.retries = retries
        self._last = 0.0

    def _get(self, url, label):
        """(Content-Type, 本文)。429・5xx・通信失敗は間隔を延ばして再試行する。"""
        for attempt in range(self.retries + 1):
            wait = self._last + self.interval * (4 ** attempt) - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=60) as r:
                    ctype, body = r.headers.get("Content-Type", ""), r.read()
            except urllib.error.HTTPError as e:
                status = e.code
            except Exception as e:   # 例外の文言は出さない（種類だけ）
                status = type(e).__name__
            else:
                status = error_status(ctype, body)
                if status is None:
                    return ctype, body
            if status in (400, 401, 403, 404):
                break
        error = EdinetAuthError if status in (401, 403) else EdinetError
        raise error("取得に失敗しました（%s、ステータス %s）" % (label, status))

    def _api(self, path, params, label):
        q = urllib.parse.urlencode(dict(params, **{"Subscription-Key": self._key}))
        return self._get("%s/%s?%s" % (API_BASE, path, q), label)

    def document_list(self, day):
        _, body = self._api("documents.json", {"date": day.isoformat(), "type": 2}, "書類一覧 %s" % day)
        try:
            data = json.loads(body.decode("utf-8"))
            ok = str(data["metadata"]["status"]) == "200" and is_entry_list(data["results"])
        except (ValueError, KeyError, TypeError):
            ok = False
        if not ok:
            raise EdinetError("書類一覧の形が想定と違います（%s）" % day)
        return data["results"]

    def document_csv(self, doc_id):
        if not re.fullmatch(r"[0-9A-Za-z]+", doc_id):
            raise EdinetError("書類管理番号の形が想定と違います")
        ctype, body = self._api("documents/%s" % doc_id, {"type": 5}, "CSV %s" % doc_id)
        if not is_valid_zip(io.BytesIO(body)):
            raise EdinetError("CSV の応答が ZIP ではありません（%s、Content-Type %s）" % (doc_id, ctype))
        return body

    def codelist(self):
        return self._get(CODELIST_URL, "EDINET コードリスト")[1]


def error_status(ctype, body):
    """API のエラーは HTTP 200 の JSON で返る（仕様書 3-3）。エラーならステータス、成功なら None。
    形は {"metadata": {"status": ..}} と {"StatusCode": ..} の両方を見る。"""
    if "json" not in ctype.lower():
        return None
    try:
        data = json.loads(body.decode("utf-8"))
        status = data.get("StatusCode") or data.get("statusCode") or data.get("metadata", {}).get("status")
        status = int(status)
    except (ValueError, TypeError, AttributeError):
        return "unreadable"
    return None if status == 200 else status


# ---------- 副作用: キャッシュ ----------

def days_between(first, last):
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def list_dates(as_of):
    """対象の有報を探す提出日。参照決算期は基準日の 15 か月前まで。提出は期末より後なので、これで足りる。"""
    return days_between(pas.add_months(as_of, -pas.MAX_AGE_MONTHS), as_of)


def history_dates(as_of):
    """過去の期の長さを確かめる分を含めた提出日。"""
    return days_between(pas.add_months(as_of, -(pas.MAX_AGE_MONTHS + HISTORY_MONTHS)), as_of)


def write_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)


def list_path(cache, day):
    return os.path.join(cache, "list", day.isoformat() + ".json")


def csv_path(cache, doc_id):
    return os.path.join(cache, "csv", doc_id + ".zip")


def read_list(path):
    """キャッシュの書類一覧。無い・壊れているときは None（fetch が取り直す）。"""
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (FileNotFoundError, ValueError):
        return None
    return rows if is_entry_list(rows) else None


def load_entries(cache, days):
    """キャッシュ済みの書類一覧を日付順に連結する。1 日でも欠けたら母集団が欠けるので止める。"""
    entries, missing = [], []
    for day in days:
        rows = read_list(list_path(cache, day))
        if rows is None:
            missing.append(day)
        else:
            entries += rows
    if missing:
        raise EdinetError("書類一覧が未取得または壊れている日が %d 日あります（最初は %s）。先に fetch してください。"
                          % (len(missing), missing[0]))
    return entries


def update_codelist(client, cache):
    """取れたものが読めるときだけ置き換える。読めなければ手元の正常なものを残す。"""
    path = os.path.join(cache, "Edinetcode.zip")
    try:
        raw = client.codelist()
    except EdinetError:
        raw = b""
    if valid_codelist(raw):
        write_atomic(path, raw)
        return
    try:
        with open(path, "rb") as f:
            usable = valid_codelist(f.read())
    except FileNotFoundError:
        usable = False
    if not usable:
        raise EdinetError("EDINET コードリストを取得できません（応答が読めない）。")
    print("警告: EDINET コードリストを更新できないので、手元のものを使います", file=sys.stderr)


def wanted_docs(selected):
    """CSV を取る書類管理番号（有価証券報告書と、その訂正のうち CSV があるもの）。"""
    out = []
    for code in sorted(selected):
        sel = selected[code]
        if sel["hidden"]:
            continue
        out += [e["docID"] for e in [sel["doc"]] + sel["amendments"] if e.get("csvFlag") == "1"]
    return out


def fetch(client, cache, as_of, limit=None, refresh_list=False):
    """戻り値: CSV を取れなかった書類管理番号のリスト。"""
    for day in history_dates(as_of):
        if refresh_list or read_list(list_path(cache, day)) is None:
            rows = client.document_list(day)
            write_atomic(list_path(cache, day), json.dumps(rows, ensure_ascii=False).encode("utf-8"))
            print("list", day, len(rows), flush=True)
    update_codelist(client, cache)
    todo = [d for d in wanted_docs(select_reports(load_entries(cache, list_dates(as_of)),
                                                 load_entries(cache, history_dates(as_of))))
            if not is_valid_zip(csv_path(cache, d))]
    print("CSV 未取得 %d 件" % len(todo), flush=True)
    failed, streak = [], 0
    for i, doc_id in enumerate(todo[:limit], 1):
        try:
            write_atomic(csv_path(cache, doc_id), client.document_csv(doc_id))
            streak = 0
        except EdinetAuthError:
            raise
        except EdinetError as e:
            print(e, file=sys.stderr)
            failed.append(doc_id)
            streak += 1
            if streak >= 5:
                raise EdinetError("取得の失敗が 5 件続いたので止めます。") from None
        if i % 100 == 0:
            print("CSV", i, flush=True)
    return failed


def build_record(sel, codes, periods, cache, as_of, checked_debt=None):
    """1 社のレコード。CSV が使えないときも extract_error を持つレコードにして、件数を落とさない。"""
    doc = sel["doc"]
    code = codes.get(doc["edinetCode"], {})
    listed = code.get("listed", False)
    sec = code["sec_code"] if listed else (doc.get("secCode") or "").strip()
    rec = {"schema": SCHEMA, "as_of": as_of.isoformat(), "edinet_code": doc["edinetCode"], "sec_code": sec,
           "listed": listed, "name": doc.get("filerName") or "", "industry": code.get("industry", ""),
           "doc_id": doc["docID"], "period_end": doc.get("periodEnd") or "",
           "period_days": period_days(doc, periods.get(doc["edinetCode"], {})),
           "submitted": doc.get("submitDateTime") or "", "amended_doc_ids": [],
           "unapplied_amendment_ids": list(sel["unresolved"]), "extract_error": ""}
    if sel["hidden"]:
        rec["extract_error"] = "latest_report_hidden"
        return rec
    if doc.get("csvFlag") != "1":
        rec["extract_error"] = "no_csv"
        return rec
    if not os.path.exists(csv_path(cache, doc["docID"])):
        rec["extract_error"] = "csv_not_downloaded"
        return rec
    errors = ZIP_ERRORS + (csv.Error,)
    try:                      # UnicodeDecodeError は ValueError に含まれる
        facts = read_zip_facts(csv_path(cache, doc["docID"]))
    except errors:
        rec["extract_error"] = "csv_parse_failed"
        return rec
    for a in sel["amendments"]:      # 訂正に載った値で上書きする（実例 1 件では訂正の CSV は本文全体だった）
        if a.get("csvFlag") == "1" and not os.path.exists(csv_path(cache, a["docID"])):
            rec["extract_error"] = "csv_not_downloaded"
            return rec
        try:
            if a.get("csvFlag") != "1":
                raise ValueError("訂正に CSV が無い")
            facts.update(read_zip_facts(csv_path(cache, a["docID"])))
            rec["amended_doc_ids"].append(a["docID"])
        except errors:
            rec["unapplied_amendment_ids"].append(a["docID"])
    rec.update(extract(facts))
    checked = (checked_debt or {}).get((doc["docID"], tuple(rec["amended_doc_ids"])))
    if checked is not None and rec["debt"] is None and not rec["unapplied_amendment_ids"]:
        rec.update(debt=checked, debt_basis="checked")
    return rec


def build_records(cache, as_of):
    history = load_entries(cache, history_dates(as_of))
    selected = select_reports(load_entries(cache, list_dates(as_of)), history)
    periods = report_periods(history)
    try:
        with open(os.path.join(cache, "Edinetcode.zip"), "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        raw = b""
    if not valid_codelist(raw):
        raise EdinetError("EDINET コードリストが無いか壊れています。先に fetch してください。")
    codes, listed_on = parse_codelist(raw), codelist_date(raw)
    checked = load_checked_debt()
    return [dict(build_record(selected[c], codes, periods, cache, as_of, checked), codelist_date=listed_on)
            for c in sorted(selected)]


def jst_yesterday(now=None):
    return (now or datetime.now(JST)).astimezone(JST).date() - timedelta(days=1)


def main(argv=None):
    yesterday = jst_yesterday()
    ap = argparse.ArgumentParser(description="EDINET の有価証券報告書から正規化レコードを作る（Issue #47）")
    ap.add_argument("cmd", choices=["fetch", "extract"])
    ap.add_argument("--as-of", type=date.fromisoformat, default=yesterday, help="基準日（既定は日本時間の昨日）")
    ap.add_argument("--cache", default=DEFAULT_CACHE)
    ap.add_argument("--out", help="extract の出力（既定 <cache>/records-<基準日>.jsonl）")
    ap.add_argument("--interval", type=float, default=DEFAULT_INTERVAL, help="リクエスト間隔の秒数（下限 1）")
    ap.add_argument("--limit", type=int, help="fetch で取る CSV の件数の上限（試し取り用）")
    ap.add_argument("--refresh-list", action="store_true", help="書類一覧を取り直す（取下げ・不開示の反映）")
    a = ap.parse_args(argv)
    if a.as_of > yesterday:
        ap.error("--as-of は日本時間の昨日以前にしてください（当日の書類一覧は更新中）")
    if a.limit is not None and a.limit < 0:
        ap.error("--limit は 0 以上")
    try:
        if a.cmd == "fetch":
            failed = fetch(Client(load_key(), a.interval), a.cache, a.as_of, a.limit, a.refresh_list)
            if failed:
                print("CSV を取れなかった書類: %d 件" % len(failed), file=sys.stderr)
                return 1
            return 0
        records = build_records(a.cache, a.as_of)
    except EdinetError as e:
        print(e, file=sys.stderr)
        return 1
    out = a.out or os.path.join(a.cache, "records-%s.jsonl" % a.as_of.isoformat())
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    write_atomic(os.path.abspath(out), text.encode("utf-8"))
    print("%d 社（抽出できず %d 社） -> %s" % (len(records), sum(1 for r in records if r["extract_error"]), out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
