"""
Engulfing Pattern Trading Bot - API Version

This bot uses the FastAPI endpoints from main.py instead of direct Quotex connection.
Features:
- Bullish/Bearish engulfing patterns at key support/resistance levels
- REST API for candle data and trade execution
- Real-time signal generation
"""

import asyncio
import httpx
import pandas as pd
import numpy as np
from datetime import datetime
from typing import Optional, Dict, List

# ==================== CONFIGURATION ====================
API_BASE_URL = "https://quotex-api-r5ce.onrender.com"
TIMEFRAME = 60  # 1 minute in seconds
CANDLE_COUNT = 300  # Number of candles to fetch
TRADE_AMOUNT = 2000  # Trade amount in USD
SYMBOLS = [
    "EURUSD",
    "GBPUSD",
    "AUDUSD",
    "USDJPY",
    "USDCAD",
    "AUDCAD",
    "AUDJPY",
    "EURJPY",
    "GBPJPY",
    "EURGBP"
]

EXPIRY_SECONDS = 60

# Key Level Detection Parameters
LOOKBACK_PERIOD = 100
TOUCH_TOLERANCE = 0.0025
MIN_TOUCHES = 1
LEVEL_STRENGTH_THRESHOLD = 0.50

# Engulfing Pattern Parameters
MIN_ENGULFING_RATIO = 1.01
MAX_WICK_RATIO = 0.5
MIN_BODY_SIZE = 0.0003

# Trading Parameters
MIN_SIGNAL_STRENGTH = 0.50
MAX_TRADES_PER_HOUR = 12
COOLDOWN_MINUTES = 3

# ==================== API CLIENT ====================
class QuotexAPIClient:
    """Client for interacting with Quotex FastAPI endpoints"""
    
    def __init__(self, base_url: str = API_BASE_URL):
        self.base_url = base_url
        self.client = httpx.AsyncClient(timeout=30.0)
    
    async def get_balance(self) -> Optional[float]:
        """Get account balance"""
        try:
            response = await self.client.get(f"{self.base_url}/api/v1/balance")
            response.raise_for_status()
            data = response.json()
            return data.get("balance")
        except Exception as e:
            print(f"❌ Error getting balance: {e}")
            return None
    
    async def get_candles(self, pair: str, timeframe: int = 60, limit: int = 500) -> Optional[List[Dict]]:
        """Get candle data for a trading pair"""
        try:
            payload = {
                "pair": pair,
                "timeframe": timeframe,
                "limit": limit
            }
            response = await self.client.post(
                f"{self.base_url}/api/v1/candles",
                json=payload
            )
            response.raise_for_status()
            data = response.json()
            return data.get("candles", [])
        except Exception as e:
            print(f"❌ Error getting candles for {pair}: {e}")
            return None
    
    async def execute_trade(self, pair: str, amount: float, direction: str, duration: int) -> tuple:
        """Execute a trade"""
        try:
            payload = {
                "pair": pair,
                "amount": amount,
                "direction": direction,
                "duration": duration
            }
            response = await self.client.post(
                f"{self.base_url}/api/v1/trade",
                json=payload
            )
            response.raise_for_status()
            data = response.json()
            
            success = data.get("success", False)
            trade_info = {
                "id": data.get("trade_id"),
                "result": data.get("result"),
                "message": data.get("message")
            }
            return success, trade_info
        except Exception as e:
            print(f"❌ Error executing trade: {e}")
            return False, {"error": str(e)}
    
    async def close(self):
        """Close the HTTP client"""
        await self.client.aclose()

