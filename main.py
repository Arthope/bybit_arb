#!/usr/bin/env python3
import os
import sys
import time
import argparse
import signal
from datetime import datetime

import yaml
from dotenv import load_dotenv

from src.logger import setup_logging
from src.exchange import BybitExchange
from src.monitor import quick_scan
from src.strategy import ArbitrageStrategy, StrategyConfig, MarketSnapshot
from src.risk import TradeLogger, PerformanceTracker, PositionMonitor

load_dotenv()
running = True

def signal_handler(signum, frame):
    global running
    print("\n⚠️  Shutdown requested...")
    running = False

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)

def load_config(path: str = "config.yaml") -> dict:
    with open(path, "r") as f:
        return yaml.safe_load(f)

def create_exchange(config: dict) -> BybitExchange:
    api_key = os.getenv("BYBIT_API_KEY", "")
    api_secret = os.getenv("BYBIT_API_SECRET", "")
    mode = config.get("mode", "paper")
    if mode in ("testnet", "live") and (not api_key or not api_secret):
        print("❌ Set BYBIT_API_KEY and BYBIT_API_SECRET in .env")
        sys.exit(1)
    return BybitExchange(api_key, api_secret, mode=mode)

def create_strategy(config: dict) -> ArbitrageStrategy:
    strat_config = StrategyConfig(
        symbol=config["symbol"],
        min_funding_rate=config["min_funding_rate"],
        min_expected_apr=config["min_expected_apr"],
        max_position_usdt=config["max_position_usdt"],
        position_size_pct=config["position_size_pct"],
        reserve_pct=config["reserve_pct"],
        spot_fee=config["spot_fee"],
        futures_fee=config["futures_fee"],
        max_hold_hours=config["max_hold_hours"],
        funding_target=config["funding_target"],
        close_on_sign_flip=config["close_on_sign_flip"],
        close_on_convergence=config["close_on_convergence"],
        spread_close_threshold=config["spread_close_threshold"],
    )
    return ArbitrageStrategy(strat_config)

def cmd_scan(args):
    print("🔍 Scanning Bybit for arbitrage opportunities...\n")
    config = load_config(args.config)
    quick_scan(
        min_funding_rate=config["min_funding_rate"],
        min_apr=config["min_expected_apr"]
    )

def cmd_monitor(args):
    config = load_config(args.config)
    setup_logging(config.get("log_level", "INFO"))
    exchange = create_exchange(config)
    symbol = config["symbol"]
    print(f"📡 Monitoring {symbol} (mode: {config['mode']})\n")
    print("Press Ctrl+C to stop\n")
    while running:
        try:
            spot = exchange.get_spot_price(symbol)
            futures = exchange.get_futures_price(symbol)
            funding = exchange.get_funding_rate(symbol)
            spread = (futures - spot) / spot * 100
            apr = abs(funding["funding_rate"]) * 3 * 365
            hours_to = (funding["next_funding_time"] - time.time() * 1000) / 3600000
            print(f"\r{datetime.now().strftime('%H:%M:%S')} | "
                  f"Spot: {spot:>10.2f} | "
                  f"Futures: {futures:>10.2f} | "
                  f"Spread: {spread:>+7.4f}% | "
                  f"Funding: {funding['funding_rate']*100:>+7.4f}% | "
                  f"APR: {apr:>6.1f}% | "
                  f"Next: {hours_to:>4.1f}h", end="", flush=True)
            time.sleep(config.get("check_interval", 10))
        except Exception as e:
            print(f"\nError: {e}")
            time.sleep(5)
    print("\n\n✅ Monitor stopped")

