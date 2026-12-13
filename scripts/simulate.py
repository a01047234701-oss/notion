"""적립식(매월 100만원) + 세후배당 재투자 시뮬레이션 및 report.md 생성.

입력: data/ 의 원자료 CSV (fetch_dart.py, fetch_prices.py 산출물)
출력: data/dividend_events.csv, data/sim_*.csv, data/results_summary.csv, report.md
"""
import os
from datetime import date
import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(__file__), "..")
D = os.path.join(ROOT, "data")
MONTHLY = 1_000_000
KR_WHT = 0.154          # 국내 배당 원천징수(소득세 14% + 지방소득세 1.4%)
US_WHT = 0.15           # 미국 배당 원천징수(한·미 조세조약)

# ---------------------------------------------------------------------------
# 1) 배당 이벤트 (DART 배당결정 공시 + alotMatter + 정기주총 결과 공시)
#    pay_month: 분기배당은 공시상 지급예정일(또는 '이사회결의일부터 20일 이내'),
#    결산배당은 공시상 지급예정일이 '-' 이므로 정기주총일이 속한 달의 다음 달(상법 §464의2: 결의일부터 1개월 이내)로 추정.
# ---------------------------------------------------------------------------
EVENTS = [
    # ticker, 사업연도, 구분, 주당배당금, 배당기준일, 지급월, 지급월 근거
    ("034950", 2016, "결산", 1947, "2016-12-31", "2017-04", "추정: 정기주총 2017-03-30 → 1개월 이내"),
    ("034950", 2017, "분기", 1480, "2017-09-30", "2017-11", "공시 지급예정일 2017-11-10"),
    ("034950", 2017, "결산", 770, "2017-12-31", "2018-04", "추정: 정기주총 2018-03-23 → 1개월 이내"),
    ("034950", 2018, "분기", 2290, "2018-09-30", "2018-11", "공시 지급예정일 2018-11-23"),
    ("034950", 2018, "결산", 70, "2018-12-31", "2019-04", "추정: 정기주총 2019-03-27 → 1개월 이내"),
    ("034950", 2019, "분기", 100, "2019-09-30", "2019-11", "공시: 이사회결의일(2019-11-08)부터 20일 이내"),
    ("034950", 2019, "결산", 8518, "2019-12-31", "2020-04", "추정: 정기주총 2020-03-24 → 1개월 이내"),
    ("034950", 2020, "결산", 2907, "2020-12-31", "2021-04", "추정: 정기주총 2021-03-25 → 1개월 이내"),
    ("034950", 2021, "결산", 3397, "2021-12-31", "2022-04", "추정: 정기주총 2022-03-29 → 1개월 이내"),
    ("034950", 2022, "결산", 5100, "2022-12-31", "2023-04", "추정: 정기주총 2023-03-29 → 1개월 이내"),
    ("034950", 2023, "분기", 1381, "2023-06-30", "2023-08", "추정: 이사회결의 2023-08-10 → 20일 이내"),
    ("034950", 2023, "결산", 3750, "2023-12-31", "2024-04", "추정: 정기주총 2024-03-28 → 1개월 이내"),
    ("034950", 2024, "결산", 3954, "2025-02-28", "2025-04", "추정: 정기주총 2025-03-26 → 1개월 이내"),
    ("034950", 2025, "결산", 8009, "2026-02-27", "2026-04", "추정: 정기주총 2026-03-26 → 1개월 이내"),
    ("092130", 2016, "결산", 530, "2016-12-31", "2017-04", "추정: 정기주총 2017-03-24 → 1개월 이내"),
    ("092130", 2017, "결산", 530, "2017-12-31", "2018-04", "추정: 정기주총 2018-03-30 → 1개월 이내"),
    ("092130", 2018, "결산", 670, "2018-12-31", "2019-04", "추정: 정기주총 2019-03-26 → 1개월 이내"),
    ("092130", 2019, "결산", 740, "2019-12-31", "2020-04", "추정: 정기주총 2020-03-24 → 1개월 이내"),
    ("092130", 2020, "결산", 700, "2020-12-31", "2021-04", "추정: 정기주총 2021-03-25 → 1개월 이내"),
    ("092130", 2021, "결산", 2720, "2021-12-31", "2022-04", "추정: 정기주총 2022-03-29 → 1개월 이내"),
    ("092130", 2022, "결산", 1040, "2022-12-31", "2023-04", "추정: 정기주총 2023-03-29 → 1개월 이내"),
    ("092130", 2023, "결산", 780, "2023-12-31", "2024-04", "추정: 정기주총 2024-03-28 → 1개월 이내"),
    ("092130", 2024, "결산", 1590, "2024-12-31", "2025-04", "추정: 정기주총 2025-03-26 → 1개월 이내"),
    ("092130", 2025, "결산", 850, "2025-12-31", "2026-04", "추정: 정기주총 2026-03-26 → 1개월 이내"),
]
EV = pd.DataFrame(EVENTS, columns=["ticker", "fy", "kind", "dps", "record_date", "pay_month", "pay_basis"])

