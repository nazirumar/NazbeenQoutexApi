import pandas as pd
import asyncio
import time
import json
import os
import numpy as np
import threading
from flask import Flask, render_template_string
from dotenv import load_dotenv
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, List, Tuple
from collections import deque, defaultdict
from pyquotex.stable_api import Quotex
import sys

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
load_dotenv()

# ================================================================================
# CONFIGURATION SECTION - SET YOUR CREDENTIALS HERE
# ================================================================================

QUOTEX_EMAIL = os.getenv("EMAIL", "your_email@example.com")
QUOTEX_PASSWORD = os.getenv("PASSWORD", "your_password")

# Trading Settings
TIMEFRAME_1M = 60          # 1 minute in seconds
TIMEFRAME_5M = 300         # 5 minutes in seconds (for MTF confirmation)
CANDLE_COUNT = 200         # Number of candles to fetch
EXPIRY_SECONDS = 60        # Trade expiry time

# Currency Configuration (Nigerian Naira)
CURRENCY = "NGN"
USD_TO_NGN = 1500
MIN_TRADE_AMOUNT_USD = 1
MIN_TRADE_AMOUNT_NGN = MIN_TRADE_AMOUNT_USD * USD_TO_NGN

# Trading Pairs
SYMBOLS = [
    # OTC pairs (24/7 trading)
    "EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "AUDUSD_otc",
    "USDCAD_otc", "NZDUSD_otc", "USDCHF_otc", "EURGBP_otc",
    "BTCUSD_otc", "ETHUSD_otc",
    # Regular pairs (session-based)
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD",
    "USDCAD", "NZDUSD", "USDCHF",
]

# Risk Management Configuration
RISK_CONFIG = {
    'max_daily_loss_percent': 10,      # Maximum daily loss percentage
    'max_trades_per_day': 25,          # Maximum trades per day
    'max_consecutive_losses': 3,       # Stop after X losses in a row
    'risk_per_trade_percent': 2,       # Risk per trade percentage
    'min_trade_amount': MIN_TRADE_AMOUNT_NGN,
    'volatility_adjustment': True,     # Enable volatility-based sizing
}

# Trading Filters
MIN_SCORE_TO_TRADE = 9.0              # Minimum score to execute trade (dynamic)
MIN_INDICATORS_PASS = 4                # Minimum indicators that must agree
MIN_ADX = 30                          # Minimum ADX for trend strength (increased from 20)
ATR_SPIKE_MULTIPLIER = 2.5            # ATR spike detection threshold
SIGNAL_COOLDOWN = 300                 # Cooldown between trades on same pair (seconds)
SESSION_BUFFER_MINUTES = 30           # Avoid first/last 30min of sessions
REQUEST_DELAY = 0.5                   # Delay between API requests

# Pattern Scoring Weights
PATTERN_STRENGTH = {
    1: 2.8,  # Bullish Engulfing
    2: 2.8,  # Bearish Engulfing
    3: 3.2,  # Morning Star
    4: 3.2,  # Evening Star
    5: 2.5,  # P5 Pattern
    6: 3.5,  # Three White Soldiers
    7: 3.5,  # Three Black Crows
}

# ================================================================================
# PATTERN PERFORMANCE TRACKER
# ================================================================================

class PatternPerformanceTracker:
    """Track and analyze performance of each pattern"""
    
    def __init__(self):
        self.data_file = "pattern_performance.json"
        self.patterns = defaultdict(lambda: {
            'total': 0,
            'wins': 0,
            'losses': 0,
            'total_pnl': 0,
            'win_rate': 0,
            'avg_score': 0,
            'scores': []
        })
        self.load_data()
    
    def record_trade(self, pattern: str, score: float, result: str, pnl: float):
        """Record a completed trade"""
        p = self.patterns[pattern]
        p['total'] += 1
        p['scores'].append(score)
        p['avg_score'] = sum(p['scores']) / len(p['scores'])
        
        if result == 'win':
            p['wins'] += 1
        elif result == 'loss':
            p['losses'] += 1
        
        p['total_pnl'] += pnl
        p['win_rate'] = (p['wins'] / p['total'] * 100) if p['total'] > 0 else 0
        self.save_data()
    
    def get_pattern_multiplier(self, pattern: str) -> float:
        """Get score multiplier based on pattern performance"""
        if pattern not in self.patterns or self.patterns[pattern]['total'] < 5:
            return 1.0  # Not enough data
        
        win_rate = self.patterns[pattern]['win_rate']
        
        # Apply multiplier based on historical win rate
        if win_rate >= 70:
            return 1.3      # Excellent performance
        elif win_rate >= 60:
            return 1.15     # Good performance
        elif win_rate >= 50:
            return 1.0      # Average performance
        elif win_rate >= 40:
            return 0.85     # Below average
        else:
            return 0.7      # Poor performance
    
    def should_trade_pattern(self, pattern: str) -> Tuple[bool, str]:
        """Check if pattern should be traded based on performance"""
        if pattern not in self.patterns or self.patterns[pattern]['total'] < 10:
            return True, "Insufficient data"
        
        # Block patterns with very poor performance
        if self.patterns[pattern]['win_rate'] < 30 and self.patterns[pattern]['total'] >= 20:
            return False, f"Poor WR: {self.patterns[pattern]['win_rate']:.1f}%"
        
        return True, "OK"
    
    def get_stats(self) -> Dict:
        """Get performance statistics for all patterns"""
        stats = {}
        for pattern, data in self.patterns.items():
            if data['total'] > 0:
                stats[pattern] = {
                    'trades': data['total'],
                    'win_rate': round(data['win_rate'], 1),
                    'pnl': round(data['total_pnl'], 2),
                    'avg_score': round(data['avg_score'], 2)
                }
        return stats
    
    def save_data(self):
        """Save statistics to file"""
        try:
            data = {k: dict(v) for k, v in self.patterns.items()}
            with open(self.data_file, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"[ERROR] Saving pattern data: {e}")
    
    def load_data(self):
        """Load statistics from file"""
        if not os.path.exists(self.data_file):
            return
        try:
            with open(self.data_file, 'r') as f:
                data = json.load(f)
            for pattern, stats in data.items():
                self.patterns[pattern] = defaultdict(lambda: 0, stats)
        except Exception as e:
            print(f"[ERROR] Loading pattern data: {e}")

# ================================================================================
# MARKET REGIME DETECTOR
# ================================================================================

