"""
Buffalo Pro Trading Bot - Real-Time Dashboard
Run: streamlit run dashboard.py
"""

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime, timedelta
import json
import os
import time
import httpx
from pathlib import Path

# ==================== CONFIG ====================
API_BASE_URL = "http://127.0.0.1:8000"
TRADE_HISTORY_FILE = "dashboard_trades.json"
BOT_STATUS_FILE = "dashboard_status.json"
REFRESH_INTERVAL = 5  # seconds

# ==================== PAGE CONFIG ====================
st.set_page_config(
    page_title="Buffalo Pro Bot Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ==================== CUSTOM CSS ====================
st.markdown("""
<style>
    .main-header {
        font-size: 2.5rem;
        font-weight: bold;
        color: #1f77b4;
        text-align: center;
        margin-bottom: 2rem;
    }
    .metric-card {
        background-color: #f0f2f6;
        padding: 1rem;
        border-radius: 0.5rem;
        border-left: 4px solid #1f77b4;
    }
    .win-badge {
        background-color: #28a745;
        color: white;
        padding: 0.2rem 0.5rem;
        border-radius: 0.3rem;
        font-weight: bold;
    }
    .loss-badge {
        background-color: #dc3545;
        color: white;
        padding: 0.2rem 0.5rem;
        border-radius: 0.3rem;
        font-weight: bold;
    }
    .pending-badge {
        background-color: #ffc107;
        color: black;
        padding: 0.2rem 0.5rem;
        border-radius: 0.3rem;
        font-weight: bold;
    }
</style>
""", unsafe_allow_html=True)

# ==================== DATA FUNCTIONS ====================

@st.cache_data(ttl=5)
def get_balance():
    """Get current account balance from API"""
    try:
        response = httpx.get(f"{API_BASE_URL}/api/v1/balance", timeout=5.0)
        if response.status_code == 200:
            return response.json().get("balance", 0)
    except:
        pass
    return None

def load_trade_history():
    """Load trade history from JSON file"""
    if os.path.exists(TRADE_HISTORY_FILE):
        try:
            with open(TRADE_HISTORY_FILE, 'r') as f:
                data = json.load(f)
                return data.get('trades', [])
        except:
            return []
    return []

def save_trade_history(trades):
    """Save trade history to JSON file"""
    with open(TRADE_HISTORY_FILE, 'w') as f:
        json.dump({'trades': trades}, f, indent=2)

def load_bot_status():
    """Load bot status from JSON file"""
    if os.path.exists(BOT_STATUS_FILE):
        try:
            with open(BOT_STATUS_FILE, 'r') as f:
                return json.load(f)
        except:
            pass
    return {
        'running': False,
        'mode': 'OTC',
        'active_pairs': 0,
        'last_scan': None,
        'current_streak': 0
    }

def calculate_metrics(trades):
    """Calculate trading metrics from history"""
    if not trades:
        return {
            'total_trades': 0,
            'wins': 0,
            'losses': 0,
            'ties': 0,
            'win_rate': 0,
            'total_pnl': 0,
            'avg_profit': 0,
            'avg_loss': 0,
            'profit_factor': 0,
            'max_streak_win': 0,
            'max_streak_loss': 0,
            'best_pattern': 'N/A',
            'best_pair': 'N/A'
        }
    
    df = pd.DataFrame(trades)
    
    wins = df[df['result'] == 'win']
    losses = df[df['result'] == 'loss']
    ties = df[df['result'] == 'tie']
    
    total_profit = wins['pnl'].sum() if len(wins) > 0 else 0
    total_loss = abs(losses['pnl'].sum()) if len(losses) > 0 else 0
    
    # Calculate streaks
    streak_win = 0
    streak_loss = 0
    max_streak_win = 0
    max_streak_loss = 0
    
    for result in df['result']:
        if result == 'win':
            streak_win += 1
            streak_loss = 0
            max_streak_win = max(max_streak_win, streak_win)
        elif result == 'loss':
            streak_loss += 1
            streak_win = 0
            max_streak_loss = max(max_streak_loss, streak_loss)
    
    # Best pattern
    if 'pattern' in df.columns:
        pattern_performance = df.groupby('pattern')['result'].apply(
            lambda x: (x == 'win').sum() / len(x) * 100 if len(x) > 0 else 0
        )
        best_pattern = pattern_performance.idxmax() if len(pattern_performance) > 0 else 'N/A'
    else:
        best_pattern = 'N/A'
    
    # Best pair
    if 'symbol' in df.columns:
        pair_performance = df.groupby('symbol')['result'].apply(
            lambda x: (x == 'win').sum() / len(x) * 100 if len(x) > 0 else 0
        )
        best_pair = pair_performance.idxmax() if len(pair_performance) > 0 else 'N/A'
    else:
        best_pair = 'N/A'
    
    return {
        'total_trades': len(df),
        'wins': len(wins),
        'losses': len(losses),
        'ties': len(ties),
        'win_rate': (len(wins) / len(df) * 100) if len(df) > 0 else 0,
        'total_pnl': df['pnl'].sum(),
        'avg_profit': wins['pnl'].mean() if len(wins) > 0 else 0,
        'avg_loss': losses['pnl'].mean() if len(losses) > 0 else 0,
        'profit_factor': total_profit / total_loss if total_loss > 0 else 0,
        'max_streak_win': max_streak_win,
        'max_streak_loss': max_streak_loss,
        'best_pattern': best_pattern,
        'best_pair': best_pair
    }

# ==================== CHARTS ====================

def create_equity_curve(trades):
    """Create equity curve chart"""
    if not trades:
        return None
    
    df = pd.DataFrame(trades)
    df['time'] = pd.to_datetime(df['time'])
    df = df.sort_values('time')
    df['cumulative_pnl'] = df['pnl'].cumsum()
    
    fig = go.Figure()
    
    fig.add_trace(go.Scatter(
        x=df['time'],
        y=df['cumulative_pnl'],
        mode='lines',
        name='Equity Curve',
        line=dict(color='#1f77b4', width=3),
        fill='tozeroy',
        fillcolor='rgba(31, 119, 180, 0.2)'
    ))
    
    fig.update_layout(
        title='Equity Curve',
        xaxis_title='Time',
        yaxis_title='Cumulative P&L (₦)',
        hovermode='x unified',
        height=400
    )
    
    return fig

def create_pattern_performance(trades):
    """Create pattern performance chart"""
    if not trades:
        return None
    
    df = pd.DataFrame(trades)
    
    if 'pattern' not in df.columns:
        return None
    
    pattern_stats = df.groupby('pattern').agg({
        'result': lambda x: (x == 'win').sum() / len(x) * 100,
        'pnl': 'sum'
    }).reset_index()
    
    pattern_stats.columns = ['Pattern', 'Win_Rate', 'Total_PnL']
    pattern_stats = pattern_stats.sort_values('Win_Rate', ascending=False)
    
    fig = go.Figure()
    
    fig.add_trace(go.Bar(
        x=pattern_stats['Pattern'],
        y=pattern_stats['Win_Rate'],
        name='Win Rate (%)',
        marker_color='#28a745',
        yaxis='y',
        text=pattern_stats['Win_Rate'].round(1),
        textposition='outside'
    ))
    
    fig.add_trace(go.Scatter(
        x=pattern_stats['Pattern'],
        y=pattern_stats['Total_PnL'],
        name='Total P&L (₦)',
        mode='lines+markers',
        marker_color='#1f77b4',
        yaxis='y2',
        line=dict(width=3)
    ))
    
    fig.update_layout(
        title='Pattern Performance Analysis',
        xaxis_title='Pattern',
        yaxis=dict(title='Win Rate (%)', side='left'),
        yaxis2=dict(title='Total P&L (₦)', overlaying='y', side='right'),
        hovermode='x unified',
        height=400
    )
    
    return fig

def create_hourly_performance(trades):
    """Create hourly performance heatmap"""
    if not trades:
        return None
    
    df = pd.DataFrame(trades)
    df['time'] = pd.to_datetime(df['time'])
    df['hour'] = df['time'].dt.hour
    df['day'] = df['time'].dt.day_name()
    
    # Win rate by hour and day
    heatmap_data = df.groupby(['day', 'hour'])['result'].apply(
        lambda x: (x == 'win').sum() / len(x) * 100 if len(x) > 0 else 0
    ).reset_index()
    
    heatmap_pivot = heatmap_data.pivot(index='day', columns='hour', values='result')
    
    # Reorder days
    day_order = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
    heatmap_pivot = heatmap_pivot.reindex([d for d in day_order if d in heatmap_pivot.index])
    
    fig = go.Figure(data=go.Heatmap(
        z=heatmap_pivot.values,
        x=heatmap_pivot.columns,
        y=heatmap_pivot.index,
        colorscale='RdYlGn',
        text=heatmap_pivot.values.round(1),
        texttemplate='%{text}%',
        textfont={"size": 10},
        colorbar=dict(title="Win Rate %")
    ))
    
    fig.update_layout(
        title='Win Rate by Hour & Day',
        xaxis_title='Hour of Day (UTC)',
        yaxis_title='Day of Week',
        height=400
    )
    
    return fig

def create_pnl_distribution(trades):
    """Create P&L distribution chart"""
    if not trades:
        return None
    
    df = pd.DataFrame(trades)
    
    fig = go.Figure()
    
    wins = df[df['result'] == 'win']['pnl']
    losses = df[df['result'] == 'loss']['pnl']
    
    fig.add_trace(go.Histogram(
        x=wins,
        name='Wins',
        marker_color='#28a745',
        opacity=0.7,
        nbinsx=20
    ))
    
    fig.add_trace(go.Histogram(
        x=losses,
        name='Losses',
        marker_color='#dc3545',
        opacity=0.7,
        nbinsx=20
    ))
    
    fig.update_layout(
        title='P&L Distribution',
        xaxis_title='P&L (₦)',
        yaxis_title='Frequency',
        barmode='overlay',
        height=400
    )
    
    return fig

# ==================== MAIN DASHBOARD ====================

def main():
    # Header
    st.markdown('<h1 class="main-header">🎯 Buffalo Pro Trading Bot Dashboard</h1>', unsafe_allow_html=True)
    
    # Sidebar
    with st.sidebar:
        st.image("https://via.placeholder.com/200x80/1f77b4/ffffff?text=Buffalo+Pro", width="stretch")
        st.markdown("---")
        
        # Bot Status
        bot_status = load_bot_status()
        
        status_color = "🟢" if bot_status.get('running', False) else "🔴"
        st.markdown(f"### {status_color} Bot Status")
        st.markdown(f"**Mode:** {bot_status.get('mode', 'N/A')}")
        st.markdown(f"**Active Pairs:** {bot_status.get('active_pairs', 0)}")
        st.markdown(f"**Current Streak:** {bot_status.get('current_streak', 0)}")
        
        if bot_status.get('last_scan'):
            st.markdown(f"**Last Scan:** {bot_status['last_scan']}")
        
        st.markdown("---")
        
        # Refresh settings
        st.markdown("### ⚙️ Settings")
        auto_refresh = st.checkbox("Auto Refresh", value=True)
        refresh_rate = st.slider("Refresh Rate (s)", 1, 60, REFRESH_INTERVAL)
        
        st.markdown("---")
        
        if st.button("🔄 Refresh Now", width="stretch"):
            st.cache_data.clear()
            st.rerun()
            
        if st.button("🗑️ Clear History", width="stretch"):
            save_trade_history([])
            st.success("History cleared!")
            st.rerun()
    
    # Load data
    balance = get_balance()
    trades = load_trade_history()
    metrics = calculate_metrics(trades)
    
    # Main body container to prevent duplication
    body_placeholder = st.empty()
    
    with body_placeholder.container():
        # Top metrics
        col1, col2, col3, col4, col5 = st.columns(5)
        
        with col1:
            st.metric(
                label="💰 Balance",
                value=f"₦{balance:,.2f}" if balance else "N/A",
                delta=f"₦{metrics['total_pnl']:,.2f}" if metrics['total_pnl'] != 0 else None
            )
        
        with col2:
            st.metric(
                label="📊 Total Trades",
                value=metrics['total_trades'],
                delta=None
            )
        
        with col3:
            st.metric(
                label="✅ Win Rate",
                value=f"{metrics['win_rate']:.1f}%",
                delta=f"+{metrics['wins']-metrics['losses']}" if metrics['wins'] > metrics['losses'] else f"{metrics['wins']-metrics['losses']}"
            )
        
        with col4:
            st.metric(
                label="💵 Total P&L",
                value=f"₦{metrics['total_pnl']:,.2f}",
                delta=f"{(metrics['total_pnl']/10000*100):.1f}%" if balance else None
            )
        
        with col5:
            st.metric(
                label="📈 Profit Factor",
                value=f"{metrics['profit_factor']:.2f}",
                delta="Good" if metrics['profit_factor'] > 1.5 else "Poor" if metrics['profit_factor'] < 1 else "Average"
            )
        
        st.markdown("---")
        
        # Tabs inside the same container
        tab1, tab2, tab3, tab4, tab5 = st.tabs([
            "📈 Overview", "📊 Analytics", "📜 Trade History", "🎯 Patterns", "⚙️ Settings"
        ])
    
        with tab1:
            # Overview
            col1, col2 = st.columns([2, 1])
            
            with col1:
                # Equity curve
                equity_fig = create_equity_curve(trades)
                if equity_fig:
                    st.plotly_chart(equity_fig, width="stretch")
                else:
                    st.info("No trades yet. Equity curve will appear after first trade.")
            
            with col2:
                st.markdown("### 📊 Performance Summary")
                
                st.markdown(f"""
                <div class="metric-card">
                    <strong>Wins:</strong> <span class="win-badge">{metrics['wins']}</span><br>
                    <strong>Losses:</strong> <span class="loss-badge">{metrics['losses']}</span><br>
                    <strong>Ties:</strong> <span class="pending-badge">{metrics['ties']}</span>
                </div>
                """, unsafe_allow_html=True)
                
                st.markdown("### 🔥 Streaks")
                st.markdown(f"**Max Win Streak:** {metrics['max_streak_win']}")
                st.markdown(f"**Max Loss Streak:** {metrics['max_streak_loss']}")
                
                st.markdown("### 💰 Averages")
                st.markdown(f"**Avg Profit:** ₦{metrics['avg_profit']:,.2f}")
                st.markdown(f"**Avg Loss:** ₦{metrics['avg_loss']:,.2f}")
                
                st.markdown("### 🏆 Best Performers")
                st.markdown(f"**Best Pattern:** {metrics['best_pattern']}")
                st.markdown(f"**Best Pair:** {metrics['best_pair']}")
            
            # Recent trades
            st.markdown("### 📋 Recent Trades (Last 10)")
            if trades:
                recent_trades = trades[-10:][::-1]  # Last 10, reversed
                
                for trade in recent_trades:
                    result_badge = "win-badge" if trade['result'] == 'win' else "loss-badge" if trade['result'] == 'loss' else "pending-badge"
                    direction_emoji = "📈" if trade['direction'] == 'call' else "📉"
                    
                    st.markdown(f"""
                    <div style="background-color: #f0f2f6; padding: 1rem; border-radius: 0.5rem; margin-bottom: 0.5rem;">
                        {direction_emoji} <strong>{trade['symbol']}</strong> | 
                        {trade['direction'].upper()} | 
                        ₦{trade['amount']:,.0f} | 
                        <span class="{result_badge}">{trade['result'].upper()}</span> | 
                        P&L: ₦{trade['pnl']:,.2f} | 
                        {trade['time']}
                    </div>
                    """, unsafe_allow_html=True)
            else:
                st.info("No trades yet.")
        
        with tab2:
            # Analytics
            col1, col2 = st.columns(2)
            
            with col1:
                pattern_fig = create_pattern_performance(trades)
                if pattern_fig:
                    st.plotly_chart(pattern_fig, width="stretch")
                else:
                    st.info("Pattern analysis will appear after trades.")
            
            with col2:
                pnl_fig = create_pnl_distribution(trades)
                if pnl_fig:
                    st.plotly_chart(pnl_fig, width="stretch")
                else:
                    st.info("P&L distribution will appear after trades.")
            
            # Hourly performance
            hourly_fig = create_hourly_performance(trades)
            if hourly_fig:
                st.plotly_chart(hourly_fig, width="stretch")
            else:
                st.info("Hourly performance will appear after trades.")
        
        with tab3:
            # Trade History Table
            st.markdown("### 📜 Complete Trade History")
            
            if trades:
                df = pd.DataFrame(trades)
                
                # Filters
                col1, col2, col3 = st.columns(3)
                
                with col1:
                    filter_result = st.multiselect(
                        "Filter by Result",
                        options=['win', 'loss', 'tie'],
                        default=['win', 'loss', 'tie']
                    )
                
                with col2:
                    if 'symbol' in df.columns:
                        filter_symbol = st.multiselect(
                            "Filter by Symbol",
                            options=df['symbol'].unique(),
                            default=df['symbol'].unique()
                        )
                    else:
                        filter_symbol = []
                
                with col3:
                    if 'pattern' in df.columns:
                        filter_pattern = st.multiselect(
                            "Filter by Pattern",
                            options=df['pattern'].unique(),
                            default=df['pattern'].unique()
                        )
                    else:
                        filter_pattern = []
                
                # Apply filters
                filtered_df = df[df['result'].isin(filter_result)]
                if filter_symbol:
                    filtered_df = filtered_df[filtered_df['symbol'].isin(filter_symbol)]
                if filter_pattern and 'pattern' in df.columns:
                    filtered_df = filtered_df[filtered_df['pattern'].isin(filter_pattern)]
                
                # Display table
                st.dataframe(
                    filtered_df.sort_values('time', ascending=False),
                    width="stretch",
                    height=400
                )
                
                # Download filtered data
                csv_data = filtered_df.to_csv(index=False).encode('utf-8')
                st.download_button(
                    label="📥 Download Filtered Data",
                    data=csv_data,
                    file_name="trade_export_filtered.csv",
                    mime="text/csv",
                    width="stretch"
                )
            else:
                st.info("No trade history available.")
        
        with tab4:
            # Pattern Analysis
            st.markdown("### 🎯 Pattern Performance Breakdown")
            
            if trades:
                df = pd.DataFrame(trades)
                
                if 'pattern' in df.columns:
                    # Pattern statistics
                    pattern_stats = df.groupby('pattern').agg({
                        'result': [
                            ('Total', 'count'),
                            ('Wins', lambda x: (x == 'win').sum()),
                            ('Losses', lambda x: (x == 'loss').sum()),
                            ('Win Rate', lambda x: (x == 'win').sum() / len(x) * 100)
                        ],
                        'pnl': [('Total P&L', 'sum'), ('Avg P&L', 'mean')],
                        'score': [('Avg Score', 'mean')]
                    }).round(2)
                    
                    pattern_stats.columns = ['Total', 'Wins', 'Losses', 'Win Rate %', 'Total P&L', 'Avg P&L', 'Avg Score']
                    pattern_stats = pattern_stats.sort_values('Win Rate %', ascending=False)
                    
                    st.dataframe(pattern_stats, width="stretch")
                    
                    # Best and worst patterns
                    col1, col2 = st.columns(2)
                    
                    with col1:
                        st.markdown("### 🏆 Top 3 Patterns")
                        top_patterns = pattern_stats.head(3)
                        for idx, (pattern, row) in enumerate(top_patterns.iterrows(), 1):
                            st.markdown(f"""
                            **{idx}. {pattern}**
                            - Win Rate: {row['Win Rate %']:.1f}%
                            - Total P&L: ₦{row['Total P&L']:,.2f}
                            - Trades: {int(row['Total'])}
                            """)
                    
                    with col2:
                        st.markdown("### ⚠️ Bottom 3 Patterns")
                        bottom_patterns = pattern_stats.tail(3)
                        for idx, (pattern, row) in enumerate(bottom_patterns.iterrows(), 1):
                            st.markdown(f"""
                            **{idx}. {pattern}**
                            - Win Rate: {row['Win Rate %']:.1f}%
                            - Total P&L: ₦{row['Total P&L']:,.2f}
                            - Trades: {int(row['Total'])}
                            """)
                else:
                    st.info("Pattern data not available in trade history.")
            else:
                st.info("No trades to analyze.")
        
        with tab5:
            # Settings & Configuration
            st.markdown("### ⚙️ Dashboard Settings")
            
            col1, col2 = st.columns(2)
            
            with col1:
                st.markdown("#### 🔗 API Configuration")
                api_url = st.text_input("API Base URL", value=API_BASE_URL)
                if st.button("Test Connection"):
                    try:
                        response = httpx.get(f"{api_url}/api/v1/balance", timeout=5.0)
                        if response.status_code == 200:
                            st.success("✅ Connection successful!")
                        else:
                            st.error(f"❌ Connection failed: {response.status_code}")
                    except Exception as e:
                        st.error(f"❌ Connection error: {e}")
            
            with col2:
                st.markdown("#### 📁 File Paths")
                st.text_input("Trade History File", value=TRADE_HISTORY_FILE, disabled=True)
                st.text_input("Bot Status File", value=BOT_STATUS_FILE, disabled=True)
            
            st.markdown("---")
            st.markdown("#### 📥 Data Export")
            if trades:
                col1, col2 = st.columns(2)
                with col1:
                    csv_data_all = pd.DataFrame(trades).to_csv(index=False).encode('utf-8')
                    st.download_button(
                        label="📥 Download All History (CSV)",
                        data=csv_data_all,
                        file_name="trade_history_full.csv",
                        mime="text/csv",
                        width="stretch"
                    )
            
            st.markdown("---")
            st.markdown("#### 🎨 Theme & Display")
            show_test_data = st.checkbox("Show with test data (for demo)")
            
            if show_test_data:
                if st.button("Generate Test Data"):
                    # Generate sample trades
                    import random
                    test_trades = []
                    patterns = ["BUY P5", "SELL P5", "BUY ENGULFING", "SELL ENGULFING", 
                               "BUY MORNING_STAR", "SELL EVENING_STAR"]
                    symbols = ["EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "BTCUSD_otc"]
                    
                    for i in range(50):
                        result = random.choices(['win', 'loss'], weights=[0.65, 0.35])[0]
                        amount = random.randint(1500, 3000)
                        pnl = amount * 0.9 if result == 'win' else -amount
                        
                        test_trades.append({
                            'id': f'test_{i}',
                            'time': (datetime.now() - timedelta(hours=i)).strftime('%Y-%m-%d %H:%M:%S'),
                            'symbol': random.choice(symbols),
                            'direction': random.choice(['call', 'put']),
                            'amount': amount,
                            'pattern': random.choice(patterns),
                            'score': round(random.uniform(5.5, 8.5), 2),
                            'result': result,
                            'pnl': pnl,
                            'balance_after': 10000 + sum(t.get('pnl', 0) for t in test_trades)
                        })
                    
                    save_trade_history(test_trades)
                    st.success("✅ Test data generated! Refresh to see.")
    
    # Auto-refresh logic Moved outside the body container but inside main()
    if auto_refresh:
        time.sleep(refresh_rate)
        st.rerun()

# ==================== RUN ====================
if __name__ == "__main__":
    main()
