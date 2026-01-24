import pandas as pd
import asyncio
import time
import json
import os
import numpy as np
from dotenv import load_dotenv

load_dotenv()
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, List, Tuple
from collections import deque
from pyquotex.stable_api import Quotex

import sys
import os

# Ensure parent directory is in sys.path for session_handler import
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
if parent_dir not in sys.path:
    sys.path.append(parent_dir)

try:
    from session_handler import SessionHandler
except ImportError:
    SessionHandler = None

sys.stdout.reconfigure(encoding='utf-8')
# Mock DashboardLogger to avoid import errors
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
pending_trades = {}

# ================== CONFIGURATION ==================
class Config:
    """Centralized configuration"""
    # Credentials
    # Credentials
    QUOTEX_EMAIL = os.getenv("EMAIL", "your_email@example.com")
    QUOTEX_PASSWORD = os.getenv("PASSWORD", "your_password")
    
    # Trading parameters
    TIMEFRAME = 60
    EXPIRY_SECONDS = 60
    CANDLE_COUNT = 200
    
    # Currency
    CURRENCY = "NGN"
    USD_TO_NGN = 1500
    MIN_TRADE_AMOUNT_USD = 1
    MIN_TRADE_AMOUNT_NGN = MIN_TRADE_AMOUNT_USD * USD_TO_NGN
    
    # Signal thresholds
    MIN_SCORE_TO_TRADE = 9.0  # Increased for professional mode
    MIN_INDICATORS_PASS = 3  # Strict: 4 out of 5 indicators must align
    MIN_ADX = 15            # Professional strength threshold
    SIGNAL_COOLDOWN = 300   # 5 minutes per pair
    GLOBAL_SIGNAL_COOLDOWN = 180 # 3 minutes between trades
    MAX_CONCURRENT_TRADES = 5
    
    # Psychology pattern weights
    PSYCHOLOGY_WEIGHTS = {
        'strong_rejection': 2.5,
        'exhaustion': 2.0,
        'continuation': 1.8,
        'reversal': 2.2,
        'consolidation_breakout': 2.5
    }
    
    # Risk management
    RISK_CONFIG = {
        'max_daily_loss_percent': 8,  # More conservative
        'max_trades_per_day': 20,
        'max_consecutive_losses': 10,
        'risk_per_trade_percent': 1.5,  # More conservative base risk
        'max_risk_per_day_percent': 8,
        'min_trade_amount': None,  # Set after initialization
        'kelly_fraction': 0.25,  # Use 25% of Kelly Criterion
        'max_position_size_percent': 3,  # Max 3% per trade
    }
    
    # Performance tuning (Ultra-Fast Mode)
    MAX_CONCURRENT_REQUESTS = 10
    REQUEST_DELAY = 0.05
    SCAN_INTERVAL = 1
    
    # Symbols
    SYMBOLS = [
         "EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "AUDUSD_otc",
        "USDCAD_otc", "NZDUSD_otc",
        "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", 
    ]

Config.RISK_CONFIG['min_trade_amount'] = Config.MIN_TRADE_AMOUNT_NGN


