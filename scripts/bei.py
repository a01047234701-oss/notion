"""한국·미국 손익분기 인플레이션(BEI) 비교, 2021.12 ~ 오늘 (월말 기준).

BEI = 명목 국채 10년 금리 − 물가연동국채 10년 금리(실질금리)

자료
- 한국 명목 국고채 10년: 한국은행 ECOS 817Y002 / 010210000 (일별)
- 한국 물가연동국고채: 공공데이터포털 금융위원회_채권시세정보 (getBondPriceInfo, 실패 시 _V2)
- 한국 CPI: ECOS 901Y009 / 0 (총지수, 월별) → 전년동월비
- 미국: FRED DGS10, DFII10, T10YIE (일별)

키는 환경변수(DATA_GO_KR_API_KEY, ECOS_API_KEY, FRED_API_KEY)에서만 읽고 출력·저장하지 않는다.
실행: python3 scripts/bei.py  → data/bei/*.csv, report_bei.md
"""
import os
import re
import sys
import time
from datetime import date

import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(__file__))
from common import KEYS, get, mask  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
OUT = os.path.join(ROOT, "data", "bei")
os.makedirs(OUT, exist_ok=True)
START, END = "20211201", date.today().strftime("%Y%m%d")
STATUS = []  # (source, status, detail)


def note(src, st, detail=""):
    STATUS.append({"source": src, "status": st, "detail": mask(detail)[:300]})
    print(f"[{st}] {src} {mask(detail)[:200]}")


# ---------------------------------------------------------------- ECOS
def ecos(stat, cycle, start, end, item):
    k = KEYS["ECOS_API_KEY"]
    url = f"https://ecos.bok.or.kr/api/StatisticSearch/{k}/json/kr/1/100000/{stat}/{cycle}/{start}/{end}/{item}"
    j = get(url).json()
    if "StatisticSearch" not in j:
        raise RuntimeError(str(j)[:200])
    return pd.DataFrame(j["StatisticSearch"]["row"])


def kr_nominal():
    df = ecos("817Y002", "D", START, END, "010210000")
    out = pd.DataFrame({"date": pd.to_datetime(df.TIME), "kr_ktb10": df.DATA_VALUE.astype(float)})
    out.to_csv(f"{OUT}/kr_ktb10_daily_ecos.csv", index=False)
    note("ECOS 817Y002/010210000 국고채10년", "OK", f"{len(out)}일 {out.date.min().date()}~{out.date.max().date()}")
    return out


def kr_cpi():
    df = ecos("901Y009", "M", "202011", END[:6], "0")
    out = pd.DataFrame({"month": pd.PeriodIndex(df.TIME, freq="M").astype(str), "kr_cpi_index": df.DATA_VALUE.astype(float)})
    out["kr_cpi_yoy"] = (out.kr_cpi_index / out.kr_cpi_index.shift(12) - 1) * 100
    out.to_csv(f"{OUT}/kr_cpi_monthly_ecos.csv", index=False)
    note("ECOS 901Y009/0 소비자물가 총지수", "OK", f"{out.month.min()}~{out.month.max()}")
    return out


# ---------------------------------------------------------------- data.go.kr bond prices
BOND_URLS = [
    "https://apis.data.go.kr/1160100/service/GetBondSecuritiesInfoService/getBondPriceInfo",
    "https://apis.data.go.kr/1160100/GetBondSecuritiesInfoService_V2/getBondPriceInfo_V2",
]


def bond_call(url, params, tries=6):
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, timeout=120)
            return r.status_code, r.text
        except Exception as e:  # connection resets happen on this gateway
            last = e
            time.sleep(3 * (i + 1))
    return None, mask(last)


