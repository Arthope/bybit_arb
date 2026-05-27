import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Dict

logger = logging.getLogger(__name__)

@dataclass
class StrategyConfig:
    symbol: str = "BTCUSDT"
    min_funding_rate: float = 0.0001
    min_expected_apr: float = 5.0
    max_position_usdt: float = 1000.0
    position_size_pct: float = 50.0
    reserve_pct: float = 10.0
    spot_fee: float = 0.001
    futures_fee: float = 0.0006
    max_hold_hours: float = 72.0
    funding_target: int = 3
    close_on_sign_flip: bool = True
    close_on_convergence: bool = True
    spread_close_threshold: float = 0.01

@dataclass
class MarketSnapshot:
    timestamp: datetime
    spot_price: float
    futures_price: float
    funding_rate: float
    next_funding_time: datetime

    @property
    def spread_pct(self) -> float:
        return (self.futures_price - self.spot_price) / self.spot_price * 100

    @property
    def basis(self) -> float:
        return self.futures_price - self.spot_price

@dataclass
class ArbPosition:
    side: str
    entry_time: datetime
    entry_spot: float
    entry_futures: float
    entry_funding: float
    quantity: float
    notional: float
    spot_order_id: Optional[str] = None
    futures_order_id: Optional[str] = None
    funding_collected: float = 0.0
    funding_count: int = 0
    last_funding_time: Optional[datetime] = None
    current_spot: float = 0.0
    current_futures: float = 0.0
    unrealized_pnl: float = 0.0

    def update_prices(self, spot: float, futures: float):
        self.current_spot = spot
        self.current_futures = futures
        if self.side == "positive":
            spot_pnl = (spot - self.entry_spot) * self.quantity
            futures_pnl = (self.entry_futures - futures) * self.quantity
        else:
            spot_pnl = (self.entry_spot - spot) * self.quantity
            futures_pnl = (futures - self.entry_futures) * self.quantity
        self.unrealized_pnl = spot_pnl + futures_pnl + self.funding_collected

    def add_funding(self, amount: float, timestamp: datetime):
        self.funding_collected += amount
        self.funding_count += 1
        self.last_funding_time = timestamp

    @property
    def hold_time_hours(self) -> float:
        return (datetime.now() - self.entry_time).total_seconds() / 3600

    def to_dict(self) -> dict:
        return {
            "side": self.side,
            "entry_time": self.entry_time.isoformat(),
            "entry_spot": self.entry_spot,
            "entry_futures": self.entry_futures,
            "entry_funding": self.entry_funding,
            "quantity": self.quantity,
            "notional": self.notional,
            "funding_collected": self.funding_collected,
            "funding_count": self.funding_count,
            "hold_time_hours": self.hold_time_hours,
            "unrealized_pnl": self.unrealized_pnl,
        }

