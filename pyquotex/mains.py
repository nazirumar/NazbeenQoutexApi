"""
BUFFALO PRO v5.2 - Direct Pyquotex Integration
P5 Pattern + 6 Advanced Patterns + 5 Elite Indicators + Risk Management + Session Detection
Using pyquotex library directly (no API server needed)

SETUP:
1. Install: pip install git+https://github.com/cleitonleonel/pyquotex.git
2. Set QUOTEX_EMAIL and QUOTEX_PASSWORD below
3. Run: python buffalo_pro.py
"""

import pandas as pd
import asyncio
import time
import json
import os
import numpy as np
from dotenv import load_dotenv

load_dotenv()
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, List
from collections import deque

# Import pyquotex
from pyquotex.stable_api import Quotex

import sys
sys.stdout.reconfigure(encoding='utf-8')

class DashboardLogger:
    def __init__(self):
        pass
        
    def update_trade_result(self, *args, **kwargs):
        pass
        
    def update_status(self, *args, **kwargs):
        pass
        
    def log_trade(self, *args, **kwargs):
        pass

    def update_bot_state(self, *args, **kwargs):
        pass

# Initialize dashboard logger
dashboard = DashboardLogger()
pending_trades = {}  # Track pending trades


async def check_trade_results():
    """Check and update pending trade results"""
    for trade_id, trade_data in list(pending_trades.items()):
        try:
            data = await quotex_client.get_trade_status(trade_id)
            
            if data and data.get('status') in ['win', 'loss', 'equal']:
                result = data.get('status')
                profit = data.get('profit', 0)
                balance = await quotex_client.get_balance()
                
                # Calculate PnL
                if result == 'win':
                    pnl = profit
                elif result == 'equal':
                    pnl = 0
                else:  # loss
                    pnl = -trade_data['amount']
                
                # Update dashboard
                dashboard.update_trade_result(trade_id, result, pnl, balance)
                
                # Update risk manager
                risk_manager.log_trade(
                    trade_data['symbol'],
                    trade_data['direction'],
                    trade_data['amount'],
                    result,
                    pnl
                )
                
                # Update status
                dashboard.update_status(current_streak=risk_manager.current_streak)
                
                # Remove from pending
                del pending_trades[trade_id]
                
                color = "✅" if result == 'win' else "⚖️" if result == 'equal' else "❌"
                print(f"\n{color} [RESULT] {trade_id} ({trade_data['symbol']}) -> {result.upper()} (₦{pnl:,.2f})")
        except Exception as e:
            print(f"[ERROR] Checking result for {trade_id}: {e}")

# ================== QUOTEX CLIENT ==================
class QuotexClient:
    """Wrapper for pyquotex library"""
    
    def __init__(self, email: str, password: str):
        self.email = email
        self.password = password
        self.client = Quotex(email=email, password=password)
        self.is_connected = False
        self.account_type = "PRACTICE"  # Change to "REAL" when ready
        
    async def connect(self) -> bool:
        """Connect to Quotex"""
        try:
            check, reason = await self.client.connect()
            if check:
                print(f"[SUCCESS] Connected to Quotex as {self.email}")
                self.is_connected = True
                
                # Uncomment to switch to real account:
                # await self.client.change_account("REAL")
                # self.account_type = "REAL"
                
                return True
            else:
                print(f"[ERROR] Connection failed: {reason}")
                return False
        except Exception as e:
            print(f"[ERROR] Connection error: {e}")
            return False
    
    async def get_balance(self) -> Optional[float]:
        """Get account balance"""
        try:
            if not self.is_connected:
                return None
            
            balance_data = await self.client.get_balance()
            
            if isinstance(balance_data, dict):
                if self.account_type == "PRACTICE":
                    return balance_data.get("demo", balance_data.get("practice", 0))
                else:
                    return balance_data.get("real", 0)
            
            return float(balance_data) if balance_data else None
            
        except Exception as e:
            print(f"[ERROR] Getting balance: {e}")
            return None
    
    async def get_candles(self, pair: str, timeframe: int = 60, limit: int = 150) -> Optional[List[Dict]]:
        """Get candle data for a trading pair"""
        try:
            if not self.is_connected:
                return None
            
            # Get candles from pyquotex
            # Use get_candle_v2 as it's more direct for history by timeframe
            candles = await self.client.get_candle_v2(pair, timeframe)
            
            if not candles:
                return None
            
            # Convert to consistent format
            formatted_candles = []
            for candle in candles:
                formatted_candles.append({
                    'time': candle.get('time', candle.get('timestamp', 0)),
                    'open': float(candle.get('open', 0)),
                    'high': float(candle.get('max', candle.get('high', 0))),
                    'low': float(candle.get('min', candle.get('low', 0))),
                    'close': float(candle.get('close', 0)),
                })
            
            return formatted_candles
            
        except Exception as e:
            if str(e):
                print(f"[ERROR] Getting candles for {pair}: {e}")
            return None
    
    async def execute_trade(self, pair: str, amount: float, direction: str, duration: int) -> tuple:
        """Execute a trade"""
        try:
            if not self.is_connected:
                return False, {"error": "Not connected"}
            
            # Convert direction to pyquotex format (CALL/PUT)
            action = direction.upper()
            
            # Execute trade using pyquotex
            status, trade_id = await self.client.buy(amount, pair, action, duration)
            
            if status:
                return True, {
                    "id": trade_id,
                    "result": "success",
                    "message": f"Trade executed: {trade_id}"
                }
            else:
                return False, {
                    "error": "Trade execution failed",
                    "message": trade_id  # Contains error message
                }
                
        except Exception as e:
            print(f"[ERROR] Executing trade: {e}")
            return False, {"error": str(e)}
    
    async def get_trade_status(self, trade_id: str) -> Optional[Dict]:
        """Check the status/result of a specific trade"""
        try:
            if not self.is_connected:
                return None
            
            # Get recent status from history
            history = await self.client.get_history()
            
            if not history:
                return None
            
            # Find the trade
            for deal in history:
                if str(deal.get('ticket')) == str(trade_id):
                    # Map pyquotex status
                    profit = float(deal.get('profitAmount', 0))
                    
                    if profit > 0:
                        status = 'win'
                    elif profit < 0:
                        status = 'loss'
                    else:
                        # Check if it was a tie (open price == close price)
                        status = 'equal'
                    
                    return {
                        'status': status,
                        'profit': profit,
                        'amount': float(deal.get('amount', 0))
                    }
            
            return None
            
        except Exception as e:
            print(f"[ERROR] Getting trade status for {trade_id}: {e}")
            return None
    
    async def check_asset_open(self, pair: str) -> bool:
        """Check if asset is open for trading"""
        try:
            if not self.is_connected:
                return False
            
            asset_info, asset_status = await self.client.check_asset_open(pair)
            return bool(asset_status[2]) if asset_status else False
            
            return False
            
        except Exception as e:
            return False
    
    async def close(self):
        """Close the connection"""
        try:
            if self.is_connected:
                await self.client.close()
                self.is_connected = False
                print("[CLOSE] Quotex connection closed")
        except Exception as e:
            print(f"[ERROR] Closing connection: {e}")

