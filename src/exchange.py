import time
import logging
from decimal import Decimal, ROUND_DOWN
from typing import Dict, Optional, List

from pybit.unified_trading import HTTP
from pybit.exceptions import InvalidRequestError

logger = logging.getLogger(__name__)

class BybitExchange:
    def __init__(self, api_key: str, api_secret: str, mode: str = "paper"):
        self.mode = mode
        self.api_key = api_key
        self.api_secret = api_secret
        testnet = (mode == "testnet")
        self.session = HTTP(
            api_key=api_key,
            api_secret=api_secret,
            testnet=testnet,
            recv_window=20000,
        )
        self._account_type = "UNIFIED"
        logger.info(f"BybitExchange initialized | mode={mode} | testnet={testnet}")

    def get_balances(self) -> Dict[str, float]:
        try:
            resp = self.session.get_wallet_balance(accountType=self._account_type)
            balances = {
                "USDT": 0.0,
                "BTC": 0.0,
                "total_equity": 0.0,
                "available": 0.0,
            }
            for account in resp["result"]["list"]:
                balances["total_equity"] = float(account.get("totalEquity", 0))
                balances["available"] = float(account.get("availableToWithdraw", 0))
                for coin in account.get("coin", []):
                    asset = coin["coin"]
                    equity = float(coin.get("equity", 0))
                    available = float(coin.get("availableToWithdraw", coin.get("availableBalance", 0)))
                    if asset in balances:
                        balances[f"{asset}_equity"] = equity
                        balances[f"{asset}_available"] = available
                        balances[asset] = equity
            return balances
        except Exception as e:
            logger.error(f"get_balances error: {e}")
            return {"USDT": 0.0, "BTC": 0.0, "total_equity": 0.0, "available": 0.0}

    def get_spot_price(self, symbol: str) -> float:
        resp = self.session.get_tickers(category="spot", symbol=symbol)
        return float(resp["result"]["list"][0]["lastPrice"])

    def get_futures_price(self, symbol: str) -> float:
        resp = self.session.get_tickers(category="linear", symbol=symbol)
        return float(resp["result"]["list"][0]["lastPrice"])

    def get_funding_rate(self, symbol: str) -> Dict:
        resp = self.session.get_tickers(category="linear", symbol=symbol)
        ticker = resp["result"]["list"][0]
        return {
            "funding_rate": float(ticker.get("fundingRate", 0)),
            "next_funding_time": int(ticker.get("nextFundingTime", 0)),
            "mark_price": float(ticker["markPrice"]),
            "index_price": float(ticker.get("indexPrice", ticker["markPrice"])),
        }

    def get_funding_rate_history(self, symbol: str, limit: int = 100) -> List[Dict]:
        try:
            resp = self.session.get_funding_rate_history(
                category="linear",
                symbol=symbol,
                limit=limit,
            )
            history = []
            for item in resp["result"]["list"]:
                history.append({
                    "funding_rate": float(item["fundingRate"]),
                    "funding_time": int(item["fundingRateTimestamp"]),
                })
            return history
        except Exception as e:
            logger.error(f"funding_history error: {e}")
            return []

    def _round_qty(self, qty: float, symbol: str, category: str) -> str:
        step = Decimal("0.001")
        rounded = Decimal(str(qty)).quantize(step, rounding=ROUND_DOWN)
        return str(rounded)

    def place_spot_order(self, symbol: str, side: str, qty: float) -> Dict:
        side = side.capitalize()
        qty_str = self._round_qty(qty, symbol, "spot")
        logger.info(f"[SPOT {side}] {symbol} qty={qty_str}")
        if self.mode == "paper":
            logger.info("  -> PAPER: order simulated")
            return {"orderId": f"paper_{int(time.time()*1000)}", "simulated": True}
        resp = self.session.place_order(
            category="spot",
            symbol=symbol,
            side=side,
            orderType="Market",
            qty=qty_str,
        )
        logger.info(f"  -> Executed: orderId={resp['result']['orderId']}")
        return resp["result"]

    def place_futures_order(self, symbol: str, side: str, qty: float, reduce_only: bool = False) -> Dict:
        side = side.capitalize()
        qty_str = self._round_qty(qty, symbol, "linear")
        logger.info(f"[FUTURES {side}] {symbol} qty={qty_str} reduceOnly={reduce_only}")
        if self.mode == "paper":
            logger.info("  -> PAPER: order simulated")
            return {"orderId": f"paper_{int(time.time()*1000)}", "simulated": True}
        kwargs = {
            "category": "linear",
            "symbol": symbol,
            "side": side,
            "orderType": "Market",
            "qty": qty_str,
        }
        if reduce_only:
            kwargs["reduceOnly"] = True
        resp = self.session.place_order(**kwargs)
        logger.info(f"  -> Executed: orderId={resp['result']['orderId']}")
        return resp["result"]

    def set_leverage(self, symbol: str, leverage: int = 1):
        try:
            self.session.set_leverage(
                category="linear",
                symbol=symbol,
                buyLeverage=str(leverage),
                sellLeverage=str(leverage),
            )
            logger.info(f"Leverage set to {leverage}x for {symbol}")
        except InvalidRequestError as e:
            logger.debug(f"Leverage setting: {e}")

    def get_futures_position(self, symbol: str) -> Optional[Dict]:
        try:
            resp = self.session.get_positions(
                category="linear",
                symbol=symbol,
            )
            positions = resp["result"]["list"]
            if not positions or float(positions[0].get("size", 0)) == 0:
                return None
            pos = positions[0]
            return {
                "side": pos["side"],
                "size": float(pos["size"]),
                "entry_price": float(pos["avgPrice"]),
                "unrealised_pnl": float(pos.get("unrealisedPnl", 0)),
                "leverage": int(pos.get("leverage", 1)),
            }
        except Exception as e:
            logger.error(f"get_position error: {e}")
            return None

    def get_funding_income(self, symbol: str, limit: int = 50) -> List[Dict]:
        try:
            resp = self.session.get_transaction_log(
                category="linear",
                symbol=symbol,
                limit=limit,
            )
            income = []
            for item in resp["result"]["list"]:
                if item.get("type") == "SETTLEFundingFee":
                    income.append({
                        "time": int(item["transactionTime"]),
                        "amount": float(item["change"]),
                        "symbol": item["symbol"],
                    })
            return income
        except Exception as e:
            logger.error(f"funding_income error: {e}")
            return []

    def get_instruments(self, category: str = "linear") -> List[Dict]:
        resp = self.session.get_instruments_info(category=category)
        instruments = []
        for item in resp["result"]["list"]:
            instruments.append({
                "symbol": item["symbol"],
                "base": item["baseCoin"],
                "quote": item["quoteCoin"],
                "status": item["status"],
                "lot_size": item["lotSizeFilter"],
            })
        return instruments