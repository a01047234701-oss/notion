"""OpenDART 수집: 배당사항, 배당결정 공시(기준일·지급일), 전체재무제표, 최대주주.
결과는 data/ 에 CSV 로 저장. 키는 OPENDART_API_KEY 환경변수에서만 읽음."""
import io, re, zipfile, json, sys, os
import pandas as pd
sys.path.insert(0, os.path.dirname(__file__))
from common import KEYS, get, mask

API = "https://opendart.fss.or.kr/api"
KEY = KEYS["OPENDART_API_KEY"]
DATA = os.path.join(os.path.dirname(__file__), "..", "data")
CORPS = {"034950": ("00156956", "한국기업평가"), "092130": ("00634728", "이크레더블")}
YEARS = range(2016, 2026)

def j(path, **p):
    p["crtfc_key"] = KEY
    return get(f"{API}/{path}", p).json()

def alot():
    rows = []
    for tick, (cc, nm) in CORPS.items():
        for y in YEARS:
            d = j("alotMatter.json", corp_code=cc, bsns_year=y, reprt_code="11011")
            for r in d.get("list", []):
                rows.append({"ticker": tick, "name": nm, "bsns_year": y, "se": r.get("se"),
                             "stock_knd": r.get("stock_knd"), "thstrm": r.get("thstrm"),
                             "frmtrm": r.get("frmtrm"), "lwfr": r.get("lwfr"), "stlm_dt": r.get("stlm_dt")})
            if d.get("status") != "000":
                rows.append({"ticker": tick, "name": nm, "bsns_year": y, "se": f"STATUS {d.get('status')} {d.get('message')}"})
    pd.DataFrame(rows).to_csv(f"{DATA}/dart_alot_matter.csv", index=False, encoding="utf-8-sig")

def disclosures():
    rows = []
    for tick, (cc, nm) in CORPS.items():
        for (b, e) in [("20161101", "20191231"), ("20200101", "20221231"), ("20230101", "20261231")]:
            page = 1
            while True:
                d = j("list.json", corp_code=cc, bgn_de=b, end_de=e, page_no=page, page_count=100)
                for r in d.get("list", []):
                    if "배당" in r["report_nm"]:
                        rows.append({"ticker": tick, "name": nm, **r})
                if page >= int(d.get("total_page", 1) or 1): break
                page += 1
    df = pd.DataFrame(rows)
    # 공시 원문에서 배당기준일·지급예정일·주당배당금 추출
    out = []
    for _, r in df.iterrows():
        info = {"rcept_no": r["rcept_no"], "ticker": r["ticker"], "name": r["name"],
                "report_nm": r["report_nm"], "rcept_dt": r["rcept_dt"]}
        if "배당결정" in r["report_nm"]:
            try:
                b = get(f"{API}/document.xml", {"crtfc_key": KEY, "rcept_no": r["rcept_no"]}, raw=True)
                z = zipfile.ZipFile(io.BytesIO(b))
                parts = []
                for n in z.namelist():
                    bb = z.read(n)
                    try: parts.append(bb.decode("utf-8"))
                    except UnicodeDecodeError: parts.append(bb.decode("cp949", "ignore"))
                txt = " ".join(parts)
                txt = re.sub(r"(?is)<style.*?</style>", " ", txt)
                t = re.sub(r"<[^>]+>", " ", txt); t = re.sub(r"&nbsp;|&#160;", " ", t); t = re.sub(r"\s+", " ", t)
                info["raw_snippet"] = t[:2500]
                def find(pat):
                    m = re.search(pat, t); return m.group(1).strip() if m else ""
                info["배당구분"] = find(r"배당구분\s*([가-힣]+배당)")
                info["주당배당금_보통"] = find(r"1주당\s*배당금\s*\(원\)\s*보통주식\s*([\d,]+)")
                info["시가배당율_보통"] = find(r"시가배당율\s*\(%\)\s*보통주식\s*([\d.]+)")
                info["배당기준일"] = find(r"배당기준일\s*(\d{4}-\d{2}-\d{2}|\d{4}년\s*\d{1,2}월\s*\d{1,2}일)")
                info["배당금지급예정일자"] = find(r"배당금\s*지급\s*예정\s*일자\s*(\d{4}-\d{2}-\d{2}|\d{4}년\s*\d{1,2}월\s*\d{1,2}일|-)")
                info["이사회결의일"] = find(r"이사회결의일\s*\(결정일\)\s*(\d{4}-\d{2}-\d{2})")
            except Exception as e:
                info["error"] = mask(e)[:200]
        out.append(info)
    pd.DataFrame(out).to_csv(f"{DATA}/dart_dividend_disclosures.csv", index=False, encoding="utf-8-sig")

# 계정 매핑: account_id(IFRS 태그) 우선, 없으면 계정명 정규식
ACCTS = {
 "매출액": (("IS", "CIS"), ["Revenue"], [r"^매출액$", r"^영업수익$", r"^수익\(매출액\)$"]),
 "영업이익": (("IS", "CIS"), ["OperatingIncomeLoss"], [r"^영업이익"]),
 "지배주주순이익": (("IS", "CIS"), ["ProfitLossAttributableToOwnersOfParent"], []),
 "당기순이익": (("IS", "CIS"), ["ProfitLoss"], [r"^당\(?분?\)?기순이익"]),
 "영업활동현금흐름": (("CF",), ["CashFlowsFromUsedInOperatingActivities"], [r"영업활동.*현금흐름"]),
 "유형자산취득": (("CF",), ["PurchaseOfPropertyPlantAndEquipment"], [r"유형자산의\s*취득"]),
 "무형자산취득": (("CF",), ["PurchaseOfIntangibleAssets"], [r"무형자산의\s*취득"]),
 "자본총계": (("BS",), ["Equity"], [r"^자본총계$"]),
 "지배기업소유주지분": (("BS",), ["EquityAttributableToOwnersOfParent"], []),
 "이익잉여금": (("BS",), ["RetainedEarnings"], [r"^이익잉여금"]),
 "배당금지급_CF": (("CF",), ["DividendsPaid", "DividendsPaidClassifiedAsFinancingActivities"], [r"배당금의?\s*지급"]),
}