# ================== RISK MANAGEMENT ==================
class RiskManager:
    """Advanced risk management system"""
    
    def __init__(self, initial_balance: float, config: dict):
        self.initial_balance = initial_balance
        self.current_balance = initial_balance
        self.config = config
        
        # Trade tracking
        self.trade_history = deque(maxlen=100)
        self.daily_trades = []
        self.daily_pnl = 0
        self.current_streak = 0
        self.max_drawdown = 0
        
        # Statistics
        self.total_trades = 0
        self.winning_trades = 0
        self.losing_trades = 0
        
        # Limits
        self.max_daily_loss = config.get('max_daily_loss_percent', 10)
        self.max_trades_per_day = config.get('max_trades_per_day', 20)
        self.max_consecutive_losses = config.get('max_consecutive_losses', 3)
        self.risk_per_trade_percent = config.get('risk_per_trade_percent', 2)
        self.max_risk_per_day_percent = config.get('risk_per_trade_percent', 10)
        
        # Persistence
        self.data_file = "bot_stats.json"
        self.load_data()
        
    def update_balance(self, balance: float):
        """Update current balance"""
        self.current_balance = balance
        drawdown = ((self.initial_balance - balance) / self.initial_balance) * 100
        self.max_drawdown = max(self.max_drawdown, drawdown)
    
    def log_trade(self, symbol: str, direction: str, amount: float, result: str, pnl: float):
        """Log a completed trade"""
        trade = {
            'time': datetime.now(timezone.utc),
            'symbol': symbol,
            'direction': direction,
            'amount': amount,
            'result': result,
            'pnl': pnl
        }
        self.trade_history.append(trade)
        self.daily_trades.append(trade)
        self.total_trades += 1
        
        if result == 'win':
            self.winning_trades += 1
            self.current_streak = max(0, self.current_streak) + 1
        elif result == 'loss':
            self.losing_trades += 1
            self.current_streak = min(0, self.current_streak) - 1
        
        self.daily_pnl += pnl
        self.save_data()

    def save_data(self):
        """Save trading statistics to file"""
        try:
            data = {
                'total_trades': self.total_trades,
                'winning_trades': self.winning_trades,
                'losing_trades': self.losing_trades,
                'current_streak': self.current_streak,
                'max_drawdown': self.max_drawdown,
                'last_reset': datetime.now(timezone.utc).date().isoformat()
            }
            with open(self.data_file, 'w') as f:
                json.dump(data, f)
        except Exception as e:
            print(f"[ERROR] Saving risk data: {e}")

    def load_data(self):
        """Load trading statistics from file"""
        if not os.path.exists(self.data_file):
            return

        try:
            with open(self.data_file, 'r') as f:
                data = json.load(f)
            
            last_reset = data.get('last_reset')
            today = datetime.now(timezone.utc).date().isoformat()
            
            self.total_trades = data.get('total_trades', 0)
            self.winning_trades = data.get('winning_trades', 0)
            self.losing_trades = data.get('losing_trades', 0)
            self.current_streak = data.get('current_streak', 0)
            self.max_drawdown = data.get('max_drawdown', 0)
            
            if last_reset != today:
                print(f"[INFO] New day detected ({today}). Resetting daily stats.")
                self.reset_daily_stats()
            
        except Exception as e:
            print(f"[ERROR] Loading risk data: {e}")
    
    def can_trade(self) -> tuple[bool, str]:
        """Check if trading is allowed based on risk rules"""
        daily_loss_percent = (abs(self.daily_pnl) / self.initial_balance) * 100
        if self.daily_pnl < 0 and daily_loss_percent >= self.max_daily_loss:
            return False, f"Daily loss limit reached ({daily_loss_percent:.1f}%)"
        
        if len(self.daily_trades) >= self.max_trades_per_day:
            return False, f"Max trades per day reached ({self.max_trades_per_day})"
        
        if self.current_streak <= -self.max_consecutive_losses:
            return False, f"Max consecutive losses reached ({abs(self.current_streak)})"
        
        if self.current_balance < self.initial_balance * 0.5:
            return False, "Balance too low (50% of initial)"
        
        return True, "OK"
    
    def calculate_position_size(self) -> float:
        """Calculate position size based on risk management"""
        risk_amount = (self.current_balance * self.risk_per_trade_percent) / 100
        
        if self.current_streak < 0:
            reduction_factor = 1 - (abs(self.current_streak) * 0.2)
            risk_amount *= max(0.5, reduction_factor)
        
        if self.current_streak > 0:
            increase_factor = 1 + (self.current_streak * 0.1)
            risk_amount *= min(1.5, increase_factor)
        
        min_amount = self.config.get('min_trade_amount', MIN_TRADE_AMOUNT_NGN)
        risk_amount = max(min_amount, risk_amount)
        risk_amount = round(risk_amount / 100) * 100
        
        return risk_amount
    
    def reset_daily_stats(self):
        """Reset daily statistics"""
        self.daily_trades = []
        self.daily_pnl = 0
    
    def get_stats(self) -> dict:
        """Get trading statistics"""
        win_rate = (self.winning_trades / self.total_trades * 100) if self.total_trades > 0 else 0
        
        return {
            'total_trades': self.total_trades,
            'winning_trades': self.winning_trades,
            'losing_trades': self.losing_trades,
            'win_rate': round(win_rate, 2),
            'current_streak': self.current_streak,
            'daily_trades': len(self.daily_trades),
            'daily_pnl': round(self.daily_pnl, 2),
            'max_drawdown': round(self.max_drawdown, 2)
        }