# S&P500 연간 주당배당금(지수 포인트, 명목, 12개월 합계). 출처: S&P DJI 집계치를 인용한 DQYDJ
# (https://dqydj.com/sp-500-dividend-per-share/). 2016·2018 값은 해당 표에 직접 노출되지 않아 확인 필요.
# 2026 값은 연중 미확정 → 2025 값을 그대로 사용(추정).
SP_DPS = {2016: (45.70, "확인 필요(기억치·S&P DJI 공표치와 대조 요망)"),
          2017: (48.93, "DQYDJ"), 2018: (53.61, "확인 필요(DQYDJ 성장률표 역산 ≈53.7)"),
          2019: (58.24, "DQYDJ"), 2020: (58.28, "DQYDJ"), 2021: (60.40, "DQYDJ"),
          2022: (66.92, "DQYDJ"), 2023: (70.30, "DQYDJ"), 2024: (74.83, "DQYDJ"),
          2025: (78.92, "DQYDJ"), 2026: (78.92, "추정: 2025 값 사용")}

NAMES = {"034950": "한국기업평가", "092130": "이크레더블", "SPX": "S&P500"}


def alot_value(tick, year, se, knd="보통주"):
    a = pd.read_csv(f"{D}/dart_alot_matter.csv", dtype={"ticker": str})
    a["ticker"] = a.ticker.str.zfill(6)
    m = a[(a.ticker == tick) & (a.bsns_year == year) & (a.se == se)]
    if knd and "stock_knd" in m:
        m2 = m[m.stock_knd == knd]
        m = m2 if len(m2) else m
    v = str(m.thstrm.iloc[0]).replace(",", "") if len(m) else ""
    try:
        return float(v)
    except ValueError:
        return np.nan


def kr_monthly(tick):
    """실제 월초 종가(2020.01~) + 2016.12~2019.12 추정치(연말가 = DART 주당배당금 / 시가배당률, 월별은 로그선형보간)."""
    act = pd.read_csv(f"{D}/price_monthly_{tick}.csv")[["month", "date", "close"]]
    act["source"] = "실제(공공데이터포털)"
    first_actual = act.month.min()
    anchors = {}
    for y in [2016, 2017, 2018, 2019]:
        dps = alot_value(tick, y, "주당 현금배당금(원)")
        yld = alot_value(tick, y, "현금배당수익률(%)")
        anchors[pd.Period(f"{y}-12", "M")] = dps / (yld / 100)
    # 실제가 첫 달(2020-01)도 보간 앵커로 사용
    anchors[pd.Period(first_actual, "M")] = float(act.close.iloc[0])
    keys = sorted(anchors)
    est = []
    p = pd.Period("2016-12", "M")
    while p < pd.Period(first_actual, "M"):
        lo = max(k for k in keys if k <= p)
        hi = min(k for k in keys if k >= p)
        if lo == hi:
            v = anchors[lo]
        else:
            w = (p - lo).n / (hi - lo).n
            v = float(np.exp(np.log(anchors[lo]) * (1 - w) + np.log(anchors[hi]) * w))
        est.append({"month": str(p), "date": "", "close": round(v, 0),
                    "source": "추정(연말앵커=DART 주당배당금/시가배당률, 로그선형보간)"})
        p += 1
    out = pd.concat([pd.DataFrame(est), act], ignore_index=True)
    return out, anchors


