"""Public, keyless market context for the LLM strategy: BTC perpetual funding
and the Crypto Fear & Greed index, as daily series."""
import pandas as pd

import httpx

FUNDING_URL = "https://fapi.binance.com/fapi/v1/fundingRate"
FEAR_GREED_URL = "https://api.alternative.me/fng/"


def fetch_context(start: str) -> pd.DataFrame:
    """Daily frame with funding_pct (sum of that UTC day's BTC funding, in %) and fear_greed."""
    with httpx.Client(timeout=30) as client:
        rows, since = [], int(pd.Timestamp(start).timestamp() * 1000)
        while True:
            batch = client.get(FUNDING_URL, params={"symbol": "BTCUSDT", "startTime": since, "limit": 1000})
            batch.raise_for_status()
            rows += batch.json()
            if len(batch.json()) < 1000:
                break
            since = rows[-1]["fundingTime"] + 1
        days = (pd.Timestamp.now() - pd.Timestamp(start)).days + 3
        greed = client.get(FEAR_GREED_URL, params={"limit": days})
        greed.raise_for_status()
    funding = pd.Series([float(r["fundingRate"]) * 100 for r in rows],
                        index=pd.to_datetime([r["fundingTime"] for r in rows], unit="ms").floor("D"))
    fear = pd.Series({pd.Timestamp(int(r["timestamp"]), unit="s").floor("D"): float(r["value"])
                      for r in greed.json()["data"]})
    return pd.DataFrame({"funding_pct": funding.groupby(level=0).sum(), "fear_greed": fear}).sort_index()