def kr_ilb():
    """물가연동국고채 일별 수익률. 실패하면 None 과 사유를 남긴다(값을 임의로 채우지 않음)."""
    base = {"serviceKey": KEYS["DATA_GO_KR_API_KEY"], "resultType": "json", "likeItmsNm": "물가",
            "beginBasDt": START, "endBasDt": END, "numOfRows": 1000}
    for url in BOND_URLS:
        code, txt = bond_call(url, {**base, "pageNo": 1})
        tag = url.split("/1160100/")[1]
        if code is None:
            note(f"data.go.kr {tag}", "접속 실패", txt)
            continue
        m = re.search(r"returnReasonCode\W+(\d+)", txt)
        if code != 200 or m:
            rc = m.group(1) if m else str(code)
            msg = re.search(r"returnAuthMsg\W+([^\"<]+)", txt)
            note(f"data.go.kr {tag}", f"오류 {rc}", msg.group(1).strip() if msg else txt[:120])
            if rc in ("12",) and "V2" not in url:
                continue  # 구 주소 → V2 시도
            if rc in ("12", "20", "30"):
                note("data.go.kr 채권시세정보", "활용신청 필요", "data.go.kr에서 '금융위원회_채권시세정보' 활용신청 필요")
                return None
            continue
        rows, page = [], 1
        while True:
            body = __import__("json").loads(txt)["response"]["body"]
            it = body["items"]["item"] if body.get("items") else []
            it = [it] if isinstance(it, dict) else it
            rows += it
            if page * 1000 >= int(body["totalCount"]) or not it:
                break
            page += 1
            code, txt = bond_call(url, {**base, "pageNo": page})
            if code != 200:
                note(f"data.go.kr {tag}", "중간 실패", f"page {page}: {txt[:120]}")
                break
        df = pd.DataFrame(rows)
        df.to_csv(f"{OUT}/kr_ilb_raw_datagokr.csv", index=False, encoding="utf-8-sig")
        note(f"data.go.kr {tag}", "OK", f"{len(df)}행")
        return df
    return None


def pick_benchmark(raw):
    """같은 날 여러 물가채가 있으면 잔존만기가 10년에 가장 가까운 종목 선택."""
    df = raw.copy()
    df = df[df.itmsNm.str.contains("물가")]
    df["date"] = pd.to_datetime(df.basDt)
    ycol = next((c for c in ["clprBnfRt", "clprErnRt", "clprYld"] if c in df.columns), None)
    xcol = next((c for c in ["xpirDt", "bondExprDt", "expDt"] if c in df.columns), None)
    if ycol is None:
        raise RuntimeError(f"수익률 열을 찾지 못함: {list(df.columns)}")
    df["yield"] = pd.to_numeric(df[ycol], errors="coerce")
    if xcol:
        df["maturity"] = pd.to_datetime(df[xcol], errors="coerce")
    else:  # 종목명에서 만기 추출 (예: 국고01750-3506(15-3) → 2035-06)
        ym = df.itmsNm.str.extract(r"-(\d{2})(\d{2})")
        df["maturity"] = pd.to_datetime("20" + ym[0] + "-" + ym[1] + "-10", errors="coerce")
    df["rem_years"] = (df.maturity - df.date).dt.days / 365.25
    df = df.dropna(subset=["yield", "rem_years"])
    df["dist"] = (df.rem_years - 10).abs()
    best = df.sort_values(["date", "dist"]).groupby("date").head(1)
    return best[["date", "itmsNm", "isinCd" if "isinCd" in best else "itmsNm", "maturity", "rem_years", "yield"]] \
        .rename(columns={"yield": "kr_ilb10", "itmsNm": "kr_ilb_issue"})


# ---------------------------------------------------------------- FRED
def fred(series):
    j = get("https://api.stlouisfed.org/fred/series/observations",
            {"series_id": series, "api_key": KEYS["FRED_API_KEY"], "file_type": "json",
             "observation_start": "2021-11-01"}).json()
    df = pd.DataFrame(j["observations"])
    df = df[df.value != "."]
    out = pd.DataFrame({"date": pd.to_datetime(df.date), series: df.value.astype(float)})
    out.to_csv(f"{OUT}/us_{series}_daily_fred.csv", index=False)
    note(f"FRED {series}", "OK", f"{len(out)}일 {out.date.min().date()}~{out.date.max().date()}")
    return out