class ArbitrageStrategy:
    def __init__(self, config: StrategyConfig):
        self.config = config
        self.position: Optional[ArbPosition] = None

    def calculate_position_size(self, balance_usdt: float) -> float:
        available = balance_usdt * (self.config.position_size_pct / 100)
        available *= (1 - self.config.reserve_pct / 100)
        return min(available, self.config.max_position_usdt)

    def calculate_quantity(self, notional: float, price: float) -> float:
        return notional / price

    def entry_costs(self, notional: float) -> Dict:
        spot_fee = notional * self.config.spot_fee
        futures_fee = notional * self.config.futures_fee
        return {
            "spot_fee": spot_fee,
            "futures_fee": futures_fee,
            "total": spot_fee + futures_fee,
            "total_pct": (spot_fee + futures_fee) / notional * 100,
        }

    def exit_costs(self, notional: float) -> Dict:
        return self.entry_costs(notional)

    def estimate_breakeven(self, funding_rate: float) -> int:
        costs = self.entry_costs(1000)
        fee_pct = costs["total"] / 1000
        if abs(funding_rate) <= 0:
            return float('inf')
        periods = fee_pct / abs(funding_rate)
        return int(periods) + 1

    def expected_apr(self, funding_rate: float) -> float:
        return abs(funding_rate) * 3 * 365

    def should_enter(self, snapshot: MarketSnapshot) -> Optional[str]:
        funding = snapshot.funding_rate
        spread = snapshot.spread_pct
        if abs(funding) < self.config.min_funding_rate:
            return None
        apr = self.expected_apr(funding)
        if apr < self.config.min_expected_apr:
            return None
        if funding > 0:
            if spread > -0.5:
                logger.info(f"ENTER signal: positive | funding={funding:.6f} | apr={apr:.1f}% | spread={spread:.4f}%")
                return "positive"
        else:
            if spread < 0.5:
                logger.info(f"ENTER signal: reverse | funding={funding:.6f} | apr={apr:.1f}% | spread={spread:.4f}%")
                return "reverse"
        return None

    def should_exit(self, snapshot: MarketSnapshot) -> bool:
        if not self.position:
            return False
        pos = self.position
        cfg = self.config
        if cfg.close_on_sign_flip:
            if pos.side == "positive" and snapshot.funding_rate < 0:
                logger.info("EXIT: funding rate turned negative")
                return True
            if pos.side == "reverse" and snapshot.funding_rate > 0:
                logger.info("EXIT: funding rate turned positive")
                return True
        if pos.funding_count >= cfg.funding_target:
            logger.info(f"EXIT: funding target reached ({pos.funding_count})")
            return True
        if pos.hold_time_hours >= cfg.max_hold_hours:
            logger.info(f"EXIT: max hold time ({pos.hold_time_hours:.1f}h)")
            return True
        if cfg.close_on_convergence:
            spread = abs(snapshot.spread_pct)
            if spread < cfg.spread_close_threshold:
                logger.info(f"EXIT: spread converged ({spread:.4f}%)")
                return True
        return False

    def enter(self, side: str, snapshot: MarketSnapshot, balance_usdt: float) -> Optional[ArbPosition]:
        notional = self.calculate_position_size(balance_usdt)
        if notional < 10:
            logger.warning(f"Position size too small: {notional:.2f} USDT")
            return None
        avg_price = (snapshot.spot_price + snapshot.futures_price) / 2
        quantity = self.calculate_quantity(notional, avg_price)
        costs = self.entry_costs(notional)
        logger.info(f"=== POSITION ENTRY ===")
        logger.info(f"Side: {side}")
        logger.info(f"Notional: {notional:.2f} USDT")
        logger.info(f"Quantity: {quantity:.6f} {self.config.symbol.replace('USDT', '')}")
        logger.info(f"Entry costs: {costs['total']:.4f} USDT ({costs['total_pct']:.4f}%)")
        breakeven = self.estimate_breakeven(snapshot.funding_rate)
        logger.info(f"Breakeven: {breakeven} funding periods (~{breakeven * 8:.0f}h)")
        self.position = ArbPosition(
            side=side,
            entry_time=datetime.now(),
            entry_spot=snapshot.spot_price,
            entry_futures=snapshot.futures_price,
            entry_funding=snapshot.funding_rate,
            quantity=quantity,
            notional=notional,
        )
        return self.position

    def exit(self, snapshot: MarketSnapshot) -> Dict:
        if not self.position:
            return {}
        pos = self.position
        pos.update_prices(snapshot.spot_price, snapshot.futures_price)
        costs = self.exit_costs(pos.notional)
        total_pnl = pos.unrealized_pnl - costs["total"]
        result = {
            "entry_time": pos.entry_time.isoformat(),
            "exit_time": datetime.now().isoformat(),
            "side": pos.side,
            "hold_time_hours": pos.hold_time_hours,
            "entry_spot": pos.entry_spot,
            "exit_spot": snapshot.spot_price,
            "entry_futures": pos.entry_futures,
            "exit_futures": snapshot.futures_price,
            "quantity": pos.quantity,
            "notional": pos.notional,
            "funding_collected": pos.funding_collected,
            "funding_count": pos.funding_count,
            "entry_costs": self.entry_costs(pos.notional)["total"],
            "exit_costs": costs["total"],
            "total_pnl": total_pnl,
            "pnl_pct": total_pnl / pos.notional * 100,
        }
        logger.info(f"=== POSITION EXIT ===")
        logger.info(f"Hold time: {pos.hold_time_hours:.1f}h")
        logger.info(f"Funding collected: {pos.funding_collected:.4f} USDT ({pos.funding_count} payments)")
        logger.info(f"Total P&L: {total_pnl:.4f} USDT ({result['pnl_pct']:.4f}%)")
        self.position = None
        return result