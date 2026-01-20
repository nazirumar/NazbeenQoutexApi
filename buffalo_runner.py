"""
BUFFALO PRO v5.1 - Quotex API Version
P5 Pattern Only + 5 Elite Indicators
Converted from IQOption to Quotex API
"""

import pandas as pd
import asyncio
import time
import numpy as np
import httpx
from datetime import datetime, timezone
from typing import Optional, Dict, List

# ================== API CLIENT ==================
class QuotexAPIClient:
    """Client for interacting with Quotex FastAPI endpoints"""
    
    def __init__(self, base_url: str):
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
    
    async def get_candles(self, pair: str, timeframe: int = 60, limit: int = 150) -> Optional[List[Dict]]:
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
            print(len(data.get("candles", [])))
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

# ================== INIT ==================
API_BASE_URL = "https://quotex-api-r5ce.onrender.com"  # Change to your API URL
aibot = QuotexAPIClient(API_BASE_URL)

# ================== CONFIG ==================
SYMBOLS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD", "USDCAD", "EURGBP", "EURJPY", "EURCHF", "EURCAD", "EURNZD", "GBPJPY", "GBPCHF", "GBPCAD", "GBPNZD", "USDINR", "EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "USDCHF_otc", "AUDUSD_otc", "NZDUSD_otc", "USDCAD_otc", "EURGBP_otc", "EURJPY_otc", "EURCHF_otc", "EURCAD_otc", "EURNZD_otc", "GBPJPY_otc", "GBPCHF_otc", "GBPCAD_otc", "GBPNZD_otc", "USDINR_otc"]
TIMEFRAME = 60
CANDLE_COUNT = 150

MIN_SCORE_TO_TRADE = 7.5
SIGNAL_COOLDOWN = 300
TRADE_AMOUNT = 1500  # Amount in your account currency
EXPIRY_SECONDS = 60  # 1 minute expiry

MIN_INDICATORS_PASS = 4

PATTERN_STRENGTH = {
    5: 2.3
}

last_signal_time = {}
last_analyzed = {}

# ================== 5 ELITE INDICATOR FILTERS (OPTIMIZED) ==================

def get_bollinger_bands(close, period=20, std_dev=2):
    """Bollinger Bands - Trend strength and reversal zones"""
    c = pd.Series(close)
    sma = c.rolling(period).mean()
    std = c.rolling(period).std()

    upper = sma + (std * std_dev)
    lower = sma - (std * std_dev)
    middle = sma

    bb_position = (close[-1] - lower.values[-1]) / (upper.values[-1] - lower.values[-1] + 1e-10)
    bb_width = (upper.values[-1] - lower.values[-1]) / middle.values[-1]

    return {
        'bb_position': bb_position,
        'bb_width': bb_width,
        'upper': upper.values[-1],
        'lower': lower.values[-1],
        'middle': middle.values[-1]
    }


def get_volume_profile(close, high, low, period=20):
    """Volume-weighted momentum"""
    c = np.array(close)
    h = np.array(high)
    l = np.array(low)

    volume_proxy = h - l

    vwma = []
    for i in range(len(c)):
        if i < period - 1:
            vwma.append(np.nan)
        else:
            weights = volume_proxy[i-period+1:i+1]
            prices = c[i-period+1:i+1]
            vwma.append(np.sum(prices * weights) / (np.sum(weights) + 1e-10))

    vwma = np.array(vwma)

    recent_vol = np.mean(volume_proxy[-5:])
    avg_vol = np.mean(volume_proxy[-20:])
    vol_ratio = recent_vol / (avg_vol + 1e-10)

    return {
        'vwma': vwma[-1],
        'vol_ratio': vol_ratio,
        'price_above_vwma': c[-1] > vwma[-1]
    }


