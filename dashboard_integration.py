"""
Add these functions to your buffalo_pro.py bot
They will log trades and update bot status for the dashboard
"""

import json
from datetime import datetime, timezone
from pathlib import Path

# ==================== DASHBOARD INTEGRATION ====================

TRADE_HISTORY_FILE = "dashboard_trades.json"
BOT_STATUS_FILE = "dashboard_status.json"

class DashboardLogger:
    """Logger for dashboard integration"""
    
    def __init__(self, trade_file=TRADE_HISTORY_FILE, status_file=BOT_STATUS_FILE):
        self.trade_file = trade_file
        self.status_file = status_file
        self._ensure_files()
    
    def _ensure_files(self):
        """Ensure JSON files exist"""
        if not Path(self.trade_file).exists():
            self.save_trades([])
        if not Path(self.status_file).exists():
            self.save_status({
                'running': False,
                'mode': 'OTC',
                'active_pairs': 0,
                'last_scan': None,
                'current_streak': 0
            })
    
    def load_trades(self):
        """Load trade history"""
        try:
            with open(self.trade_file, 'r') as f:
                data = json.load(f)
                return data.get('trades', [])
        except:
            return []
    
    def save_trades(self, trades):
        """Save trade history"""
        with open(self.trade_file, 'w') as f:
            json.dump({'trades': trades}, f, indent=2)
    
    def log_trade(self, trade_data):
        """
        Log a trade to dashboard
        
        trade_data = {
            'id': 'trade_123',
            'time': '2026-01-21 20:30:00',
            'symbol': 'EURUSD_otc',
            'direction': 'call',
            'amount': 1500,
            'pattern': 'BUY THREE_SOLDIERS',
            'score': 7.5,
            'result': 'pending',  # or 'win', 'loss', 'tie'
            'pnl': 0,
            'balance_after': 10000
        }
        """
        trades = self.load_trades()
        
        # Add timestamp if not present
        if 'time' not in trade_data:
            trade_data['time'] = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
        
        trades.append(trade_data)
        self.save_trades(trades)
        print(f"[DASHBOARD] Trade logged: {trade_data['symbol']} {trade_data['direction']}")
    
    def update_trade_result(self, trade_id, result, pnl, balance_after):
        """
        Update trade result after completion
        
        Args:
            trade_id: Trade ID to update
            result: 'win', 'loss', or 'tie'
            pnl: Profit/loss amount
            balance_after: Balance after trade
        """
        trades = self.load_trades()
        
        for trade in trades:
            if trade.get('id') == trade_id:
                trade['result'] = result
                trade['pnl'] = pnl
                trade['balance_after'] = balance_after
                break
        
        self.save_trades(trades)
        print(f"[DASHBOARD] Trade result updated: {trade_id} -> {result} (₦{pnl:,.2f})")
    
    def save_status(self, status):
        """Save bot status"""
        with open(self.status_file, 'w') as f:
            json.dump(status, f, indent=2)
    
    def update_status(self, **kwargs):
        """
        Update bot status
        
        Example:
            dashboard.update_status(
                running=True,
                mode='REAL',
                active_pairs=6,
                current_streak=2
            )
        """
        try:
            with open(self.status_file, 'r') as f:
                status = json.load(f)
        except:
            status = {}
        
        # Update fields
        for key, value in kwargs.items():
            status[key] = value
        
        # Always update last_scan time
        status['last_scan'] = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
        
        self.save_status(status)


# ==================== USAGE IN YOUR BOT ====================