# ================== MARKET SESSIONS ==================
class MarketSession:
    """Market session detector for forex pairs"""
    
    OTC_PAIRS = [
        "EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "AUDUSD_otc",
        "USDCAD_otc", "NZDUSD_otc", "USDCHF_otc", "EURGBP_otc",
        "EURJPY_otc", "GBPJPY_otc", "BTCUSD_otc", "ETHUSD_otc"
    ]
    
    SESSIONS = {
        'SYDNEY': {'start': 22, 'end': 7, 'pairs': ['AUDUSD', 'NZDUSD', 'AUDNZD']},
        'TOKYO': {'start': 0, 'end': 9, 'pairs': ['USDJPY', 'EURJPY', 'GBPJPY', 'AUDJPY']},
        'LONDON': {'start': 8, 'end': 17, 'pairs': ['EURUSD', 'GBPUSD', 'EURGBP', 'EURJPY']},
        'NEW_YORK': {'start': 13, 'end': 22, 'pairs': ['EURUSD', 'GBPUSD', 'USDCAD', 'USDJPY']}
    }
    
    @staticmethod
    def is_otc_pair(symbol: str) -> bool:
        return symbol in MarketSession.OTC_PAIRS or '_otc' in symbol.lower()
    
    @staticmethod
    def is_weekend(utc_dt: datetime) -> bool:
        """Check if it's currently a weekend (Friday 21:00 UTC to Sunday 22:00 UTC)"""
        weekday = utc_dt.weekday()  # 4=Friday, 5=Saturday, 6=Sunday
        hour = utc_dt.hour
        
        if weekday == 4 and hour >= 21:  # Friday night
            return True
        if weekday == 5:  # Saturday
            return True
        if weekday == 6 and hour < 22:  # Sunday morning/afternoon
            return True
        return False

    @staticmethod
    def get_active_session(utc_dt: datetime) -> Optional[str]:
        if MarketSession.is_weekend(utc_dt):
            return None
            
        utc_hour = utc_dt.hour
        for session, times in MarketSession.SESSIONS.items():
            start, end = times['start'], times['end']
            if start > end:
                if utc_hour >= start or utc_hour < end:
                    return session
            else:
                if start <= utc_hour < end:
                    return session
        return None
    
    @staticmethod
    def is_pair_active(symbol: str) -> tuple[bool, str]:
        if MarketSession.is_otc_pair(symbol):
            return True, "OTC (24/7)"
        
        current_utc = datetime.now(timezone.utc)
        session = MarketSession.get_active_session(current_utc)
        if not session:
            return False, "Market Closed"
        
        session_pairs = MarketSession.SESSIONS[session]['pairs']
        base_symbol = symbol.replace('_otc', '').upper()
        
        for session_pair in session_pairs:
            if session_pair in base_symbol:
                return True, session
        
        return True, session
    
    @staticmethod
    def get_currently_tradable_symbols(all_symbols: List[str]) -> List[str]:
        current_utc = datetime.now(timezone.utc)
        session = MarketSession.get_active_session(current_utc)
        
        if session:
            # Main market is open - filter session pairs or just return all non-OTC if preferred
            # Recommending all non-OTC during week for better selection
            return [s for s in all_symbols if not MarketSession.is_otc_pair(s)]
        else:
            # Weekend or after-hours - return only OTC
            return [s for s in all_symbols if MarketSession.is_otc_pair(s)]