class MarketRegimeDetector:
    """Detect current market conditions"""
    
    @staticmethod
    def detect_regime(close, high, low, period=20) -> Dict:
        """
        Classify market regime based on ADX and ATR
        Returns: regime type, quality rating, and metrics
        """
        c = np.array(close)
        h = np.array(high)
        l = np.array(low)
        
        # Calculate ATR (Average True Range)
        tr = np.maximum.reduce([
            h - l, 
            np.abs(h - np.roll(c, 1)), 
            np.abs(l - np.roll(c, 1))
        ])
        atr = pd.Series(tr).rolling(14).mean().values[-1]
        atr_pct = (atr / c[-1]) * 100
        
        # Calculate ADX (Average Directional Index)
        plus_dm = np.diff(h, prepend=h[0])
        minus_dm = np.diff(l, prepend=l[0])
        plus_dm = np.where((plus_dm > minus_dm) & (plus_dm > 0), plus_dm, 0)
        minus_dm = np.where((minus_dm > plus_dm) & (minus_dm > 0), minus_dm, 0)
        
        atr_series = pd.Series(tr).rolling(14).mean().values
        plus_di = 100 * pd.Series(plus_dm).rolling(14).mean().values / (atr_series + 1e-10)
        minus_di = 100 * pd.Series(minus_dm).rolling(14).mean().values / (atr_series + 1e-10)
        dx = 100 * np.abs(plus_di - minus_di) / (plus_di + minus_di + 1e-10)
        adx = pd.Series(dx).rolling(14).mean().values[-1]
        
        # Classify market regime
        if adx > 35 and atr_pct > 0.5:
            regime = "STRONG_TREND"
            quality = "EXCELLENT"
        elif adx > 30 and atr_pct > 0.3:
            regime = "TRENDING"
            quality = "GOOD"
        elif adx < 20 and atr_pct < 0.3:
            regime = "RANGING"
            quality = "POOR"
        elif atr_pct > 1.0:
            regime = "VOLATILE"
            quality = "DANGEROUS"
        else:
            regime = "MIXED"
            quality = "MODERATE"
        
        return {
            'regime': regime,
            'quality': quality,
            'adx': round(adx, 1),
            'atr_pct': round(atr_pct, 3)
        }

# ================================================================================
# MARKET SESSION MANAGER
# ================================================================================

class MarketSession:
    """Manage trading sessions and detect stable periods"""
    
    OTC_PAIRS = [
        "EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "AUDUSD_otc",
        "USDCAD_otc", "NZDUSD_otc", "USDCHF_otc", "EURGBP_otc",
        "EURJPY_otc", "GBPJPY_otc", "BTCUSD_otc", "ETHUSD_otc"
    ]
    
    SESSIONS = {
        'SYDNEY': {'start': 22, 'end': 7},
        'TOKYO': {'start': 0, 'end': 9},
        'LONDON': {'start': 8, 'end': 17},
        'NEW_YORK': {'start': 13, 'end': 22}
    }
    
    @staticmethod
    def is_otc_pair(symbol: str) -> bool:
        """Check if symbol is an OTC pair"""
        return symbol in MarketSession.OTC_PAIRS or '_otc' in symbol.lower()
    
    @staticmethod
    def is_weekend(utc_dt: datetime) -> bool:
        """Check if it's weekend (Friday 21:00 UTC to Sunday 22:00 UTC)"""
        weekday = utc_dt.weekday()
        hour = utc_dt.hour
        
        if weekday == 4 and hour >= 21:  # Friday night
            return True
        if weekday == 5:  # Saturday
            return True
        if weekday == 6 and hour < 22:  # Sunday before 22:00
            return True
        return False
    
    @staticmethod
    def get_active_session(utc_dt: datetime) -> Optional[str]:
        """Get currently active trading session"""
        if MarketSession.is_weekend(utc_dt):
            return None
        
        utc_hour = utc_dt.hour
        for session, times in MarketSession.SESSIONS.items():
            start, end = times['start'], times['end']
            if start > end:  # Session crosses midnight
                if utc_hour >= start or utc_hour < end:
                    return session
            else:
                if start <= utc_hour < end:
                    return session
        return None
    
    @staticmethod
    def is_session_stable(utc_dt: datetime) -> Tuple[bool, str]:
        """
        Check if we're in a stable trading period
        Avoid first/last 30 minutes of sessions (high volatility)
        """
        session = MarketSession.get_active_session(utc_dt)
        if not session:
            return True, "OTC trading period"
        
        hour = utc_dt.hour
        minute = utc_dt.minute
        session_times = MarketSession.SESSIONS[session]
        start_hour = session_times['start']
        end_hour = session_times['end']
        
        # Check if within first 30 minutes of session opening
        if hour == start_hour and minute < SESSION_BUFFER_MINUTES:
            return False, f"{session} opening - high volatility"
        
        # Check if within last 30 minutes before session closing
        if end_hour > start_hour:  # Normal session (doesn't cross midnight)
            if hour == end_hour - 1 and minute >= (60 - SESSION_BUFFER_MINUTES):
                return False, f"{session} closing - high volatility"
        
        return True, "Stable period"

# ================================================================================
# DASHBOARD DATA & SERVER
# ================================================================================

# Global data for dashboard
dashboard_data = {
    'balance': 0,
    'total_trades': 0,
    'wins': 0,
    'losses': 0,
    'win_rate': 0,
    'current_streak': 0,
    'daily_pnl': 0,
    'max_drawdown': 0,
    'last_update': 'Never',
    'status': 'Initializing...',
    'active_pairs': 0,
    'recent_trades': deque(maxlen=10),
    'mode': 'DEMO'
}