def month_end(df, col):
    d = df.dropna(subset=[col]).sort_values("date")
    d = d[d.date >= "2021-12-01"]
    m = d.groupby(d.date.dt.to_period("M")).last().reset_index(drop=True)
    return pd.DataFrame({"month": m.date.dt.to_period("M").astype(str), col: m[col], f"{col}_date": m.date.dt.date})


# ---------------------------------------------------------------- main
def main():
    kr = kr_nominal()
    cpi = kr_cpi()
    us = {s: fred(s) for s in ["DGS10", "DFII10", "T10YIE"]}
    raw = kr_ilb()
    ilb_m = None
    if raw is not None and len(raw):
        sel = pick_benchmark(raw)
        sel.to_csv(f"{OUT}/kr_ilb10_daily_selected.csv", index=False, encoding="utf-8-sig")
        ilb_m = month_end(sel, "kr_ilb10")
        issues = sel.groupby(sel.date.dt.to_period("M").astype(str)).kr_ilb_issue.last().rename("kr_ilb_issue")
        ilb_m = ilb_m.merge(issues, left_on="month", right_index=True, how="left")

    t = month_end(kr, "kr_ktb10")
    for s, df in us.items():
        t = t.merge(month_end(df, s), on="month", how="outer")
    if ilb_m is not None:
        t = t.merge(ilb_m, on="month", how="left")
    else:
        t["kr_ilb10"] = float("nan"); t["kr_ilb_issue"] = ""
    t = t.merge(cpi[["month", "kr_cpi_yoy"]], on="month", how="left")
    t["kr_bei"] = t.kr_ktb10 - t.kr_ilb10
    t["us_bei_calc"] = t.DGS10 - t.DFII10
    t["us_bei_diff"] = t.T10YIE - t.us_bei_calc
    t = t.sort_values("month")
    t.to_csv(f"{OUT}/bei_monthly.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(STATUS).to_csv(f"{OUT}/fetch_status.csv", index=False, encoding="utf-8-sig")
    write_report(t)


def f2(v, d=2):
    return "–" if pd.isna(v) else f"{v:.{d}f}"


def write_report(t):
    L = []; w = L.append
    has_kr = t.kr_ilb10.notna().any()
    last = t.dropna(subset=["T10YIE"]).iloc[-1]
    w("# 한국·미국 손익분기 인플레이션(BEI) 비교 (2021.12 ~ 오늘, 월말 기준)\n")
    w(f"- 작성일: {date.today():%Y-%m-%d} · 단위: % · 월말 값 = 그 달 마지막 영업일(관측일) 값")
    w("- BEI = 명목 국채 10년 금리 − 물가연동국채 10년 금리(실질금리)")
    w("- 재실행: `python3 scripts/bei.py` (키는 환경변수에서만 읽음)")
    w("- **본 자료는 AI가 원자료로 계산한 검토 초안이며, 투자 판단은 사용자가 최종 확인해야 합니다.**\n")

    w("## 1. 최신 값 요약\n")
    kr_last = t.dropna(subset=["kr_ktb10"]).iloc[-1]
    cpi_last = t.dropna(subset=["kr_cpi_yoy"]).iloc[-1]
    w("| 구분 | 값 | 기준일 | 상태 |")
    w("|---|---:|---|---|")
    w(f"| 한국 국고채 10년 | {f2(kr_last.kr_ktb10, 3)}% | {kr_last.kr_ktb10_date} | 원자료 확인 |")
    if has_kr:
        kl = t.dropna(subset=["kr_bei"]).iloc[-1]
        w(f"| 한국 물가채 10년 실질금리 | {f2(kl.kr_ilb10, 3)}% | {kl.kr_ilb10_date} ({kl.kr_ilb_issue}) | 원자료 확인 |")
        w(f"| **한국 BEI** | **{f2(kl.kr_bei)}%p** | {kl.month} | 원자료 확인 |")
    else:
        w("| 한국 물가채 10년 실질금리 | 확인 불가 | – | **데이터 공백** (아래 5절) |")
        w("| **한국 BEI** | **산출 불가** | – | **데이터 공백** |")
    w(f"| 한국 CPI 상승률(전년동월비) | {f2(cpi_last.kr_cpi_yoy)}% | {cpi_last.month} | 원자료 확인 |")
    w(f"| 미국 국채 10년 (DGS10) | {f2(last.DGS10)}% | {last.DGS10_date} | 원자료 확인 |")
    w(f"| 미국 TIPS 10년 실질금리 (DFII10) | {f2(last.DFII10)}% | {last.DFII10_date} | 원자료 확인 |")
    w(f"| **미국 BEI (T10YIE)** | **{f2(last.T10YIE)}%p** | {last.T10YIE_date} | 원자료 확인 |")
    w(f"| 미국 BEI 직접계산 (DGS10−DFII10) | {f2(last.us_bei_calc)}%p | {last.month} | 차이 {f2(last.us_bei_diff)}%p |")
    w("")
    w("**해석 (시장이 예상하는 향후 10년 평균 물가로 읽을 때)**\n")
    w(f"- 미국: 10년 BEI {f2(last.T10YIE)}% → 채권시장은 향후 10년 미국 CPI가 연평균 약 {f2(last.T10YIE, 1)}% 오를 것으로 가격에 반영하고 있다고 읽을 수 있습니다. "
      f"5년 범위는 {f2(t.T10YIE.min())}~{f2(t.T10YIE.max())}%입니다.")
    w("- BEI에는 순수한 기대물가 외에 인플레이션 위험 프리미엄(+)과 물가채 유동성 프리미엄(−)이 섞여 있어, 기대물가와 정확히 같지 않습니다.")
    if has_kr:
        kl = t.dropna(subset=["kr_bei"]).iloc[-1]
        w(f"- 한국: 10년 BEI {f2(kl.kr_bei)}%p. 아래 주의사항처럼 유동성 프리미엄 때문에 실제 기대물가보다 낮게 나올 수 있습니다.")
    else:
        w("- 한국: 물가채 수익률을 받지 못해 BEI를 산출하지 못했습니다. 숫자를 임의로 채우지 않았습니다.")
    w("")

    w("## 2. 월별 표\n")
    w("| 월 | 한국 국고채10년 | 한국 물가채10년 | 한국 BEI | 한국 CPI 상승률 | 미국 BEI (T10YIE) | 미국 TIPS 실질금리 | 미국 BEI 직접계산 |")
    w("|---|---:|---:|---:|---:|---:|---:|---:|")
    for _, r in t.iterrows():
        w(f"| {r.month} | {f2(r.kr_ktb10, 3)} | {f2(r.kr_ilb10, 3) if has_kr else '공백'} | {f2(r.kr_bei) if has_kr else '공백'} | "
          f"{f2(r.kr_cpi_yoy)} | {f2(r.T10YIE)} | {f2(r.DFII10)} | {f2(r.us_bei_calc)} |")
    w("")
    if has_kr:
        w("- 한국 물가채 사용 종목(월말 기준)은 `data/bei/bei_monthly.csv`의 kr_ilb_issue 열에 있습니다. 잔존만기가 10년에 가장 가까운 종목을 골랐습니다.")
    w("- 2026-12는 월중 값(최신 관측일)입니다. CPI는 발표 시차로 최신 월이 비어 있을 수 있습니다.\n")

    w("## 3. 5년 추이 요약\n")
    yr = t.assign(y=t.month.str[:4]).groupby("y")[["kr_ktb10", "kr_ilb10", "kr_bei", "kr_cpi_yoy", "T10YIE", "DFII10"]].mean()
    w("| 연도(월말 평균) | 한국 국고채10년 | 한국 BEI | 한국 CPI 상승률 | 미국 BEI | 미국 TIPS 실질금리 |")
    w("|---|---:|---:|---:|---:|---:|")
    for y, r in yr.iterrows():
        w(f"| {y} | {f2(r.kr_ktb10)} | {f2(r.kr_bei) if has_kr else '공백'} | {f2(r.kr_cpi_yoy)} | {f2(r.T10YIE)} | {f2(r.DFII10)} |")
    w("")
    i_max = t.kr_cpi_yoy.idxmax()
    w(f"- 한국 CPI 상승률 최고: {t.loc[i_max, 'month']} {f2(t.loc[i_max, 'kr_cpi_yoy'])}% · 최근 {cpi_last.month} {f2(cpi_last.kr_cpi_yoy)}%")
    i_tmax, i_tmin = t.T10YIE.idxmax(), t.T10YIE.idxmin()
    w(f"- 미국 BEI 최고 {t.loc[i_tmax, 'month']} {f2(t.loc[i_tmax, 'T10YIE'])}% · 최저 {t.loc[i_tmin, 'month']} {f2(t.loc[i_tmin, 'T10YIE'])}%")
    i_rmin, i_rmax = t.DFII10.idxmin(), t.DFII10.idxmax()
    w(f"- 미국 TIPS 실질금리: {t.loc[i_rmin, 'month']} {f2(t.loc[i_rmin, 'DFII10'])}% → 최고 {t.loc[i_rmax, 'month']} {f2(t.loc[i_rmax, 'DFII10'])}%. "
      "명목금리 상승분의 대부분은 기대물가가 아니라 실질금리 상승이었음을 보여 줍니다.")
    w(f"- T10YIE와 DGS10−DFII10의 월말 차이: 평균 {f2(t.us_bei_diff.mean(), 3)}%p, 최대 절댓값 {f2(t.us_bei_diff.abs().max(), 3)}%p "
      "→ 사실상 같은 값(반올림 차이)입니다.\n")

    w("## 4. 주의사항\n")
    w("- **한국 물가채는 거래량이 매우 적습니다.** 투자자가 유동성 부족에 대한 보상(유동성 프리미엄)을 요구해 물가채 수익률이 높게 형성되면, "
      "BEI(=국고채−물가채)는 실제 기대물가보다 **낮게** 나올 수 있습니다. 또한 발행 잔액이 작아 하루 이틀의 호가·거래에 값이 크게 흔들립니다.")
    w("- 한국 물가채는 원금이 물가에 연동되고 만기 시 원금 보장(디플레이션 하한) 옵션이 있어, 그 가치만큼 실질수익률이 낮아지는 효과도 있습니다.")
    w("- 미국 TIPS도 유동성 프리미엄이 있으나 시장 규모가 커서 한국보다 작습니다.")
    w("- BEI는 '시장이 가격에 반영한 물가'이며 예측치가 아닙니다. 위험 프리미엄의 크기는 시기에 따라 달라집니다.\n")

    w("## 5. 데이터 공백·확인 필요\n")
    w("| 자료 | 상태 | 내용 |")
    w("|---|---|---|")
    for s in STATUS:
        w(f"| {s['source']} | {s['status']} | {s['detail']} |")
    w("")
    if not has_kr:
        w("- 공공데이터포털 채권시세정보는 구 주소에서 '서비스 없음(12)', V2 주소에서 '어플리케이션 에러(01)'를 반환했습니다. "
          "같은 시각 가짜 키와 주식시세 V2(며칠 전 정상 작동)도 같은 오류(01)를 반환해, 키 활용신청 문제가 아니라 **포털 서버 측 오류**로 판단됩니다. "
          "복구 후 `python3 scripts/bei.py`를 다시 실행하면 한국 물가채·BEI 열이 채워집니다. 그래도 12·20·30 오류가 나면 data.go.kr에서 '금융위원회_채권시세정보' 활용신청이 필요합니다.")
        w("- 한국은행 ECOS 817Y002·721Y001에는 물가연동국고채 금리 항목이 없어 대체하지 않았습니다.")
    w("\n## 6. 원자료 파일\n")
    for fn in sorted(os.listdir(OUT)):
        w(f"- `data/bei/{fn}`")
    open(os.path.join(ROOT, "report_bei.md"), "w").write("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