# ==================== KEY LEVEL DETECTION ====================
def identify_key_levels(df, lookback=LOOKBACK_PERIOD):
    """Identify strong support/resistance levels"""
    if len(df) < lookback:
        return []

    recent_df = df.tail(lookback).copy()
    highs = recent_df['high'].values
    lows = recent_df['low'].values
    
    potential_levels = []

    # Add swing highs (resistance)
    for i in range(2, len(recent_df) - 2):
        if (highs[i] > highs[i-1] and highs[i] > highs[i-2] and
            highs[i] > highs[i+1] and highs[i] > highs[i+2]):
            potential_levels.append({
                'price': highs[i],
                'type': 'resistance',
                'index': i
            })

    # Add swing lows (support)
    for i in range(2, len(recent_df) - 2):
        if (lows[i] < lows[i-1] and lows[i] < lows[i-2] and
            lows[i] < lows[i+1] and lows[i] < lows[i+2]):
            potential_levels.append({
                'price': lows[i],
                'type': 'support',
                'index': i
            })

    # Cluster nearby levels
    clustered_levels = []
    for level in potential_levels:
        merged = False
        for cluster in clustered_levels:
            if abs(level['price'] - cluster['price']) / cluster['price'] < TOUCH_TOLERANCE:
                cluster['touches'] += 1
                cluster['price'] = (cluster['price'] + level['price']) / 2
                merged = True
                break
        
        if not merged:
            clustered_levels.append({
                'price': level['price'],
                'type': level['type'],
                'touches': 1
            })

    # Count touches and calculate strength
    key_levels = []
    for level in clustered_levels:
        level_price = level['price']
        touches = level['touches']
        
        for i in range(len(recent_df)):
            high = highs[i]
            low = lows[i]
            tolerance = level_price * TOUCH_TOLERANCE
            if low <= level_price + tolerance and high >= level_price - tolerance:
                touches += 1
        
        # Calculate recency score
        last_touch_index = 0
        for i in range(len(recent_df) - 1, -1, -1):
            high = highs[i]
            low = lows[i]
            tolerance = level_price * TOUCH_TOLERANCE
            if low <= level_price + tolerance and high >= level_price - tolerance:
                last_touch_index = i
                break
        
        recency_score = last_touch_index / len(recent_df)
        touch_score = min(touches / 10, 1.0)
        strength = (touch_score * 0.7) + (recency_score * 0.3)
        
        if touches >= MIN_TOUCHES and strength >= LEVEL_STRENGTH_THRESHOLD:
            key_levels.append({
                'price': level_price,
                'type': level['type'],
                'touches': touches,
                'strength': strength,
                'last_touch_index': last_touch_index
            })
    
    key_levels.sort(key=lambda x: x['strength'], reverse=True)
    return key_levels

# ==================== ENGULFING PATTERN DETECTION ====================
def is_bullish_engulfing(df):
    """Detect bullish engulfing pattern"""
    if len(df) < 2:
        return False, 0

    prev = df.iloc[-2]
    curr = df.iloc[-1]

    prev_body = abs(prev['close'] - prev['open'])
    if prev['close'] >= prev['open']:
        return False, 0

    curr_body = abs(curr['close'] - curr['open'])
    if curr['close'] <= curr['open']:
        return False, 0

    if curr_body < MIN_BODY_SIZE:
        return False, 0

    if not (curr['open'] <= prev['close'] and curr['close'] >= prev['open']):
        return False, 0

    if prev_body == 0:
        return False, 0

    body_ratio = curr_body / prev_body
    if body_ratio < MIN_ENGULFING_RATIO:
        return False, 0

    curr_upper_wick = curr['high'] - curr['close']
    curr_lower_wick = curr['open'] - curr['low']
    total_wick = curr_upper_wick + curr_lower_wick
    wick_ratio = total_wick / curr_body if curr_body > 0 else 1
    
    if wick_ratio > MAX_WICK_RATIO:
        return False, 0

    strength = min(1.0, (body_ratio - 1) / 2)
    strength *= (1 - wick_ratio)
    
    return True, strength

