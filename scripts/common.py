"""공통 유틸: API 키는 환경변수에서만 읽고, 로그/예외 메시지에서 키를 마스킹한다."""
import os, re, time, requests

KEYS = {k: os.environ.get(k, "") for k in
        ["OPENDART_API_KEY", "DATA_GO_KR_API_KEY", "ECOS_API_KEY", "FRED_API_KEY"]}

def mask(s: str) -> str:
    s = str(s)
    for v in KEYS.values():
        if v:
            s = s.replace(v, "***")
            s = s.replace(requests.utils.quote(v, safe=""), "***")
    return s

def get(url, params=None, retries=4, timeout=60, raw=False):
    last = None
    for i in range(retries):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            return r.content if raw else r
        except Exception as e:  # noqa
            last = mask(e)
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"GET 실패: {mask(url)} :: {last}")