# ================== CONFIG ==================
# ⚠️ SET YOUR QUOTEX CREDENTIALS HERE ⚠️
QUOTEX_EMAIL = os.getenv("EMAIL", "your_email@example.com")
QUOTEX_PASSWORD = os.getenv("PASSWORD", "your_password")

TIMEFRAME = 60  # 60 seconds = 1 minute

# Currency Configuration (Nigerian Naira)
CURRENCY = "NGN"
USD_TO_NGN = 1500
MIN_TRADE_AMOUNT_USD = 1
MIN_TRADE_AMOUNT_NGN = MIN_TRADE_AMOUNT_USD * USD_TO_NGN

# Trading pairs
SYMBOLS = [
    # OTC pairs (24/7 trading)
    "EURUSD_otc",
    "GBPUSD_otc",
    "USDJPY_otc",
    "AUDUSD_otc",
    "USDCAD_otc",
    "NZDUSD_otc",
    "USDCHF_otc",
    "EURGBP_otc",
    "BTCUSD_otc",
    "ETHUSD_otc",
    # Regular pairs (session-based)
    "EURUSD",
    "GBPUSD", 
    "USDJPY",
    "AUDUSD",
    "USDCAD",
    "NZDUSD",
    "USDCHF",
]

# Risk Management Configuration
RISK_CONFIG = {
    'max_daily_loss_percent': 10,
    'max_trades_per_day': 25,
    'max_consecutive_losses': 3,
    'risk_per_trade_percent': 2,
    'max_risk_per_day_percent': 10,
    'min_trade_amount': MIN_TRADE_AMOUNT_NGN,
}

CANDLE_COUNT = 200
MIN_SCORE_TO_TRADE = 8.5
SIGNAL_COOLDOWN = 300
EXPIRY_SECONDS = 60
MIN_INDICATORS_PASS = 4
MAX_CONCURRENT_REQUESTS = 2
REQUEST_DELAY = 0.5

PATTERN_STRENGTH = {
    5: 2.3
}

last_signal_time = {}
last_analyzed = {}
working_symbols = set()
failed_symbols = set()

# Initialize Quotex client and risk manager
quotex_client = QuotexClient(QUOTEX_EMAIL, QUOTEX_PASSWORD)
risk_manager = None

# ================== 5 ELITE INDICATOR FILTERS ==================

def get_bollinger_bands(close, period=20, std_dev=2):
    """Bollinger Bands"""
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
    """SuperTrend"""
    h = np.array(high)
    l = np.array(low)
    c = np.array(close)
    tr = np.maximum.reduce([h - l, np.abs(h - np.roll(c, 1)), np.abs(l - np.roll(c, 1))])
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
    """Ichimoku Cloud"""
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
    """MFI"""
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
    tr = np.maximum.reduce([h - l, np.abs(h - np.roll(c, 1)), np.abs(l - np.roll(c, 1))])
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


# ================== PATTERNS ==================
def p5(c, col, h, l, o, k, d):
    """P5 Pattern - Stack continuation after pullback"""
    if len(col) < 7: return None
    greens = np.sum(col[-7:] == 'green')
    reds = np.sum(col[-7:] == 'red')
    if greens >= 5 and col[-1] == 'green' and min(l[-greens:]) > min(l[-greens-3:-greens]):
        return "BUY P5", 5.3
    if reds >= 5 and col[-1] == 'red' and max(h[-reds:]) < max(h[-reds-3:-reds]):
        return "SELL P5", 5.3
    return None


def bullish_engulfing(c, col, h, l, o, k, d):
    """Bullish Engulfing - Strong reversal pattern"""
    if len(col) < 6: return None
    recent_reds = np.sum(col[-6:-1] == 'red')
    if recent_reds < 3:
        return None
    if col[-1] != 'green' or col[-2] != 'red':
        return None
    prev_body = abs(c[-2] - o[-2])
    curr_body = abs(c[-1] - o[-1])
    if curr_body < prev_body * 1.5:
        return None
    if o[-1] <= min(o[-2], c[-2]) and c[-1] >= max(o[-2], c[-2]):
        prev_range = h[-2] - l[-2]
        curr_range = h[-1] - l[-1]
        if curr_range > prev_range * 1.2:
            if k < 30 or d < 30:
                return "BUY ENGULFING", 6.8
            return "BUY ENGULFING", 5.5
    return None


def bearish_engulfing(c, col, h, l, o, k, d):
    """Bearish Engulfing - Strong reversal pattern"""
    if len(col) < 6: return None
    recent_greens = np.sum(col[-6:-1] == 'green')
    if recent_greens < 3:
        return None
    if col[-1] != 'red' or col[-2] != 'green':
        return None
    prev_body = abs(c[-2] - o[-2])
    curr_body = abs(c[-1] - o[-1])
    if curr_body < prev_body * 1.5:
        return None
    if o[-1] >= max(o[-2], c[-2]) and c[-1] <= min(o[-2], c[-2]):
        prev_range = h[-2] - l[-2]
        curr_range = h[-1] - l[-1]
        if curr_range > prev_range * 1.2:
            if k > 70 or d > 70:
                return "SELL ENGULFING", 6.8
            return "SELL ENGULFING", 5.5
    return None