def cmd_trade(args):
    config = load_config(args.config)
    setup_logging(config.get("log_level", "INFO"), config.get("log_file", "logs/arbitrage.log"))
    import logging
    logger = logging.getLogger(__name__)
    exchange = create_exchange(config)
    strategy = create_strategy(config)
    trade_logger = TradeLogger(config.get("trades_file", "data/trades.csv"))
    perf_tracker = PerformanceTracker(trade_logger)
    pos_monitor = PositionMonitor()
    symbol = config["symbol"]
    interval = config.get("check_interval", 10)
    logger.info("=" * 60)
    logger.info("BYBIT SPOT-FUTURES ARBITRAGE BOT")
    logger.info("=" * 60)
    logger.info(f"Symbol: {symbol}")
    logger.info(f"Mode: {config['mode']}")
    logger.info(f"Min funding: {config['min_funding_rate']:.6f}")
    logger.info(f"Max position: {config['max_position_usdt']:.2f} USDT")
    logger.info("=" * 60)
    exchange.set_leverage(symbol, leverage=1)
    print(f"\n🚀 Trading started (mode: {config['mode']})")
    print("Press Ctrl+C to stop\n")
    cycle_count = 0
    while running:
        try:
            cycle_count += 1
            spot_price = exchange.get_spot_price(symbol)
            futures_price = exchange.get_futures_price(symbol)
            funding_data = exchange.get_funding_rate(symbol)
            snapshot = MarketSnapshot(
                timestamp=datetime.now(),
                spot_price=spot_price,
                futures_price=futures_price,
                funding_rate=funding_data["funding_rate"],
                next_funding_time=datetime.fromtimestamp(funding_data["next_funding_time"] / 1000),
            )
            if strategy.position:
                strategy.position.update_prices(spot_price, futures_price)
                pos_monitor.snapshot(strategy.position)
                # Проверяем доход от финансирования
                if cycle_count % (config.get("funding_check_interval", 60) // interval) == 0:
                    income = exchange.get_funding_income(symbol)
                    for inc in income:
                        # Обновляем учтённое финансирование в позиции
                        strategy.position.add_funding(
                            inc['amount'],
                            datetime.fromtimestamp(inc['time'] / 1000)
                        )
                if strategy.should_exit(snapshot):
                    result = strategy.exit(snapshot)
                    if result:
                        result["symbol"] = symbol
                        trade_logger.log(result)
                        perf_tracker.add_funding(result["funding_collected"])
                else:
                    if cycle_count % 6 == 0:
                        pnl = strategy.position.unrealized_pnl
                        print(f"📊 Position: {strategy.position.side} | "
                              f"PnL: {pnl:+.4f} | "
                              f"Funding: {strategy.position.funding_collected:.4f} | "
                              f"Hold: {strategy.position.hold_time_hours:.1f}h")
            else:
                signal = strategy.should_enter(snapshot)
                if signal:
                    balances = exchange.get_balances()
                    balance_usdt = balances.get("USDT", 0)
                    if balance_usdt > 100:
                        position = strategy.enter(signal, snapshot, balance_usdt)
                        if position and config["mode"] != "paper":
                            if signal == "positive":
                                exchange.place_spot_order(symbol, "Buy", position.quantity)
                                exchange.place_futures_order(symbol, "Sell", position.quantity)
                            else:
                                exchange.place_spot_order(symbol, "Sell", position.quantity)
                                exchange.place_futures_order(symbol, "Buy", position.quantity)
                        print(f"✅ Position opened: {signal} | "
                              f"Qty: {position.quantity:.6f} | "
                              f"Notional: {position.notional:.2f} USDT")
                    else:
                        logger.warning(f"Insufficient balance: {balance_usdt:.2f} USDT")
            time.sleep(interval)
        except Exception as e:
            logger.error(f"Cycle error: {e}", exc_info=True)
            time.sleep(5)
    logger.info("Shutting down...")
    if strategy.position:
        logger.info("Closing position before exit...")
        snapshot = MarketSnapshot(
            timestamp=datetime.now(),
            spot_price=exchange.get_spot_price(symbol),
            futures_price=exchange.get_futures_price(symbol),
            funding_rate=0,
            next_funding_time=datetime.now(),
        )
        result = strategy.exit(snapshot)
        if result:
            result["symbol"] = symbol
            trade_logger.log(result)
    pos_monitor.save()
    perf_tracker.print_report()
    print("\n✅ Trading stopped")

def main():
    parser = argparse.ArgumentParser(description="Bybit Spot-Futures Arbitrage")
    parser.add_argument("--config", default="config.yaml", help="Config file path")
    subparsers = parser.add_subparsers(dest="command", help="Commands")
    subparsers.add_parser("scan", help="Scan for opportunities")
    subparsers.add_parser("monitor", help="Monitor single pair")
    subparsers.add_parser("trade", help="Start trading")
    subparsers.add_parser("backtest", help="Run backtest")
    args = parser.parse_args()
    if args.command == "scan":
        cmd_scan(args)
    elif args.command == "monitor":
        cmd_monitor(args)
    elif args.command == "trade":
        cmd_trade(args)
    elif args.command == "backtest":
        print("Backtest not implemented yet.")
    else:
        parser.print_help()

if __name__ == "__main__":
    main()