def xirr(cfs):
    """cfs: list of (date, amount). 연환산 IRR."""
    d0 = cfs[0][0]
    t = np.array([(d - d0).days / 365.0 for d, _ in cfs])
    a = np.array([x for _, x in cfs])
    lo, hi = -0.99, 5.0
    f = lambda r: np.sum(a / (1 + r) ** t)
    for _ in range(300):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def to_date(month, d):
    if isinstance(d, str) and d:
        return pd.Timestamp(d).date()
    return pd.Period(month, "M").start_time.date()


def sim_kr(tick, start_month, prices, last_price, last_date):
    ev = EV[EV.ticker == tick].copy()
    ev["record_month"] = ev.record_date.str[:7]
    px = prices.set_index("month")
    months = [m for m in px.index if m >= start_month]
    shares, rows, cfs, reinv_total, gross_total = 0.0, [], [], 0.0, 0.0
    hist = {}  # month -> shares after buy (기준일 보유주식수 산정용)
    for m in months:
        price = float(px.loc[m, "close"])
        dt = to_date(m, px.loc[m, "date"])
        # 이번 달에 지급되는 배당: 기준일이 속한 달 말 기준 보유주식(그 달 월초 매수 포함)
        div_gross = div_net = 0.0
        for _, e in ev[ev.pay_month == m].iterrows():
            held = hist.get(e.record_month, 0.0)
            if e.record_month < start_month:
                held = 0.0
            g = held * e.dps
            div_gross += g
            div_net += g * (1 - KR_WHT)
        buy_sh = MONTHLY / price
        reinv_sh = div_net / price
        shares += buy_sh + reinv_sh
        hist[m] = shares
        reinv_total += div_net
        gross_total += div_gross
        cfs.append((dt, -MONTHLY))
        rows.append({"month": m, "price": price, "price_source": px.loc[m, "source"], "buy_krw": MONTHLY,
                     "div_gross": round(div_gross), "div_net_reinvested": round(div_net),
                     "shares": shares, "value": shares * price})
    value = shares * last_price
    cfs.append((last_date, value))
    return pd.DataFrame(rows), value, reinv_total, gross_total, xirr(cfs)


def sim_spx(start_month, spx, fx, last_spx, last_fx, last_date):
    s = spx.set_index("month"); f = fx.set_index("month")
    months = [m for m in s.index if m >= start_month]
    units, rows, cfs, reinv_total, gross_total = 0.0, [], [], 0.0, 0.0
    for m in months:
        p, r = float(s.loc[m, "sp500"]), float(f.loc[m, "usdkrw"])
        y = int(m[:4])
        # 월초 보유분에 대해 연간 DPS/12 지급 가정(실제 ETF는 분기 지급), 미국 원천징수 15%
        div_usd = units * SP_DPS[y][0] / 12
        div_gross = div_usd * r
        div_net = div_gross * (1 - US_WHT)
        units += (MONTHLY + div_net) / (p * r)
        reinv_total += div_net; gross_total += div_gross
        cfs.append((pd.Timestamp(s.loc[m, "date"]).date(), -MONTHLY))
        rows.append({"month": m, "sp500": p, "usdkrw": r, "buy_krw": MONTHLY, "div_gross": round(div_gross),
                     "div_net_reinvested": round(div_net), "units": units, "value": units * p * r})
    value = units * last_spx * last_fx
    cfs.append((last_date, value))
    return pd.DataFrame(rows), value, reinv_total, gross_total, xirr(cfs)