def morning_star(c, col, h, l, o, k, d):
    """Morning Star - Powerful 3-candle bullish reversal"""
    if len(col) < 8: return None
    recent_reds = np.sum(col[-8:-3] == 'red')
    if recent_reds < 3:
        return None
    c1_body = abs(c[-3] - o[-3])
    c1_range = h[-3] - l[-3]
    if col[-3] != 'red' or c1_body < c1_range * 0.6:
        return None
    c2_body = abs(c[-2] - o[-2])
    c2_range = h[-2] - l[-2]
    if c2_body > c1_body * 0.4:
        return None
    if min(c[-2], o[-2]) > c[-3]:
        return None
    c3_body = abs(c[-1] - o[-1])
    c3_range = h[-1] - l[-1]
    if col[-1] != 'green' or c3_body < c3_range * 0.6:
        return None
    c1_midpoint = (o[-3] + c[-3]) / 2
    if c[-1] > c1_midpoint:
        if c[-1] > h[-2]:
            if k < 30 and k > d:
                return "BUY MORNING_STAR", 7.2
            return "BUY MORNING_STAR", 6.0
    return None


def evening_star(c, col, h, l, o, k, d):
    """Evening Star - Powerful 3-candle bearish reversal"""
    if len(col) < 8: return None
    recent_greens = np.sum(col[-8:-3] == 'green')
    if recent_greens < 3:
        return None
    c1_body = abs(c[-3] - o[-3])
    c1_range = h[-3] - l[-3]
    if col[-3] != 'green' or c1_body < c1_range * 0.6:
        return None
    c2_body = abs(c[-2] - o[-2])
    c2_range = h[-2] - l[-2]
    if c2_body > c1_body * 0.4:
        return None
    if max(c[-2], o[-2]) < c[-3]:
        return None
    c3_body = abs(c[-1] - o[-1])
    c3_range = h[-1] - l[-1]
    if col[-1] != 'red' or c3_body < c3_range * 0.6:
        return None
    c1_midpoint = (o[-3] + c[-3]) / 2
    if c[-1] < c1_midpoint:
        if c[-1] < l[-2]:
            if k > 70 and k < d:
                return "SELL EVENING_STAR", 7.2
            return "SELL EVENING_STAR", 6.0
    return None


def three_white_soldiers(c, col, h, l, o, k, d):
    """Three White Soldiers - Very strong bullish continuation"""
    if len(col) < 6: return None
    if not all(col[-3:] == 'green'):
        return None
    for i in range(-3, 0):
        body = abs(c[i] - o[i])
        candle_range = h[i] - l[i]
        upper_wick = h[i] - max(o[i], c[i])
        if body < candle_range * 0.6:
            return None
        if upper_wick > body * 0.3:
            return None
        if i > -3:
            prev_open = o[i-1]
            prev_close = c[i-1]
            if o[i] < min(prev_open, prev_close) or o[i] > max(prev_open, prev_close):
                return None
    if not (c[-3] < c[-2] < c[-1]):
        return None
    bodies = [abs(c[i] - o[i]) for i in range(-3, 0)]
    avg_body = np.mean(bodies)
    if min(bodies) < avg_body * 0.6:
        return None
    prev_high = max(h[-10:-3])
    if c[-1] > prev_high:
        if k > 50:
            return "BUY THREE_SOLDIERS", 7.5
        return "BUY THREE_SOLDIERS", 6.5
    return "BUY THREE_SOLDIERS", 5.8


def three_black_crows(c, col, h, l, o, k, d):
    """Three Black Crows - Very strong bearish continuation"""
    if len(col) < 6: return None
    if not all(col[-3:] == 'red'):
        return None
    for i in range(-3, 0):
        body = abs(c[i] - o[i])
        candle_range = h[i] - l[i]
        lower_wick = min(o[i], c[i]) - l[i]
        if body < candle_range * 0.6:
            return None
        if lower_wick > body * 0.3:
            return None
        if i > -3:
            prev_open = o[i-1]
            prev_close = c[i-1]
            if o[i] < min(prev_open, prev_close) or o[i] > max(prev_open, prev_close):
                return None
    if not (c[-3] > c[-2] > c[-1]):
        return None
    bodies = [abs(c[i] - o[i]) for i in range(-3, 0)]
    avg_body = np.mean(bodies)
    if min(bodies) < avg_body * 0.6:
        return None
    prev_low = min(l[-10:-3])
    if c[-1] < prev_low:
        if k < 50:
            return "SELL THREE_CROWS", 7.5
        return "SELL THREE_CROWS", 6.5
    return "SELL THREE_CROWS", 5.8


pattern_checks = [
    p5,
    bullish_engulfing,
    bearish_engulfing,
    morning_star,
    evening_star,
    three_white_soldiers,
    three_black_crows
]


