import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
from src.exchange import BybitExchange

load_dotenv()

def test_public_endpoints():
    print("🔍 Testing PUBLIC endpoints...")
    print("=" * 50)
    exchange = BybitExchange("", "", mode="paper")
    symbol = "BTCUSDT"
    try:
        spot_price = exchange.get_spot_price(symbol)
        print(f"✅ Spot price: {spot_price:.2f} USDT")
        futures_price = exchange.get_futures_price(symbol)
        print(f"✅ Futures price: {futures_price:.2f} USDT")
        funding = exchange.get_funding_rate(symbol)
        print(f"✅ Funding rate: {funding['funding_rate']:.6f} ({funding['funding_rate']*100:.4f}%)")
        print(f"   Mark price: {funding['mark_price']:.2f}")
        print(f"   Next funding: {funding['next_funding_time']}")
        spread = (futures_price - spot_price) / spot_price * 100
        apr = abs(funding['funding_rate']) * 3 * 365
        print(f"✅ Spread: {spread:.4f}%")
        print(f"✅ Expected APR: {apr:.1f}%")
        instruments = exchange.get_instruments("linear")
        print(f"✅ Linear instruments: {len(instruments)}")
        print("\n🎉 All public endpoints OK!")
        return True
    except Exception as e:
        print(f"❌ Error: {e}")
        return False

def test_private_endpoints():
    print("\n🔐 Testing PRIVATE endpoints...")
    print("=" * 50)
    api_key = os.getenv("BYBIT_API_KEY", "")
    api_secret = os.getenv("BYBIT_API_SECRET", "")
    if not api_key or not api_secret:
        print("⚠️  Skipped: set BYBIT_API_KEY and BYBIT_API_SECRET in .env")
        return None
    mode = os.getenv("MODE", "paper")
    print(f"Mode: {mode}")
    exchange = BybitExchange(api_key, api_secret, mode=mode)
    try:
        balances = exchange.get_balances()
        print(f"✅ Balances:")
        print(f"   USDT equity: {balances.get('USDT', 0):.4f}")
        print(f"   BTC equity: {balances.get('BTC', 0):.6f}")
        print(f"   Total equity: {balances.get('total_equity', 0):.4f} USDT")
        position = exchange.get_futures_position("BTCUSDT")
        if position:
            print(f"✅ Futures position:")
            print(f"   Side: {position['side']}")
            print(f"   Size: {position['size']}")
            print(f"   Entry: {position['entry_price']:.2f}")
            print(f"   Unrealized PnL: {position['unrealised_pnl']:.4f}")
        else:
            print("✅ No open futures position")
        income = exchange.get_funding_income("BTCUSDT", limit=10)
        print(f"✅ Funding income history: {len(income)} records")
        if income:
            total = sum(i['amount'] for i in income)
            print(f"   Total: {total:.6f} USDT")
        print("\n🎉 All private endpoints OK!")
        return True
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    print("=" * 50)
    print("BYBIT API CONNECTION TEST")
    print("=" * 50)
    public_ok = test_public_endpoints()
    private_ok = test_private_endpoints()
    print("\n" + "=" * 50)
    print("SUMMARY")
    print("=" * 50)
    print(f"Public endpoints:  {'✅ OK' if public_ok else '❌ FAIL'}")
    if private_ok is not None:
        print(f"Private endpoints: {'✅ OK' if private_ok else '❌ FAIL'}")
    else:
        print("Private endpoints: ⏭️  SKIPPED (no API keys)")
    if public_ok and (private_ok is None or private_ok):
        print("\n🚀 Ready to trade!")
    else:
        print("\n⚠️  Fix errors before trading")

if __name__ == "__main__":
    main()