DASHBOARD_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Buffalo Pro v6.0 Dashboard</title>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="refresh" content="5">
    <style>
        :root {
            --bg: #0f172a;
            --card: #1e293b;
            --accent: #38bdf8;
            --green: #4ade80;
            --red: #f87171;
            --text: #f8fafc;
            --muted: #94a3b8;
        }
        body { font-family: 'Inter', system-ui, sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 20px; }
        .container { max-width: 1000px; margin: 0 auto; }
        .header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; background: var(--card); padding: 20px; border-radius: 12px; border: 1px solid #334155; }
        .status-badge { background: #064e3b; color: var(--green); padding: 4px 12px; border-radius: 20px; font-size: 0.8rem; font-weight: bold; border: 1px solid var(--green); }
        .stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 15px; margin-bottom: 20px; }
        .stat-card { background: var(--card); padding: 20px; border-radius: 12px; border: 1px solid #334155; }
        .stat-label { color: var(--muted); font-size: 0.85rem; margin-bottom: 5px; }
        .stat-value { font-size: 1.5rem; font-weight: 700; color: var(--accent); }
        .win { color: var(--green); }
        .loss { color: var(--red); }
        .trade-table { width: 100%; border-collapse: collapse; background: var(--card); border-radius: 12px; overflow: hidden; border: 1px solid #334155; }
        .trade-table th { text-align: left; padding: 12px 15px; background: #334155; color: var(--muted); font-size: 0.8rem; text-transform: uppercase; }
        .trade-table td { padding: 12px 15px; border-bottom: 1px solid #334155; }
        .footer { text-align: center; margin-top: 30px; color: var(--muted); font-size: 0.8rem; }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <div>
                <h1 style="margin:0; font-size: 1.2rem;">🚀 BUFFALO PRO <span style="color:var(--accent)">v6.0</span></h1>
                <p style="margin:5px 0 0 0; color:var(--muted); font-size:0.8rem">Production Ready • Render Deployment</p>
            </div>
            <div style="text-align:right">
                <span class="status-badge">{{ data.status }}</span>
                <p style="margin:5px 0 0 0; color:var(--muted); font-size:0.7rem">Last Update: {{ data.last_update }}</p>
            </div>
        </div>

        <div class="stats-grid">
            <div class="stat-card">
                <div class="stat-label">Wallet Balance ({{ data.mode }})</div>
                <div class="stat-value">₦{{ "{:,.2f}".format(data.balance) }}</div>
            </div>
            <div class="stat-card">
                <div class="stat-label">Total P&L</div>
                <div class="stat-value {{ 'win' if data.daily_pnl >= 0 else 'loss' }}">
                    ₦{{ "{:,.2f}".format(data.daily_pnl) }}
                </div>
            </div>
            <div class="stat-card">
                <div class="stat-label">Win Rate</div>
                <div class="stat-value">{{ data.win_rate }}%</div>
            </div>
            <div class="stat-card">
                <div class="stat-label">Active Pairs</div>
                <div class="stat-value">{{ data.active_pairs }}</div>
            </div>
        </div>

        <h3 style="margin-bottom: 10px;">Recent Signals & Trades</h3>
        <table class="trade-table">
            <thead>
                <tr>
                    <th>Time</th>
                    <th>Symbol</th>
                    <th>Type</th>
                    <th>Amount</th>
                    <th>Result</th>
                </tr>
            </thead>
            <tbody>
                {% for trade in data.recent_trades %}
                <tr>
                    <td>{{ trade.time }}</td>
                    <td><b>{{ trade.symbol }}</b></td>
                    <td><span class="{{ 'win' if trade.direction == 'call' else 'loss' }}">{{ trade.direction.upper() }}</span></td>
                    <td>₦{{ "{:,.2f}".format(trade.amount) }}</td>
                    <td><span class="{{ 'win' if trade.result == 'win' else 'loss' if trade.result == 'loss' else 'muted' }}">{{ trade.result.upper() }}</span></td>
                </tr>
                {% endfor %}
            </tbody>
        </table>

        <div class="footer">
            &copy; 2026 Nazbeen AI • Buffalo Pro Trading System
        </div>
    </div>
</body>
</html>
"""

class DashboardServer:
    def __init__(self, port=10000):
        self.app = Flask(__name__)
        self.port = port
        self.define_routes()

    def define_routes(self):
        @self.app.route('/')
        def index():
            return render_template_string(DASHBOARD_TEMPLATE, data=dashboard_data)

    def run(self):
        # Use simple WSGI server for dashboard
        from werkzeug.serving import run_simple
        run_simple('0.0.0.0', self.port, self.app, threaded=True, use_reloader=False)

    @staticmethod
    def start_in_background():
        # Render provides PORT env var, fallback to 10000
        port = int(os.environ.get("PORT", 10000))
        server = DashboardServer(port)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        print(f"🌐 [DASHBOARD] Web interface starting on port {port}...")
        return server

# ================================================================================
# QUOTEX CLIENT
# ================================================================================

class QuotexClient:
    """Wrapper for pyquotex library with session and Render support"""
    
    def __init__(self, email: str, password: str, session_file: str = "session.json"):
        self.email = email
        self.password = password
        self.session_file = session_file
        self.client = Quotex(email=email, password=password)
        self.is_connected = False
        self.account_type = "PRACTICE"  # Change to "REAL" when ready

    async def connect(self) -> bool:
        """Connect with session-first logic and Render support"""
        
        # Detect if we are on Render or similar restricted environments
        is_restricted = os.getenv("RENDER") == "true" or os.getenv("SESSION_ONLY") == "true"
        
        # Try loading session first using standalone handler
        session_loaded = False
        if SessionHandler:
            if SessionHandler.inject_session(self.client, self.session_file):
                print(f"✅ [SESSION] Connection ready via session handler.")
                session_loaded = True
            else:
                print(f"ℹ️ [SESSION] No valid session found or injection failed.")
        
        if session_loaded:
            # Try to connect with injected session
            try:
                # Add timeout to prevent hanging
                check, reason = await asyncio.wait_for(
                    self.client.connect(), 
                    timeout=30.0
                )
                
                if check:
                    print("✅ [SESSION] WebSocket connected successfully")
                    self.is_connected = True
                    return True
                else:
                    print(f"⚠️ [SESSION] WebSocket failed: {reason}")
                    
                    # If on Render, can't retry with Playwright
                    if is_restricted:
                        print("❌ [CRITICAL] Session expired. Please update session.json")
                        print("💡 Run session generator locally and upload new session.json")
                        return False
                    
                    # Not restricted - try standard login
                    print("🔄 [AUTH] Attempting standard login...")
                    
            except asyncio.TimeoutError:
                print("⚠️ [SESSION] Connection timeout")
                if is_restricted:
                    print("❌ [CRITICAL] Session may be expired. Please update session.json")
                    return False
                    
            except Exception as e:
                print(f"⚠️ [SESSION] Connection error: {e}")
                if is_restricted:
                    print("❌ [CRITICAL] Please update session.json")
                    return False

        # Fallback to standard login if NOT in restricted mode
        if not is_restricted:
            print(f"🔄 [AUTH] Attempting standard login (Playwright/Requests)...")
            try:
                check, reason = await self.client.connect()
                if check:
                    print(f"✅ Connected to Quotex as {self.email}")
                    
                    # Save new session for future use
                    if SessionHandler:
                        SessionHandler.save_session(self.client, self.session_file)
                        print("💾 [SESSION] New session saved")
                    
                    self.is_connected = True
                    return True
                else:
                    print(f"❌ Connection failed: {reason}")
                    return False
            except Exception as e:
                print(f"❌ Connection error: {e}")
                return False
        
        return False

    async def get_balance(self) -> Optional[float]:
        """Get current account balance"""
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
            return None
    
    async def get_candles(self, pair: str, timeframe: int = 60, limit: int = 150) -> Optional[List[Dict]]:
        """Fetch candle data for analysis"""
        try:
            if not self.is_connected:
                return None
            
            candles = await self.client.get_candle_v2(pair, timeframe)
            
            if not candles:
                return None
            
            # Format candles to standard structure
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
            return None
    
    async def execute_trade(self, pair: str, amount: float, direction: str, duration: int) -> Tuple[bool, Dict]:
        """Execute a trade"""
        try:
            if not self.is_connected:
                return False, {"error": "Not connected"}
            
            status, trade_id = await self.client.buy(amount, pair, direction, duration)
            
            if status:
                return True, {
                    "id": trade_id,
                    "result": "success",
                    "message": f"Trade executed: {trade_id}"
                }
            else:
                return False, {
                    "error": "Trade execution failed",
                    "message": trade_id
                }
        except Exception as e:
            return False, {"error": str(e)}
    
    async def get_trade_status(self, trade_id: str) -> Optional[Dict]:
        """Check trade result"""
        try:
            if not self.is_connected:
                return None
            
            history = await self.client.get_history()
            if not history:
                return None
            
            for deal in history:
                # Handle both string IDs and dict comparisons
                deal_id = str(deal.get('id', deal.get('ticket', '')))
                
                if deal_id == str(trade_id):
                    profit = float(deal.get('profit', deal.get('profitAmount', 0)))
                    
                    if profit > 0:
                        status = 'win'
                    elif profit < 0:
                        status = 'loss'
                    else:
                        status = 'equal'
                    
                    return {
                        'status': status,
                        'profit': profit,
                        'amount': float(deal.get('amount', 0))
                    }
            
            return None
        except Exception as e:
            return None
    
    async def close(self):
        """Close connection"""
        try:
            if self.is_connected:
                await self.client.close()
                self.is_connected = False
                print("✅ Connection closed")
        except Exception as e:
            print(f"❌ Error closing connection: {e}")

# ================================================================================
# RISK MANAGER
# ================================================================================

class RiskManager:
    """Advanced risk management with volatility adjustment"""
    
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
        
        # Load saved data
        self.data_file = "bot_stats.json"
        self.load_data()
    
    def update_balance(self, balance: float):
        """Update current balance and calculate drawdown"""
        self.current_balance = balance
        drawdown = ((self.initial_balance - balance) / self.initial_balance) * 100
        self.max_drawdown = max(self.max_drawdown, drawdown)
        
        # Update dashboard
        dashboard_data['balance'] = balance
        dashboard_data['max_drawdown'] = round(self.max_drawdown, 2)
        dashboard_data['last_update'] = datetime.now().strftime('%H:%M:%S')
    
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
        
        # Update dashboard
        stats = self.get_stats()
        dashboard_data['wins'] = stats['winning_trades']
        dashboard_data['losses'] = stats['losing_trades']
        dashboard_data['win_rate'] = stats['win_rate']
        dashboard_data['total_trades'] = stats['total_trades']
        dashboard_data['current_streak'] = stats['current_streak']
        dashboard_data['daily_pnl'] = stats['daily_pnl']
        
        dashboard_data['recent_trades'].appendleft({
            'time': trade['time'].strftime('%H:%M:%S'),
            'symbol': symbol,
            'direction': direction,
            'amount': amount,
            'result': result
        })
        
        self.save_data()
    
    def can_trade(self) -> Tuple[bool, str]:
        """Check if trading is allowed"""
        # Check daily loss limit
        daily_loss_percent = (abs(self.daily_pnl) / self.initial_balance) * 100
        if self.daily_pnl < 0 and daily_loss_percent >= self.config['max_daily_loss_percent']:
            return False, f"Daily loss limit reached ({daily_loss_percent:.1f}%)"
        
        # Check max trades per day
        if len(self.daily_trades) >= self.config['max_trades_per_day']:
            return False, f"Max trades per day reached"
        
        # Check consecutive losses
        if self.current_streak <= -self.config['max_consecutive_losses']:
            return False, f"Max consecutive losses reached"
        
        # Check minimum balance
        if self.current_balance < self.initial_balance * 0.5:
            return False, "Balance too low (50% of initial)"
        
        return True, "OK"
    
    def calculate_position_size(self, atr_pct: float = None, regime_quality: str = "GOOD") -> float:
        """
        Calculate position size with volatility adjustment
        
        Args:
            atr_pct: ATR as percentage of price
            regime_quality: Market regime quality (EXCELLENT/GOOD/MODERATE/POOR/DANGEROUS)
        """
        base_risk = (self.current_balance * self.config['risk_per_trade_percent']) / 100
        
        # Adjust for winning/losing streak
        if self.current_streak < 0:
            # Reduce size after losses
            reduction_factor = 1 - (abs(self.current_streak) * 0.2)
            base_risk *= max(0.5, reduction_factor)
        elif self.current_streak > 0:
            # Increase size after wins
            increase_factor = 1 + (self.current_streak * 0.1)
            base_risk *= min(1.5, increase_factor)
        
        # Volatility adjustment
        if self.config['volatility_adjustment'] and atr_pct is not None:
            if atr_pct > 1.0:  # Very high volatility
                base_risk *= 0.6
            elif atr_pct > 0.7:  # High volatility
                base_risk *= 0.8
            elif atr_pct < 0.3:  # Low volatility
                base_risk *= 1.2
        
        # Market regime adjustment
        if regime_quality == "EXCELLENT":
            base_risk *= 1.2
        elif regime_quality == "POOR":
            base_risk *= 0.7
        elif regime_quality == "DANGEROUS":
            base_risk *= 0.5
        
        # Ensure minimum amount
        min_amount = self.config['min_trade_amount']
        base_risk = max(min_amount, base_risk)
        
        # Round to nearest 100
        base_risk = round(base_risk / 100) * 100
        
        return base_risk
    
    def reset_daily_stats(self):
        """Reset daily statistics"""
        self.daily_trades = []
        self.daily_pnl = 0
    
    def get_stats(self) -> Dict:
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
    
    def save_data(self):
        """Save statistics to file"""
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
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"❌ Error saving data: {e}")
    
    def load_data(self):
        """Load statistics from file"""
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
                print(f"📅 New trading day - Daily stats reset")
                self.reset_daily_stats()
        except Exception as e:
            print(f"❌ Error loading data: {e}")

# ================================================================================
# TECHNICAL INDICATORS
# ================================================================================

def get_atr_analysis(close, high, low, period=14) -> Dict:
    """Calculate ATR with spike detection"""
    h = np.array(high)
    l = np.array(low)
    c = np.array(close)
    
    # True Range
    tr = np.maximum.reduce([
        h - l, 
        np.abs(h - np.roll(c, 1)), 
        np.abs(l - np.roll(c, 1))
    ])
    
    # Average True Range
    atr = pd.Series(tr).rolling(period).mean().values
    current_atr = atr[-1]
    avg_atr = np.mean(atr[-20:])
    atr_pct = (current_atr / c[-1]) * 100
    
    # Detect spike (unusual volatility)
    is_spike = current_atr > (avg_atr * ATR_SPIKE_MULTIPLIER)
    
    return {
        'atr': current_atr,
        'atr_pct': atr_pct,
        'avg_atr': avg_atr,
        'is_spike': is_spike,
        'spike_ratio': current_atr / (avg_atr + 1e-10)
    }

def get_trend_filter(close, high, low) -> Dict:
    """Calculate trend indicators (ADX, EMA200, DI)"""
    c = np.array(close)
    h = np.array(high)
    l = np.array(low)
    
    # EMA 200
    ema200 = pd.Series(c).ewm(span=200, adjust=False).mean().values[-1]
    price = c[-1]
    
    # Directional Movement
    plus_dm = np.diff(h, prepend=h[0])
    minus_dm = np.diff(l, prepend=l[0])
    plus_dm = np.where((plus_dm > minus_dm) & (plus_dm > 0), plus_dm, 0)
    minus_dm = np.where((minus_dm > plus_dm) & (minus_dm > 0), minus_dm, 0)
    
    # True Range and ATR
    tr = np.maximum.reduce([h - l, np.abs(h - np.roll(c, 1)), np.abs(l - np.roll(c, 1))])
    atr = pd.Series(tr).rolling(14).mean().values
    
    # Directional Indicators
    plus_di = 100 * pd.Series(plus_dm).rolling(14).mean().values / (atr + 1e-10)
    minus_di = 100 * pd.Series(minus_dm).rolling(14).mean().values / (atr + 1e-10)
    
    # ADX
    dx = 100 * np.abs(plus_di - minus_di) / (plus_di + minus_di + 1e-10)
    adx = pd.Series(dx).rolling(14).mean().values[-1]
    
    # Trend classification
    trend = "UP" if price > ema200 else "DOWN" if price < ema200 else "SIDEWAYS"
    
    return {
        'trend': trend,
        'adx': adx,
        'plus_di': plus_di[-1],
        'minus_di': minus_di[-1],
        'ema200': ema200,
        'price': price
    }

def get_indicators(close, high, low) -> Dict:
    """Calculate standard indicators (RSI, MACD, Stochastic)"""
    c, h, l = np.array(close), np.array(high), np.array(low)
    
    # Stochastic
    low14 = pd.Series(l).rolling(14).min().values
    high14 = pd.Series(h).rolling(14).max().values
    k = 100 * (c - low14) / (high14 - low14 + 1e-8)
    d = pd.Series(k).rolling(3).mean().values
    
    # RSI
    delta = np.diff(c, prepend=c[0])
    up, down = delta.clip(min=0), np.abs(delta.clip(max=0))
    roll_up = pd.Series(up).rolling(14).mean().values
    roll_down = pd.Series(down).rolling(14).mean().values
    rs = roll_up / (roll_down + 1e-8)
    rsi = 100 - (100 / (1 + rs))
    
    # MACD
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

def get_bollinger_bands(close, period=20, std_dev=2) -> Dict:
    """Calculate Bollinger Bands"""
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

def get_volume_profile(close, high, low, period=20) -> Dict:
    """Calculate Volume-weighted momentum"""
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

def get_supertrend(close, high, low, period=10, multiplier=3) -> Dict:
    """Calculate SuperTrend indicator"""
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

def get_ichimoku_cloud(close, high, low) -> Dict:
    """Calculate Ichimoku Cloud"""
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

def get_money_flow_index(close, high, low, period=14) -> Dict:
    """Calculate Money Flow Index (MFI)"""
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

def check_mtf_confirmation(df_1m, df_5m, is_buy: bool) -> Tuple[bool, float]:
    """
    Multi-timeframe confirmation
    Check if 5-minute timeframe agrees with 1-minute signal
    """
    if df_5m is None or len(df_5m) < 50:
        return True, 0  # Allow trade if no 5m data
    
    # Get 5m trend and indicators
    trend_5m = get_trend_filter(df_5m['close'], df_5m['high'], df_5m['low'])
    ind_5m = get_indicators(df_5m['close'], df_5m['high'], df_5m['low'])
    
    bonus = 0
    
    if is_buy:
        # Check 5m alignment for BUY signals
        if trend_5m['trend'] == "UP" and trend_5m['adx'] > 25:
            bonus += 0.8
        if ind_5m['rsi'] < 60:
            bonus += 0.4
        if ind_5m['macd'] > ind_5m['signal']:
            bonus += 0.5
        
        # Require at least moderate confirmation
        if bonus >= 1.2:
            return True, bonus
        elif bonus >= 0.4:
            return True, bonus * 0.5
        else:
            return False, 0
    else:
        # Check 5m alignment for SELL signals
        if trend_5m['trend'] == "DOWN" and trend_5m['adx'] > 25:
            bonus += 0.8
        if ind_5m['rsi'] > 40:
            bonus += 0.4
        if ind_5m['macd'] < ind_5m['signal']:
            bonus += 0.5
        
        # Require at least moderate confirmation
        if bonus >= 1.2:
            return True, bonus
        elif bonus >= 0.4:
            return True, bonus * 0.5
        else:
            return False, 0

# ================================================================================
# CANDLESTICK PATTERNS
# ================================================================================

def p5(c, col, h, l, o, k, d):
    """P5 Pattern - Stack continuation after pullback"""
    if len(col) < 7:
        return None
    
    greens = np.sum(col[-7:] == 'green')
    reds = np.sum(col[-7:] == 'red')
    
    if greens >= 5 and col[-1] == 'green' and min(l[-greens:]) > min(l[-greens-3:-greens]):
        return "BUY P5", 5.5
    if reds >= 5 and col[-1] == 'red' and max(h[-reds:]) < max(h[-reds-3:-reds]):
        return "SELL P5", 5.5
    
    return None

def bullish_engulfing(c, col, h, l, o, k, d):
    """Bullish Engulfing - Strong reversal pattern"""
    if len(col) < 6:
        return None
    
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
                return "BUY ENGULFING", 7.0
            return "BUY ENGULFING", 5.8
    
    return None

def bearish_engulfing(c, col, h, l, o, k, d):
    """Bearish Engulfing - Strong reversal pattern"""
    if len(col) < 6:
        return None
    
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
                return "SELL ENGULFING", 7.0
            return "SELL ENGULFING", 5.8
    
    return None

def morning_star(c, col, h, l, o, k, d):
    """Morning Star - Powerful 3-candle bullish reversal"""
    if len(col) < 8:
        return None
    
    recent_reds = np.sum(col[-8:-3] == 'red')
    if recent_reds < 3:
        return None
    
    c1_body = abs(c[-3] - o[-3])
    c1_range = h[-3] - l[-3]
    if col[-3] != 'red' or c1_body < c1_range * 0.6:
        return None
    
    c2_body = abs(c[-2] - o[-2])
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
                return "BUY MORNING_STAR", 7.5
            return "BUY MORNING_STAR", 6.3
    
    return None

def evening_star(c, col, h, l, o, k, d):
    """Evening Star - Powerful 3-candle bearish reversal"""
    if len(col) < 8:
        return None
    
    recent_greens = np.sum(col[-8:-3] == 'green')
    if recent_greens < 3:
        return None
    
    c1_body = abs(c[-3] - o[-3])
    c1_range = h[-3] - l[-3]
    if col[-3] != 'green' or c1_body < c1_range * 0.6:
        return None
    
    c2_body = abs(c[-2] - o[-2])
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
                return "SELL EVENING_STAR", 7.5
            return "SELL EVENING_STAR", 6.3
    
    return None

def three_white_soldiers(c, col, h, l, o, k, d):
    """Three White Soldiers - Very strong bullish continuation"""
    if len(col) < 6:
        return None
    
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
            return "BUY THREE_SOLDIERS", 7.8
        return "BUY THREE_SOLDIERS", 6.8
    
    return "BUY THREE_SOLDIERS", 6.0

def three_black_crows(c, col, h, l, o, k, d):
    """Three Black Crows - Very strong bearish continuation"""
    if len(col) < 6:
        return None
    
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
            return "SELL THREE_CROWS", 7.8
        return "SELL THREE_CROWS", 6.8
    
    return "SELL THREE_CROWS", 6.0

# List of all pattern functions
PATTERN_CHECKS = [
    bullish_engulfing,
    bearish_engulfing,
    morning_star,
    evening_star,
    p5,
    three_white_soldiers,
    three_black_crows
]

# ================================================================================
# DATA FETCHING
# ================================================================================

async def get_candles(client: QuotexClient, symbol: str, timeframe: int, working_symbols: set, failed_symbols: set) -> Optional[pd.DataFrame]:
    """Fetch and format candle data"""
    if symbol in failed_symbols:
        return None
    
    try:
        candles = await client.get_candles(symbol, timeframe, CANDLE_COUNT)
        
        if not candles or len(candles) < 50:
            if candles is not None and len(candles) == 0:
                failed_symbols.add(symbol)
            return None
        
        if symbol not in working_symbols:
            working_symbols.add(symbol)
        
        candles = candles[-CANDLE_COUNT:]
        df = pd.DataFrame(candles)
        
        # Validate columns
        required_cols = ['open', 'high', 'low', 'close']
        for col in required_cols:
            if col not in df.columns:
                failed_symbols.add(symbol)
                return None
        
        # Convert to numeric
        for col in required_cols:
            df[col] = pd.to_numeric(df[col], errors='coerce')
        
        # Check for NaN values
        if df[required_cols].isna().any().any():
            failed_symbols.add(symbol)
            return None
        
        # Add timestamp
        if 'time' in df.columns:
            df['time'] = pd.to_datetime(df['time'], unit='s')
        elif 'timestamp' in df.columns:
            df['time'] = pd.to_datetime(df['timestamp'], unit='s')
        else:
            df['time'] = pd.date_range(end=datetime.now(), periods=len(df), freq='1min')
        
        # Add color column
        df['color'] = np.where(df['close'] > df['open'], 'green', 'red')
        
        return df
        
    except Exception as e:
        failed_symbols.add(symbol)
        return None

# ================================================================================
# TRADE RESULT CHECKER
# ================================================================================

async def check_trade_results(client: QuotexClient, pending_trades: dict, risk_manager: RiskManager, pattern_tracker: PatternPerformanceTracker):
    """Check and update pending trade results"""
    for trade_id, trade_data in list(pending_trades.items()):
        try:
            data = await client.get_trade_status(trade_id)
            
            if data and data.get('status') in ['win', 'loss', 'equal']:
                result = data.get('status')
                profit = data.get('profit', 0)
                
                # Calculate PnL
                if result == 'win':
                    pnl = profit
                elif result == 'equal':
                    pnl = 0
                else:
                    pnl = -trade_data['amount']
                
                # Update risk manager
                risk_manager.log_trade(
                    trade_data['symbol'],
                    trade_data['direction'],
                    trade_data['amount'],
                    result,
                    pnl
                )
                
                # Track pattern performance
                pattern_tracker.record_trade(
                    trade_data['pattern'],
                    trade_data['score'],
                    result,
                    pnl
                )
                
                # Remove from pending
                del pending_trades[trade_id]
                
                # Print result
                color = "✅" if result == 'win' else "⚖️" if result == 'equal' else "❌"
                print(f"\n{color} [RESULT] {trade_data['symbol']} -> {result.upper()} | P&L: ₦{pnl:,.2f}")
                
                # Show pattern stats after each trade
                if result in ['win', 'loss']:
                    pattern_stats = pattern_tracker.patterns[trade_data['pattern']]
                    if pattern_stats['total'] >= 5:
                        print(f"   📊 Pattern '{trade_data['pattern']}': {pattern_stats['wins']}/{pattern_stats['total']} trades ({pattern_stats['win_rate']:.1f}% WR)")
                
        except Exception as e:
            pass  # Continue checking other trades

# ================================================================================
# MAIN TRADING LOOP
# ================================================================================

async def main():
    """Main trading bot logic"""
    
    # Initialize tracking variables
    global MIN_SCORE_TO_TRADE
    
    working_symbols = set()
    failed_symbols = set()
    pending_trades = {}
    last_signal_time = {}
    last_analyzed = {}
    
    print("=" * 70)
    print("🚀 BUFFALO PRO v6.0 - ELITE PROFESSIONAL TRADING BOT")
    print("=" * 70)
    print("✅ ATR Spike Filter")
    print("✅ Session Opening/Closing Filter")
    print("✅ Multi-Timeframe Confirmation (1m + 5m)")
    print("✅ Volatility-Adjusted Position Sizing")
    print("✅ Dynamic Score Threshold")
    print("✅ Pattern Performance Tracking")
    print("✅ Enhanced ADX (30+ requirement)")
    print("=" * 70)
    print(f"💰 Currency: {CURRENCY} (1 USD = ₦{USD_TO_NGN:,})")
    print(f"💵 Min Trade: ₦{MIN_TRADE_AMOUNT_NGN:,} (${MIN_TRADE_AMOUNT_USD})")
    print("=" * 70)
    
    # Initialize clients
    print("\n🔌 Connecting to Quotex...")
    quotex_client = QuotexClient(QUOTEX_EMAIL, QUOTEX_PASSWORD)
    connected = await quotex_client.connect()
    
    if not connected:
        print("❌ Failed to connect to Quotex")
        print("   Please check your email and password in the CONFIG section")
        return
    
    # Get balance
    balance = await quotex_client.get_balance()
    if balance is None:
        print("❌ Failed to get balance")
        return
    
    print(f"✅ Balance: ₦{balance:,.2f} (${balance/USD_TO_NGN:,.2f})")
    
    # Update initial dashboard state
    dashboard_data['balance'] = balance
    dashboard_data['mode'] = quotex_client.account_type
    dashboard_data['status'] = 'Active'
    
    # Start Dashboard Server
    DashboardServer.start_in_background()

    # Initialize managers
    risk_manager = RiskManager(balance, RISK_CONFIG)
    pattern_tracker = PatternPerformanceTracker()
    
    print("\n🛡️ Risk Management Initialized")
    print(f"   ├─ Volatility-Adjusted Sizing: ENABLED")
    print(f"   ├─ Max Daily Loss: {RISK_CONFIG['max_daily_loss_percent']}%")
    print(f"   ├─ Risk/Trade: {RISK_CONFIG['risk_per_trade_percent']}%")
    print(f"   └─ Max Consecutive Losses: {RISK_CONFIG['max_consecutive_losses']}")
    
    # Test symbols
    print(f"\n🔍 Testing {len(SYMBOLS)} trading pairs...")
    print("=" * 70)
    
    for symbol in SYMBOLS:
        df = await get_candles(quotex_client, symbol, TIMEFRAME_1M, working_symbols, failed_symbols)
        if df is not None:
            print(f"✅ {symbol} - {len(df)} candles loaded")
        await asyncio.sleep(REQUEST_DELAY)
    
    print("=" * 70)
    
    if not working_symbols:
        print("❌ No working symbols found!")
        return
    
    print(f"✅ {len(working_symbols)} pairs ready for trading")
    
    # Show pattern performance
    pattern_stats = pattern_tracker.get_stats()
    if pattern_stats:
        print("\n📊 Pattern Performance History:")
        for pattern, stats in pattern_stats.items():
            print(f"   {pattern}: {stats['trades']} trades | WR: {stats['win_rate']}% | P&L: ₦{stats['pnl']:,.2f}")
    
    print("\n" + "=" * 70)
    print("🤖 Bot started - Scanning for trade opportunities...")
    print("=" * 70 + "\n")
    
    scan_count = 0
    last_daily_reset = datetime.now(timezone.utc).date()
    last_threshold_adjustment = time.time()
    
    try:
        while True:
            try:
                # Check pending trade results
                await check_trade_results(quotex_client, pending_trades, risk_manager, pattern_tracker)
                
                current_utc = datetime.now(timezone.utc)
                
                # Dynamic threshold adjustment (every hour)
                if time.time() - last_threshold_adjustment > 3600:
                    stats = risk_manager.get_stats()
                    if stats['total_trades'] >= 20:
                        if stats['win_rate'] < 45:
                            MIN_SCORE_TO_TRADE = min(9.5, MIN_SCORE_TO_TRADE + 0.2)
                            print(f"\n⬆️ Increasing threshold to {MIN_SCORE_TO_TRADE} (WR: {stats['win_rate']}%)\n")
                        elif stats['win_rate'] > 65:
                            MIN_SCORE_TO_TRADE = max(8.5, MIN_SCORE_TO_TRADE - 0.2)
                            print(f"\n⬇️ Decreasing threshold to {MIN_SCORE_TO_TRADE} (WR: {stats['win_rate']}%)\n")
                    last_threshold_adjustment = time.time()
                
                # Reset daily stats at midnight
                if current_utc.date() != last_daily_reset:
                    risk_manager.reset_daily_stats()
                    last_daily_reset = current_utc.date()
                    print(f"\n📅 Daily stats reset for {current_utc.date()}\n")
                
                # Check session stability
                is_stable, stability_msg = MarketSession.is_session_stable(current_utc)
                
                # Check if trading allowed
                can_trade, trade_reason = risk_manager.can_trade()
                
                scan_count += 1
                best_global = None
                
                # Fetch candles for all working symbols
                active_symbols = list(working_symbols)
                dfs_1m = []
                dfs_5m = []
                
                for symbol in active_symbols:
                    df_1m = await get_candles(quotex_client, symbol, TIMEFRAME_1M, working_symbols, failed_symbols)
                    df_5m = await get_candles(quotex_client, symbol, TIMEFRAME_5M, working_symbols, failed_symbols)
                    dfs_1m.append(df_1m)
                    dfs_5m.append(df_5m)
                    if len(active_symbols) > 1:
                        await asyncio.sleep(REQUEST_DELAY)
                
                # Analyze each symbol
                for idx, symbol in enumerate(active_symbols):
                    df = dfs_1m[idx]
                    df_5m = dfs_5m[idx]
                    
                    if df is None or len(df) < 200:
                        continue
                    
                    # Skip if already analyzed this minute
                    current_min = df.iloc[-1]['time'].replace(second=0, microsecond=0)
                    if symbol in last_analyzed and last_analyzed[symbol] >= current_min:
                        continue
                    
                    # Calculate trend and indicators
                    trend = get_trend_filter(df['close'], df['high'], df['low'])
                    ind = get_indicators(df['close'], df['high'], df['low'])
                    
                    # ATR Spike Filter
                    atr_data = get_atr_analysis(df['close'].values, df['high'].values, df['low'].values)
                    if atr_data['is_spike']:
                        continue  # Skip chaotic markets
                    
                    # Market Regime Detection
                    regime = MarketRegimeDetector.detect_regime(df['close'], df['high'], df['low'])
                    if regime['quality'] == "DANGEROUS":
                        continue  # Skip dangerous regimes
                    
                    # Enhanced ADX filter
                    if trend['adx'] < MIN_ADX:
                        continue
                    
                    # Calculate other indicators
                    bb = get_bollinger_bands(df['close'].values)
                    vol = get_volume_profile(df['close'].values, df['high'].values, df['low'].values)
                    st = get_supertrend(df['close'].values, df['high'].values, df['low'].values)
                    ichi = get_ichimoku_cloud(df['close'].values, df['high'].values, df['low'].values)
                    mfi = get_money_flow_index(df['close'].values, df['high'].values, df['low'].values)
                    
                    # Check for NaN values
                    if any(np.isnan(v) for v in ind.values()):
                        continue
                    
                    # Prepare pattern analysis data
                    o = df['open'].values[-40:]
                    c = df['close'].values[-40:]
                    h = df['high'].values[-40:]
                    l = df['low'].values[-40:]
                    col = df['color'].values[-40:]
                    
                    best_local = None
                    
                    # Check all patterns
                    for pnum, func in enumerate(PATTERN_CHECKS, 1):
                        result = func(c, col, h, l, o, ind['k'], ind['d'])
                        if not result:
                            continue
                        
                        signal, base_score = result
                        is_buy = "BUY" in signal
                        
                        # Extract pattern name
                        pattern_name = signal.split()[1] if len(signal.split()) > 1 else signal
                        
                        # Check pattern performance
                        can_trade_pattern, pattern_msg = pattern_tracker.should_trade_pattern(pattern_name)
                        if not can_trade_pattern:
                            continue
                        
                        # Check trend alignment
                        if trend['adx'] > 30:
                            if trend['trend'] == "UP" and not is_buy:
                                continue
                            if trend['trend'] == "DOWN" and is_buy:
                                continue
                        
                        # Count indicator confirmations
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
                        
                        # Require minimum indicator confirmations
                        if indicators_passed < MIN_INDICATORS_PASS:
                            continue
                        
                        # Calculate base score
                        score = base_score + PATTERN_STRENGTH.get(pnum, 1.5) + filter_score
                        
                        # Add oscillator bonuses
                        if is_buy:
                            if ind['rsi'] < 50:
                                score += 0.4
                            if ind['macd'] > ind['signal']:
                                score += 0.5
                            if trend['plus_di'] > trend['minus_di']:
                                score += 0.3
                        else:
                            if ind['rsi'] > 50:
                                score += 0.4
                            if ind['macd'] < ind['signal']:
                                score += 0.5
                            if trend['minus_di'] > trend['plus_di']:
                                score += 0.3
                        
                        # Multi-timeframe confirmation
                        mtf_confirmed, mtf_bonus = check_mtf_confirmation(df, df_5m, is_buy)
                        if not mtf_confirmed:
                            continue
                        score += mtf_bonus
                        
                        # Apply pattern performance multiplier
                        pattern_multiplier = pattern_tracker.get_pattern_multiplier(pattern_name)
                        score *= pattern_multiplier
                        
                        # Regime bonus
                        if regime['quality'] == "EXCELLENT":
                            score += 0.8
                        elif regime['quality'] == "GOOD":
                            score += 0.4
                        
                        # Cap score at 10
                        score = round(min(score, 10.0), 2)
                        
                        # Update best local signal
                        if score > (best_local.get('score', 0) if best_local else 0):
                            best_local = {
                                'score': score,
                                'signal': signal,
                                'pattern_name': pattern_name,
                                'symbol': symbol,
                                'direction': 'call' if is_buy else 'put',
                                'trend': trend['trend'],
                                'adx': round(trend['adx'], 1),
                                'indicators_passed': indicators_passed,
                                'regime': regime['regime'],
                                'regime_quality': regime['quality'],
                                'atr_pct': round(atr_data['atr_pct'], 3),
                                'mtf_bonus': round(mtf_bonus, 2),
                                'pattern_multiplier': round(pattern_multiplier, 2),
                            }
                    
                    # Update best global signal
                    if best_local and best_local['score'] >= MIN_SCORE_TO_TRADE:
                        if best_global is None or best_local['score'] > best_global['score']:
                            best_global = best_local
                    
                    # Mark as analyzed
                    last_analyzed[symbol] = current_min
                
                # Periodic status update
                if scan_count % 5 == 0:
                    balance = await quotex_client.get_balance()
                    if balance:
                        risk_manager.update_balance(balance)
                    
                    stats = risk_manager.get_stats()
                    session = MarketSession.get_active_session(current_utc)
                    
                    print(f"[SCAN #{scan_count}] Session: {session or 'OTC'} | Stable: {is_stable} | "
                          f"Pairs: {len(active_symbols)} | Bal: ₦{balance:,.2f} | "
                          f"W/L: {stats['winning_trades']}/{stats['losing_trades']} | "
                          f"WR: {stats['win_rate']}% | Threshold: {MIN_SCORE_TO_TRADE}")
                    
                    # Update dashboard
                    dashboard_data['active_pairs'] = len(active_symbols)
                    dashboard_data['last_update'] = datetime.now().strftime('%H:%M:%S')
                
                # Execute trade if signal found
                if best_global and can_trade and is_stable:
                    symbol = best_global['symbol']
                    
                    # Check cooldown
                    if (time.time() - last_signal_time.get(symbol, 0)) > SIGNAL_COOLDOWN:
                        
                        # Calculate position size
                        trade_amount = risk_manager.calculate_position_size(
                            atr_pct=best_global['atr_pct'],
                            regime_quality=best_global['regime_quality']
                        )
                        
                        if trade_amount < MIN_TRADE_AMOUNT_NGN:
                            trade_amount = MIN_TRADE_AMOUNT_NGN
                        
                        # Display signal details
                        print(f"""
{'='*70}
🎯 ELITE TRADE OPPORTUNITY
{'='*70}
Symbol: {symbol}
Direction: {best_global['direction'].upper()}
Score: {best_global['score']}/10.0 (Threshold: {MIN_SCORE_TO_TRADE})
Pattern: {best_global['signal']}

📊 PATTERN ANALYSIS
   ├─ Pattern Multiplier: {best_global['pattern_multiplier']}x
   ├─ Indicators Passed: {best_global['indicators_passed']}/{MIN_INDICATORS_PASS}
   └─ MTF Bonus: +{best_global['mtf_bonus']}

💰 POSITION SIZING
   ├─ Amount: ₦{trade_amount:,.2f} (${trade_amount/USD_TO_NGN:.2f})
   ├─ Risk: {RISK_CONFIG['risk_per_trade_percent']}%
   ├─ Volatility Adjusted: YES
   └─ Streak: {risk_manager.current_streak}

📈 MARKET REGIME
   ├─ Regime: {best_global['regime']}
   ├─ Quality: {best_global['regime_quality']}
   ├─ ADX: {best_global['adx']} (Min: {MIN_ADX})
   ├─ ATR: {best_global['atr_pct']}%
   └─ Trend: {best_global['trend']}

✅ FILTERS PASSED
   ✅ ATR Spike: NO
   ✅ Session Stable: YES
   ✅ Multi-Timeframe: CONFIRMED
   ✅ Pattern Performance: ALLOWED
   ✅ Market Regime: {best_global['regime_quality']}

🛡️ RISK STATUS
   ├─ Daily Trades: {len(risk_manager.daily_trades)}/{RISK_CONFIG['max_trades_per_day']}
   ├─ Daily P&L: ₦{risk_manager.daily_pnl:,.2f}
   └─ Win Rate: {stats['win_rate']}%

⏰ Time: {current_utc.strftime('%H:%M:%S UTC')}
{'='*70}
                        """)
                        
                        # Execute trade
                        success, result = await quotex_client.execute_trade(
                            symbol,
                            trade_amount,
                            best_global['direction'],
                            EXPIRY_SECONDS
                        )
                        
                        if success:
                            trade_id = result.get('id')
                            trade_data_full = result.get('trade_data', {})
                            
                            # Display trade info
                            print(f"✅ Trade executed successfully!")
                            print(f"   ├─ Trade ID: {trade_id}")
                            print(f"   ├─ Amount: ₦{trade_amount:,.2f}")
                            print(f"   ├─ Open Price: {trade_data_full.get('openPrice', 'N/A')}")
                            print(f"   ├─ Potential Profit: {trade_data_full.get('percentProfit', 'N/A')}%")
                            print(f"   └─ Expiry: {EXPIRY_SECONDS}s\n")
                            
                            # Store trade data
                            pending_trades[trade_id] = {
                                'id': trade_id,
                                'time': current_utc.strftime('%Y-%m-%d %H:%M:%S'),
                                'symbol': symbol,
                                'direction': best_global['direction'],
                                'amount': trade_amount,
                                'pattern': best_global['pattern_name'],
                                'score': best_global['score'],
                                'result': 'pending',
                                'pnl': 0,
                                'balance_after': balance,
                                'open_price': trade_data_full.get('openPrice', 0)
                            }
                        else:
                            error_msg = result.get('message', 'Unknown error')
                            print(f"❌ Trade failed: {error_msg}\n")
                        
                        # Update cooldown
                        last_signal_time[symbol] = time.time()
                
                elif best_global and not can_trade:
                    print(f"\n🚫 Trade blocked: {trade_reason}\n")
                elif best_global and not is_stable:
                    print(f"\n⚠️ Trade blocked: {stability_msg}\n")
                
                # Wait before next scan
                await asyncio.sleep(5)
            
            except Exception as e:
                print(f"❌ Error in main loop: {e}")
                await asyncio.sleep(10)
    
    except KeyboardInterrupt:
        print("\n\n⏹️ Bot stopped by user")
        
        # Display final statistics
        stats = risk_manager.get_stats()
        balance = await quotex_client.get_balance()
        
        print("\n" + "="*70)
        print("📊 FINAL STATISTICS")
        print("="*70)
        print(f"Initial Balance: ₦{risk_manager.initial_balance:,.2f}")
        
        if balance:
            pnl = balance - risk_manager.initial_balance
            pnl_percent = (pnl / risk_manager.initial_balance) * 100
            print(f"Final Balance: ₦{balance:,.2f}")
            print(f"Total P&L: ₦{pnl:,.2f} ({pnl_percent:+.2f}%)")
        
        print(f"\nTotal Trades: {stats['total_trades']}")
        print(f"Win Rate: {stats['win_rate']}%")
        print(f"Max Drawdown: {stats['max_drawdown']}%")
        print(f"Current Streak: {stats['current_streak']}")
        
        # Pattern performance summary
        print("\n" + "="*70)
        print("📈 PATTERN PERFORMANCE SUMMARY")
        print("="*70)
        pattern_stats = pattern_tracker.get_stats()
        
        if pattern_stats:
            # Sort by win rate
            sorted_patterns = sorted(pattern_stats.items(), key=lambda x: x[1]['win_rate'], reverse=True)
            for pattern, pstats in sorted_patterns:
                print(f"{pattern:20} | {pstats['trades']:3} trades | {pstats['win_rate']:5.1f}% WR | P&L: ₦{pstats['pnl']:8,.2f}")
        else:
            print("No pattern data available")
        
        print("="*70)
    
    finally:
        await quotex_client.close()
        print("\n✅ Connection closed. Thank you for using Buffalo Pro v6.0!\n")


# ================================================================================
# ENTRY POINT
# ================================================================================

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n⏹️ Bot terminated")
    except Exception as e:
        print(f"\n❌ Fatal error: {e}")