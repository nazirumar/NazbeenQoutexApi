"""
Buffalo Pro v6.5 - Flask Web Application
Professional Trading Bot Dashboard with Real-time Updates
"""

from flask import Flask, render_template, jsonify, request, session
from flask_socketio import SocketIO, emit
from flask_cors import CORS
import asyncio
import threading
import json
from datetime import datetime, timezone
from collections import deque
import os
from dotenv import load_dotenv

load_dotenv()

# Import bot components (assuming they're in buffalo_runner.py)
import sys
sys.path.insert(0, os.path.dirname(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = 'buffalo-pro-secret-key-change-this'
CORS(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

# Global bot state
bot_state = {
    'running': False,
    'mode': 'OTC',
    'active_pairs': 0,
    'current_streak': 0,
    'stats': {
        'balance': 0,
        'initial_balance': 0,
        'total_trades': 0,
        'winning_trades': 0,
        'losing_trades': 0,
        'win_rate': 0,
        'recent_win_rate': 0,
        'daily_pnl': 0,
        'total_pnl': 0,
        'max_drawdown': 0
    },
    'recent_trades': deque(maxlen=20),
    'active_signals': deque(maxlen=5),
    'config': {
        'email': os.getenv('EMAIL'),
        'password': os.getenv('PASSWORD'),
        'min_score': 3.0,
        'min_confirmations': 1,
        'risk_percent': 1.5,
        'max_daily_loss': 8,
        'max_trades_per_day': 20
    }
}

bot_instance = None
bot_thread = None


# =================== WEBSOCKET HANDLERS ===================

@socketio.on('connect')
def handle_connect(auth=None):
    """Client connected"""
    print(f"[WEBSOCKET] Client connected: {request.sid}")
    # Send current state immediately
    emit('bot_state', get_serializable_state())


@socketio.on('disconnect')
def handle_disconnect():
    """Client disconnected"""
    print(f"[WEBSOCKET] Client disconnected: {request.sid}")


@socketio.on('start_bot')
def handle_start_bot(data):
    """Start the trading bot"""
    global bot_thread, bot_state
    
    if bot_state['running']:
        emit('error', {'message': 'Bot is already running'})
        return
    
    # Update config from client
    if data and 'config' in data:
        bot_state['config'].update(data['config'])
    
    # Validate config
    if not bot_state['config']['email'] or not bot_state['config']['password']:
        emit('error', {'message': 'Please configure email and password first'})
        return
    
    bot_state['running'] = True
    
    # Start bot in background thread
    bot_thread = threading.Thread(target=run_bot_async, daemon=True)
    bot_thread.start()
    
    emit('bot_state', get_serializable_state(), broadcast=True)
    print("[BOT] Started successfully")


@socketio.on('stop_bot')
def handle_stop_bot():
    """Stop the trading bot"""
    global bot_state, bot_instance
    
    if not bot_state['running']:
        emit('error', {'message': 'Bot is not running'})
        return
    
    bot_state['running'] = False
    
    # Signal bot to stop (you'll need to implement graceful shutdown in bot)
    if bot_instance:
        bot_instance.stop()
    
    emit('bot_state', get_serializable_state(), broadcast=True)
    print("[BOT] Stopped")


@socketio.on('update_config')
def handle_update_config(data):
    """Update bot configuration"""
    global bot_state
    
    if bot_state['running']:
        emit('error', {'message': 'Cannot update config while bot is running'})
        return
    
    if 'config' in data:
        bot_state['config'].update(data['config'])
        save_config()
        emit('config_updated', {'config': bot_state['config']})
        print("[CONFIG] Updated successfully")


# =================== REST API ENDPOINTS ===================

@app.route('/')
def index():
    """Serve the dashboard"""
    return render_template('dashboard.html')


@app.route('/api/status')
def get_status():
    """Get current bot status"""
    return jsonify({
        'running': bot_state['running'],
        'mode': bot_state['mode'],
        'active_pairs': bot_state['active_pairs'],
        'current_streak': bot_state['current_streak']
    })


@app.route('/api/stats')
def get_stats():
    """Get trading statistics"""
    return jsonify(bot_state['stats'])


@app.route('/api/trades')
def get_trades():
    """Get recent trades"""
    return jsonify({
        'trades': list(bot_state['recent_trades'])
    })


@app.route('/api/signals')
def get_signals():
    """Get active signals"""
    return jsonify({
        'signals': list(bot_state['active_signals'])
    })


@app.route('/api/config', methods=['GET', 'POST'])
def config():
    """Get or update configuration"""
    if request.method == 'GET':
        # Don't send password to client
        safe_config = bot_state['config'].copy()
        safe_config['password'] = '***' if safe_config['password'] else ''
        return jsonify(safe_config)
    
    elif request.method == 'POST':
        if bot_state['running']:
            return jsonify({'error': 'Cannot update config while bot is running'}), 400
        
        data = request.json
        bot_state['config'].update(data)
        save_config()
        return jsonify({'success': True})


# =================== BOT INTEGRATION ===================

def update_bot_state(key, value):
    """Update bot state and broadcast to all clients"""
    global bot_state
    # print(f"[DEBUG] State Update: {key}")
    
    if key == 'stats':
        bot_state['stats'].update(value)
    elif key == 'trade':
        bot_state['recent_trades'].appendleft(value)
        # Update stats
        bot_state['stats']['total_trades'] += 1
        if value['result'] == 'win':
            bot_state['stats']['winning_trades'] += 1
        elif value['result'] == 'loss':
            bot_state['stats']['losing_trades'] += 1
        
        # Calculate win rate
        if bot_state['stats']['total_trades'] > 0:
            bot_state['stats']['win_rate'] = round(
                (bot_state['stats']['winning_trades'] / bot_state['stats']['total_trades']) * 100, 2
            )
    elif key == 'signal':
        bot_state['active_signals'].appendleft(value)
    else:
        bot_state[key] = value
    
    # Broadcast update to all connected clients
    try:
        state = get_serializable_state()
        socketio.emit('bot_state', state)
        # print(f"[DEBUG] Emitted bot_state update for: {key}")
    except Exception as e:
        print(f"[ERROR] Failed to emit bot_state: {e}")


def get_serializable_state():
    """Convert deque objects and sub-dicts to fresh objects for JSON serialization"""
    state_copy = bot_state.copy()
    # Ensure nested dicts are copied to avoid "dict changed size during iteration"
    state_copy['stats'] = bot_state['stats'].copy()
    state_copy['config'] = bot_state['config'].copy()
    state_copy['recent_trades'] = list(bot_state['recent_trades'])
    state_copy['active_signals'] = list(bot_state['active_signals'])
    return state_copy


def run_bot_async():
    """Run the bot in async context"""
    try:
        # Create new event loop for this thread
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        # Run bot main function
        loop.run_until_complete(bot_main())
        
    except Exception as e:
        print(f"[ERROR] Bot crashed: {e}")
        bot_state['running'] = False
        socketio.emit('error', {'message': f'Bot error: {str(e)}'})
    finally:
        loop.close()


async def bot_main():
    """Main bot function - adapted from buffalo_runner.py"""
    from main import (
        QuotexClient, RiskManager, MarketSession,
        get_candles_safe, analyze_symbol, check_pending_trades,
        Config
    )
    
    global bot_instance, bot_state
    
    # Update config from bot_state
    Config.QUOTEX_EMAIL = bot_state['config']['email']
    Config.QUOTEX_PASSWORD = bot_state['config']['password']
    Config.MIN_SCORE_TO_TRADE = bot_state['config']['min_score']
    Config.MIN_INDICATORS_PASS = bot_state['config'].get('min_confirmations', 2)
    Config.RISK_CONFIG['risk_per_trade_percent'] = bot_state['config']['risk_percent']
    Config.RISK_CONFIG['max_daily_loss_percent'] = bot_state['config']['max_daily_loss']
    
    # Initialize client
    client = QuotexClient(Config.QUOTEX_EMAIL, Config.QUOTEX_PASSWORD)
    bot_instance = client
    
    # Connect
    update_bot_state('mode', 'CONNECTING')
    if not await client.connect():
        update_bot_state('running', False)
        socketio.emit('error', {'message': 'Failed to connect to Quotex'})
        return
    
    # Get balance
    balance = await client.get_balance()
    if not balance:
        update_bot_state('running', False)
        socketio.emit('error', {'message': 'Failed to get balance'})
        return
    
    # Initialize risk manager
    risk_manager = RiskManager(balance, Config.RISK_CONFIG)
    
    # Update initial stats
    update_bot_state('stats', {
        'balance': balance,
        'initial_balance': balance,
        'total_trades': risk_manager.total_trades,
        'winning_trades': risk_manager.winning_trades,
        'losing_trades': risk_manager.losing_trades,
        'win_rate': risk_manager.get_stats()['win_rate'],
        'recent_win_rate': risk_manager.get_stats()['recent_win_rate'],
        'daily_pnl': risk_manager.daily_pnl,
        'total_pnl': 0,
        'max_drawdown': risk_manager.max_drawdown
    })
    
    # Discover working symbols
    working_symbols = set()
    failed_symbols = set()
    
    for symbol in Config.SYMBOLS:
        df = await get_candles_safe(client, symbol, failed_symbols, working_symbols)
        if df is not None:
            pass
        await asyncio.sleep(Config.REQUEST_DELAY)
    
    update_bot_state('active_pairs', len(working_symbols))
    update_bot_state('mode', 'OTC' if not MarketSession.get_active_session(datetime.now(timezone.utc)) else 'REAL')
    
    # Main trading loop
    scan_count = 0
    last_signal_time = {}
    last_analyzed = {}
    pending_trades = {}
    
    print(f"[BOT] Entered main loop for {Config.QUOTEX_EMAIL}")
    
    while bot_state['running']:
        try:
            # Heartbeat update to keep UI alive and show activity
            socketio.emit('heartbeat', {'time': datetime.now().isoformat()})
            # Check pending trades
            for trade_id, trade_data in list(pending_trades.items()):
                status_data = await client.get_trade_status(trade_id)
                
                if status_data and status_data.get('status') in ['win', 'loss', 'equal']:
                    result = status_data['status']
                    profit = status_data.get('profit', 0)
                    amount = status_data.get('amount', trade_data['amount'])
                    
                    if result == 'win':
                        pnl = profit # Already the net winnings
                    elif result == 'equal':
                        pnl = 0
                    else:
                        pnl = -amount
                    
                    print(f"✅ [RESOLVED] {trade_data['symbol']} {result.upper()} | PnL: ₦{pnl:+.2f}")
                    
                    # Update risk manager
                    balance = await client.get_balance()
                    if balance:
                        risk_manager.update_balance(balance)
                    
                    risk_manager.log_trade(
                        trade_data['symbol'],
                        trade_data['direction'],
                        trade_data['amount'],
                        result,
                        pnl
                    )
                    
                    # Broadcast trade result
                    update_bot_state('trade', {
                        'id': trade_id,
                        'symbol': trade_data['symbol'],
                        'direction': trade_data['direction'],
                        'pattern': trade_data.get('pattern', 'UNKNOWN'),
                        'amount': trade_data['amount'],
                        'result': result,
                        'pnl': pnl,
                        'time': datetime.now().strftime('%H:%M:%S')
                    })
                    
                    # Update stats
                    stats = risk_manager.get_stats()
                    update_bot_state('stats', {
                        'balance': balance,
                        'total_trades': stats['total_trades'],
                        'winning_trades': stats['winning_trades'],
                        'losing_trades': stats['losing_trades'],
                        'win_rate': stats['win_rate'],
                        'recent_win_rate': stats['recent_win_rate'],
                        'daily_pnl': stats['daily_pnl'],
                        'total_pnl': balance - risk_manager.initial_balance,
                        'max_drawdown': stats['max_drawdown']
                    })
                    
                    update_bot_state('current_streak', risk_manager.current_streak)
                    
                    del pending_trades[trade_id]
            
            scan_count += 1
            current_time = datetime.now(timezone.utc)
            
            # Determine active symbols
            current_session = MarketSession.get_active_session(current_time)
            if current_session:
                active_symbols = [s for s in working_symbols 
                                if not MarketSession.is_otc_pair(s) 
                                and MarketSession.is_pair_active(s)[0]]
                update_bot_state('mode', f'REAL ({current_session})')
            else:
                active_symbols = [s for s in working_symbols 
                                if MarketSession.is_otc_pair(s)]
                update_bot_state('mode', 'OTC')
            
            update_bot_state('active_pairs', len(active_symbols))
            
            if not active_symbols:
                await asyncio.sleep(30)
                continue
            
            # Check if can trade
            can_trade, reason = risk_manager.can_trade()
            
            # Scan for signals in parallel (Ultra-Fast)
            best_signal = None
            semaphore = asyncio.Semaphore(Config.MAX_CONCURRENT_REQUESTS)
            
            async def scan_one(symbol):
                nonlocal best_signal
                async with semaphore:
                    df = await get_candles_safe(client, symbol, failed_symbols, working_symbols)
                    if df is None: return
                    
                    try:
                        last_time = df.iloc[-1]['time']
                        if isinstance(last_time, (int, np.integer)):
                            # Convert Unix timestamp to datetime with UTC timezone
                            current_min = pd.to_datetime(last_time, unit='s', utc=True).replace(second=0, microsecond=0)
                        else:
                            current_min = pd.to_datetime(last_time, utc=True).replace(second=0, microsecond=0)
                    except:
                        current_min = datetime.now(timezone.utc).replace(second=0, microsecond=0)
                    
                    if symbol in last_analyzed and last_analyzed[symbol] >= current_min:
                        return
                    
                    signal = await analyze_symbol(df, symbol)
                    last_analyzed[symbol] = current_min
                    
                    if signal and signal['score'] >= Config.MIN_SCORE_TO_TRADE:
                        if not best_signal or signal['score'] > best_signal['score']:
                            best_signal = signal
                        
                        # Broadcast active signals to UI
                        update_bot_state('signal', {
                            'symbol': signal['symbol'],
                            'pattern': signal['pattern_name'],
                            'direction': signal['direction'],
                            'score': signal['score'],
                            'rsi': signal['rsi'],
                            'adx': signal['adx'],
                            'srZone': signal.get('sr_zone', 'NEUTRAL'),
                            'time': datetime.now().strftime('%H:%M:%S')
                        })
            
            # Start parallel scanning across all active symbols
            if active_symbols:
                await asyncio.gather(*(scan_one(s) for s in active_symbols))
            
            # Execute trade
            if best_signal and can_trade:
                symbol = best_signal['symbol']
                
                if (datetime.now(timezone.utc).timestamp() - last_signal_time.get(symbol, 0)) < Config.SIGNAL_COOLDOWN:
                    await asyncio.sleep(Config.SCAN_INTERVAL)
                    continue
                
                direction = "call" if best_signal['direction'] == "BUY" else "put"
                amount = risk_manager.calculate_position_size(best_signal['score'])
                
                success, result = await client.execute_trade(symbol, amount, direction, Config.EXPIRY_SECONDS)
                
                if success:
                    trade_id = result['id']
                    
                    trade_data = {
                        'id': trade_id,
                        'time': current_time.isoformat(),
                        'symbol': symbol,
                        'direction': direction.upper(),
                        'amount': amount,
                        'pattern': best_signal['pattern_name'],
                        'score': best_signal['score']
                    }
                    
                    pending_trades[trade_id] = trade_data
                    last_signal_time[symbol] = datetime.now(timezone.utc).timestamp()
                    
                    socketio.emit('trade_executed', trade_data)
            
            await asyncio.sleep(Config.SCAN_INTERVAL)
            
        except Exception as e:
            print(f"[ERROR] Bot loop error: {e}")
            await asyncio.sleep(10)
    
    # Cleanup
    if 'client' in locals():
        await client.close()
    bot_state['running'] = False
    socketio.emit('bot_state', get_serializable_state())


# =================== CONFIGURATION PERSISTENCE ===================

def load_config():
    """Load saved configuration"""
    global bot_state
    
    if os.path.exists('bot_config.json'):
        try:
            with open('bot_config.json', 'r') as f:
                saved_config = json.load(f)
                bot_state['config'].update(saved_config)
                print("[CONFIG] Loaded from file")
        except Exception as e:
            print(f"[ERROR] Loading config: {e}")


def save_config():
    """Save configuration to file"""
    try:
        with open('bot_config.json', 'w') as f:
            json.dump(bot_state['config'], f, indent=2)
        print("[CONFIG] Saved to file")
    except Exception as e:
        print(f"[ERROR] Saving config: {e}")


# =================== STARTUP ===================

if __name__ == '__main__':
    load_config()
    
    print("=" * 70)
    print(" " * 15 + "BUFFALO PRO v6.5 - WEB DASHBOARD")
    print("=" * 70)
    print("\n🌐 Starting Flask server...")
    print("📊 Dashboard will be available at: http://localhost:5000")
    print("🔌 WebSocket enabled for real-time updates")
    print("\n" + "=" * 70)
    
    # Run Flask with SocketIO
    socketio.run(app, host='0.0.0.0', port=5000, debug=False, allow_unsafe_werkzeug=True)