def get_supertrend(close, high, low, period=10, multiplier=3):
    """SuperTrend - Trend direction"""
    h = np.array(high)
    l = np.array(low)
    c = np.array(close)

    tr = np.maximum.reduce([h - l,
                            np.abs(h - np.roll(c, 1)),
                            np.abs(l - np.roll(c, 1))])
    atr = pd.Series(tr).rolling(period).mean().values

    hl_avg = (h + l) / 2
    upper_band = hl_avg + (multiplier * atr)
    lower_band = hl_avg - (multiplier * atr)

    supertrend = np.zeros(len(c))
    trend = np.ones(len(c))

    for i in range(period, len(c)):
        if c[i] > upper_band[i-1]:
            trend[i] = 1
            supertrend[i] = lower_band[i]
        elif c[i] < lower_band[i-1]:
            trend[i] = -1
            supertrend[i] = upper_band[i]
        else:
            trend[i] = trend[i-1]
            if trend[i] == 1:
                supertrend[i] = max(lower_band[i], supertrend[i-1])
            else:
                supertrend[i] = min(upper_band[i], supertrend[i-1])

    return {
        'supertrend': supertrend[-1],
        'trend': int(trend[-1]),
        'distance': abs(c[-1] - supertrend[-1]) / c[-1] * 100
    }


def get_ichimoku_cloud(close, high, low):
    """Ichimoku Cloud - Support/Resistance"""
    h = pd.Series(high)
    l = pd.Series(low)
    c = pd.Series(close)

    nine_high = h.rolling(9).max()
    nine_low = l.rolling(9).min()
    tenkan = (nine_high + nine_low) / 2

    twenty_six_high = h.rolling(26).max()
    twenty_six_low = l.rolling(26).min()
    kijun = (twenty_six_high + twenty_six_low) / 2

    senkou_a = ((tenkan + kijun) / 2).shift(26)

    fifty_two_high = h.rolling(52).max()
    fifty_two_low = l.rolling(52).min()
    senkou_b = ((fifty_two_high + fifty_two_low) / 2).shift(26)

    current_price = c.values[-1]
    span_a = senkou_a.values[-27] if len(senkou_a) > 26 else np.nan
    span_b = senkou_b.values[-27] if len(senkou_b) > 26 else np.nan

    if pd.isna(span_a) or pd.isna(span_b):
        cloud_position = 0
    else:
        cloud_top = max(span_a, span_b)
        cloud_bottom = min(span_a, span_b)

        if current_price > cloud_top:
            cloud_position = 1
        elif current_price < cloud_bottom:
            cloud_position = -1
        else:
            cloud_position = 0

    tk_cross = tenkan.values[-1] - kijun.values[-1]

    return {
        'cloud_position': cloud_position,
        'tk_cross': tk_cross,
        'tenkan': tenkan.values[-1],
        'kijun': kijun.values[-1]
    }


def get_money_flow_index(close, high, low, period=14):
    """MFI - Money flow pressure"""
    h = np.array(high)
    l = np.array(low)
    c = np.array(close)

    tp = (h + l + c) / 3
    volume_proxy = h - l
    raw_mf = tp * volume_proxy

    pos_mf = np.where(tp > np.roll(tp, 1), raw_mf, 0)
    neg_mf = np.where(tp < np.roll(tp, 1), raw_mf, 0)

    pos_mf_sum = pd.Series(pos_mf).rolling(period).sum().values
    neg_mf_sum = pd.Series(neg_mf).rolling(period).sum().values

    mfr = pos_mf_sum / (neg_mf_sum + 1e-10)
    mfi = 100 - (100 / (1 + mfr))

    return {
        'mfi': mfi[-1],
        'mfi_oversold': mfi[-1] < 30,
        'mfi_overbought': mfi[-1] > 70
    }