def main():
    EV.to_csv(f"{D}/dividend_events.csv", index=False, encoding="utf-8-sig")
    spx = pd.read_csv(f"{D}/sp500_monthly.csv"); fx = pd.read_csv(f"{D}/usdkrw_monthly.csv")
    spx_d = pd.read_csv(f"{D}/sp500_daily_fred.csv"); fx_d = pd.read_csv(f"{D}/usdkrw_daily_ecos.csv")
    last_spx, last_spx_dt = float(spx_d.sp500.iloc[-1]), spx_d.date.iloc[-1]
    last_fx, last_fx_dt = float(fx_d.usdkrw.iloc[-1]), fx_d.date.iloc[-1]

    windows = {"10년": "2016-12", "5년": "2021-12"}
    results, yearly, anchors_all = [], [], {}
    for wname, start in windows.items():
        for tick in ["034950", "092130"]:
            prices, anchors = kr_monthly(tick)
            anchors_all[tick] = anchors
            daily = pd.read_csv(f"{D}/price_daily_{tick}.csv")
            lp, ld = float(daily.close.iloc[-1]), daily.date.iloc[-1]
            df, val, reinv, gross, irr = sim_kr(tick, start, prices, lp, pd.Timestamp(ld).date())
            df.to_csv(f"{D}/sim_{tick}_{wname}.csv", index=False, encoding="utf-8-sig")
            est_months = int((df.price_source.str.startswith("추정")).sum())
            results.append(dict(window=wname, asset=NAMES[tick], months=len(df), principal=MONTHLY * len(df),
                                value=val, reinvested_net=reinv, div_gross=gross, irr=irr,
                                valuation=f"{ld} 종가 {lp:,.0f}원", est_months=est_months))
            g = df.assign(year=df.month.str[:4]).groupby("year").div_gross.sum()
            for y, v in g.items():
                yearly.append(dict(window=wname, asset=NAMES[tick], year=y, div_gross=v))
        df, val, reinv, gross, irr = sim_spx(start, spx, fx, last_spx, last_fx, pd.Timestamp(last_spx_dt).date())
        df.to_csv(f"{D}/sim_SPX_{wname}.csv", index=False, encoding="utf-8-sig")
        results.append(dict(window=wname, asset="S&P500", months=len(df), principal=MONTHLY * len(df), value=val,
                            reinvested_net=reinv, div_gross=gross, irr=irr,
                            valuation=f"{last_spx_dt} SP500 {last_spx:,.2f} × {last_fx_dt} 환율 {last_fx:,.1f}",
                            est_months=0))
        g = df.assign(year=df.month.str[:4]).groupby("year").div_gross.sum()
        for y, v in g.items():
            yearly.append(dict(window=wname, asset="S&P500", year=y, div_gross=v))

    R = pd.DataFrame(results)
    R["gain"] = R.value - R.principal
    R["return_pct"] = R.gain / R.principal * 100
    # 매도 시 세금(오늘 전량 매도, 단순)
    # 취득가액 = 적립원금 + 세후배당 재투자액(재투자분도 세후 현금으로 매수한 것이므로 취득가액에 포함)
    R["cost_basis"] = R.principal + R.reinvested_net
    R["cap_gain"] = R.value - R.cost_basis
    def tax(row, mode):
        if row.asset == "S&P500":
            if mode == "us_etf":
                return max(0.0, row.cap_gain - 2_500_000) * 0.22
            if mode == "kr_etf":
                return max(0.0, row.cap_gain) * 0.154
        return 0.0
    R["tax_us_etf"] = R.apply(lambda r: tax(r, "us_etf"), axis=1)
    R["tax_kr_etf"] = R.apply(lambda r: tax(r, "kr_etf"), axis=1)
    R.to_csv(f"{D}/results_summary.csv", index=False, encoding="utf-8-sig")
    Y = pd.DataFrame(yearly)
    Y.to_csv(f"{D}/yearly_dividends.csv", index=False, encoding="utf-8-sig")
    write_report(R, Y, anchors_all, last_spx_dt, last_fx_dt)


def won(x):
    return f"{x/1e4:,.0f}만"