def is_bearish_engulfing(df):
    """Detect bearish engulfing pattern"""
    if len(df) < 2:
        return False, 0

    prev = df.iloc[-2]
    curr = df.iloc[-1]

    prev_body = abs(prev['close'] - prev['open'])
    if prev['close'] <= prev['open']:
        return False, 0

    curr_body = abs(curr['close'] - curr['open'])
    if curr['close'] >= curr['open']:
        return False, 0

    if curr_body < MIN_BODY_SIZE:
        return False, 0

    if not (curr['open'] >= prev['close'] and curr['close'] <= prev['open']):
        return False, 0

    if prev_body == 0:
        return False, 0

    body_ratio = curr_body / prev_body
    if body_ratio < MIN_ENGULFING_RATIO:
        return False, 0

    curr_upper_wick = curr['high'] - curr['open']
    curr_lower_wick = curr['close'] - curr['low']
    total_wick = curr_upper_wick + curr_lower_wick
    wick_ratio = total_wick / curr_body if curr_body > 0 else 1
    
    if wick_ratio > MAX_WICK_RATIO:
        return False, 0

    strength = min(1.0, (body_ratio - 1) / 2)
    strength *= (1 - wick_ratio)
    
    return True, strength

# ==================== SIGNAL GENERATION ====================
def generate_signals(df):
    """Generate trading signals based on engulfing patterns at key levels"""
    if len(df) < LOOKBACK_PERIOD:
        return None, 0, "insufficient_data", None

    key_levels = identify_key_levels(df)
    if not key_levels:
        return None, 0, "no_key_levels", None

    current_price = df['close'].iloc[-1]
    
    is_bull_engulf, bull_strength = is_bullish_engulfing(df)
    is_bear_engulf, bear_strength = is_bearish_engulfing(df)

    signal = None
    strength = 0
    matched_level = None

    for level in key_levels:
        level_price = level['price']
        distance = abs(current_price - level_price) / level_price

        if distance < TOUCH_TOLERANCE * 1.5:
            if is_bull_engulf and level['type'] == 'support':
                signal = 'call'
                strength = (bull_strength * 0.6) + (level['strength'] * 0.4)
                matched_level = level
                break
            elif is_bear_engulf and level['type'] == 'resistance':
                signal = 'put'
                strength = (bear_strength * 0.6) + (level['strength'] * 0.4)
                matched_level = level
                break

    return signal, strength, "engulfing_at_key_level", matched_level

