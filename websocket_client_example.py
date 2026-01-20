"""
Example WebSocket client for receiving live candle data from Quotex API.

This script demonstrates how to connect to the WebSocket endpoint and
process real-time candle data for signal generation.

Usage:
    python websocket_client_example.py
"""

import asyncio
import json
import websockets
from datetime import datetime


class CandleStreamClient:
    """Client for streaming live candle data via WebSocket."""
    
    def __init__(self, base_url: str = "ws://localhost:8000"):
        self.base_url = base_url
        self.candles_buffer = []
        
    async def connect_and_stream(self, pair: str = "EURUSD_otc", timeframe: int = 60):
        """
        Connect to WebSocket and stream candle data.
        
        Args:
            pair: Trading pair (e.g., 'EURUSD_otc')
            timeframe: Timeframe in seconds (e.g., 60 for 1 minute)
        """
        url = f"{self.base_url}/ws/candles/{pair}/{timeframe}"
        print(f"🔗 Connecting to: {url}")
        
        try:
            async with websockets.connect(url) as websocket:
                print("✅ Connected successfully!")
                
                # Receive messages
                async for message in websocket:
                    data = json.loads(message)
                    await self.process_message(data)
                    
        except websockets.exceptions.ConnectionClosed:
            print("❌ Connection closed by server")
        except Exception as e:
            print(f"❌ Error: {e}")
    
    async def process_message(self, data: dict):
        """
        Process incoming WebSocket messages.
        
        Args:
            data: Parsed JSON message from server
        """
        msg_type = data.get("type") or data.get("status")
        
        if msg_type == "connected":
            # Connection confirmation
            print(f"📡 Streaming {data['pair']} @ {data['timeframe']}s candles")
            print(f"   Asset Name: {data['asset_name']}")
            print(f"   Time: {data['timestamp']}")
            print("-" * 60)
            
        elif msg_type == "candle":
            # New candle data
            candle = data['data']
            self.candles_buffer.append(candle)
            
            # Keep only last 100 candles in buffer
            if len(self.candles_buffer) > 100:
                self.candles_buffer.pop(0)
            
            # Display candle info
            print(f"📊 New Candle - {data['pair']}")
            print(f"   Time: {datetime.fromtimestamp(candle['time']).strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"   Price: {candle.get('price', 'N/A')}")
            print(f"   Buffer Size: {len(self.candles_buffer)} candles")
            
            # Generate signals based on candles
            await self.generate_signal(data['pair'], data['timeframe'])
            
        elif "error" in data:
            # Error message
            print(f"⚠️  Error: {data['error']}")
            print(f"   Time: {data['timestamp']}")
    
    async def generate_signal(self, pair: str, timeframe: int):
        """
        Generate trading signals based on candle data.
        
        This is where you'd implement your signal generation logic.
        
        Args:
            pair: Trading pair
            timeframe: Timeframe in seconds
        """
        # Example: Check if we have enough candles
        if len(self.candles_buffer) < 20:
            return  # Need more data
        
        # Example signal logic (replace with your strategy)
        recent_candles = self.candles_buffer[-10:]
        
        # Simple example: Check for price momentum
        prices = [c.get('price', 0) for c in recent_candles if 'price' in c]
        
        if len(prices) >= 10:
            trend = "UP" if prices[-1] > prices[0] else "DOWN"
            momentum = abs(prices[-1] - prices[0])
            
            # Only print signals occasionally to avoid spam
            if momentum > 0.0001:  # Adjust threshold as needed
                print(f"   🎯 SIGNAL: {trend} trend detected (momentum: {momentum:.5f})")


async def main():
    """Main function to run the WebSocket client."""
    
    # Configuration
    PAIR = "EURUSD_otc"  # Change to your preferred pair
    TIMEFRAME = 60       # 60 seconds = 1 minute candles
    
    print("=" * 60)
    print("🚀 Quotex Live Candle Stream Client")
    print("=" * 60)
    print(f"Trading Pair: {PAIR}")
    print(f"Timeframe: {TIMEFRAME}s ({TIMEFRAME//60} minute)")
    print("=" * 60)
    print()
    
    # Create client and connect
    client = CandleStreamClient()
    
    try:
        await client.connect_and_stream(pair=PAIR, timeframe=TIMEFRAME)
    except KeyboardInterrupt:
        print("\n\n✅ Stream stopped by user")
    except Exception as e:
        print(f"\n\n❌ Unexpected error: {e}")


if __name__ == "__main__":
    # Install required package: pip install websockets
    asyncio.run(main())