def _num(v):
    v = str(v or "").replace(",", "").strip()
    return int(v) if re.fullmatch(r"-?\d+", v) else None

def extract(lst):
    rec = {}
    for k, (sjs, ids, pats) in ACCTS.items():
        val, src = None, ""
        cand = [r for r in lst if r.get("sj_div") in sjs]
        for i in ids:
            for r in cand:
                aid = (r.get("account_id") or "").split("_", 1)[-1]
                if aid == i and _num(r.get("thstrm_amount")) is not None:
                    val, src = _num(r["thstrm_amount"]), r.get("account_id"); break
            if val is not None: break
        if val is None:
            for p in pats:
                for r in cand:
                    if re.search(p, (r.get("account_nm") or "").strip()) and _num(r.get("thstrm_amount")) is not None:
                        val, src = _num(r["thstrm_amount"]), r.get("account_nm"); break
                if val is not None: break
        rec[k] = val
    # 비지배지분이 없는 회사는 당기순이익 = 지배주주순이익
    if rec["지배주주순이익"] is None and rec["당기순이익"] is not None:
        rec["지배주주순이익"] = rec["당기순이익"]; rec["지배주주순이익_비고"] = "비지배지분 없음→당기순이익"
    if rec["자본총계"] is None and rec["지배기업소유주지분"] is not None:
        rec["자본총계"] = rec["지배기업소유주지분"]; rec["자본총계_비고"] = "자본총계 태그 없음→지배기업소유주지분(비지배 0)"
    return rec

def fin():
    raw = []
    for tick, (cc, nm) in CORPS.items():
        for y in YEARS:
            for fs in ["CFS", "OFS"]:
                d = j("fnlttSinglAcntAll.json", corp_code=cc, bsns_year=y, reprt_code="11011", fs_div=fs)
                if d.get("status") == "000" and d.get("list"):
                    for r in d["list"]:
                        raw.append({"ticker": tick, "name": nm, "year": y, "fs_div": fs, "sj_div": r.get("sj_div"),
                                    "account_id": r.get("account_id"), "account_nm": r.get("account_nm"),
                                    "thstrm_amount": r.get("thstrm_amount")})
                    break
    pd.DataFrame(raw).to_csv(f"{DATA}/dart_financials_raw.csv", index=False, encoding="utf-8-sig")
    build_fin()

def build_fin():
    raw = pd.read_csv(f"{DATA}/dart_financials_raw.csv", dtype=str)
    rows = []
    for (tick, y), g in raw.groupby(["ticker", "year"]):
        rec = {"ticker": tick, "name": CORPS[tick][1], "year": int(y), "fs_div": g.fs_div.iloc[0]}
        rec.update(extract(g.to_dict("records")))
        rows.append(rec)
    pd.DataFrame(rows).sort_values(["ticker", "year"]).to_csv(f"{DATA}/dart_financials.csv", index=False, encoding="utf-8-sig")

def holders():
    rows = []
    for tick, (cc, nm) in CORPS.items():
        for y in [2016, 2020, 2025]:
            d = j("hyslrSttus.json", corp_code=cc, bsns_year=y, reprt_code="11011")
            for r in d.get("list", []):
                rows.append({"ticker": tick, "name": nm, "bsns_year": y, "nm": r.get("nm"), "relate": r.get("relate"),
                             "stock_knd": r.get("stock_knd"), "trmend_posesn_stock_co": r.get("trmend_posesn_stock_co"),
                             "trmend_posesn_stock_qota_rt": r.get("trmend_posesn_stock_qota_rt")})
    pd.DataFrame(rows).to_csv(f"{DATA}/dart_major_holders.csv", index=False, encoding="utf-8-sig")

def agm():
    """정기주주총회결과 공시일(결산배당 지급시기 추정용: 상법 §464의2 — 결의일부터 1개월 이내 지급)."""
    rows = []
    for tick, (cc, nm) in CORPS.items():
        for (b, e) in [("20170101", "20191231"), ("20200101", "20221231"), ("20230101", "20261231")]:
            page = 1
            while True:
                d = j("list.json", corp_code=cc, bgn_de=b, end_de=e, page_no=page, page_count=100, pblntf_ty="I")
                for r in d.get("list", []):
                    if "주주총회결과" in r["report_nm"]:
                        rows.append({"ticker": tick, "name": nm, "rcept_no": r["rcept_no"],
                                     "report_nm": r["report_nm"].strip(), "rcept_dt": r["rcept_dt"]})
                if page >= int(d.get("total_page", 1) or 1): break
                page += 1
    pd.DataFrame(rows).to_csv(f"{DATA}/dart_agm_results.csv", index=False, encoding="utf-8-sig")

if __name__ == "__main__":
    fs = [globals()[a] for a in sys.argv[1:]] or (alot, disclosures, fin, holders, agm)
    for f in fs:
        print("->", f.__name__); f()
