import os
import csv
import json
import logging
from datetime import datetime
from typing import List, Dict

logger = logging.getLogger(__name__)

class TradeLogger:
    def __init__(self, filepath: str = "data/trades.csv"):
        self.filepath = filepath
        self._ensure_file()

    def _ensure_file(self):
        os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
        if not os.path.exists(self.filepath):
            with open(self.filepath, "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "entry_time", "exit_time", "symbol", "side",
                    "entry_spot", "exit_spot", "entry_futures", "exit_futures",
                    "quantity", "notional", "funding_collected", "funding_count",
                    "entry_costs", "exit_costs", "total_pnl", "pnl_pct",
                    "hold_time_hours"
                ])

    def log(self, record: Dict):
        with open(self.filepath, "a", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                record.get("entry_time", ""),
                record.get("exit_time", ""),
                record.get("symbol", ""),
                record.get("side", ""),
                record.get("entry_spot", 0),
                record.get("exit_spot", 0),
                record.get("entry_futures", 0),
                record.get("exit_futures", 0),
                record.get("quantity", 0),
                record.get("notional", 0),
                record.get("funding_collected", 0),
                record.get("funding_count", 0),
                record.get("entry_costs", 0),
                record.get("exit_costs", 0),
                record.get("total_pnl", 0),
                record.get("pnl_pct", 0),
                record.get("hold_time_hours", 0),
            ])
        logger.info(f"Trade logged: P&L={record.get('total_pnl', 0):.4f} USDT")

    def load_all(self) -> List[Dict]:
        if not os.path.exists(self.filepath):
            return []
        records = []
        with open(self.filepath, "r") as f:
            reader = csv.DictReader(f)
            for row in reader:
                records.append({k: self._cast(v) for k, v in row.items()})
        return records

    @staticmethod
    def _cast(value):
        try:
            return float(value)
        except (ValueError, TypeError):
            return value

class PerformanceTracker:
    def __init__(self, trade_logger: TradeLogger):
        self.trade_logger = trade_logger
        self.daily_pnl: Dict[str, float] = {}
        self.funding_total: float = 0.0

    def add_funding(self, amount: float, date: str = None):
        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")
        self.daily_pnl[date] = self.daily_pnl.get(date, 0) + amount
        self.funding_total += amount

    def get_stats(self) -> Dict:
        trades = self.trade_logger.load_all()
        if not trades:
            return {
                "total_trades": 0,
                "total_pnl": 0,
                "win_rate": 0,
                "avg_pnl": 0,
                "avg_hold_time": 0,
                "total_funding": self.funding_total,
            }
        import pandas as pd
        df = pd.DataFrame(trades)
        profitable = df[df["total_pnl"] > 0]
        losing = df[df["total_pnl"] <= 0]
        return {
            "total_trades": len(df),
            "profitable_trades": len(profitable),
            "losing_trades": len(losing),
            "win_rate": len(profitable) / len(df) * 100,
            "total_pnl": df["total_pnl"].sum(),
            "avg_pnl": df["total_pnl"].mean(),
            "best_trade": df["total_pnl"].max(),
            "worst_trade": df["total_pnl"].min(),
            "avg_hold_time": df["hold_time_hours"].mean(),
            "total_funding": df["funding_collected"].sum(),
            "avg_funding_per_trade": df["funding_collected"].mean(),
        }

    def print_report(self):
        stats = self.get_stats()
        print("\n" + "=" * 60)
        print("📊 ARBITRAGE PERFORMANCE REPORT")
        print("=" * 60)
        print(f"Total Trades:    {stats['total_trades']}")
        print(f"Win Rate:        {stats['win_rate']:.1f}%")
        print(f"Total P&L:       {stats['total_pnl']:.4f} USDT")
        print(f"Avg P&L/Trade:   {stats['avg_pnl']:.4f} USDT")
        print(f"Best Trade:      {stats['best_trade']:.4f} USDT")
        print(f"Worst Trade:     {stats['worst_trade']:.4f} USDT")
        print(f"Avg Hold Time:   {stats['avg_hold_time']:.1f}h")
        print(f"Total Funding:   {stats['total_funding']:.4f} USDT")
        print("=" * 60)

class PositionMonitor:
    def __init__(self):
        self.position_history: List[Dict] = []

    def snapshot(self, position):
        if not position:
            return
        snapshot = {
            "time": datetime.now().isoformat(),
            "unrealized_pnl": position.unrealized_pnl,
            "funding_collected": position.funding_collected,
            "funding_count": position.funding_count,
            "hold_time_hours": position.hold_time_hours,
            "current_spot": position.current_spot,
            "current_futures": position.current_futures,
        }
        self.position_history.append(snapshot)

    def get_equity_curve(self) -> List[float]:
        return [s["unrealized_pnl"] for s in self.position_history]

    def save(self, filepath: str = "data/position_history.json"):
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, "w") as f:
            json.dump(self.position_history, f, indent=2)