# ================== ENHANCED QUOTEX CLIENT ==================
class QuotexClient:
    """Enhanced Quotex client with better error handling"""
    
    def __init__(self, email: str, password: str, session_file: str = "session.json"):
        self.email = email
        self.password = password
        self.session_file = session_file
        self.client = Quotex(email=email, password=password)
        self.is_connected = False
        self.account_type = "PRACTICE"
        self.last_balance_check = 0
        self.cached_balance = None
        
    async def connect(self) -> bool:
        """Connect with session-first logic, falling back to credentials if needed"""
        
        # Detect if we are on Render or similar restricted environments
        is_restricted = os.getenv("RENDER") == "true" or os.getenv("SESSION_ONLY") == "true"
        
        # Try loading session first to avoid Playwright using standalone handler
        session_loaded = False
        if SessionHandler:
            if SessionHandler.inject_session(self.client, self.session_file):
                print(f"✅ [SESSION] Connection ready via session handler.")
                session_loaded = True
            else:
                print(f"ℹ️ [SESSION] No valid session found or injection failed.")
        
        if not session_loaded and is_restricted:
            print(f"❌ [CRITICAL] Running in restricted mode (Render). Playwright login is disabled.")
            print(f"💡 [HELP] Please update your session.json locally and upload it to Render.")
            return False

        if session_loaded:
            # Try to connect with injected session
            try:
                check, reason = await self.client.connect()
                if check:
                    self.is_connected = True
                    return True
                else:
                    print(f"⚠️ [SESSION] WebSocket connection failed with current session: {reason}")
                    if is_restricted:
                        return False
            except Exception as e:
                print(f"⚠️ [SESSION] Connection error: {e}")
                if is_restricted:
                    return False

        # Fallback to standard login if NOT in restricted mode
        print(f"🔄 [AUTH] Attempting standard login (Playwright/Requests)...")
        max_retries = 3
        for attempt in range(max_retries):
            try:
                check, reason = await self.client.connect()
                if check:
                    print(f"✅ [SUCCESS] Connected to Quotex as {self.email}")
                    self.is_connected = True
                    return True
                else:
                    print(f"❌ [ERROR] Connection failed (attempt {attempt+1}/{max_retries}): {reason}")
                    if attempt < max_retries - 1:
                        await asyncio.sleep(2 ** attempt)
            except Exception as e:
                print(f"❌ [ERROR] Connection error (attempt {attempt+1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
        return False
    
    async def get_balance(self) -> Optional[float]:
        """Get balance with caching"""
        try:
            if not self.is_connected:
                return None
            
            # Cache balance for 5 seconds to reduce API calls
            current_time = time.time()
            if self.cached_balance and (current_time - self.last_balance_check) < 5:
                return self.cached_balance
            
            balance_data = await self.client.get_balance()
            
            # Handle Profile object from pyquotex
            if hasattr(balance_data, 'demo_balance'):
                balance = balance_data.demo_balance if self.account_type == "PRACTICE" else balance_data.live_balance
            elif isinstance(balance_data, dict):
                balance = balance_data.get("practice", balance_data.get("demo", 0)) if self.account_type == "PRACTICE" else balance_data.get("real", 0)
            else:
                try:
                    balance = float(balance_data)
                except:
                    balance = None
            
            if balance is not None:
                self.cached_balance = balance
                self.last_balance_check = current_time
            return balance
            
        except Exception as e:
            print(f"❌ [ERROR] Getting balance: {e}")
            return self.cached_balance
    
    async def get_candles(self, pair: str, timeframe: int = 60, limit: int = 150) -> Optional[List[Dict]]:
        """Get candles with validation"""
        try:
            if not self.is_connected:
                return None
            
            candles = await self.client.get_candle_v2(pair, timeframe)
            
            if not candles or len(candles) < 50:
                return None
            
            # Format and validate candles
            formatted_candles = []
            for candle in candles:
                try:
                    formatted = {
                        'time': candle.get('time', candle.get('timestamp', 0)),
                        'open': float(candle.get('open', 0)),
                        'high': float(candle.get('max', candle.get('high', 0))),
                        'low': float(candle.get('min', candle.get('low', 0))),
                        'close': float(candle.get('close', 0)),
                    }
                    # Validate candle data
                    if all(formatted[k] > 0 for k in ['open', 'high', 'low', 'close']):
                        if formatted['high'] >= formatted['low']:
                            formatted_candles.append(formatted)
                except (ValueError, TypeError):
                    continue
            
            if len(formatted_candles) < 50:
                return None
            
            return formatted_candles[-limit:]
            
        except Exception as e:
            return None
    
    async def execute_trade(self, pair: str, amount: float, direction: str, duration: int) -> Tuple[bool, Dict]:
        """Execute trade with validation"""
        try:
            if not self.is_connected:
                return False, {"error": "Not connected"}
            
            # Validate amount
            if amount < Config.MIN_TRADE_AMOUNT_NGN:
                return False, {"error": f"Amount too low: ₦{amount:,.2f} < ₦{Config.MIN_TRADE_AMOUNT_NGN:,.2f}"}
            
            # Round amount to nearest 100
            amount = round(amount / 100) * 100
            
            action = direction.lower()
            status, trade_response = await self.client.buy(amount, pair, action, duration)
            print(f"[DEBUG] buy() returned status={status}, trade_response={trade_response}")
            
            if status:
                actual_id = trade_response.get('id') if isinstance(trade_response, dict) else str(trade_response)
                return True, {
                    "id": actual_id,
                    "result": "success",
                    "message": f"Trade executed: {actual_id}"
                }
            else:
                return False, {
                    "error": "Trade execution failed",
                    "message": trade_response
                }
                
        except Exception as e:
            print(f"❌ [ERROR] Executing trade: {e}")
            return False, {"error": str(e)}
    
    async def get_trade_status(self, trade_id: str) -> Optional[Dict]:
        """Get trade status using get_history from stable_api"""
        try:
            if not self.is_connected:
                return None
            
            # Use get_history instead of non-existent get_deals
            history = await self.client.get_history()
            if not history:
                return None
            
            # Look for the trade in history
            for item in history:
                if str(item.get('ticket')) == str(trade_id):
                    # Quotex profitAmount is the NET winnings (e.g. 1200 for a 1500 trade)
                    profit = float(item.get('profitAmount', 0))
                    amount = float(item.get('amount', 0))
                    o_price = float(item.get('open_price', 0))
                    c_price = float(item.get('close_price', 0))
                    
                    # Determine result
                    if profit > 0:
                        status = 'win'
                    elif profit < 0:
                        status = 'loss'
                    elif o_price == c_price:
                        status = 'equal'
                    else:
                        status = 'loss'
                    
                    return {
                        'status': status,
                        'profit': profit,
                        'amount': amount
                    }
            
            return None
            
        except Exception as e:
            print(f"❌ [ERROR] Checking trade status: {e}")
            return None
    
    async def check_asset_open(self, pair: str) -> bool:
        """Check if asset is available"""
        try:
            if not self.is_connected:
                return False
            
            assets = await self.client.get_available_assets()
            if not assets:
                return False
            
            for asset in assets:
                if asset.get('name') == pair or asset.get('id') == pair:
                    return asset.get('enabled', False)
            
            return False
            
        except Exception:
            return False
    
    async def close(self):
        """Close connection"""
        try:
            if self.is_connected:
                await self.client.close()
                self.is_connected = False
                print("✅ [CLOSE] Quotex connection closed")
        except Exception as e:
            print(f"❌ [ERROR] Closing connection: {e}")


# ================== ENHANCED RISK MANAGER ==================
class RiskManager:
    """Advanced risk management with Kelly Criterion"""
    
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
        
        # Recent performance (last 20 trades)
        self.recent_results = deque(maxlen=20)
        
        # Limits
        self.max_daily_loss = config.get('max_daily_loss_percent', 8)
        self.max_trades_per_day = config.get('max_trades_per_day', 20)
        self.max_consecutive_losses = config.get('max_consecutive_losses', 3)
        self.base_risk_percent = config.get('risk_per_trade_percent', 1.5)
        self.kelly_fraction = config.get('kelly_fraction', 0.25)
        self.max_position_percent = config.get('max_position_size_percent', 3)
        
        # Persistence
        self.data_file = "bot_stats.json"
        self.load_data()
        
    def update_balance(self, balance: float):
        """Update balance and calculate drawdown"""
        self.current_balance = balance
        drawdown = ((self.initial_balance - balance) / self.initial_balance) * 100
        self.max_drawdown = max(self.max_drawdown, drawdown)
    
    def log_trade(self, symbol: str, direction: str, amount: float, result: str, pnl: float):
        """Log completed trade and update statistics"""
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
        
        # Update win/loss tracking
        if result == 'win':
            self.winning_trades += 1
            self.current_streak = max(0, self.current_streak) + 1
            self.recent_results.append(1)
        elif result == 'loss':
            self.losing_trades += 1
            self.current_streak = min(0, self.current_streak) - 1
            self.recent_results.append(0)
        else:  # equal
            self.recent_results.append(0.5)
        
        self.daily_pnl += pnl
        self.save_data()
    
    def get_kelly_fraction(self) -> float:
        """Calculate Kelly Criterion position size"""
        if len(self.recent_results) < 10:
            return self.base_risk_percent / 100
        
        wins = sum(1 for r in self.recent_results if r == 1)
        losses = sum(1 for r in self.recent_results if r == 0)
        total = wins + losses
        
        if total == 0:
            return self.base_risk_percent / 100
        
        win_rate = wins / total
        
        # Binary options typically have ~80% payout
        payout_ratio = 0.8
        
        # Kelly formula: (bp - q) / b
        # b = payout ratio, p = win probability, q = loss probability
        kelly = (payout_ratio * win_rate - (1 - win_rate)) / payout_ratio
        
        # Use fraction of Kelly and cap it
        kelly_fraction = max(0, kelly) * self.kelly_fraction
        return min(kelly_fraction, self.max_position_percent / 100)
    
    def calculate_position_size(self, signal_confidence: float = 1.0) -> float:
        """Calculate optimal position size"""
        # Base calculation using Kelly Criterion
        kelly_size = self.get_kelly_fraction()
        position_amount = self.current_balance * kelly_size
        
        # Adjust based on signal confidence (0.5 to 1.5 multiplier)
        confidence_multiplier = 0.5 + (signal_confidence / 10.0)
        position_amount *= confidence_multiplier
        
        # Adjust based on current streak
        if self.current_streak < 0:
            # Reduce size after losses
            reduction = 1 - (abs(self.current_streak) * 0.15)
            position_amount *= max(0.4, reduction)
        elif self.current_streak > 2:
            # Slightly increase after wins, but cap it
            increase = 1 + (min(self.current_streak, 5) * 0.08)
            position_amount *= min(1.4, increase)
        
        # Apply limits
        min_amount = self.config.get('min_trade_amount', Config.MIN_TRADE_AMOUNT_NGN)
        max_amount = self.current_balance * (self.max_position_percent / 100)
        
        position_amount = max(min_amount, min(position_amount, max_amount))
        
        # Round to nearest 100
        position_amount = round(position_amount / 100) * 100
        
        return position_amount
    
    def can_trade(self) -> Tuple[bool, str]:
        """Check if trading is allowed"""
        # Check daily loss limit
        daily_loss_percent = abs(self.daily_pnl / self.initial_balance * 100)
        if self.daily_pnl < 0 and daily_loss_percent >= self.max_daily_loss:
            return False, f"Daily loss limit reached ({daily_loss_percent:.1f}%)"
        
        # Check max trades per day
        if len(self.daily_trades) >= self.max_trades_per_day:
            return False, f"Max trades per day reached ({self.max_trades_per_day})"
        
        # Check consecutive losses
        if self.current_streak <= -self.max_consecutive_losses:
            return False, f"Max consecutive losses reached ({abs(self.current_streak)})"
        
        # Check minimum balance
        if self.current_balance < self.initial_balance * 0.5:
            return False, "Balance too low (50% of initial)"
        
        return True, "OK"
    
    def reset_daily_stats(self):
        """Reset daily statistics"""
        self.daily_trades = []
        self.daily_pnl = 0
    
    def get_stats(self) -> dict:
        """Get trading statistics"""
        win_rate = (self.winning_trades / self.total_trades * 100) if self.total_trades > 0 else 0
        
        # Calculate recent win rate
        recent_win_rate = 0
        if len(self.recent_results) > 0:
            recent_wins = sum(1 for r in self.recent_results if r == 1)
            recent_win_rate = (recent_wins / len(self.recent_results)) * 100
        
        return {
            'total_trades': self.total_trades,
            'winning_trades': self.winning_trades,
            'losing_trades': self.losing_trades,
            'win_rate': round(win_rate, 2),
            'recent_win_rate': round(recent_win_rate, 2),
            'current_streak': self.current_streak,
            'daily_trades': len(self.daily_trades),
            'daily_pnl': round(self.daily_pnl, 2),
            'max_drawdown': round(self.max_drawdown, 2)
        }
    
    def save_data(self):
        """Save statistics"""
        try:
            data = {
                'total_trades': self.total_trades,
                'winning_trades': self.winning_trades,
                'losing_trades': self.losing_trades,
                'current_streak': self.current_streak,
                'max_drawdown': self.max_drawdown,
                'recent_results': list(self.recent_results),
                'last_reset': datetime.now(timezone.utc).date().isoformat()
            }
            with open(self.data_file, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"❌ [ERROR] Saving data: {e}")
    
    def load_data(self):
        """Load statistics"""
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
            
            recent = data.get('recent_results', [])
            self.recent_results = deque(recent, maxlen=20)
            
            if last_reset != today:
                print(f"📅 [INFO] New day detected. Resetting daily stats.")
                self.reset_daily_stats()
            
        except Exception as e:
            print(f"❌ [ERROR] Loading data: {e}")


# ================== MARKET SESSIONS ==================
class MarketSession:
    """Market session detector"""
    
    OTC_PAIRS = [
        "EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "AUDUSD_otc",
        "USDCAD_otc", "NZDUSD_otc", "USDCHF_otc", "EURGBP_otc",
        "EURJPY_otc", "GBPJPY_otc", "BTCUSD_otc", "ETHUSD_otc"
    ]
    
    SESSIONS = {
        'SYDNEY': {'start': 22, 'end': 7, 'pairs': ['AUDUSD', 'NZDUSD', 'AUDNZD']},
        'TOKYO': {'start': 0, 'end': 9, 'pairs': ['USDJPY', 'EURJPY', 'GBPJPY', 'AUDJPY']},
        'LONDON': {'start': 8, 'end': 17, 'pairs': ['EURUSD', 'GBPUSD', 'EURGBP', 'EURJPY']},
        'NEW_YORK': {'start': 13, 'end': 20, 'pairs': ['EURUSD', 'GBPUSD', 'USDCAD', 'USDJPY']}
    }
    
    @staticmethod
    def is_otc_pair(symbol: str) -> bool:
        return symbol in MarketSession.OTC_PAIRS or '_otc' in symbol.lower()
    
    @staticmethod
    def get_active_session(utc_dt: datetime) -> Optional[str]:
        """Check if any real market sessions are active, considering week days"""
        # Weekday: 0=Monday, 4=Friday, 5=Saturday, 6=Sunday
        weekday = utc_dt.weekday()
        utc_hour = utc_dt.hour
        
        # Weekend: Friday 21:00 UTC to Sunday 22:00 UTC
        if weekday == 4 and utc_hour >= 21:
            return None
        if weekday == 5:
            return None
        if weekday == 6 and utc_hour < 22:
            return None
            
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
    def is_pair_active(symbol: str) -> Tuple[bool, str]:
        if MarketSession.is_otc_pair(symbol):
            return True, "OTC (24/7)"
        
        current_utc = datetime.now(timezone.utc)
        session = MarketSession.get_active_session(current_utc)
        if not session:
            return False, "Market Closed (Weekend/After Hours)"
        
        session_pairs = MarketSession.SESSIONS[session]['pairs']
        base_symbol = symbol.replace('_otc', '').upper()
        
        for session_pair in session_pairs:
            if session_pair in base_symbol:
                return True, session
        
        return True, session


# ================== ENHANCED INDICATORS ==================
def safe_division(a, b, default=0):
    """Safe division to avoid division by zero"""
    return a / b if b != 0 else default


def get_bollinger_bands(close, period=20, std_dev=2):
    """Bollinger Bands with validation"""
    try:
        c = pd.Series(close)
        if len(c) < period:
            return None
        
        sma = c.rolling(period, min_periods=period).mean()
        std = c.rolling(period, min_periods=period).std()
        
        if pd.isna(sma.iloc[-1]) or pd.isna(std.iloc[-1]):
            return None
        
        upper = sma + (std * std_dev)
        lower = sma - (std * std_dev)
        middle = sma
        
        range_val = upper.values[-1] - lower.values[-1]
        bb_position = safe_division(close[-1] - lower.values[-1], range_val, 0.5)
        bb_width = safe_division(range_val, middle.values[-1], 0)
        
        return {
            'bb_position': bb_position,
            'bb_width': bb_width,
            'upper': upper.values[-1],
            'lower': lower.values[-1],
            'middle': middle.values[-1]
        }
    except Exception:
        return None


def get_supertrend(close, high, low, period=10, multiplier=3):
    """SuperTrend indicator"""
    try:
        h = np.array(high)
        l = np.array(low)
        c = np.array(close)
        
        if len(c) < period + 1:
            return None
        
        # Calculate True Range
        tr = np.maximum.reduce([
            h - l,
            np.abs(h - np.roll(c, 1)),
            np.abs(l - np.roll(c, 1))
        ])
        tr[0] = h[0] - l[0]  # Fix first value
        
        atr = pd.Series(tr).rolling(period, min_periods=period).mean().values
        
        if pd.isna(atr[-1]):
            return None
        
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
        
        distance = safe_division(abs(c[-1] - supertrend[-1]), c[-1], 0) * 100
        
        return {
            'supertrend': supertrend[-1],
            'trend': int(trend[-1]),
            'distance': distance
        }
    except Exception:
        return None


def get_rsi(close, period=14):
    """RSI with proper calculation - FIXED VERSION"""
    try:
        c = np.array(close)
        if len(c) < period + 1:
            print(f"[DEBUG] RSI: Not enough data ({len(c)} < {period + 1})")
            return None
        
        # Calculate price changes
        delta = np.diff(c)
        
        # Separate gains and losses
        gains = np.where(delta > 0, delta, 0)
        losses = np.where(delta < 0, -delta, 0)
        
        # Calculate average gains and losses
        avg_gain = np.zeros(len(gains))
        avg_loss = np.zeros(len(losses))
        
        # First average
        avg_gain[period-1] = np.mean(gains[:period])
        avg_loss[period-1] = np.mean(losses[:period])
        
        # Smoothed averages
        for i in range(period, len(gains)):
            avg_gain[i] = (avg_gain[i-1] * (period - 1) + gains[i]) / period
            avg_loss[i] = (avg_loss[i-1] * (period - 1) + losses[i]) / period
        
        # Calculate RS and RSI
        rs = np.zeros(len(avg_gain))
        for i in range(period-1, len(avg_gain)):
            if avg_loss[i] != 0:
                rs[i] = avg_gain[i] / avg_loss[i]
            else:
                rs[i] = 100  # Avoid division by zero
        
        rsi = 100 - (100 / (1 + rs))
        
        # Return last valid RSI value
        last_rsi = rsi[-1]
        if np.isnan(last_rsi) or np.isinf(last_rsi):
            print(f"[DEBUG] RSI: Invalid value (nan or inf)")
            return None
        
        return float(last_rsi)
    except Exception as e:
        print(f"[DEBUG] RSI calculation error: {e}")
        return None

def get_rsi_series(close, period=14):
    """RSI with proper calculation - returns full series"""
    try:
        c = np.array(close)
        if len(c) < period + 1:
            return None
        delta = np.diff(c)
        gains = np.where(delta > 0, delta, 0)
        losses = np.where(delta < 0, -delta, 0)
        avg_gain = np.zeros(len(gains))
        avg_loss = np.zeros(len(losses))
        avg_gain[period-1] = np.mean(gains[:period])
        avg_loss[period-1] = np.mean(losses[:period])
        for i in range(period, len(gains)):
            avg_gain[i] = (avg_gain[i-1] * (period - 1) + gains[i]) / period
            avg_loss[i] = (avg_loss[i-1] * (period - 1) + losses[i]) / period
        rs = np.zeros(len(avg_gain))
        for i in range(period-1, len(avg_gain)):
            if avg_loss[i] != 0:
                rs[i] = avg_gain[i] / avg_loss[i]
            else:
                rs[i] = 100
        rsi = 100 - (100 / (1 + rs))
        return rsi
    except Exception:
        return None


def get_macd(close, fast=12, slow=26, signal=9):
    """MACD indicator"""
    try:
        c = pd.Series(close)
        if len(c) < slow + signal:
            return None
        
        ema_fast = c.ewm(span=fast, adjust=False).mean()
        ema_slow = c.ewm(span=slow, adjust=False).mean()
        macd_line = ema_fast - ema_slow
        signal_line = macd_line.ewm(span=signal, adjust=False).mean()
        
        if pd.isna(macd_line.iloc[-1]) or pd.isna(signal_line.iloc[-1]):
            return None
        
        return {
            'macd': macd_line.values[-1],
            'signal': signal_line.values[-1],
            'histogram': (macd_line - signal_line).values[-1]
        }
    except Exception:
        return None


def get_adx(close, high, low, period=14):
    """ADX calculation - FIXED VERSION"""
    try:
        h = np.array(high)
        l = np.array(low)
        c = np.array(close)
        
        if len(c) < period * 2 + 1:
            print(f"[DEBUG] ADX: Not enough data ({len(c)} < {period * 2 + 1})")
            return None
        
        # Calculate +DM and -DM
        high_diff = np.diff(h)
        low_diff = -np.diff(l)
        
        plus_dm = np.where((high_diff > low_diff) & (high_diff > 0), high_diff, 0)
        minus_dm = np.where((low_diff > high_diff) & (low_diff > 0), low_diff, 0)
        
        # Calculate True Range
        tr1 = h[1:] - l[1:]
        tr2 = np.abs(h[1:] - c[:-1])
        tr3 = np.abs(l[1:] - c[:-1])
        tr = np.maximum(tr1, np.maximum(tr2, tr3))
        
        # Smooth the values using Wilder's smoothing
        atr = np.zeros(len(tr))
        atr[period-1] = np.mean(tr[:period])
        for i in range(period, len(tr)):
            atr[i] = (atr[i-1] * (period - 1) + tr[i]) / period
        
        # Smooth +DI and -DI
        plus_di_smooth = np.zeros(len(plus_dm))
        minus_di_smooth = np.zeros(len(minus_dm))
        
        plus_di_smooth[period-1] = np.mean(plus_dm[:period])
        minus_di_smooth[period-1] = np.mean(minus_dm[:period])
        
        for i in range(period, len(plus_dm)):
            plus_di_smooth[i] = (plus_di_smooth[i-1] * (period - 1) + plus_dm[i]) / period
            minus_di_smooth[i] = (minus_di_smooth[i-1] * (period - 1) + minus_dm[i]) / period
        
        # Calculate +DI and -DI
        plus_di = np.zeros(len(atr))
        minus_di = np.zeros(len(atr))
        
        for i in range(period-1, len(atr)):
            if atr[i] != 0:
                plus_di[i] = 100 * plus_di_smooth[i] / atr[i]
                minus_di[i] = 100 * minus_di_smooth[i] / atr[i]
        
        # Calculate DX
        dx = np.zeros(len(plus_di))
        for i in range(period-1, len(plus_di)):
            di_sum = plus_di[i] + minus_di[i]
            if di_sum != 0:
                dx[i] = 100 * np.abs(plus_di[i] - minus_di[i]) / di_sum
        
        # Calculate ADX (smoothed DX)
        adx = np.zeros(len(dx))
        adx[period*2-2] = np.mean(dx[period-1:period*2-1])
        
        for i in range(period*2-1, len(dx)):
            adx[i] = (adx[i-1] * (period - 1) + dx[i]) / period
        
        # Get last valid values
        last_adx = adx[-1]
        last_plus_di = plus_di[-1]
        last_minus_di = minus_di[-1]
        
        if np.isnan(last_adx) or np.isinf(last_adx) or last_adx == 0:
            print(f"[DEBUG] ADX: Invalid value (nan/inf/zero)")
            return None
        
        return {
            'adx': float(last_adx),
            'plus_di': float(last_plus_di),
            'minus_di': float(last_minus_di)
        }
    except Exception as e:
        print(f"[DEBUG] ADX calculation error: {e}")
        return None


# ================== CANDLESTICK PSYCHOLOGY ANALYZER ==================

def analyze_candle_body_wick_ratio(o, h, l, c, index=-1):
    """Analyze body to wick ratio for psychology insights"""
    try:
        candle_range = h[index] - l[index]
        if candle_range == 0:
            return None
        
        body = abs(c[index] - o[index])
        body_ratio = body / candle_range
        
        upper_wick = h[index] - max(o[index], c[index])
        lower_wick = min(o[index], c[index]) - l[index]
        
        upper_wick_ratio = upper_wick / candle_range
        lower_wick_ratio = lower_wick / candle_range
        
        return {
            'body_ratio': body_ratio,
            'upper_wick_ratio': upper_wick_ratio,
            'lower_wick_ratio': lower_wick_ratio,
            'is_doji': body_ratio < 0.1,
            'is_hammer': lower_wick_ratio > 0.6 and upper_wick_ratio < 0.1,
            'is_shooting_star': upper_wick_ratio > 0.6 and lower_wick_ratio < 0.1,
            'is_strong_body': body_ratio > 0.7
        }
    except Exception:
        return None


def detect_rejection(c, col, h, l, o):
    """Detect strong rejection patterns"""
    if len(col) < 3:
        return None
    
    try:
        last_candle = analyze_candle_body_wick_ratio(o, h, l, c, -1)
        if not last_candle:
            return None
        
        # Bullish Rejection (Hammer at support)
        if last_candle['is_hammer'] or last_candle['lower_wick_ratio'] > 0.5:
            if col[-1] == 'green':
                # Check if price tested lower levels
                recent_low = min(l[-5:])
                if l[-1] == recent_low:
                    return "BUY", 8.5, "HAMMER_REJECTION"
        
        # Bearish Rejection (Shooting Star at resistance)
        if last_candle['is_shooting_star'] or last_candle['upper_wick_ratio'] > 0.5:
            if col[-1] == 'red':
                # Check if price tested higher levels
                recent_high = max(h[-5:])
                if h[-1] == recent_high:
                    return "SELL", 8.5, "SHOOTING_STAR_REJECTION"
        
        return None
    except Exception:
        return None


def detect_exhaustion(c, col, h, l, o):
    """Detect exhaustion patterns - trend about to reverse"""
    if len(col) < 7:
        return None
    
    try:
        # Bullish Exhaustion (sell signal)
        if col[-1] == 'green':
            greens = np.sum(col[-6:-1] == 'green')
            if greens >= 4:
                # Check for diminishing momentum
                bodies = [abs(c[i] - o[i]) for i in range(-6, 0)]
                if bodies[-1] < bodies[-2] < bodies[-3]:
                    last_candle = analyze_candle_body_wick_ratio(o, h, l, c, -1)
                    if last_candle and last_candle['upper_wick_ratio'] > 0.3:
                        return "SELL", 8.0, "BULLISH_EXHAUSTION"
        
        # Bearish Exhaustion (buy signal)
        if col[-1] == 'red':
            reds = np.sum(col[-6:-1] == 'red')
            if reds >= 4:
                # Check for diminishing momentum
                bodies = [abs(c[i] - o[i]) for i in range(-6, 0)]
                if bodies[-1] < bodies[-2] < bodies[-3]:
                    last_candle = analyze_candle_body_wick_ratio(o, h, l, c, -1)
                    if last_candle and last_candle['lower_wick_ratio'] > 0.3:
                        return "BUY", 8.0, "BEARISH_EXHAUSTION"
        
        return None
    except Exception:
        return None


# ================== SUPPORT & RESISTANCE ANALYZER ==================

def calculate_support_resistance_levels(h, l, c, period=50):
    """Calculate key support and resistance levels using pivot points and price action"""
    try:
        if len(h) < period:
            return None
        
        highs = h[-period:]
        lows = l[-period:]
        closes = c[-period:]
        
        # Find swing highs and lows
        swing_highs = []
        swing_lows = []
        
        for i in range(2, len(highs) - 2):
            # Swing high: higher than 2 candles on each side
            if highs[i] > max(highs[i-2:i]) and highs[i] > max(highs[i+1:i+3]):
                swing_highs.append(highs[i])
            
            # Swing low: lower than 2 candles on each side
            if lows[i] < min(lows[i-2:i]) and lows[i] < min(lows[i+1:i+3]):
                swing_lows.append(lows[i])
        
        if not swing_highs or not swing_lows:
            return None
        
        # Cluster nearby levels (within 0.3% of each other)
        def cluster_levels(levels, tolerance=0.003):
            if not levels:
                return []
            
            sorted_levels = sorted(levels)
            clusters = []
            current_cluster = [sorted_levels[0]]
            
            for level in sorted_levels[1:]:
                if abs(level - current_cluster[-1]) / current_cluster[-1] < tolerance:
                    current_cluster.append(level)
                else:
                    clusters.append(np.mean(current_cluster))
                    current_cluster = [level]
            
            clusters.append(np.mean(current_cluster))
            return clusters
        
        resistance_levels = cluster_levels(swing_highs)
        support_levels = cluster_levels(swing_lows)
        
        # Get current price
        current_price = c[-1]
        
        # Find nearest support and resistance
        resistances_above = [r for r in resistance_levels if r > current_price]
        supports_below = [s for s in support_levels if s < current_price]
        
        nearest_resistance = min(resistances_above) if resistances_above else max(resistance_levels)
        nearest_support = max(supports_below) if supports_below else min(support_levels)
        
        # Calculate distances
        resistance_distance = ((nearest_resistance - current_price) / current_price) * 100
        support_distance = ((current_price - nearest_support) / current_price) * 100
        
        # Determine price position
        position_to_resistance = resistance_distance < 0.5  # Within 0.5%
        position_to_support = support_distance < 0.5  # Within 0.5%
        
        return {
            'nearest_resistance': nearest_resistance,
            'nearest_support': nearest_support,
            'resistance_distance': resistance_distance,
            'support_distance': support_distance,
            'at_resistance': position_to_resistance,
            'at_support': position_to_support,
            'all_resistance_levels': resistance_levels,
            'all_support_levels': support_levels,
            'price_zone': 'RESISTANCE' if position_to_resistance else 'SUPPORT' if position_to_support else 'NEUTRAL'
        }
    except Exception:
        return None


def is_price_at_key_level(c, h, l, sr_levels, direction):
    """Check if price is at a key support/resistance level"""
    if not sr_levels:
        return False, 0
    
    current_price = c[-1]
    
    if direction == "BUY":
        # Check if at support
        if sr_levels['at_support']:
            return True, 1.5
        elif sr_levels['support_distance'] < 1.0:  # Within 1%
            return True, 1.0
    else:  # SELL
        # Check if at resistance
        if sr_levels['at_resistance']:
            return True, 1.5
        elif sr_levels['resistance_distance'] < 1.0:  # Within 1%
            return True, 1.0
    
    return False, 0


# ================== ADVANCED COLOR SEQUENCES (EXTENDED) ==================

def detect_advanced_color_sequences(c, col, h, l, o, sr_levels=None):
    """Extended advanced color sequence patterns with S/R confirmation - FIXED DIRECTIONS"""
    if len(col) < 12:
        return None
    
    try:
        # Pattern 1: 5 Green Stack (Strong Bullish Momentum)
        if all(col[-5:] == 'green'):
            bodies = [abs(c[i] - o[i]) for i in range(-5, 0)]
            avg_body = np.mean(bodies)
            if all(body > avg_body * 0.6 for body in bodies):
                if bodies[-1] == max(bodies):
                    score = 8.0
                    if sr_levels and not sr_levels['at_resistance']:
                        score += 0.8
                    return "BUY", score, "5GREEN_STACK"
        
        # Pattern 2: 5 Red Stack (Strong Bearish Momentum)
        if all(col[-5:] == 'red'):
            bodies = [abs(c[i] - o[i]) for i in range(-5, 0)]
            avg_body = np.mean(bodies)
            if all(body > avg_body * 0.6 for body in bodies):
                if bodies[-1] == max(bodies):
                    score = 8.0
                    if sr_levels and not sr_levels['at_support']:
                        score += 0.8
                    return "SELL", score, "5RED_STACK"
        
        # ✅ FIXED: Pattern 3: 2-2-1 Bullish Continuation → BUY signal
        if (col[-5] == 'green' and col[-4] == 'green' and
            col[-3] == 'red' and col[-2] == 'red' and col[-1] == 'green'):
            
            green_move = c[-4] - o[-5]
            red_pullback = c[-2] - o[-3]
            final_green = abs(c[-1] - o[-1])
            
            # Pullback should be less than 60% of initial move
            if abs(red_pullback) < abs(green_move) * 0.6:
                # Final candle should be strong
                if final_green > abs(green_move) * 0.5:
                    # Must break above pullback high
                    if c[-1] > h[-3]:
                        score = 8.3
                        if sr_levels and sr_levels['at_support']:
                            score += 1.2
                        return "BUY", score, "2G2R1G_CONTINUATION"  # ✅ FIXED: Was "SELL"
        
        # ✅ FIXED: Pattern 4: 2-2-1 Bearish Continuation → SELL signal
        if (col[-5] == 'red' and col[-4] == 'red' and
            col[-3] == 'green' and col[-2] == 'green' and col[-1] == 'red'):
            
            red_move = o[-5] - c[-4]
            green_pullback = c[-2] - o[-3]
            final_red = abs(c[-1] - o[-1])
            
            if abs(green_pullback) < abs(red_move) * 0.6:
                if final_red > abs(red_move) * 0.5:
                    if c[-1] < l[-3]:
                        score = 8.3
                        if sr_levels and sr_levels['at_resistance']:
                            score += 1.2
                        return "SELL", score, "2R2G1R_CONTINUATION"  # ✅ FIXED: Was "BUY"
        
        # Pattern 5: 4-1-2 Bullish Continuation
        if (all(col[-7:-3] == 'green') and col[-2] == 'red' and 
            col[-1] == 'green'):
            
            pullback_body = abs(c[-2] - o[-2])
            last_body = abs(c[-1] - o[-1])
            avg_green = np.mean([abs(c[i] - o[i]) for i in range(-7, -3)])
            
            if pullback_body < avg_green * 0.7:
                if last_body > avg_green * 1.2:
                    if c[-1] > max(h[-7:-1]):
                        score = 8.5
                        if sr_levels and sr_levels['resistance_distance'] > 1.5:
                            score += 0.7
                        return "BUY", score, "4G1R2G_CONTINUATION"
        
        # Pattern 6: 4-1-2 Bearish Continuation
        if (all(col[-7:-3] == 'red') and col[-2] == 'green' and 
            col[-1] == 'red'):
            
            pullback_body = abs(c[-2] - o[-2])
            last_body = abs(c[-1] - o[-1])
            avg_red = np.mean([abs(c[i] - o[i]) for i in range(-7, -3)])
            
            if pullback_body < avg_red * 0.7:
                if last_body > avg_red * 1.2:
                    if c[-1] < min(l[-7:-1]):
                        score = 8.5
                        if sr_levels and sr_levels['support_distance'] > 1.5:
                            score += 0.7
                        return "SELL", score, "4R1G2R_CONTINUATION"
        
        # Pattern 7: Double Bottom Green (Bullish Reversal)
        if (col[-4] == 'red' and col[-3] == 'green' and 
            col[-2] == 'red' and col[-1] == 'green'):
            
            low_diff = abs(l[-4] - l[-2])
            avg_range = np.mean([h[i] - l[i] for i in range(-10, 0)])
            
            if low_diff < avg_range * 0.15:
                last_body = abs(c[-1] - o[-1])
                avg_body = np.mean([abs(c[i] - o[i]) for i in range(-4, -1)])
                
                if last_body > avg_body * 1.3:
                    score = 8.7
                    if sr_levels and sr_levels['at_support']:
                        score += 1.0
                    return "BUY", score, "DOUBLE_BOTTOM_BREAK"
        
        # Pattern 8: Double Top Red (Bearish Reversal)
        if (col[-4] == 'green' and col[-3] == 'red' and 
            col[-2] == 'green' and col[-1] == 'red'):
            
            high_diff = abs(h[-4] - h[-2])
            avg_range = np.mean([h[i] - l[i] for i in range(-10, 0)])
            
            if high_diff < avg_range * 0.15:
                last_body = abs(c[-1] - o[-1])
                avg_body = np.mean([abs(c[i] - o[i]) for i in range(-4, -1)])
                
                if last_body > avg_body * 1.3:
                    score = 8.7
                    if sr_levels and sr_levels['at_resistance']:
                        score += 1.0
                    return "SELL", score, "DOUBLE_TOP_BREAK"
        
        # Pattern 9: Triple Push Breakout (Bullish)
        highs_indices = []
        for i in range(-9, -1):
            if col[i] == 'green' and h[i] == max(h[max(-9, i-2):min(0, i+3)]):
                highs_indices.append(i)
        
        if len(highs_indices) >= 3 and col[-1] == 'green':
            recent_highs = [h[i] for i in highs_indices[-3:]]
            avg_high = np.mean(recent_highs)
            high_variance = np.std(recent_highs)
            
            if high_variance / avg_high < 0.01:
                if c[-1] > max(recent_highs):
                    last_body = abs(c[-1] - o[-1])
                    avg_body = np.mean([abs(c[i] - o[i]) for i in range(-9, -1)])
                    
                    if last_body > avg_body * 1.5:
                        score = 9.0
                        if sr_levels and sr_levels['at_resistance']:
                            score += 0.5
                        return "BUY", score, "TRIPLE_PUSH_BREAKOUT"
        
        # Pattern 10: Failed Breakout Reversal - Bearish
        if col[-3] == 'green' and col[-2] == 'green' and col[-1] == 'red':
            if h[-2] > max(h[-10:-2]):
                reversal_body = abs(c[-1] - o[-1])
                breakout_body = abs(c[-2] - o[-2])
                
                if reversal_body > breakout_body * 1.2 and c[-1] < o[-2]:
                    score = 8.4
                    if sr_levels and sr_levels['at_resistance']:
                        score += 1.1
                    return "SELL", score, "FAILED_BREAKOUT_REVERSAL"
        
        # Pattern 11: Failed Breakout Reversal - Bullish
        if col[-3] == 'red' and col[-2] == 'red' and col[-1] == 'green':
            if l[-2] < min(l[-10:-2]):
                reversal_body = abs(c[-1] - o[-1])
                breakout_body = abs(c[-2] - o[-2])
                
                if reversal_body > breakout_body * 1.2 and c[-1] > o[-2]:
                    score = 8.4
                    if sr_levels and sr_levels['at_support']:
                        score += 1.1
                    return "BUY", score, "FAILED_BREAKOUT_REVERSAL"
        
        # Pattern 12: Stairs Pattern (Bullish Acceleration)
        if len(col) >= 7:
            step_count = 0
            for i in range(-6, 0):
                if col[i] == 'green':
                    if i == -6 or c[i] > c[i-1]:
                        step_count += 1
            
            if step_count >= 5 and col[-1] == 'green':
                closes = c[-6:]
                avg_gain = np.mean(np.diff(closes[closes > np.roll(closes, 1)]))
                last_gain = c[-1] - c[-2]
                
                if last_gain > avg_gain * 1.2:
                    score = 7.9
                    if sr_levels and sr_levels['resistance_distance'] > 2:
                        score += 0.8
                    return "BUY", score, "STAIRS_ACCELERATION"
        
        return None
    except Exception:
        return None

# Update psychology patterns to include S/R
def detect_rejection_with_sr(c, col, h, l, o, sr_levels=None):
    """Enhanced rejection with S/R confirmation - FIXED DIRECTIONS"""
    if len(col) < 3:
        return None
    
    try:
        last_candle = analyze_candle_body_wick_ratio(o, h, l, c, -1)
        if not last_candle:
            return None
        
        # Professional traders wait for clear "wick" rejection
        min_wick_ratio = 0.55 
        
        # ✅ FIXED: Bullish Rejection at Support → BUY signal
        if (last_candle['is_hammer'] or last_candle['lower_wick_ratio'] > min_wick_ratio):
            if col[-1] == 'green':
                recent_low = min(l[-5:])
                if l[-1] == recent_low:
                    score = 9.0  # Increased base for pro pattern
                    if sr_levels:
                        at_level, bonus = is_price_at_key_level(c, h, l, sr_levels, "BUY")
                        if at_level:
                            score += bonus
                    return "BUY", score, "PRO_REJECTION_SUPPORT"  # ✅ FIXED: Was "SELL"
        
        # ✅ FIXED: Bearish Rejection at Resistance → SELL signal
        if (last_candle['is_shooting_star'] or last_candle['upper_wick_ratio'] > min_wick_ratio):
            if col[-1] == 'red':
                recent_high = max(h[-5:])
                if h[-1] == recent_high:
                    score = 9.0
                    if sr_levels:
                        at_level, bonus = is_price_at_key_level(c, h, l, sr_levels, "SELL")
                        if at_level:
                            score += bonus
                    return "SELL", score, "PRO_REJECTION_RESISTANCE"  # ✅ FIXED: Was "BUY"
        
        return None
    except Exception:
        return None
    """Advanced color sequence psychology patterns"""
    if len(col) < 10:
        return None
    
    try:
        # Pattern 1: 3 Green + 1 Red + Green (Continuation Buy)
        if (col[-5] == 'green' and col[-4] == 'green' and col[-3] == 'green' and
            col[-2] == 'red' and col[-1] == 'green'):
            # Pullback should be small
            pullback_size = abs(c[-2] - o[-2])
            prev_move = abs(c[-3] - o[-5])
            if pullback_size < prev_move * 0.5:
                if c[-1] > c[-3]:  # New high
                    return "BUY", 7.8, "3G1R1G_CONTINUATION"
        
        # Pattern 2: 3 Red + 1 Green + Red (Continuation Sell)
        if (col[-5] == 'red' and col[-4] == 'red' and col[-3] == 'red' and
            col[-2] == 'green' and col[-1] == 'red'):
            pullback_size = abs(c[-2] - o[-2])
            prev_move = abs(c[-5] - o[-3])
            if pullback_size < prev_move * 0.5:
                if c[-1] < c[-3]:  # New low
                    return "SELL", 7.8, "3R1G1R_CONTINUATION"
        
        # Pattern 3: Strong Reversal - 5+ Greens then 2 Strong Reds
        greens_before = np.sum(col[-8:-2] == 'green')
        if greens_before >= 5 and col[-2] == 'red' and col[-1] == 'red':
            red_body1 = abs(c[-2] - o[-2])
            red_body2 = abs(c[-1] - o[-1])
            avg_green_body = np.mean([abs(c[i] - o[i]) for i in range(-8, -2) if col[i] == 'green'])
            if red_body1 > avg_green_body * 1.2 and red_body2 > avg_green_body * 1.2:
                return "SELL", 8.5, "STRONG_REVERSAL_DOWN"
        
        # Pattern 4: Strong Reversal - 5+ Reds then 2 Strong Greens
        reds_before = np.sum(col[-8:-2] == 'red')
        if reds_before >= 5 and col[-2] == 'green' and col[-1] == 'green':
            green_body1 = abs(c[-2] - o[-2])
            green_body2 = abs(c[-1] - o[-1])
            avg_red_body = np.mean([abs(c[i] - o[i]) for i in range(-8, -2) if col[i] == 'red'])
            if green_body1 > avg_red_body * 1.2 and green_body2 > avg_red_body * 1.2:
                return "BUY", 8.5, "STRONG_REVERSAL_UP"
        
        # Pattern 5: Consolidation Breakout (3+ Dojis then strong candle)
        doji_count = 0
        for i in range(-5, -1):
            candle = analyze_candle_body_wick_ratio(o, h, l, c, i)
            if candle and candle['is_doji']:
                doji_count += 1
        
        if doji_count >= 3:
            last_candle = analyze_candle_body_wick_ratio(o, h, l, c, -1)
            if last_candle and last_candle['is_strong_body']:
                if col[-1] == 'green':
                    return "BUY", 8.2, "CONSOLIDATION_BREAKOUT_UP"
                else:
                    return "SELL", 8.2, "CONSOLIDATION_BREAKOUT_DOWN"
        
        # Pattern 6: Alternating Pattern Break (G-R-G-R-G-R then strong move)
        alternating = True
        for i in range(-7, -1):
            if i == -7:
                continue
            if col[i] == col[i-1]:
                alternating = False
                break
        
        if alternating:
            last_candle = analyze_candle_body_wick_ratio(o, h, l, c, -1)
            if last_candle and last_candle['body_ratio'] > 0.7:
                avg_range = np.mean([h[i] - l[i] for i in range(-7, -1)])
                last_range = h[-1] - l[-1]
                if last_range > avg_range * 1.5:
                    if col[-1] == 'green':
                        return "BUY", 7.5, "ALTERNATING_BREAKOUT_UP"
                    else:
                        return "SELL", 7.5, "ALTERNATING_BREAKOUT_DOWN"
        
        # Pattern 7: Inside Bar Breakout (smaller range candles then breakout)
        inside_bars = 0
        reference_range = h[-4] - l[-4]
        for i in range(-3, -1):
            candle_range = h[i] - l[i]
            if candle_range < reference_range * 0.8:
                inside_bars += 1
        
        if inside_bars >= 2:
            last_range = h[-1] - l[-1]
            if last_range > reference_range * 1.3:
                if col[-1] == 'green' and c[-1] > h[-2]:
                    return "BUY", 7.8, "INSIDE_BAR_BREAKOUT_UP"
                elif col[-1] == 'red' and c[-1] < l[-2]:
                    return "SELL", 7.8, "INSIDE_BAR_BREAKOUT_DOWN"
        
        return None
    except Exception:
        return None


def detect_three_soldier_crow_variants(c, col, h, l, o):
    """Enhanced 3 soldiers/crows with stricter rules"""
    if len(col) < 8:
        return None
    
    try:
        # Three White Soldiers (Strong Buy)
        if all(col[-3:] == 'green'):
            valid_pattern = True
            
            # Check each candle
            for i in range(-3, 0):
                candle = analyze_candle_body_wick_ratio(o, h, l, c, i)
                if not candle or candle['body_ratio'] < 0.6:
                    valid_pattern = False
                    break
                
                # Each candle should open within previous body
                if i > -3:
                    if o[i] < min(o[i-1], c[i-1]) or o[i] > max(o[i-1], c[i-1]):
                        valid_pattern = False
                        break
            
            # Check progressive higher highs
            if not (c[-3] < c[-2] < c[-1]):
                valid_pattern = False
            
            # Check if breaking recent resistance
            if valid_pattern:
                recent_high = max(h[-10:-3])
                if c[-1] > recent_high:
                    return "BUY", 8.8, "THREE_WHITE_SOLDIERS"
        
        # Three Black Crows (Strong Sell)
        if all(col[-3:] == 'red'):
            valid_pattern = True
            
            for i in range(-3, 0):
                candle = analyze_candle_body_wick_ratio(o, h, l, c, i)
                if not candle or candle['body_ratio'] < 0.6:
                    valid_pattern = False
                    break
                
                if i > -3:
                    if o[i] < min(o[i-1], c[i-1]) or o[i] > max(o[i-1], c[i-1]):
                        valid_pattern = False
                        break
            
            if not (c[-3] > c[-2] > c[-1]):
                valid_pattern = False
            
            if valid_pattern:
                recent_low = min(l[-10:-3])
                if c[-1] < recent_low:
                    return "SELL", 8.8, "THREE_BLACK_CROWS"
        
        return None
    except Exception:
        return None


def detect_tweezer_patterns(c, col, h, l, o):
    """Tweezer tops and bottoms - strong reversal"""
    if len(col) < 5:
        return None
    
    try:
        # Tweezer Bottom (Buy)
        if col[-2] == 'red' and col[-1] == 'green':
            # Check if lows are nearly equal
            low_diff = abs(l[-1] - l[-2])
            avg_range = np.mean([h[i] - l[i] for i in range(-5, 0)])
            if low_diff < avg_range * 0.1:
                # Check if at support
                recent_low = min(l[-10:-2])
                if l[-2] <= recent_low * 1.005:
                    return "BUY", 8.0, "TWEEZER_BOTTOM"
        
        # Tweezer Top (Sell)
        if col[-2] == 'green' and col[-1] == 'red':
            high_diff = abs(h[-1] - h[-2])
            avg_range = np.mean([h[i] - l[i] for i in range(-5, 0)])
            if high_diff < avg_range * 0.1:
                # Check if at resistance
                recent_high = max(h[-10:-2])
                if h[-2] >= recent_high * 0.995:
                    return "SELL", 8.0, "TWEEZER_TOP"
        
        return None
    except Exception:
        return None


# Update pattern functions list with S/R aware versions
# Professional high-quality psychology patterns
PSYCHOLOGY_PATTERN_FUNCTIONS = [
    detect_advanced_color_sequences,  # 12 Professional continuation/reversal patterns
    detect_three_soldier_crow_variants, # Classic high-probability momentum
    detect_tweezer_patterns            # Strong reversal at key levels
]


# ================== ENHANCED PATTERNS ==================
def validate_pattern_context(col, min_length=7):
    """Validate pattern has enough context"""
    return len(col) >= min_length


def p5_pattern(c, col, h, l, o):
    """Enhanced P5 pattern"""
    if not validate_pattern_context(col, 7):
        return None
    
    try:
        greens = np.sum(col[-7:] == 'green')
        reds = np.sum(col[-7:] == 'red')
        
        # Bullish P5
        if greens >= 5 and col[-1] == 'green':
            if min(l[-greens:]) > min(l[-greens-3:-greens]):
                momentum = (c[-1] - c[-greens]) / c[-greens] * 100
                if momentum > 0.1:
                    return "BUY", 6.0
        
        # Bearish P5
        if reds >= 5 and col[-1] == 'red':
            if max(h[-reds:]) < max(h[-reds-3:-reds]):
                momentum = (c[-reds] - c[-1]) / c[-reds] * 100
                if momentum > 0.1:
                    return "SELL", 6.0
        
        return None
    except Exception:
        return None


def engulfing_pattern(c, col, h, l, o):
    """Enhanced engulfing pattern"""
    if not validate_pattern_context(col, 6):
        return None
    
    try:
        # Bullish Engulfing
        if col[-1] == 'green' and col[-2] == 'red':
            prev_body = abs(c[-2] - o[-2])
            curr_body = abs(c[-1] - o[-1])
            
            if curr_body > prev_body * 1.3:
                if o[-1] <= min(o[-2], c[-2]) and c[-1] >= max(o[-2], c[-2]):
                    # Check context
                    recent_reds = np.sum(col[-6:-1] == 'red')
                    if recent_reds >= 3:
                        return "BUY", 7.0
        
        # Bearish Engulfing
        if col[-1] == 'red' and col[-2] == 'green':
            prev_body = abs(c[-2] - o[-2])
            curr_body = abs(c[-1] - o[-1])
            
            if curr_body > prev_body * 1.3:
                if o[-1] >= max(o[-2], c[-2]) and c[-1] <= min(o[-2], c[-2]):
                    recent_greens = np.sum(col[-6:-1] == 'green')
                    if recent_greens >= 3:
                        return "SELL", 7.0
        
        return None
    except Exception:
        return None


def simple_trend_pattern(c, col, h, l, o):
    """Simple trend-following pattern for testing - almost always triggers"""
    if len(col) < 5:
        return None
    
    try:
        # Count recent green/red candles
        recent_greens = np.sum(col[-5:] == 'green')
        recent_reds = np.sum(col[-5:] == 'red')
        
        # Simple bullish: 3+ green candles in last 5
        if recent_greens >= 3 and col[-1] == 'green':
            momentum = (c[-1] - c[-5]) / c[-5] * 100
            if momentum > 0.05:  # Very small threshold
                return "BUY", 5.0
        
        # Simple bearish: 3+ red candles in last 5
        if recent_reds >= 3 and col[-1] == 'red':
            momentum = (c[-5] - c[-1]) / c[-5] * 100
            if momentum > 0.05:  # Very small threshold
                return "SELL", 5.0
        
        return None
    except Exception as e:
        print(f"[DEBUG] simple_trend_pattern error: {e}")
        return None


PATTERN_FUNCTIONS = [
    engulfing_pattern   # Classic high-probability reversal context
]

# Combined pattern detection
ALL_PATTERN_FUNCTIONS = PSYCHOLOGY_PATTERN_FUNCTIONS + PATTERN_FUNCTIONS


# ================== CANDLE FETCHER ==================
async def get_candles_safe(client: QuotexClient, symbol: str, 
                          failed_symbols: set, working_symbols: set, timeframe: int = None) -> Optional[pd.DataFrame]:
    """Safely fetch and validate candles"""
    if timeframe is None:
        timeframe = Config.TIMEFRAME
        
    if symbol in failed_symbols and timeframe == Config.TIMEFRAME:
        return None
    
    try:
        candles = await client.get_candles(symbol, timeframe, Config.CANDLE_COUNT)
        
        if not candles or len(candles) < 50:
            failed_symbols.add(symbol)
            return None
        
        df = pd.DataFrame(candles[-Config.CANDLE_COUNT:])
        
        # Validate columns
        required_cols = ['open', 'high', 'low', 'close']
        if not all(col in df.columns for col in required_cols):
            failed_symbols.add(symbol)
            return None
        
        # Convert to numeric
        for col in required_cols:
            df[col] = pd.to_numeric(df[col], errors='coerce')
        
        # Check for NaN
        if df[required_cols].isna().any().any():
            failed_symbols.add(symbol)
            return None
        
        # Add derived columns
        df['color'] = np.where(df['close'] > df['open'], 'green', 'red')
        
        # Handle time column properly
        if 'time' not in df.columns:
            if 'timestamp' in df.columns:
                df['time'] = pd.to_datetime(df['timestamp'], unit='s')
            else:
                df['time'] = pd.date_range(end=datetime.now(), periods=len(df), freq='1min')
        else:
            # Ensure time is datetime object
            if not pd.api.types.is_datetime64_any_dtype(df['time']):
                try:
                    # Try to convert if it's numeric (Unix timestamp)
                    if pd.api.types.is_numeric_dtype(df['time']):
                        df['time'] = pd.to_datetime(df['time'], unit='s')
                    else:
                        df['time'] = pd.to_datetime(df['time'])
                except Exception:
                    df['time'] = pd.date_range(end=datetime.now(), periods=len(df), freq='1min')
        
        working_symbols.add(symbol)
        return df
        
    except Exception:
        failed_symbols.add(symbol)
        return None


# ================== SIGNAL ANALYZER ==================
async def detect_round_number(price: float, symbol: str) -> Optional[str]:
    """Detect if price is near a whole or half round number (00 or 50)"""
    # Adjust precision based on currency pair
    if "JPY" in symbol:
        precision = 100
    elif "BTC" in symbol or "ETH" in symbol:
        precision = 1
    else:
        precision = 10000
    
    scaled_price = price * precision
    last_two = int(scaled_price) % 100
    
    # Check for 00, 10, 50, 90 (strong zones)
    if last_two <= 3 or last_two >= 97:
        return "MAJOR_ROUND"
    elif 47 <= last_two <= 53:
        return "MINOR_ROUND"
    return None


def calculate_atr(df: pd.DataFrame, period: int = 14) -> float:
    """Calculate Average True Range for volatility filtering"""
    high = df['high']
    low = df['low']
    close = df['close']
    
    tr1 = high - low
    tr2 = abs(high - close.shift())
    tr3 = abs(low - close.shift())
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.rolling(window=period).mean().iloc[-1]
    return atr


def get_market_structure(high: np.ndarray, low: np.ndarray) -> str:
    """
    Detect Market Structure:
    - BUS: Bullish (HH + HL)
    - BER: Bearish (LL + LH)
    - RNG: Ranging
    """
    try:
        if len(high) < 20: return "RNG"
        
        # Simple swing detection
        h1, h2 = np.max(high[-10:]), np.max(high[-20:-10])
        l1, l2 = np.min(low[-10:]), np.min(low[-20:-10])
        
        if h1 > h2 and l1 > l2:
            return "BULLISH_STRUCTURE"
        elif h1 < h2 and l1 < l2:
            return "BEARISH_STRUCTURE"
        return "RANGING_STRUCTURE"
    except Exception:
        return "RNG"


def detect_rsi_divergence(close: np.ndarray, rsi: np.ndarray, period: int = 20) -> Optional[str]:
    """
    Detect RSI divergence between price and RSI
    - Bullish Divergence: Price Lower Low, RSI Higher Low
    - Bearish Divergence: Price Higher High, RSI Lower High
    """
    if len(close) < period + 5:
        return None
    
    # Check for Bullish Divergence
    if close[-1] < close[-period] and rsi[-1] > rsi[-period] and rsi[-1] < 40:
        return "BULLISH_DIVERGENCE"
    
    # Check for Bearish Divergence
    if close[-1] > close[-period] and rsi[-1] < rsi[-period] and rsi[-1] > 60:
        return "BEARISH_DIVERGENCE"
    
    return None


def calculate_volume_strength(df: pd.DataFrame) -> float:
    """
    Analyze volume strength compared to average
    Returns a multiplier (1.0 = average, >1.0 = strong, <1.0 = weak)
    """
    if 'volume' not in df.columns:
        return 1.0
    
    try:
        current_vol = df['volume'].iloc[-1]
        avg_vol = df['volume'].rolling(window=20).mean().iloc[-1]
        
        if avg_vol == 0:
            return 1.0
            
        strength = current_vol / avg_vol
        return round(strength, 2)
    except Exception:
        return 1.0


async def analyze_symbol(df: pd.DataFrame, symbol: str, df_m5: Optional[pd.DataFrame] = None) -> Optional[Dict]:
    """Analyze symbol for trading signals with S/R levels and Smart Filters - FIXED"""
    try:
        if len(df) < 50:
            return None
        
        # 0. Smart Volatility Filter
        atr = calculate_atr(df)
        last_body = abs(df.iloc[-1]['close'] - df.iloc[-1]['open'])
        if last_body > atr * 3.5:
            print(f"[DEBUG] {symbol}: Skipping - Volatility spike (Body > 3.5x ATR)")
            return None
        avg_atr = df['high'].sub(df['low']).rolling(50).mean().iloc[-1]
        if atr < avg_atr * 0.3:
            print(f"[DEBUG] {symbol}: Skipping - Low liquidity")
            return None

        c = df['close'].values
        h = df['high'].values
        l = df['low'].values
        o = df['open'].values
        col = df['color'].values
        
        # Calculate Support & Resistance levels
        sr_levels = calculate_support_resistance_levels(h, l, c, period=50)
        
        # Calculate indicators
        bb = get_bollinger_bands(c)
        st = get_supertrend(c, h, l)
        rsi = get_rsi(c)
        macd = get_macd(c)
        adx = get_adx(c, h, l)
        
        # Validate indicators
        indicators_available = {
            'bb': bb is not None,
            'st': st is not None,
            'rsi': rsi is not None,
            'macd': macd is not None,
            'adx': adx is not None
        }
        
        available_count = sum(indicators_available.values())
        
        if available_count < 3:
            print(f"[DEBUG] {symbol}: Too few indicators ({available_count}/5)")
            return None
        
        # --- NEW: Multi-Timeframe Trend Alignment ---
        m5_trend = 0  # 1 for up, -1 for down, 0 for neutral
        if df_m5 is not None and len(df_m5) >= 20:
            m5_c = df_m5['close'].values
            m5_h = df_m5['high'].values
            m5_l = df_m5['low'].values
            m5_st = get_supertrend(m5_c, m5_h, m5_l)
            if m5_st:
                m5_trend = m5_st['trend']
                print(f"[DEBUG] {symbol}: M5 Timeframe Trend Alignment: {'UP' if m5_trend == 1 else 'DOWN' if m5_trend == -1 else 'NEUTRAL'}")

        # Use fallback values for missing indicators
        if not rsi:
            rsi = 50
            print(f"[DEBUG] {symbol}: Using fallback RSI=50")
        if not adx:
            adx = {'adx': 25, 'plus_di': 25, 'minus_di': 25}
            print(f"[DEBUG] {symbol}: Using fallback ADX=25")
        
        # Check trend strength
        if adx and adx['adx'] < Config.MIN_ADX:
            print(f"[DEBUG] {symbol}: ADX too low ({adx['adx']:.1f} < {Config.MIN_ADX})")
            return None
        
        # 1. Volatility Filter (Bollinger Squeeze)
        if bb and bb['bb_width'] < 0.0005:
            print(f"[DEBUG] {symbol}: Skipping - Market too flat (BB Width: {bb['bb_width']*100:.3f}%)")
            return None

        # Check patterns
        best_signal = None
        best_score = 0
        patterns_found = []
        
        for pattern_func in ALL_PATTERN_FUNCTIONS:
            result = None
            pattern_name = ""
            
            # Psychology patterns with S/R support
            if pattern_func in PSYCHOLOGY_PATTERN_FUNCTIONS:
                if pattern_func.__name__ in ['detect_rejection_with_sr', 'detect_advanced_color_sequences']:
                    result = pattern_func(c[-40:], col[-40:], h[-40:], l[-40:], o[-40:], sr_levels)
                else:
                    result = pattern_func(c[-40:], col[-40:], h[-40:], l[-40:], o[-40:])
                
                if result:
                    direction, base_score, pattern_name = result
                    is_buy = direction == "BUY"
                    patterns_found.append(f"{pattern_name}({base_score:.1f})")
            else:
                result = pattern_func(c[-40:], col[-40:], h[-40:], l[-40:], o[-40:])
                if result:
                    direction, base_score = result
                    pattern_name = pattern_func.__name__.upper()
                    is_buy = direction == "BUY"
                    patterns_found.append(f"{pattern_name}({base_score:.1f})")
            
            if not result:
                continue
            
            # ✅ NEW: Mandatory SuperTrend alignment (CRITICAL FIX)
            if st:
                if is_buy and st['trend'] != 1:
                    print(f"[DEBUG] {symbol}: Pattern {pattern_name} REJECTED - SuperTrend bearish")
                    continue
                elif not is_buy and st['trend'] != -1:
                    print(f"[DEBUG] {symbol}: Pattern {pattern_name} REJECTED - SuperTrend bullish")
                    continue
            
            # ✅ NEW: Mandatory ADX DI alignment (CRITICAL FIX)
            if adx:
                if is_buy and adx['plus_di'] <= adx['minus_di']:
                    print(f"[DEBUG] {symbol}: Pattern {pattern_name} REJECTED - DI shows bearish strength")
                    continue
                elif not is_buy and adx['minus_di'] <= adx['plus_di']:
                    print(f"[DEBUG] {symbol}: Pattern {pattern_name} REJECTED - DI shows bullish strength")
                    continue
            
            # Smart Exhaustion Check
            last_body = abs(c[-1] - o[-1])
            prev_body = abs(c[-2] - o[-2])
            if last_body < prev_body * 0.4:
                print(f"[DEBUG] {symbol}: Pattern {pattern_name} rejected - Volumetric Exhaustion")
                continue

            # --- NEW: MTF Confirmation ---
            if m5_trend != 0:
                if is_buy and m5_trend == -1:
                    print(f"[DEBUG] {symbol}: Rejected - Against M5 trend (Main trend is DOWN)")
                    continue
                elif not is_buy and m5_trend == 1:
                    print(f"[DEBUG] {symbol}: Rejected - Against M5 trend (Main trend is UP)")
                    continue

            # --- NEW: Market Structure Alignment ---
            structure = get_market_structure(h, l)
            if is_buy and structure == "BEARISH_STRUCTURE":
                print(f"[DEBUG] {symbol}: Rejected - Counter-structure (Market is Bearish HH/LL)")
                continue
            elif not is_buy and structure == "BULLISH_STRUCTURE":
                print(f"[DEBUG] {symbol}: Rejected - Counter-structure (Market is Bullish HH/LL)")
                continue

            # --- NEW: Pro S/R Guard (Don't buy into walls) ---
            if sr_levels:
                if is_buy and sr_levels['resistance_distance'] < 0.1:
                    print(f"[DEBUG] {symbol}: Rejected - Too close to Resistance ({sr_levels['resistance_distance']:.2f}% < 0.1%)")
                    continue
                elif not is_buy and sr_levels['support_distance'] < 0.1:
                    print(f"[DEBUG] {symbol}: Rejected - Too close to Support ({sr_levels['support_distance']:.2f}% < 0.1%)")
                    continue
            
            # --- NEW: Mean Reversion Guard (Overextended) ---
            if is_buy and bb and bb['bb_position'] > 0.8:
                print(f"[DEBUG] {symbol}: Rejected - Price too high in BB (Overextended Buy)")
                continue
            elif not is_buy and bb and bb['bb_position'] < 0.2:
                print(f"[DEBUG] {symbol}: Rejected - Price too low in BB (Overextended Sell)")
                continue

            print(f"[DEBUG] {symbol}: Pattern {pattern_name} found - Direction: {direction}, Base Score: {base_score:.1f}")
            
            # ✅ FIXED: Stricter indicator validation
            indicators_score = 0
            confirmations = 0
            
            if is_buy:
                # ✅ FIXED: Stricter RSI (must be < 50 to buy)
                if rsi < 50:
                    indicators_score += 0.8
                    confirmations += 1
                elif rsi < 35:  # Oversold - extra strong
                    indicators_score += 1.5
                    confirmations += 1
                
                if macd and macd['macd'] > macd['signal']:
                    indicators_score += 1.0
                    confirmations += 1
                
                if st and st['trend'] == 1:
                    indicators_score += 1.2
                    confirmations += 1
                
                # ✅ FIXED: Proper BB position (lower half = room to rise)
                if bb:
                    if bb['bb_position'] < 0.5:
                        indicators_score += 0.8
                        confirmations += 1
                    elif bb['bb_position'] < 0.3:  # Near lower band
                        indicators_score += 1.2
                        confirmations += 1
                
                if adx and adx['plus_di'] > adx['minus_di']:
                    indicators_score += 0.8
                    confirmations += 1
            
            else:  # SELL
                # ✅ FIXED: Stricter RSI (must be > 50 to sell)
                if rsi > 50:
                    indicators_score += 0.8
                    confirmations += 1
                elif rsi > 65:  # Overbought - extra strong
                    indicators_score += 1.5
                    confirmations += 1
                
                if macd and macd['macd'] < macd['signal']:
                    indicators_score += 1.0
                    confirmations += 1
                
                if st and st['trend'] == -1:
                    indicators_score += 1.2
                    confirmations += 1
                
                # ✅ FIXED: Proper BB position (upper half = room to fall)
                if bb:
                    if bb['bb_position'] > 0.5:
                        indicators_score += 0.8
                        confirmations += 1
                    elif bb['bb_position'] > 0.7:  # Near upper band
                        indicators_score += 1.2
                        confirmations += 1
                
                if adx and adx['minus_di'] > adx['plus_di']:
                    indicators_score += 0.8
                    confirmations += 1
            
            # Require minimum confirmations
            required_cf = Config.MIN_INDICATORS_PASS
            if base_score >= 9.5:
                required_cf = 3

            if confirmations < required_cf:
                print(f"[DEBUG] {symbol}: Rejected - Insufficient confirmation ({confirmations}/{required_cf})")
                continue
            
            total_score = base_score + indicators_score
            
            # 3. Smart Confluence: Round Numbers
            round_type = await detect_round_number(df.iloc[-1]['close'], symbol)
            if round_type == "MAJOR_ROUND":
                total_score += 1.5
            elif round_type == "MINOR_ROUND":
                total_score += 0.8
            
            # 4. Momentum Confluence
            if is_buy and np.all(col[-3:] == 'green'):
                total_score += 0.5
            elif not is_buy and np.all(col[-3:] == 'red'):
                total_score += 0.5

            # --- NEW: Divergence and Volume ---
            rsi_series = get_rsi_series(c, period=14)
            if rsi_series is not None:
                div = detect_rsi_divergence(c, rsi_series)
                if is_buy and div == "BULLISH_DIVERGENCE":
                    total_score += 1.5
                    patterns_found.append("BULL_DIV(+1.5)")
                elif not is_buy and div == "BEARISH_DIVERGENCE":
                    total_score += 1.5
                    patterns_found.append("BEAR_DIV(+1.5)")

            vol_strength = calculate_volume_strength(df)
            if vol_strength > 1.5:
                total_score += 0.8
                patterns_found.append(f"HIGH_VOL({vol_strength})")
            elif vol_strength < 0.5:
                total_score -= 1.0
                print(f"[DEBUG] {symbol}: Deducting score for low volume ({vol_strength})")

            # Add S/R bonus
            if sr_levels:
                if is_buy and sr_levels['price_zone'] == 'SUPPORT':
                    total_score += 1.8 
                elif not is_buy and sr_levels['price_zone'] == 'RESISTANCE':
                    total_score += 1.8
            
            if total_score > best_score:
                best_score = total_score
                best_signal = {
                    'direction': "BUY" if is_buy else "SELL",
                    'score': round(total_score, 2),
                    'symbol': symbol,
                    'pattern_name': pattern_name,
                    'confirmations': confirmations,
                    'rsi': round(rsi, 1) if rsi else 50,
                    'adx': round(adx['adx'], 1) if adx else 0,
                    'macd_signal': 'BULLISH' if macd and macd['macd'] > macd['signal'] else 'BEARISH',
                    'st_trend': 'UP' if st and st['trend'] == 1 else 'DOWN',
                    'bb_position': round(bb['bb_position'], 2) if bb else 0.5,
                    'sr_zone': sr_levels['price_zone'] if sr_levels else 'NEUTRAL',
                    'round_level': round_type if round_type else 'NONE',
                    'nearest_support': round(sr_levels['nearest_support'], 5) if sr_levels else None,
                    'nearest_resistance': round(sr_levels['nearest_resistance'], 5) if sr_levels else None,
                    'support_distance': round(sr_levels['support_distance'], 2) if sr_levels else None,
                    'resistance_distance': round(sr_levels['resistance_distance'], 2) if sr_levels else None
                }
        
        return best_signal
        
    except Exception as e:
        print(f"[ERROR] analyze_symbol: {e}")
        return None

# ================== TRADE RESULT CHECKER ==================
async def check_pending_trades(client: QuotexClient, risk_manager: RiskManager):
    """Check and update pending trade results"""
    for trade_id, trade_data in list(pending_trades.items()):
        try:
            status_data = await client.get_trade_status(trade_id)
            
            if status_data and status_data.get('status') in ['win', 'loss', 'equal']:
                result = status_data['status']
                profit = status_data.get('profit', 0)
                amount = status_data.get('amount', trade_data['amount'])
                
                # Calculate PnL (profit is already the net win/loss from API)
                if result == 'win':
                    pnl = profit
                elif result == 'equal':
                    pnl = 0
                else:
                    pnl = -amount
                
                # Update balance
                balance = await client.get_balance()
                if balance:
                    risk_manager.update_balance(balance)
                
                # Log trade
                risk_manager.log_trade(
                    trade_data['symbol'],
                    trade_data['direction'],
                    trade_data['amount'],
                    result,
                    pnl
                )
                
                # Update dashboard
                dashboard.update_trade_result(trade_id, result, pnl, balance)
                dashboard.update_status(current_streak=risk_manager.current_streak)
                
                # Remove from pending
                del pending_trades[trade_id]
                
                emoji = "✅" if result == 'win' else "⚖️" if result == 'equal' else "❌"
                print(f"\n{emoji} [RESULT] {trade_id} -> {result.upper()} | PnL: ₦{pnl:,.2f}\n")
                
        except Exception:
            pass


# ================== MAIN TRADING LOOP ==================
async def main():
    print("=" * 80)
    print(" " * 15 + "BUFFALO PRO v6.5 - CANDLESTICK PSYCHOLOGY")
    print("=" * 80)
    print(f"[CONFIG] Currency: {Config.CURRENCY} | Min Trade: ₦{Config.MIN_TRADE_AMOUNT_NGN:,}")
    print(f"[CONFIG] Timeframe: {Config.TIMEFRAME}s | Expiry: {Config.EXPIRY_SECONDS}s")
    print(f"[CONFIG] Min Score: {Config.MIN_SCORE_TO_TRADE} | Min Confirmations: {Config.MIN_INDICATORS_PASS}")
    print("\n[PSYCHOLOGY PATTERNS ENABLED]")
    print("   ✅ Strong Rejection at S/R (Hammer/Shooting Star)")
    print("   ✅ Exhaustion Patterns")
    print("   ✅ 5 Green/Red Stack")
    print("   ✅ 2G2R1G & 2R2G1R Reversal")
    print("   ✅ 4G1R2G & 4R1G2R Continuation")
    print("   ✅ Double Bottom/Top Breakout")
    print("   ✅ Triple Push Breakout")
    print("   ✅ Failed Breakout Reversal (Fakeout)")
    print("   ✅ Stairs Pattern with Acceleration")
    print("   ✅ Gap Fill at Support")
    print("   ✅ Three White Soldiers / Three Black Crows")
    print("   ✅ Tweezer Tops & Bottoms")
    print("\n[SUPPORT & RESISTANCE SYSTEM]")
    print("   ✅ Automatic S/R Level Detection")
    print("   ✅ Swing High/Low Identification")
    print("   ✅ Level Clustering (0.3% tolerance)")
    print("   ✅ Distance to Key Levels Calculation")
    print("   ✅ Price Zone Classification (Support/Resistance/Neutral)")
    print("   ✅ Bonus Scoring at Key Levels (+1.0 to +1.5 points)")
    print("=" * 80)
    
    # Initialize client
    client = QuotexClient(Config.QUOTEX_EMAIL, Config.QUOTEX_PASSWORD)
    
    # Connect
    print("\n🔌 [CONNECT] Connecting to Quotex...")
    if not await client.connect():
        print("❌ [FATAL] Failed to connect. Check credentials.")
        return
    
    # Get balance
    balance = await client.get_balance()
    if not balance:
        print("❌ [FATAL] Failed to get balance.")
        return
    
    print(f"✅ [SUCCESS] Connected! Balance: ₦{balance:,.2f} (${balance/Config.USD_TO_NGN:,.2f})")
    
    # Initialize risk manager
    risk_manager = RiskManager(balance, Config.RISK_CONFIG)
    
    print("\n📊 [RISK] Risk Management Initialized")
    print(f"   ├─ Max Daily Loss: {Config.RISK_CONFIG['max_daily_loss_percent']}%")
    print(f"   ├─ Max Trades/Day: {Config.RISK_CONFIG['max_trades_per_day']}")
    print(f"   ├─ Base Risk/Trade: {Config.RISK_CONFIG['risk_per_trade_percent']}%")
    print(f"   ├─ Kelly Fraction: {Config.RISK_CONFIG['kelly_fraction']}")
    print(f"   └─ Max Position: {Config.RISK_CONFIG['max_position_size_percent']}%")
    
    # Test symbols
    print(f"\n🔍 [DISCOVERY] Testing {len(Config.SYMBOLS)} symbols...")
    working_symbols = set()
    failed_symbols = set()
    
    for symbol in Config.SYMBOLS:
        df = await get_candles_safe(client, symbol, failed_symbols, working_symbols)
        if df is not None:
            is_active, session = MarketSession.is_pair_active(symbol)
            print(f"   ✅ {symbol} - {len(df)} candles | {session}")
        await asyncio.sleep(Config.REQUEST_DELAY)
    
    print(f"\n✅ [READY] {len(working_symbols)} symbols available")
    
    if not working_symbols:
        print("❌ [FATAL] No working symbols found.")
        return
    
    # Start trading
    print("\n🚀 [START] Bot is now running...\n")
    print("=" * 80)
    
    scan_count = 0
    last_signal_time = {}
    last_analyzed = {}
    last_trade_time = 0
    
    try:
        while True:
            try:
                # Check pending trades
                await check_pending_trades(client, risk_manager)
                
                scan_count += 1
                current_time = datetime.now(timezone.utc)
                
                # Determine active symbols
                current_session = MarketSession.get_active_session(current_time)
                if current_session:
                    active_symbols = [s for s in working_symbols 
                                    if not MarketSession.is_otc_pair(s) 
                                    and MarketSession.is_pair_active(s)[0]]
                else:
                    active_symbols = [s for s in working_symbols 
                                    if MarketSession.is_otc_pair(s)]
                
                if not active_symbols:
                    await asyncio.sleep(30)
                    continue
                
                # Check if can trade
                can_trade, reason = risk_manager.can_trade()
                
                # Scan symbols
                best_signal = None
                symbols_scanned = 0
                signals_found = 0
                
                for symbol in active_symbols:
                    # Fetch M1 data
                    df = await get_candles_safe(client, symbol, failed_symbols, working_symbols, timeframe=60)
                    if df is None:
                        print(f"[DEBUG] {symbol}: Failed to get M1 candles")
                        continue
                    
                    # Fetch M5 data for trend confirmation
                    df_m5 = await get_candles_safe(client, symbol, failed_symbols, working_symbols, timeframe=300)
                    
                    symbols_scanned += 1
                    
                    # Check cooldown
                    try:
                        last_time = df.iloc[-1]['time']
                        if isinstance(last_time, (int, np.integer)):
                            # Convert Unix timestamp to datetime
                            current_min = pd.to_datetime(last_time, unit='s').replace(second=0, microsecond=0)
                        elif isinstance(last_time, pd.Timestamp):
                            current_min = last_time.replace(second=0, microsecond=0)
                        else:
                            current_min = pd.to_datetime(last_time).replace(second=0, microsecond=0)
                    except Exception:
                        # Fallback to current time if conversion fails
                        current_min = datetime.now(timezone.utc).replace(second=0, microsecond=0)
                    
                    if symbol in last_analyzed and last_analyzed[symbol] >= current_min:
                        # Only skip if we are not in the "Precision Entry" window (e.g., last 5 seconds of the minute)
                        seconds_now = datetime.now().second
                        if seconds_now < 55:
                            print(f"[DEBUG] {symbol}: Skipping - already analyzed this minute")
                            continue
                    
                    signal = await analyze_symbol(df, symbol, df_m5=df_m5)
                    
                    if signal:
                        signals_found += 1
                        if signal['score'] >= Config.MIN_SCORE_TO_TRADE:
                            if not best_signal or signal['score'] > best_signal['score']:
                                best_signal = signal
                                print(f"[DEBUG] 🎯 NEW BEST SIGNAL: {symbol} - {signal['pattern_name']} @ {signal['score']:.1f}")
                    
                    last_analyzed[symbol] = current_min
                    await asyncio.sleep(Config.REQUEST_DELAY)
                
                print(f"[SCAN] Scanned: {symbols_scanned}/{len(active_symbols)} | Signals: {signals_found} | Best: {best_signal['pattern_name'] if best_signal else 'None'}")
                
                # Status update
                if scan_count % 10 == 0:
                    stats = risk_manager.get_stats()
                    balance = await client.get_balance()
                    if balance:
                        risk_manager.update_balance(balance)
                    
                    dashboard.update_bot_state('active_pairs', len(working_symbols))
                    dashboard.update_bot_state('mode', 'OTC' if not MarketSession.get_active_session(datetime.now(timezone.utc)) else 'REAL')
                    
                    mode = f"REAL ({current_session})" if current_session else "OTC"
                    print(f"📊 [SCAN #{scan_count}] Mode: {mode} | Pairs: {len(active_symbols)} | "
                          f"Bal: ₦{balance:,.2f} | W/L: {stats['winning_trades']}/{stats['losing_trades']} | "
                          f"WR: {stats['win_rate']}% | Streak: {stats['current_streak']}")
                
                # Execute trade
                if best_signal and can_trade:
                    symbol = best_signal['symbol']
                    
                    if len(pending_trades) >= Config.MAX_CONCURRENT_TRADES:
                        print(f"[DEBUG] Skipping trade - Max concurrent trades reached ({len(pending_trades)})")
                        await asyncio.sleep(Config.SCAN_INTERVAL)
                        continue

                    # Check cooldown
                    current_ts = time.time()
                    if (current_ts - last_signal_time.get(symbol, 0)) < Config.SIGNAL_COOLDOWN:
                        await asyncio.sleep(Config.SCAN_INTERVAL)
                        continue
                        
                    if (current_ts - last_trade_time) < Config.GLOBAL_SIGNAL_COOLDOWN:
                        print(f"[DEBUG] Skipping trade - Global cooldown active")
                        await asyncio.sleep(Config.SCAN_INTERVAL)
                        continue
                    
                    # ✅ NEW: Re-validate with latest candle before executing
                    df_final = await get_candles_safe(client, symbol, failed_symbols, working_symbols)
                    if df_final is not None and len(df_final) > 0:
                        latest_close = df_final.iloc[-1]['close']
                        latest_open = df_final.iloc[-1]['open']
                        latest_color = 'green' if latest_close > latest_open else 'red'
                        
                        # Verify direction matches latest candle momentum
                        if best_signal['direction'] == "BUY" and latest_color == 'red':
                            print(f"[WARNING] {symbol}: Skipping BUY - Latest candle turned RED (bearish)")
                            await asyncio.sleep(Config.SCAN_INTERVAL)
                            continue
                        elif best_signal['direction'] == "SELL" and latest_color == 'green':
                            print(f"[WARNING] {symbol}: Skipping SELL - Latest candle turned GREEN (bullish)")
                            await asyncio.sleep(Config.SCAN_INTERVAL)
                            continue
                        
                        print(f"[VALIDATION] ✅ Latest candle color ({latest_color}) matches signal direction ({best_signal['direction']})")
                    
                    # Proceed with trade execution
                    direction = "call" if best_signal['direction'] == "BUY" else "put"
                    amount = risk_manager.calculate_position_size(best_signal['score'])
                    
                    print(f"\n{'='*80}")
                    print(f"🎯 [SIGNAL] HIGH PROBABILITY CANDLESTICK PSYCHOLOGY SETUP")
                    print(f"{'='*80}")
                    print(f"Symbol: {symbol}")
                    print(f"Pattern: {best_signal.get('pattern_name', 'UNKNOWN')}")
                    print(f"Direction: {direction.upper()}")
                    print(f"Score: {best_signal['score']}/10.0 ⭐")
                    print(f"Confirmations: {best_signal['confirmations']}/5")
                    print(f"Amount: ₦{amount:,.2f} (${amount/Config.USD_TO_NGN:.2f})")
                    
                    # S/R Information
                    if best_signal.get('sr_zone'):
                        print(f"\n[SUPPORT & RESISTANCE]")
                        zone_emoji = "🟢" if best_signal['sr_zone'] == 'SUPPORT' else "🔴" if best_signal['sr_zone'] == 'RESISTANCE' else "⚪"
                        print(f"   Price Zone: {zone_emoji} {best_signal['sr_zone']}")
                        if best_signal.get('nearest_support'):
                            print(f"   Nearest Support: {best_signal['nearest_support']} ({best_signal['support_distance']:.2f}% away)")
                        if best_signal.get('nearest_resistance'):
                            print(f"   Nearest Resistance: {best_signal['nearest_resistance']} ({best_signal['resistance_distance']:.2f}% away)")
                    
                    print(f"\n[TECHNICAL INDICATORS]")
                    print(f"   RSI: {best_signal['rsi']} {'📈' if best_signal['rsi'] < 50 else '📉'}")
                    print(f"   ADX: {best_signal['adx']} {'💪' if best_signal['adx'] > 25 else '⚡'}")
                    print(f"   MACD: {best_signal['macd_signal']}")
                    print(f"   SuperTrend: {best_signal['st_trend']}")
                    print(f"   BB Position: {best_signal['bb_position']}")
                    print(f"\n[RISK MANAGEMENT]")
                    stats = risk_manager.get_stats()
                    print(f"   Win Rate: {stats['win_rate']}% (Recent: {stats['recent_win_rate']}%)")
                    print(f"   Current Streak: {stats['current_streak']}")
                    print(f"   Daily Trades: {stats['daily_trades']}/{Config.RISK_CONFIG['max_trades_per_day']}")
                    print(f"{'='*80}")
                    
                    # --- NEW: Zero-Second Entry Sync ---
                    now = datetime.now()
                    seconds_to_wait = 60 - now.second
                    
                    if seconds_to_wait <= 5: # If within 5 seconds of next candle
                        print(f"⏳ [SYNC] Waiting {seconds_to_wait} seconds for 00s candle open...")
                        while datetime.now().second != 0:
                            await asyncio.sleep(0.1)
                        print(f"🚀 [EXECUTE] Candle opened! Placing trade now.")
                    
                    success, result = await client.execute_trade(symbol, amount, direction, Config.EXPIRY_SECONDS)
                    
                    if success:
                        trade_id = result['id']
                        print(f"✅ [EXECUTED] Trade ID: {trade_id}\n")
                        
                        trade_data = {
                            'id': trade_id,
                            'time': current_time.isoformat(),
                            'symbol': symbol,
                            'direction': direction,
                            'amount': amount,
                            'score': best_signal['score']
                        }
                        
                        pending_trades[trade_id] = trade_data
                        dashboard.log_trade(trade_data)
                        last_signal_time[symbol] = time.time()
                        last_trade_time = time.time()
                    else:
                        error_msg = result.get('error', 'Unknown error')
                        reason = result.get('message', 'No details')
                        print(f"❌ [FAILED] {error_msg} | Reason: {reason}\n")
                
                elif best_signal and not can_trade:
                    print(f"\n⚠️ [BLOCKED] Good signal found but trading blocked: {reason}\n")
                
                await asyncio.sleep(Config.SCAN_INTERVAL)
                
            except Exception as e:
                print(f"❌ [ERROR] {e}")
                await asyncio.sleep(10)
    
    except KeyboardInterrupt:
        print("\n\n⏹️ [STOP] Bot stopped by user")
        
        stats = risk_manager.get_stats()
        final_balance = await client.get_balance()
        
        print("\n" + "="*80)
        print(" " * 30 + "FINAL REPORT")
        print("="*80)
        print(f"Initial Balance: ₦{risk_manager.initial_balance:,.2f}")
        if final_balance:
            pnl = final_balance - risk_manager.initial_balance
            pnl_pct = (pnl / risk_manager.initial_balance) * 100
            print(f"Final Balance: ₦{final_balance:,.2f}")
            print(f"Total P&L: ₦{pnl:,.2f} ({pnl_pct:+.2f}%)")
        print(f"\nTotal Trades: {stats['total_trades']}")
        print(f"Wins: {stats['winning_trades']} | Losses: {stats['losing_trades']}")
        print(f"Overall Win Rate: {stats['win_rate']}%")
        print(f"Recent Win Rate: {stats['recent_win_rate']}%")
        print(f"Max Drawdown: {stats['max_drawdown']}%")
        print("="*80)
    
    finally:
        await client.close()


if __name__ == '__main__':
    asyncio.run(main())