# ================== CANDLE FETCH ==================
async def get_candles(symbol):
    """Fetch candles with error handling"""
    if symbol in failed_symbols:
        return None
    
    try:
        candles = await quotex_client.get_candles(symbol, TIMEFRAME, CANDLE_COUNT)
        
        if not candles or len(candles) < 50:
            if candles is not None and len(candles) == 0:
                failed_symbols.add(symbol)
                print(f"[SKIP] {symbol} - No data available")
            return None
        
        if symbol not in working_symbols:
            working_symbols.add(symbol)
            is_active, session = MarketSession.is_pair_active(symbol)
            print(f"[SUCCESS] {symbol} - {len(candles)} candles | Session: {session} ✓")
        
        candles = candles[-CANDLE_COUNT:]
        df = pd.DataFrame(candles)
        
        required_cols = ['open', 'high', 'low', 'close']
        for col in required_cols:
            if col not in df.columns:
                print(f"[ERROR] Missing column {col} for {symbol}")
                failed_symbols.add(symbol)
                return None
        
        for col in required_cols:
            df[col] = pd.to_numeric(df[col], errors='coerce')
        
        if df[required_cols].isna().any().any():
            print(f"[ERROR] NaN values in {symbol} data")
            failed_symbols.add(symbol)
            return None
        
        if 'time' in df.columns:
            df['time'] = pd.to_datetime(df['time'], unit='s')
        elif 'timestamp' in df.columns:
            df['time'] = pd.to_datetime(df['timestamp'], unit='s')
        else:
            df['time'] = pd.date_range(end=datetime.now(), periods=len(df), freq='1min')
        
        df['color'] = np.where(df['close'] > df['open'], 'green', 'red')
        return df
        
    except Exception as e:
        if str(e):
            print(f"[ERROR] {symbol}: {e}")
        failed_symbols.add(symbol)
        return None