# ================== TREND FILTER ==================
def get_trend_filter(close, high, low):
    c = np.array(close)
    h = np.array(high)
    l = np.array(low)

    ema200 = pd.Series(c).ewm(span=200, adjust=False).mean().values[-1]
    price = c[-1]

    plus_dm = np.diff(h, prepend=h[0])
    minus_dm = np.diff(l, prepend=l[0])
    plus_dm = np.where((plus_dm > minus_dm) & (plus_dm > 0), plus_dm, 0)
    minus_dm = np.where((minus_dm > plus_dm) & (minus_dm > 0), minus_dm, 0)

    tr = np.maximum.reduce([h - l,
                            np.abs(h - np.roll(c, 1)),
                            np.abs(l - np.roll(c, 1))])
    atr = pd.Series(tr).rolling(14).mean().values

    plus_di = 100 * pd.Series(plus_dm).rolling(14).mean().values / (atr + 1e-10)
    minus_di = 100 * pd.Series(minus_dm).rolling(14).mean().values / (atr + 1e-10)

    dx = 100 * np.abs(plus_di - minus_di) / (plus_di + minus_di + 1e-10)
    adx = pd.Series(dx).rolling(14).mean().values[-1]

    plus_di_now = plus_di[-1]
    minus_di_now = minus_di[-1]

    trend = "UP" if price > ema200 else "DOWN" if price < ema200 else "SIDEWAYS"

    return {
        'trend': trend,
        'adx': adx,
        'plus_di': plus_di_now,
        'minus_di': minus_di_now,
        'ema200': ema200,
        'price': price
    }


# ================== INDICATORS ==================
def get_indicators(close, high, low):
    c, h, l = np.array(close), np.array(high), np.array(low)

    low14 = pd.Series(l).rolling(14).min().values
    high14 = pd.Series(h).rolling(14).max().values
    k = 100 * (c - low14) / (high14 - low14 + 1e-8)
    d = pd.Series(k).rolling(3).mean().values

    delta = np.diff(c, prepend=c[0])
    up, down = delta.clip(min=0), np.abs(delta.clip(max=0))
    roll_up = pd.Series(up).rolling(14).mean().values
    roll_down = pd.Series(down).rolling(14).mean().values
    rs = roll_up / (roll_down + 1e-8)
    rsi = 100 - (100 / (1 + rs))

    ema12 = pd.Series(c).ewm(span=12, adjust=False).mean().values
    ema26 = pd.Series(c).ewm(span=26, adjust=False).mean().values
    macd_line = ema12 - ema26
    signal_line = pd.Series(macd_line).ewm(span=9, adjust=False).mean().values

    return {
        'rsi': rsi[-1],
        'macd': macd_line[-1],
        'signal': signal_line[-1],
        'k': k[-1],
        'd': d[-1]
    }


# ================== PATTERN (P5 ONLY) ==================
def p5(c, col, h, l, o, k, d):
    """Stack continuation after pullback - The strongest trend-following pattern"""
    if len(col) < 7: return None
    greens = np.sum(col[-7:] == 'green')
    reds = np.sum(col[-7:] == 'red')
    if greens >= 5 and col[-1] == 'green' and min(l[-greens:]) > min(l[-greens-3:-greens]):
        return "BUY P5", 5.3
    if reds >= 5 and col[-1] == 'red' and max(h[-reds:]) < max(h[-reds-3:-reds]):
        return "SELL P5", 5.3
    return None

pattern_checks = [p5]


# ================== CANDLE FETCH ==================
async def get_candles(symbol):
    try:
        candles = await aibot.get_candles(symbol, TIMEFRAME, CANDLE_COUNT)
        if not candles or len(candles) < 50:
            return None
        candles = candles[-CANDLE_COUNT:]
        df = pd.DataFrame(candles)
        
        # Ensure required columns exist
        required_cols = ['open', 'high', 'low', 'close']
        for col in required_cols:
            if col not in df.columns:
                print(f"❌ Missing column {col} in candle data for {symbol}")
                return None
        
        # Add timestamp if available
        if 'time' in df.columns:
            df['time'] = pd.to_datetime(df['time'], unit='s')
        elif 'timestamp' in df.columns:
            df['time'] = pd.to_datetime(df['timestamp'], unit='s')
        else:
            df['time'] = pd.date_range(end=datetime.now(), periods=len(df), freq='1min')
        
        df['color'] = np.where(df['close'] > df['open'], 'green', 'red')
        return df
    except Exception as e:
        print(f"Fetch error {symbol}: {e}")
        return None


