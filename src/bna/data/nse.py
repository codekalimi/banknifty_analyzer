"""Public NSE files: F&O bhavcopy (daily list of every contract) and the trading-holiday list.

Used only to build and verify the calendar. Downloads are polite (paced, browser user agent)
and cached, so each file is fetched once.
"""

from __future__ import annotations

import io
import json
import logging
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Safari/537.36"
)
OLD_URL = (
    "https://nsearchives.nseindia.com/content/historical/DERIVATIVES/{y}/{mon}/fo{d:02d}{mon}{y}bhav.csv.zip"
)
NEW_URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip"
NEW_FORMAT_FROM = date(2024, 7, 8)  # NSE switched to the UDiFF bhavcopy format
HOLIDAY_URL = "https://www.nseindia.com/api/holiday-master?type=trading"


class NseFetcher:
    def __init__(self, cache_dir: Path, min_interval_s: float = 0.6) -> None:
        self.cache = cache_dir
        self.min_interval = min_interval_s
        self._last = 0.0
        self.downloads = 0

    def _get(self, url: str, accept: str = "*/*", referer: str | None = None) -> bytes | None:
        wait = self._last + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        headers = {"User-Agent": UA, "Accept": accept}
        if referer:
            headers["Referer"] = referer
        req = urllib.request.Request(url, headers=headers)  # noqa: S310 (fixed https NSE URLs)
        for attempt in range(3):
            self._last = time.monotonic()
            try:
                with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310
                    self.downloads += 1
                    return r.read()
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                log.warning("NSE %s -> HTTP %s (try %d)", url, e.code, attempt + 1)
            except OSError as e:
                log.warning("NSE %s -> %s (try %d)", url, e, attempt + 1)
            time.sleep(2 * (attempt + 1))
        raise OSError(f"could not download {url}")

    def fo_contracts(self, day: date, symbol: str = "BANKNIFTY") -> pd.DataFrame | None:
        """Unique (instrument, expiry) of `symbol` in NSE's F&O bhavcopy for `day`.

        None when NSE has no file for that day (holiday).
        """
        path = self.cache / "fo_contracts" / symbol / f"{day:%Y%m%d}.csv"
        miss = path.with_suffix(".none")
        if path.exists():
            return pd.read_csv(path, parse_dates=["expiry"]).assign(expiry=lambda d: d["expiry"].dt.date)
        if miss.exists():
            return None
        df = self._download_fo(day, symbol)
        path.parent.mkdir(parents=True, exist_ok=True)
        if df is None:
            miss.touch()
            return None
        df.to_csv(path, index=False)
        return df

    def fo_bhavcopy(self, day: date) -> pd.DataFrame | None:
        """The whole F&O bhavcopy for `day`, with NSE's own columns (old format or UDiFF).

        None when NSE has no file for that day (holiday). Not cached: callers keep what they need."""
        urls = []
        if day < NEW_FORMAT_FROM:
            mon = day.strftime("%b").upper()
            urls.append(OLD_URL.format(y=day.year, mon=mon, d=day.day))
        urls.append(NEW_URL.format(ymd=f"{day:%Y%m%d}"))
        for url in urls:
            raw = self._get(url)
            if raw is None:
                continue
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    csv = z.read(z.namelist()[0])
            except zipfile.BadZipFile:
                continue  # an error page instead of a file
            df = pd.read_csv(io.BytesIO(csv), low_memory=False)
            df.columns = [c.strip() for c in df.columns]
            return df
        return None

    def _download_fo(self, day: date, symbol: str) -> pd.DataFrame | None:
        df = self.fo_bhavcopy(day)
        if df is None:
            return None
        if "EXPIRY_DT" in df.columns:  # old format
            df = df[df["SYMBOL"].str.strip() == symbol]
            out = pd.DataFrame(
                {
                    "instrument": df["INSTRUMENT"].str.strip(),
                    "expiry": pd.to_datetime(df["EXPIRY_DT"], format="%d-%b-%Y"),
                }
            )
        else:  # UDiFF format
            df = df[df["TckrSymb"].astype(str).str.strip() == symbol]
            inst = df["FinInstrmTp"].map({"IDF": "FUTIDX", "IDO": "OPTIDX"}).fillna(df["FinInstrmTp"])
            col = "FininstrmActlXpryDt" if "FininstrmActlXpryDt" in df.columns else "XpryDt"
            out = pd.DataFrame({"instrument": inst, "expiry": pd.to_datetime(df[col])})
        out["expiry"] = out["expiry"].dt.date
        return out.drop_duplicates().sort_values(["expiry", "instrument"], ignore_index=True)

    def holidays(self) -> list[dict[str, str]]:
        """This year's NSE trading holidays for the F&O segment: [{date, description}]."""
        raw = self._get(
            HOLIDAY_URL, accept="application/json",
            referer="https://www.nseindia.com/resources/exchange-communication-holidays",
        )  # fmt: skip
        if raw is None:
            raise OSError("NSE holiday list not available")
        data = json.loads(raw)
        rows = data.get("FO") or data.get("CM") or []
        return [
            {
                "date": datetime.strptime(r["tradingDate"], "%d-%b-%Y").date().isoformat(),
                "description": r["description"],
            }
            for r in rows
        ]
