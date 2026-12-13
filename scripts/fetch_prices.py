"""시세 수집: 공공데이터포털(금융위 주식시세 V2), 한국은행 ECOS 원/달러, FRED SP500.
data/ 에 일별 원자료 CSV 와 월초(첫 거래일) CSV 저장."""
import os, sys, time
import pandas as pd, requests
sys.path.insert(0, os.path.dirname(__file__))
from common import KEYS, get, mask

DATA = os.path.join(os.path.dirname(__file__), "..", "data")
START, END = "20161201", pd.Timestamp.today().strftime("%Y%m%d")
DGK = "https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2"

def stock(code):
    rows, page = [], 1
    while True:
        r = get(DGK, {"serviceKey": KEYS["DATA_GO_KR_API_KEY"], "resultType": "json", "numOfRows": 1000,
                      "pageNo": page, "likeSrtnCd": code, "beginBasDt": "20000101", "endBasDt": END}, timeout=90)
        body = r.json()["response"]["body"]
        it = body["items"]["item"] if body.get("items") else []
        if isinstance(it, dict): it = [it]
        rows += it
        if page * 1000 >= int(body["totalCount"]) or not it: break
        page += 1
    df = pd.DataFrame(rows)
    df = df[df.srtnCd == code]
    df["date"] = pd.to_datetime(df.basDt)
    df["close"] = df.clpr.astype(float)
    return df.sort_values("date")[["date", "srtnCd", "itmsNm", "close", "lstgStCnt"]].drop_duplicates("date")

def ecos():
    k = KEYS["ECOS_API_KEY"]
    r = get(f"https://ecos.bok.or.kr/api/StatisticSearch/{k}/json/kr/1/100000/731Y001/D/{START}/{END}/0000001")
    rows = r.json()["StatisticSearch"]["row"]
    df = pd.DataFrame(rows)
    return pd.DataFrame({"date": pd.to_datetime(df.TIME), "usdkrw": df.DATA_VALUE.astype(float)})

def fred():
    r = get("https://api.stlouisfed.org/fred/series/observations",
            {"series_id": "SP500", "api_key": KEYS["FRED_API_KEY"], "file_type": "json",
             "observation_start": "2016-11-01"})
    df = pd.DataFrame(r.json()["observations"])
    df = df[df.value != "."]
    return pd.DataFrame({"date": pd.to_datetime(df.date), "sp500": df.value.astype(float)})

def month_first(df, col):
    df = df.dropna(subset=[col]).sort_values("date")
    m = df.groupby(df.date.dt.to_period("M")).first().reset_index(drop=True)
    m.insert(0, "month", m.date.dt.to_period("M").astype(str))
    return m

if __name__ == "__main__":
    for code in ["034950", "092130"]:
        d = stock(code); d.to_csv(f"{DATA}/price_daily_{code}.csv", index=False, encoding="utf-8-sig")
        month_first(d, "close").to_csv(f"{DATA}/price_monthly_{code}.csv", index=False, encoding="utf-8-sig")
        print(code, len(d), d.date.min().date(), d.date.max().date())
    e = ecos(); e.to_csv(f"{DATA}/usdkrw_daily_ecos.csv", index=False)
    month_first(e, "usdkrw").to_csv(f"{DATA}/usdkrw_monthly.csv", index=False)
    print("ECOS", len(e), e.date.min().date(), e.date.max().date())
    f = fred(); f.to_csv(f"{DATA}/sp500_daily_fred.csv", index=False)
    month_first(f, "sp500").to_csv(f"{DATA}/sp500_monthly.csv", index=False)
    print("FRED", len(f), f.date.min().date(), f.date.max().date())