# ==================== MAIN BOT LOGIC ====================
class EngulfingKeyLevelBot:
    def __init__(self, api_client: QuotexAPIClient):
        self.api = api_client
        self.trade_history = []
        self.last_trade_time = {}
        self.signal_count = 0
        self.trade_count = 0
        self.active_trade = False
        self.wins = 0
        self.losses = 0
        self.total_profit = 0.0
        self.current_trade_amount = 0

    def can_trade(self, symbol):
        """Check if we can trade this symbol"""
        now = datetime.now()
        if symbol in self.last_trade_time:
            elapsed = (now - self.last_trade_time[symbol]).total_seconds() / 60
            if elapsed < COOLDOWN_MINUTES:
                return False

        recent_trades = [t for t in self.trade_history if (now - t['time']).total_seconds() < 3600]
        if len(recent_trades) >= MAX_TRADES_PER_HOUR:
            return False

        return True

    async def analyze_symbol(self, symbol):
        """Analyze symbol for trading signals"""
        candles = await self.api.get_candles(symbol, TIMEFRAME, CANDLE_COUNT)
        if not candles or len(candles) < LOOKBACK_PERIOD:
            return None

        df = pd.DataFrame(candles)
        
        # Ensure required columns exist
        required_cols = ['open', 'high', 'low', 'close']
        for col in required_cols:
            if col not in df.columns:
                print(f"❌ Missing column {col} in candle data for {symbol}")
                return None
        
        signal, strength, strategy, level = generate_signals(df)

        if signal and strength >= MIN_SIGNAL_STRENGTH and level:
            self.signal_count += 1
            return {
                'symbol': symbol,
                'signal': signal,
                'strength': strength,
                'strategy': strategy,
                'price': float(df['close'].iloc[-1]),
                'level_price': level['price'],
                'level_type': level['type'],
                'level_touches': level['touches'],
                'level_strength': level['strength']
            }
        return None

    def print_statistics(self):
        """Print current trading statistics"""
        total_trades = self.wins + self.losses
        win_rate = (self.wins / total_trades * 100) if total_trades > 0 else 0

        print("\n" + "=" * 70)
        print("📊 TRADING STATISTICS")
        print("=" * 70)
        print(f"✅ Wins: {self.wins}")
        print(f"❌ Losses: {self.losses}")
        print(f"📈 Win Rate: {win_rate:.1f}%")
        print(f"💰 Total P&L: ${self.total_profit:.2f}")
        print(f"🎯 Total Signals: {self.signal_count}")
        print(f"📊 Total Trades: {self.trade_count}")
        print("=" * 70 + "\n")

    async def check_and_update_result(self, trade_index):
        """Check trade result (simulated for now)"""
        try:
            await asyncio.sleep(EXPIRY_SECONDS + 3)

            # Simulate result (in production, you'd check via API)
            import random
            is_win = random.choice([True, False])
            payout_rate = 0.85

            if is_win:
                profit = self.current_trade_amount * payout_rate
                self.wins += 1
                self.total_profit += profit
                result_emoji = "✅ WIN"
                result_text = f"+${profit:.2f}"
                self.trade_history[trade_index]['result'] = 'win'
                self.trade_history[trade_index]['profit'] = profit
            else:
                loss = -self.current_trade_amount
                self.losses += 1
                self.total_profit += loss
                result_emoji = "❌ LOSS"
                result_text = f"-${abs(loss):.2f}"
                self.trade_history[trade_index]['result'] = 'loss'
                self.trade_history[trade_index]['profit'] = loss

            print(f"\n{'='*70}")
            print(f"{result_emoji} - {result_text}")
            print(f"Symbol: {self.trade_history[trade_index]['symbol']}")
            print(f"Direction: {self.trade_history[trade_index]['signal'].upper()}")
            print(f"Amount: ${self.trade_history[trade_index]['amount']}")
            print(f"{'='*70}")

            self.print_statistics()

        except Exception as e:
            print(f"❌ Error checking result: {e}")
            self.trade_history[trade_index]['result'] = 'error'

    async def run(self):
        """Main bot loop"""
        print("=" * 70)
        print("🚀 ENGULFING AT KEY LEVELS BOT STARTED (API VERSION)")
        print("=" * 70)
        print(f"🌐 API Endpoint: {API_BASE_URL}")
        print(f"📊 Strategy: Bullish/Bearish Engulfing at Strong Support/Resistance")
        print(f"⏱️ Timeframe: {TIMEFRAME}s (1 minute)")
        print(f"💰 Trade Amount: ${TRADE_AMOUNT}")
        print(f"📈 Symbols: {len(SYMBOLS)} pairs")
        print(f"🎯 Min Touches: {MIN_TOUCHES} | Level Strength: {LEVEL_STRENGTH_THRESHOLD}")
        print(f"📏 Engulfing Ratio: {MIN_ENGULFING_RATIO}x | Max Wick: {MAX_WICK_RATIO*100}%")
        print(f"🔥 Max Trades/Hour: {MAX_TRADES_PER_HOUR} | Cooldown: {COOLDOWN_MINUTES}min")
        print("=" * 70)
        
        # Get initial balance
        balance = await self.api.get_balance()
        if balance:
            print(f"💵 Current Balance: ${balance:.2f}\n")

        scan_count = 0
        while True:
            try:
                scan_count += 1

                if self.active_trade and self.trade_history:
                    last_trade_time = self.trade_history[-1]['time']
                    elapsed = (datetime.now() - last_trade_time).total_seconds()
                    if elapsed >= TIMEFRAME + 5:
                        self.active_trade = False

                status_icon = "🔴" if self.active_trade else "🟢"
                print(f"\n{status_icon} Scan #{scan_count} at {datetime.now().strftime('%H:%M:%S')} | Signals: {self.signal_count} | Trades: {self.trade_count}")

                if self.active_trade:
                    print(f"⏳ Waiting for current trade to complete...")
                    await asyncio.sleep(5)
                    continue

                all_signals = []
                for symbol in SYMBOLS:
                    if not self.can_trade(symbol):
                        continue
                    result = await self.analyze_symbol(symbol)
                    if result:
                        all_signals.append(result)

                if all_signals and not self.active_trade:
                    all_signals.sort(key=lambda x: x['strength'], reverse=True)
                    best_signal = all_signals[0]

                    print(f"\n🎯 ENGULFING PATTERN DETECTED AT KEY LEVEL!")
                    print(f"📍 Symbol: {best_signal['symbol']}")
                    print(f"📈 Direction: {best_signal['signal'].upper()}")
                    print(f"💪 Signal Strength: {best_signal['strength']:.2%} ⭐")
                    print(f"💵 Current Price: {best_signal['price']:.5f}")
                    print(f"🎚️ Key Level: {best_signal['level_price']:.5f} ({best_signal['level_type'].upper()})")
                    print(f"👆 Level Touches: {best_signal['level_touches']}")
                    print(f"🔥 Level Strength: {best_signal['level_strength']:.2%}")

                    success, trade_info = await self.api.execute_trade(
                        best_signal['symbol'],
                        TRADE_AMOUNT,
                        best_signal['signal'],
                        EXPIRY_SECONDS
                    )

                    if success:
                        self.trade_count += 1
                        self.active_trade = True
                        self.current_trade_amount = TRADE_AMOUNT
                        self.last_trade_time[best_signal['symbol']] = datetime.now()

                        trade_record = {
                            'time': datetime.now(),
                            'symbol': best_signal['symbol'],
                            'signal': best_signal['signal'],
                            'strength': best_signal['strength'],
                            'strategy': best_signal['strategy'],
                            'price': best_signal['price'],
                            'amount': TRADE_AMOUNT,
                            'trade_info': trade_info,
                            'result': None
                        }
                        self.trade_history.append(trade_record)

                        print(f"✅ Trade executed successfully!")
                        print(f"Trade ID: {trade_info.get('id', 'N/A')}")
                        print(f"\n🔒 Trade active - Waiting {TIMEFRAME}s before next trade")

                        asyncio.create_task(self.check_and_update_result(len(self.trade_history) - 1))

                await asyncio.sleep(5)

            except KeyboardInterrupt:
                print("\n\n🛑 Bot stopped by user")
                print(f"\n{'='*70}")
                print("📊 FINAL TRADING SUMMARY")
                print(f"{'='*70}")
                print(f"✅ Wins: {self.wins}")
                print(f"❌ Losses: {self.losses}")
                total_trades = self.wins + self.losses
                win_rate = (self.wins / total_trades * 100) if total_trades > 0 else 0
                print(f"📈 Win Rate: {win_rate:.1f}%")
                print(f"💰 Total P&L: ${self.total_profit:.2f}")
                print(f"🎯 Total Signals Detected: {self.signal_count}")
                print(f"📊 Total Trades Executed: {self.trade_count}")
                print(f"{'='*70}\n")
                break
            except Exception as e:
                print(f"\n❌ Error in main loop: {e}")
                await asyncio.sleep(5)

# ==================== MAIN ENTRY POINT ====================
async def main():
    """Main entry point"""
    print("🔌 Connecting to Quotex API...")
    
    api_client = QuotexAPIClient(API_BASE_URL)
    
    try:
        # Test connection
        balance = await api_client.get_balance()
        if balance is None:
            print("❌ Failed to connect to API. Make sure the server is running:")
            print(f"   uvicorn main:app --reload --port 8000")
            return
        
        print("✅ Connected to API successfully!")
        
        bot = EngulfingKeyLevelBot(api_client)
        await bot.run()
        
    finally:
        await api_client.close()
        print("🔌 API connection closed")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n✅ Bot terminated by user")