# ================== OPTIMIZED MAIN LOOP ==================
async def main():
    print("=" * 70)
    print("BUFFALO PRO v5.1 - QUOTEX API VERSION")
    print("P5 PATTERN ONLY + 5 INDICATORS")
    print("Strategy: Stack continuation (5+ green/red) with elite filters")
    print("=" * 70)
    print(f"🌐 API Endpoint: {API_BASE_URL}")
    print(f"💰 Trade Amount: ${TRADE_AMOUNT}")
    print(f"⏱️ Expiry: {EXPIRY_SECONDS}s")
    print("=" * 70)
    
    # Test connection
    balance = await aibot.get_balance()
    if balance is None:
        print("❌ Failed to connect to Quotex API")
        print("   Make sure your API server is running!")
        return
    
    print(f"✅ Connected! Balance: ${balance:.2f}\n")

    scan_count = 0

    try:
        while True:
            try:
                start = time.time()
                best_global = None
                scan_count += 1

                tasks = [get_candles(s) for s in SYMBOLS]
                dfs = await asyncio.gather(*tasks)

                analyzed_this_scan = 0

                for symbol, df in zip(SYMBOLS, dfs):
                    if df is None or len(df) < 200:
                        continue

                    current_min = df.iloc[-1]['time'].replace(second=0, microsecond=0)
                    if symbol in last_analyzed and last_analyzed[symbol] >= current_min:
                        continue

                    # Calculate all indicators
                    trend = get_trend_filter(df['close'], df['high'], df['low'])
                    ind = get_indicators(df['close'], df['high'], df['low'])

                    bb = get_bollinger_bands(df['close'].values)
                    vol = get_volume_profile(df['close'].values, df['high'].values, df['low'].values)
                    st = get_supertrend(df['close'].values, df['high'].values, df['low'].values)
                    ichi = get_ichimoku_cloud(df['close'].values, df['high'].values, df['low'].values)
                    mfi = get_money_flow_index(df['close'].values, df['high'].values, df['low'].values)

                    if trend['adx'] < 20:
                        continue

                    if any(np.isnan(v) for v in ind.values()):
                        continue

                    analyzed_this_scan += 1

                    o = df['open'].values[-40:]
                    c = df['close'].values[-40:]
                    h = df['high'].values[-40:]
                    l = df['low'].values[-40:]
                    col = df['color'].values[-40:]

                    best_local = None
                    for pnum, func in enumerate(pattern_checks, 1):
                        result = func(c, col, h, l, o, ind['k'], ind['d'])
                        if not result: continue

                        signal, base_score = result
                        is_buy = "BUY" in signal

                        if trend['adx'] > 30:
                            if trend['trend'] == "UP" and not is_buy: continue
                            if trend['trend'] == "DOWN" and is_buy: continue

                        indicators_passed = 0
                        filter_score = 0

                        if is_buy:
                            if bb['bb_position'] > 0.35:
                                indicators_passed += 1
                                filter_score += 0.3

                            if vol['price_above_vwma'] and vol['vol_ratio'] > 0.85:
                                indicators_passed += 1
                                filter_score += 0.4

                            if st['trend'] == 1:
                                indicators_passed += 1
                                filter_score += 0.5

                            if ichi['cloud_position'] >= 0:
                                indicators_passed += 1
                                filter_score += 0.3

                            if 30 < mfi['mfi'] < 85:
                                indicators_passed += 1
                                filter_score += 0.3

                        else:  # SELL
                            if bb['bb_position'] < 0.65:
                                indicators_passed += 1
                                filter_score += 0.3

                            if not vol['price_above_vwma'] and vol['vol_ratio'] > 0.85:
                                indicators_passed += 1
                                filter_score += 0.4

                            if st['trend'] == -1:
                                indicators_passed += 1
                                filter_score += 0.5

                            if ichi['cloud_position'] <= 0:
                                indicators_passed += 1
                                filter_score += 0.3

                            if 15 < mfi['mfi'] < 70:
                                indicators_passed += 1
                                filter_score += 0.3

                        if indicators_passed < MIN_INDICATORS_PASS:
                            continue

                        score = base_score + PATTERN_STRENGTH.get(pnum, 1.5) + filter_score

                        if is_buy:
                            if ind['rsi'] < 50: score += 0.4
                            if ind['macd'] > ind['signal']: score += 0.5
                            if trend['plus_di'] > trend['minus_di']: score += 0.3
                        else:
                            if ind['rsi'] > 50: score += 0.4
                            if ind['macd'] < ind['signal']: score += 0.5
                            if trend['minus_di'] > trend['plus_di']: score += 0.3

                        score = round(min(score, 10.0), 2)

                        if score > (best_local.get('score', 0) if best_local else 0):
                            best_local = {
                                'score': score,
                                'signal': signal,
                                'pnum': pnum,
                                'symbol': symbol,
                                'trend': trend['trend'],
                                'adx': round(trend['adx'], 1),
                                'indicators_passed': indicators_passed,
                                'bb_pos': round(bb['bb_position'], 2),
                                'st_trend': 'UP' if st['trend'] == 1 else 'DOWN',
                                'cloud': 'ABOVE' if ichi['cloud_position'] == 1 else 'BELOW' if ichi['cloud_position'] == -1 else 'IN',
                                'mfi': round(mfi['mfi'], 1),
                                'vol_ratio': round(vol['vol_ratio'], 2)
                            }

                    if best_local and best_local['score'] >= MIN_SCORE_TO_TRADE:
                        if best_global is None or best_local['score'] > best_global['score']:
                            best_global = best_local

                    last_analyzed[symbol] = current_min

                if scan_count % 10 == 0:
                    current_time = datetime.now(timezone.utc).strftime('%H:%M:%S')
                    print(f"📊 Scan #{scan_count} | Analyzed {analyzed_this_scan}/{len(SYMBOLS)} symbols | {current_time}")

                    if analyzed_this_scan == 0:
                        print("   ⚠️ No symbols analyzed - checking reasons...")
                        for symbol, df in zip(SYMBOLS, dfs):
                            if df is None:
                                print(f"   ├─ {symbol}: Data fetch failed")
                            elif len(df) < 200:
                                print(f"   ├─ {symbol}: Insufficient data ({len(df)} candles)")
                            else:
                                current_min = df.iloc[-1]['time'].replace(second=0, microsecond=0)
                                if symbol in last_analyzed and last_analyzed[symbol] >= current_min:
                                    print(f"   ├─ {symbol}: Already analyzed this minute")
                                else:
                                    trend = get_trend_filter(df['close'], df['high'], df['low'])
                                    print(f"   ├─ {symbol}: ADX={round(trend['adx'], 1)} (need >20)")

                # === EXECUTE TRADE ===
                if best_global:
                    symbol = best_global['symbol']
                    if (time.time() - last_signal_time.get(symbol, 0)) > SIGNAL_COOLDOWN:
                        direction = "call" if "BUY" in best_global['signal'] else "put"

                        print(f"""
{'='*70}
🎯 TRADE SIGNAL FOUND
{'='*70}
Symbol: {symbol}
Direction: {direction.upper()}
Score: {best_global['score']}/10.0 ⭐
Pattern: {best_global['signal']}
Indicators Passed: {best_global['indicators_passed']}/5 ✓

📊 FILTERS:
   ├─ Trend: {best_global['trend']} | ADX: {best_global['adx']}
   ├─ SuperTrend: {best_global['st_trend']}
   ├─ Ichimoku: {best_global['cloud']}
   ├─ BB Position: {best_global['bb_pos']}
   ├─ Volume: {best_global['vol_ratio']}x
   └─ MFI: {best_global['mfi']}

⏰ Time: {datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}
{'='*70}
                        """)

                        success, result = await aibot.execute_trade(
                            symbol,
                            TRADE_AMOUNT,
                            direction,
                            EXPIRY_SECONDS
                        )

                        print(f"{'✅ SUCCESS' if success else '❌ FAILED'} | Result: {result}\n")
                        last_signal_time[symbol] = time.time()

                elapsed = time.time() - start
                await asyncio.sleep(max(0.3, 1.1 - elapsed))

            except Exception as e:
                print(f"⚠️  Error: {e}")
                await asyncio.sleep(10)

    except KeyboardInterrupt:
        print("\n\n🛑 Bot stopped by user")
    finally:
        await aibot.close()
        print("🔌 API connection closed")

if __name__ == '__main__':
    asyncio.run(main())