"""
ADD THIS TO YOUR buffalo_pro.py:

1. At the top, after imports:
   from dashboard_integration import DashboardLogger
   
   # Initialize dashboard logger
   dashboard = DashboardLogger()

2. In main() function, after bot starts:
   dashboard.update_status(
       running=True,
       mode=current_mode,
       active_pairs=len(active_symbols),
       current_streak=0
   )

3. When executing a trade (in the main loop):
   
   success, result = await aibot.execute_trade(...)
   
   if success:
       # Log trade to dashboard
       trade_data = {
           'id': result.get('id', f'trade_{int(time.time())}'),
           'time': datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),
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
       
       # Store trade_id for later update
       pending_trades[result.get('id')] = trade_data

4. Add trade result tracking (NEW FUNCTION):

   async def check_trade_results():
       '''Check and update pending trade results'''
       for trade_id, trade_data in list(pending_trades.items()):
           # Poll API for trade result
           try:
               response = await aibot.client.get(
                   f"{API_BASE_URL}/api/v1/trade/{trade_id}/status"
               )
               if response.status_code == 200:
                   data = response.json()
                   
                   if data.get('status') == 'completed':
                       result = data.get('result')  # 'win', 'loss', or 'tie'
                       pnl = data.get('pnl', 0)
                       balance = await aibot.get_balance()
                       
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
           except:
               pass

5. In main loop, add periodic status updates:

   if scan_count % 5 == 0:
       dashboard.update_status(
           running=True,
           mode=current_mode,
           active_pairs=len(tradeable_symbols),
           current_streak=risk_manager.current_streak
       )

6. Before bot starts, initialize pending trades dict:
   pending_trades = {}

7. In the main loop, add result checking:
   # Check pending trades every 10 seconds
   if scan_count % 2 == 0:
       await check_trade_results()
"""

# ==================== COMPLETE EXAMPLE ====================

"""
Here's how your main() function should look with dashboard integration:

async def main():
    global risk_manager, dashboard
    
    # Initialize dashboard
    dashboard = DashboardLogger()
    
    print("=" * 70)
    print("BUFFALO PRO v5.2 - WITH DASHBOARD")
    print("=" * 70)
    
    # ... your existing setup code ...
    
    # Update initial status
    dashboard.update_status(
        running=True,
        mode=current_mode,
        active_pairs=len(active_symbols),
        current_streak=0
    )
    
    scan_count = 0
    pending_trades = {}  # Track trades waiting for results
    
    try:
        while True:
            try:
                # ... your existing scan code ...
                
                # Update dashboard status every 5 scans
                if scan_count % 5 == 0:
                    dashboard.update_status(
                        running=True,
                        mode=current_mode,
                        active_pairs=len(tradeable_symbols),
                        current_streak=risk_manager.current_streak
                    )
                
                # Check pending trade results every 2 scans
                if scan_count % 2 == 0:
                    await check_trade_results(pending_trades, dashboard, risk_manager)
                
                # === EXECUTE TRADE ===
                if best_global and can_trade:
                    # ... your existing trade execution ...
                    
                    success, result = await aibot.execute_trade(...)
                    
                    if success:
                        trade_id = result.get('id', f'trade_{int(time.time())}')
                        
                        # Log to dashboard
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
                
                # ... rest of your code ...
                
    except KeyboardInterrupt:
        dashboard.update_status(running=False)
        # ... your existing cleanup ...

# Helper function for checking results
async def check_trade_results(pending_trades, dashboard, risk_manager):
    '''Check and update pending trade results'''
    for trade_id, trade_data in list(pending_trades.items()):
        try:
            # If your API has a status endpoint:
            response = await aibot.client.get(
                f"{API_BASE_URL}/api/v1/trade/{trade_id}/status"
            )
            
            if response.status_code == 200:
                data = response.json()
                
                if data.get('status') == 'completed':
                    result = data.get('result')  # 'win', 'loss', or 'tie'
                    pnl = data.get('pnl', 0)
                    balance = await aibot.get_balance()
                    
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
                    
                    # Update streak in status
                    dashboard.update_status(current_streak=risk_manager.current_streak)
                    
                    # Remove from pending
                    del pending_trades[trade_id]
                    
                    print(f"[RESULT] {trade_id} -> {result.upper()} (₦{pnl:,.2f})")
        except:
            pass
"""