def write_report(R, Y, anchors, spx_dt, fx_dt):
    fin = pd.read_csv(f"{D}/dart_financials.csv", dtype={"ticker": str})
    fin["ticker"] = fin.ticker.str.zfill(6)
    L = []
    w = L.append
    w("# 적립식 투자 비교: S&P500 vs 한국기업평가(034950) vs 이크레더블(092130)\n")
    w(f"- 작성일: {date.today():%Y-%m-%d} / 조건: 매월 첫 거래일 종가로 100만원 매수(소수점 허용), 세후배당 재투자")
    w(f"- 평가일: 국내주식은 공공데이터포털 최신 종가일, S&P500은 FRED {spx_dt}, 환율은 ECOS {fx_dt}")
    w("- 재실행: `python3 scripts/fetch_dart.py && python3 scripts/fetch_prices.py && python3 scripts/simulate.py` (API 키는 환경변수)")
    w("- **본 자료는 AI가 원자료로 계산한 검토 초안이며, 투자·세무 판단은 담당 전문가가 최종 확인해야 합니다.**\n")

    w("## 요약\n")
    for wname in ["10년", "5년"]:
        sub = R[R.window == wname].sort_values("irr", ascending=False)
        w(f"- {wname}: " + " > ".join(f"{r.asset} IRR {r.irr*100:.1f}%" for _, r in sub.iterrows())
          + (" (국내 2종목은 2016.12~2019.12 가격 추정 포함)" if wname == "10년" else " (전 구간 실제 시세)"))
    w("- 국내 2종목은 높은 배당성향(특별배당 포함)으로 세후배당 재투자 누계가 S&P500보다 크지만, 이크레더블은 주가 하락으로 총수익이 낮음.")
    w("- 한국기업평가가 이크레더블 지분 67.77%를 보유한 지배회사이므로 두 종목은 같은 사업 위험에 중복 노출됨.\n")
    w("## 1. 결과 비교표\n")
    for wname in ["10년", "5년"]:
        sub = R[R.window == wname]
        w(f"### {wname} ({'2016.12' if wname=='10년' else '2021.12'} ~ 오늘)\n")
        w("| 자산 | 납입월수 | 원금 | 평가액(세전) | 총수익 | 수익률 | 연환산 IRR | 세후배당 재투자 누계 | 신뢰도 |")
        w("|---|---:|---:|---:|---:|---:|---:|---:|---|")
        for _, r in sub.iterrows():
            if r.asset == "S&P500":
                rel = "제출자료 기준(배당은 연간 DPS 근사, 2016.12 매수일 12-12)" if wname == "10년" else "제출자료 기준(배당 연간 DPS 근사)"
            elif r.est_months:
                rel = f"**추정 포함**: {r.months}개월 중 {r.est_months}개월(2016.12~2019.12) 가격 추정"
            else:
                rel = "원자료 기준(결산배당 지급월은 추정)"
            w(f"| {r.asset} | {r.months} | {won(r.principal)} | {won(r.value)} | {won(r.gain)} | {r.return_pct:,.1f}% | "
              f"{r.irr*100:,.2f}% | {won(r.reinvested_net)} | {rel} |")
        w("")
        w("**매도 시 세후 비교 (오늘 전량 매도 가정, 단순계산)**\n")
        w("| 자산·보유형태 | 평가액 | 취득가액(원금+재투자) | 양도(매매)차익 | 매도 시 세금 | 세후 회수액 | 세후 총수익률 |")
        w("|---|---:|---:|---:|---:|---:|---:|")
        for _, r in sub.iterrows():
            if r.asset == "S&P500":
                for lab, t in [("S&P500 – 미국 상장 ETF 직접(250만 공제 후 22%)", r.tax_us_etf),
                               ("S&P500 – 국내 상장 ETF 일반계좌(15.4%)", r.tax_kr_etf)]:
                    net = r.value - t
                    w(f"| {lab} | {won(r.value)} | {won(r.cost_basis)} | {won(r.cap_gain)} | {won(t)} | {won(net)} | {(net-r.principal)/r.principal*100:,.1f}% |")
            else:
                w(f"| {r.asset} – 소액주주(양도세 없음) | {won(r.value)} | {won(r.cost_basis)} | {won(r.cap_gain)} | 0 | {won(r.value)} | {r.return_pct:,.1f}% |")
        w("")
    w("> 세후 총수익률 = (세후 회수액 − 적립원금) / 적립원금. 배당 원천징수는 이미 재투자 단계에서 차감됨.")
    w("> 증권거래세(국내주식 매도 시, 2026년 코스닥 0.20%로 알려짐 — **확인 필요**)와 매매수수료, ETF 총보수·추적오차는 반영하지 않음.")
    w("> 국내 상장 해외지수 ETF는 실제로는 '매매차익과 과표기준가 증분 중 작은 금액'에 15.4%가 과세되고, 분배금도 15.4%(외국납부세액 조정) 원천징수되므로 단순화된 값임.\n")

    w("## 2. 연도별 배당 합계(세전)와 금융소득종합과세 해당 여부\n")
    w("기준: 해당 자산 하나만 보유하고 다른 이자·배당소득이 없다고 가정. 연 2,000만원 초과 시 종합과세 대상.\n")
    for wname in ["10년", "5년"]:
        sub = Y[Y.window == wname].pivot_table(index="year", columns="asset", values="div_gross", aggfunc="sum").fillna(0)
        w(f"### {wname} 구간\n")
        cols = [c for c in ["S&P500", "한국기업평가", "이크레더블"] if c in sub.columns]
        w("| 연도 | " + " | ".join(cols) + " |")
        w("|---|" + "---:|" * len(cols))
        for y, r in sub.iterrows():
            cells = []
            for c in cols:
                v = r[c]
                flag = " ⚠️초과" if v > 20_000_000 else ""
                cells.append(f"{v/1e4:,.0f}만{flag}")
            w(f"| {y} | " + " | ".join(cells) + " |")
        w("")
    w("- 판단: 표에 ⚠️ 표시가 없는 연도는 단일 자산 기준 2,000만원 이하 → 분리과세(원천징수로 종결). 여러 자산을 동시에 보유하면 합산해 판단해야 함.")
    w("- 참고(확인 필요): 2026년 지급분부터 '고배당기업 배당소득 분리과세' 특례(조특법 신설, 배당성향 등 요건)가 도입된 것으로 알려져 있으며, 한국기업평가·이크레더블처럼 배당성향이 높은 기업은 해당 여부를 별도로 확인할 필요가 있음.\n")

    w("## 3. 회사별 10년 재무·배당 추이 (DART, 연결 기준)\n")
    for tick in ["034950", "092130"]:
        nm = NAMES[tick]
        w(f"### {nm} ({tick})\n")
        w("| 사업연도 | 매출액 | 영업이익 | 지배주주순이익 | 영업CF | CAPEX(유형+무형) | FCF | 주당배당금 | 배당총액 | 배당성향(DART) | FCF 대비 배당 |")
        w("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        f = fin[fin.ticker == tick].sort_values("year")
        for _, r in f.iterrows():
            y = int(r.year)
            dps = alot_value(tick, y, "주당 현금배당금(원)")
            tot = alot_value(tick, y, "현금배당금총액(백만원)", knd=None) * 1e6
            payout = alot_value(tick, y, "(연결)현금배당성향(%)", knd=None)
            capex = (r.유형자산취득 or 0) + (r.무형자산취득 or 0)
            fcf = r.영업활동현금흐름 - capex
            e = lambda v: f"{v/1e8:,.0f}억" if pd.notna(v) else "확인 필요"
            w(f"| {y} | {e(r.매출액)} | {e(r.영업이익)} | {e(r.지배주주순이익)} | {e(r.영업활동현금흐름)} | {e(capex)} | {e(fcf)} | "
              f"{dps:,.0f}원 | {e(tot)} | {payout:,.1f}% | {tot/fcf*100:,.0f}% |")
        w("")
    w("- FCF = 영업활동현금흐름 − (유형자산 취득 + 무형자산 취득). 배당총액·배당성향은 DART '배당에 관한 사항'(사업보고서) 값.")
    w("- 한국기업평가 연결재무제표에는 자회사 이크레더블(지분 67.77%)이 포함되므로, 두 회사의 이익·배당은 상당 부분 겹침(중복 노출).")
    w("- **확인 필요**: 2016~2019·2023년 무형자산 취득액이 두 회사에서 원 단위까지 동일 — 연결 내 무형자산 취득이 이크레더블에서만 발생했을 가능성이 있으나 원문 확인 요망.")
    w("- 이크레더블 2025년 자본총계는 '자본총계' 태그가 없어 '지배기업 소유주지분'(비지배지분 0)으로 대체함.\n")

    w("## 4. 최대주주\n")
    h = pd.read_csv(f"{D}/dart_major_holders.csv", dtype={"ticker": str})
    h["ticker"] = h.ticker.str.zfill(6)
    w("| 회사 | 사업연도 | 최대주주 | 지분율 |")
    w("|---|---|---|---:|")
    for _, r in h[h.relate.astype(str).str.contains("본인")].iterrows():
        w(f"| {r['name']} | {r.bsns_year} | {str(r.nm).replace(chr(10),' ')} | {r.trmend_posesn_stock_qota_rt}% |")
    w("\n- 이크레더블의 최대주주는 **한국기업평가(주)** 로 확인됨(2016년 64.54% → 2020·2025년 67.77%). 한국기업평가의 최대주주는 Fitch Ratings(73.55%).\n")

    w("## 5. 데이터 공백·추정·확인 필요 항목\n")
    w("| 항목 | 내용 | 처리 | 상태 |")
    w("|---|---|---|---|")
    w("| 국내 주가 2016.12~2019.12 | 공공데이터포털 V2가 2020-01-02부터만 제공 | 연말가 = DART 주당배당금 ÷ 시가배당률로 역산, 월별 로그선형보간 → 10년 국내주식 결과는 **추정** | 추정 |")
    anc = []
    for tick, a in anchors.items():
        anc.append(f"{NAMES[tick]}: " + ", ".join(f"{k}={v:,.0f}" for k, v in sorted(a.items())))
    w(f"| 추정 앵커값 | {' / '.join(anc)} (마지막 값은 실제 2020-01 종가) | 시가배당률이 소수1자리 반올림값이라 ±1~3% 오차 가능 | 확인 필요 |")
    w("| 추정치 검증 | 2019년말 추정가 vs 2020-01-02 실제: 한국기업평가 60,690 vs 58,000(+4.6%), 이크레더블 18,974 vs 18,550(+2.3%) | 시가배당률은 기준일 전 1주 평균가 기준이라 연말 종가와 다름 | 참고 |")
    w("| 공공데이터포털 엔드포인트 | 구 주소(`GetStockSecuritiesInfoService/getStockPriceInfo`)는 '서비스 없음(12)' 반환 | V2 주소(`GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2`) 사용 | 해결 |")
    w("| FRED SP500 | 2016-12-12부터만 제공(FRED SP500은 최근 10년만 공개) | 2016년 12월 매수는 12-12 값 사용 | 제출자료 기준 |")
    w("| S&P500 배당 | FRED SP500은 가격지수 | 연간 주당배당금(지수포인트)/12를 매월 지급으로 근사. 2016·2018 값과 2026(=2025값) **확인 필요** | 확인 필요 |")
    sp = ", ".join(f"{y}: {v[0]}" for y, v in SP_DPS.items())
    w(f"| S&P500 DPS 사용값 | {sp} (출처: S&P DJI 집계 인용 DQYDJ) | 실제 ETF(SPY·VOO 등)는 분기 지급, 보수 차감 | 확인 필요 |")
    w("| 결산배당 지급일 | DART 배당결정 공시의 지급예정일이 '-' | 정기주총 결과 공시일 + 1개월 이내(상법 §464의2) → 주총 다음 달로 추정 | 추정 |")
    w("| 분기배당 지급일 | 2017·2018은 공시 지급예정일 확인, 2019·2023은 '결의일부터 20일 이내' 문구로 추정 | 해당 월 사용 | 제출자료 기준/추정 |")
    w("| 한국기업평가 배당기준일 변경 | 2024.12 공시로 결산배당 기준일을 이사회 결정일로 변경(FY2024 2025-02-28, FY2025 2026-02-27) | 기준일 속한 달 보유수량 기준 | 원자료 확인 |")
    w("| 2026 사업연도 배당 | 아직 미결정(이크레더블 2026-12-11 기준일 공시만 존재) | 미반영 | - |")
    w("| 배당 재투자 시점 | 지급월의 '월초 종가'로 재투자(지급일 당일가 아님) | 과업 조건(\"그 달 가격\") 따름 | 단순화 |")
    w("")
    w("## 6. 원자료 파일\n")
    for fn in sorted(os.listdir(D)):
        w(f"- `data/{fn}`")
    w("\n## 7. 출처\n")
    w("- OpenDART API: corpCode, alotMatter, list, document, fnlttSinglAcntAll, hyslrSttus")
    w("- 공공데이터포털 금융위원회_주식시세정보 V2 (apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2)")
    w("- 한국은행 ECOS 731Y001 / 0000001 (원/미국달러 매매기준율)")
    w("- FRED SP500")
    w("- S&P500 주당배당금: [DQYDJ – S&P 500 Dividend Per Share History](https://dqydj.com/sp-500-dividend-per-share/)")
    open(os.path.join(ROOT, "report.md"), "w").write("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