# ================== MAIN LOOP ==================
async def main():
    global risk_manager
    
    print("=" * 70)
    print("BUFFALO PRO v5.2 - DIRECT PYQUOTEX INTEGRATION")
    print("P5 PATTERN + 5 INDICATORS + RISK MANAGEMENT + SESSION DETECTION")
    print("=" * 70)
    print(f"[CURRENCY] {CURRENCY} (1 USD = ₦{USD_TO_NGN:,})")
    print(f"[TRADE] Min Amount: ₦{MIN_TRADE_AMOUNT_NGN:,} (${MIN_TRADE_AMOUNT_USD})")
    print(f"[TRADE] Expiry: {EXPIRY_SECONDS}s | Timeframe: {TIMEFRAME}s")
    print("=" * 70)
    
    # Connect to Quotex
    print("\n[CONNECT] Connecting to Quotex...")
    connected = await quotex_client.connect()
    if not connected:
        print("[ERROR] Failed to connect to Quotex")
        print("   Check your email and password in the CONFIG section")
        return
    
    # Get balance
    balance = await quotex_client.get_balance()
    if balance is None:
        print("[ERROR] Failed to get balance")
        return
    
    print(f"[SUCCESS] Connected! Balance: ₦{balance:,.2f} (${balance/USD_TO_NGN:,.2f})")
    
    # Initialize risk manager
    risk_manager = RiskManager(balance, RISK_CONFIG)
    print("\n[RISK] Risk Management Initialized")
    print(f"   ├─ Max Daily Loss: {RISK_CONFIG['max_daily_loss_percent']}% (₦{balance * RISK_CONFIG['max_daily_loss_percent'] / 100:,.2f})")
    print(f"   ├─ Max Trades/Day: {RISK_CONFIG['max_trades_per_day']}")
    print(f"   ├─ Risk/Trade: {RISK_CONFIG['risk_per_trade_percent']}% (₦{balance * RISK_CONFIG['risk_per_trade_percent'] / 100:,.2f})")
    print(f"   ├─ Min Trade Amount: ₦{MIN_TRADE_AMOUNT_NGN:,}")
    print(f"   └─ Max Consecutive Losses: {RISK_CONFIG['max_consecutive_losses']}")
    
    # Test symbols
    print(f"\n[DISCOVERY] Testing {len(SYMBOLS)} symbols...")
    print("=" * 70)
    
    for symbol in SYMBOLS:
        df = await get_candles(symbol)
        await asyncio.sleep(REQUEST_DELAY)
    
    print("=" * 70)
    if working_symbols:
        print(f"[READY] Found {len(working_symbols)} working symbols")
        
        otc_pairs = [s for s in working_symbols if MarketSession.is_otc_pair(s)]
        regular_pairs = [s for s in working_symbols if not MarketSession.is_otc_pair(s)]
        
        if otc_pairs:
            print(f"\n[OTC] {len(otc_pairs)} pairs (24/7 trading):")
            for sym in sorted(otc_pairs):
                print(f"   ✓ {sym}")
        
        if regular_pairs:
            print(f"\n[SESSION] {len(regular_pairs)} pairs (session-based):")
            current_session = MarketSession.get_active_session(datetime.now(timezone.utc))
            active_count = 0
            closed_count = 0
            for sym in sorted(regular_pairs):
                is_active, session = MarketSession.is_pair_active(sym)
                if is_active:
                    print(f"   ✓ ACTIVE ({session}) - {sym}")
                    active_count += 1
                else:
                    closed_count += 1
            
            if closed_count > 0:
                print(f"   └─ {closed_count} pairs currently closed")
    else:
        print("[ERROR] No working symbols found!")
        return
    
    if failed_symbols:
        print(f"\n[SKIP] {len(failed_symbols)} symbols unavailable")
    print("=" * 70)
    
    # Filter active symbols
    current_session = MarketSession.get_active_session(datetime.now(timezone.utc))
    
    if current_session:
        active_symbols = [s for s in working_symbols if not MarketSession.is_otc_pair(s) and MarketSession.is_pair_active(s)[0]]
        print(f"\n[MODE] REAL MARKET - Session {current_session} is active")
        print(f"       Using {len(active_symbols)} real market pairs")
    else:
        active_symbols = [s for s in working_symbols if MarketSession.is_otc_pair(s)]
        print(f"\n[MODE] OTC ONLY - No trading session active")
        print(f"       Using {len(active_symbols)} OTC pairs (24/7)")
    
    all_working_symbols = list(working_symbols)
    
    if not active_symbols:
        print("\n[WARNING] No pairs available in current mode!")
        active_symbols = list(working_symbols)
    
    print(f"\n[ACTIVE] Currently trading: {', '.join(sorted(active_symbols)[:5])}{'...' if len(active_symbols) > 5 else ''}")
    print("=" * 70)
    print("\n[START] Starting trading bot...\n")

    scan_count = 0
    last_daily_reset = datetime.now(timezone.utc).date()
    last_session_check = datetime.now(timezone.utc).hour
    current_mode = "REAL" if current_session else "OTC"

    dashboard.update_status(
        running=True,
        mode=current_mode,
        active_pairs=len(active_symbols),
        current_streak=0
    )
    
    try:
        while True:
            try:
                await check_trade_results()
                
                start = time.time()
                current_utc = datetime.now(timezone.utc)
                current_hour = current_utc.hour
                
                # Check for mode switch
                if current_hour != last_session_check:
                    last_session_check = current_hour
                    new_session = MarketSession.get_active_session(current_utc)
                    new_mode = "REAL" if new_session else "OTC"
                    
                    if new_mode != current_mode:
                        current_mode = new_mode
                        
                        if new_mode == "REAL":
                            active_symbols = [s for s in all_working_symbols 
                                            if not MarketSession.is_otc_pair(s) and MarketSession.is_pair_active(s)[0]]
                            print(f"\n{'='*70}")
                            print(f"[MODE SWITCH] REAL MARKET - {new_session} session opened")
                            print(f"              Switching to {len(active_symbols)} real market pairs")
                            print(f"{'='*70}\n")
                        else:
                            active_symbols = [s for s in all_working_symbols if MarketSession.is_otc_pair(s)]
                            print(f"\n{'='*70}")
                            print(f"[MODE SWITCH] OTC ONLY - Trading session closed")
                            print(f"              Switching to {len(active_symbols)} OTC pairs (24/7)")
                            print(f"{'='*70}\n")
                    elif new_mode == "REAL":
                        active_symbols = [s for s in all_working_symbols 
                                        if not MarketSession.is_otc_pair(s) and MarketSession.is_pair_active(s)[0]]
                        if new_session:
                            print(f"\n[SESSION UPDATE] Now in {new_session} session | Trading {len(active_symbols)} pairs\n")
                
                # Reset daily stats at midnight
                if current_utc.date() != last_daily_reset:
                    risk_manager.reset_daily_stats()
                    last_daily_reset = current_utc.date()
                    print(f"\n[RESET] Daily statistics reset for {current_utc.date()}\n")
                
                # Check if trading is allowed
                can_trade, reason = risk_manager.can_trade()
                
                best_global = None
                scan_count += 1

                tradeable_symbols = active_symbols
                
                if not tradeable_symbols:
                    if scan_count % 5 == 0:
                        dashboard.update_status(
                            running=True,
                            mode=current_mode,
                            active_pairs=len(tradeable_symbols),
                            current_streak=risk_manager.current_streak
                        )
                        print(f"[WAITING] No pairs available. Checking for session changes...")
                    await asyncio.sleep(60)
                    continue

                # Fetch candles
                dfs = []
                for symbol in tradeable_symbols:
                    df = await get_candles(symbol)
                    dfs.append(df)
                    if len(tradeable_symbols) > 1:
                        await asyncio.sleep(REQUEST_DELAY)

                analyzed_this_scan = 0

                for symbol, df in zip(tradeable_symbols, dfs):
                    if df is None or len(df) < 200:
                        continue

                    current_min = df.iloc[-1]['time'].replace(second=0, microsecond=0)
                    if symbol in last_analyzed and last_analyzed[symbol] >= current_min:
                        continue

                    # Calculate indicators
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
                        else:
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

                # Periodic status
                if scan_count % 5 == 0:
                    current_time = current_utc.strftime('%H:%M:%S')
                    balance = await quotex_client.get_balance()
                    if balance:
                        risk_manager.update_balance(balance)
                    
                    stats = risk_manager.get_stats()
                    session = MarketSession.get_active_session(current_utc)
                    
                    if current_mode == "REAL":
                        mode_info = f"REAL MARKET ({session})"
                    else:
                        mode_info = "OTC (24/7)"
                    
                    print(f"[SCAN] #{scan_count} | Mode: {mode_info} | Pairs: {len(tradeable_symbols)} | "
                          f"Bal: ₦{balance:,.2f} | "
                          f"W/L: {stats['winning_trades']}/{stats['losing_trades']} | "
                          f"WR: {stats['win_rate']}% | {current_time}")

                # Execute trade
                if best_global and can_trade:
                    symbol = best_global['symbol']
                    
                    if symbol not in tradeable_symbols:
                        print(f"[SKIP] {symbol} - Not in current trading mode")
                        continue
                    
                    is_active, session = MarketSession.is_pair_active(symbol)
                    if not is_active and not MarketSession.is_otc_pair(symbol):
                        print(f"[SKIP] {symbol} - Market closed")
                        continue
                    
                    if (time.time() - last_signal_time.get(symbol, 0)) > SIGNAL_COOLDOWN:
                        direction = "call" if "BUY" in best_global['signal'] else "put"
                        
                        trade_amount = risk_manager.calculate_position_size()
                        
                        if trade_amount < MIN_TRADE_AMOUNT_NGN:
                            print(f"[WARNING] Calculated amount ₦{trade_amount:,.2f} below minimum")
                            trade_amount = MIN_TRADE_AMOUNT_NGN
                        
                        pair_type = "OTC (24/7)" if MarketSession.is_otc_pair(symbol) else f"REAL ({session})"

                        print(f"""
{'='*70}
[SIGNAL] TRADE OPPORTUNITY FOUND
{'='*70}
Symbol: {symbol} | Type: {pair_type}
Direction: {direction.upper()}
Score: {best_global['score']}/10.0
Pattern: {best_global['signal']}
Indicators Passed: {best_global['indicators_passed']}/5

[POSITION SIZING]
   |- Risk-Adjusted: ₦{trade_amount:,.2f} (${trade_amount/USD_TO_NGN:.2f})
   |- Risk %: {RISK_CONFIG['risk_per_trade_percent']}%
   |- Streak: {risk_manager.current_streak}

[FILTERS]
   |- Trend: {best_global['trend']} | ADX: {best_global['adx']}
   |- SuperTrend: {best_global['st_trend']}
   |- Ichimoku: {best_global['cloud']}
   |- BB Position: {best_global['bb_pos']}
   |- Volume: {best_global['vol_ratio']}x
   |- MFI: {best_global['mfi']}

[RISK STATUS]
   |- Daily Trades: {len(risk_manager.daily_trades)}/{RISK_CONFIG['max_trades_per_day']}
   |- Daily P&L: ₦{risk_manager.daily_pnl:,.2f}
   |- Win Rate: {stats['win_rate']}%

Time: {current_utc.strftime('%H:%M:%S UTC')}
{'='*70}
                        """)

                        success, result = await quotex_client.execute_trade(
                            symbol,
                            trade_amount,
                            direction,
                            EXPIRY_SECONDS
                        )
                        
                        if success:
                            trade_id = result.get('id')
                            print(f"[SUCCESS] Trade executed | ID: {trade_id} | ₦{trade_amount:,.2f}")
                            
                            trade_data = {
                                'id': trade_id,
                                'time': current_utc.strftime('%Y-%m-%d %H:%M:%S'),
                                'symbol': symbol,
                                'direction': direction,
                                'amount': trade_amount,
                                'pattern': best_global['signal'],
                                'score': best_global['score'],
                                'result': 'pending',
                                'pnl': 0,
                                'balance_after': balance
                            }
                            dashboard.log_trade(trade_data)
                            pending_trades[trade_id] = trade_data
                        else:
                            error_msg = result.get('message', 'Unknown error')
                            if error_msg == 'min_amount':
                                print(f"[FAILED] Trade rejected - Amount ₦{trade_amount:,.2f} below platform minimum")
                                print(f"        Try increasing your balance or adjusting MIN_TRADE_AMOUNT_NGN")
                            else:
                                print(f"[FAILED] Trade failed | {result}")
                        
                        last_signal_time[symbol] = time.time()
                        print()

                elif best_global and not can_trade:
                    print(f"\n[BLOCKED] Trade opportunity found but trading blocked: {reason}\n")
                    stats = risk_manager.get_stats()
                    print(f"   Daily Trades: {stats['daily_trades']}/{RISK_CONFIG['max_trades_per_day']}")
                    print(f"   Daily P&L: ₦{stats['daily_pnl']:,.2f}")
                    print(f"   Current Streak: {stats['current_streak']}")
                    print(f"   Win Rate: {stats['win_rate']}%\n")

                elapsed = time.time() - start
                scan_interval = max(3, len(tradeable_symbols) * REQUEST_DELAY + 1)
                await asyncio.sleep(max(0.5, scan_interval - elapsed))

            except Exception as e:
                print(f"[ERROR] {e}")
                await asyncio.sleep(10)

    except KeyboardInterrupt:
        print("\n\n[STOP] Bot stopped by user")
        
        # Print final statistics
        stats = risk_manager.get_stats()
        balance = await quotex_client.get_balance()
        
        print("\n" + "="*70)
        print("FINAL STATISTICS")
        print("="*70)
        print(f"Initial Balance: ₦{risk_manager.initial_balance:,.2f} (${risk_manager.initial_balance/USD_TO_NGN:,.2f})")
        if balance:
            pnl = balance - risk_manager.initial_balance
            pnl_percent = (pnl / risk_manager.initial_balance) * 100
            print(f"Final Balance: ₦{balance:,.2f} (${balance/USD_TO_NGN:,.2f})")
            print(f"Total P&L: ₦{pnl:,.2f} ({pnl_percent:+.2f}%)")
        else:
            print("Final Balance: N/A")
        print(f"\nTotal Trades: {stats['total_trades']}")
        print(f"Winning Trades: {stats['winning_trades']}")
        print(f"Losing Trades: {stats['losing_trades']}")
        print(f"Win Rate: {stats['win_rate']}%")
        print(f"Max Drawdown: {stats['max_drawdown']}%")
        print(f"Current Streak: {stats['current_streak']}")
        print("="*70)
        
    finally:
        await quotex_client.close()
        print("[CLOSE] Connection closed")


if __name__ == '__main__':
    asyncio.run(main())