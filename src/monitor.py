import logging
from typing import List, Dict
from dataclasses import dataclass

import requests

logger = logging.getLogger(__name__)

@dataclass
class Opportunity:
    symbol: str
    base: str
    quote: str
    funding_rate: float
    funding_rate_pct: float
    mark_price: float
    index_price: float
    spread_pct: float
    apr: float
    next_funding_time: int
    hours_to_funding: float

    @property
    def strategy(self) -> str:
        return "positive" if self.funding_rate > 0 else "reverse"

    @property
    def emoji(self) -> str:
        return "🟢" if self.funding_rate > 0 else "🔴"

class FundingMonitor:
    BASE_URL = "https://api.bybit.com"
    TESTNET_URL = "https://api-testnet.bybit.com"

    def __init__(self, testnet: bool = False):
        self.base_url = self.TESTNET_URL if testnet else self.BASE_URL

    def _request(self, endpoint: str, params: dict = None) -> dict:
        url = f"{self.base_url}{endpoint}"
        resp = requests.get(url, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        if data.get("retCode") != 0:
            raise RuntimeError(f"API error: {data.get('retMsg')}")
        return data["result"]

    def scan_all(self, min_funding_rate: float = 0.0001) -> List[Opportunity]:
        logger.info(f"Scanning all linear perpetuals (|funding| >= {min_funding_rate:.6f})...")
        result = self._request("/v5/market/tickers", {"category": "linear"})
        opportunities = []
        import time
        now = time.time() * 1000
        for ticker in result.get("list", []):
            try:
                funding_rate = float(ticker.get("fundingRate", 0))
                if abs(funding_rate) < min_funding_rate:
                    continue
                mark_price = float(ticker["markPrice"])
                index_price = float(ticker.get("indexPrice", mark_price))
                next_funding = int(ticker.get("nextFundingTime", 0))
                spread_pct = (mark_price - index_price) / index_price * 100
                apr = abs(funding_rate) * 3 * 365
                hours_to = max(0, (next_funding - now) / 3600000)
                opp = Opportunity(
                    symbol=ticker["symbol"],
                    base=ticker.get("baseCoin", ""),
                    quote=ticker.get("quoteCoin", ""),
                    funding_rate=funding_rate,
                    funding_rate_pct=funding_rate * 100,
                    mark_price=mark_price,
                    index_price=index_price,
                    spread_pct=spread_pct,
                    apr=apr,
                    next_funding_time=next_funding,
                    hours_to_funding=hours_to,
                )
                opportunities.append(opp)
            except (KeyError, ValueError) as e:
                logger.debug(f"Skip ticker {ticker.get('symbol')}: {e}")
                continue
        opportunities.sort(key=lambda x: x.apr, reverse=True)
        logger.info(f"Found {len(opportunities)} opportunities")
        return opportunities

    def get_best(self, n: int = 10, min_apr: float = 5.0) -> List[Opportunity]:
        all_opps = self.scan_all()
        filtered = [o for o in all_opps if o.apr >= min_apr]
        return filtered[:n]

    @staticmethod
    def print_table(opportunities: List[Opportunity]):
        if not opportunities:
            print("❌ No opportunities found")
            return
        print("\n" + "=" * 110)
        print(f"{'SYMBOL':<<12} {'FUNDING':>10} {'APR':>8} {'SPREAD':>8} {'NEXT':>10} {'STRATEGY'}")
        print("=" * 110)
        for opp in opportunities:
            strategy = "LONG spot / SHORT futures" if opp.funding_rate > 0 else "SHORT spot / LONG futures"
            print(
                f"{opp.emoji} {opp.symbol:<10} "
                f"{opp.funding_rate_pct:>+8.4f}% "
                f"{opp.apr:>6.1f}% "
                f"{opp.spread_pct:>+6.3f}% "
                f"{opp.hours_to_funding:>5.1f}h "
                f"{strategy}"
            )
        print("=" * 110)
        positive = sum(1 for o in opportunities if o.funding_rate > 0)
        negative = len(opportunities) - positive
        avg_apr = sum(o.apr for o in opportunities) / len(opportunities)
        print(f"\n📊 Stats: {positive} positive | {negative} negative | avg APR: {avg_apr:.1f}%")

    @staticmethod
    def print_summary(opportunities: List[Opportunity]):
        if not opportunities:
            return
        best = opportunities[0]
        print(f"\n🏆 Best opportunity: {best.symbol}")
        print(f"   Funding: {best.funding_rate_pct:+.4f}% | APR: {best.apr:.1f}%")
        print(f"   Strategy: {'LONG spot / SHORT futures' if best.funding_rate > 0 else 'SHORT spot / LONG futures'}")
        print(f"   Next funding in: {best.hours_to_funding:.1f}h")

def quick_scan(min_funding_rate: float = 0.0001, min_apr: float = 5.0):
    monitor = FundingMonitor()
    opps = monitor.get_best(n=20, min_apr=min_apr)
    print(f"\n🔍 Bybit Spot-Futures Arbitrage Scanner")
    print(f"   Min funding: {min_funding_rate*100:.4f}% | Min APR: {min_apr:.1f}%\n")
    FundingMonitor.print_table(opps)
    FundingMonitor.print_summary(opps)
    return opps

if __name__ == "__main__":
    quick_scan()