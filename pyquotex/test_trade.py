
import asyncio
import os
import sys

# Ensure we can import main
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from main import QuotexClient, Config

async def test_trade():
    print("Testing trade execution...")
    
    # Force credentials from env if not loaded by main import (but they should be)
    # Config definition executes on import
    
    email = Config.QUOTEX_EMAIL
    password = Config.QUOTEX_PASSWORD
    print(f"Connecting as {email}...")
    
    client = QuotexClient(email, password)
    if not await client.connect():
        print("Failed to connect!")
        return

    print("Connected.")
    balance = await client.get_balance()
    print(f"Balance: {balance}")

    # Try standard duration first (60s is safe bet for digital)
    # User's setting was 1s which might fail.
    # We will try the user's current setting from main.py
    duration = Config.EXPIRY_SECONDS 
    symbol = "USDJPY"
    
    print(f"Attempting trade on {symbol} for {duration}s...")
    
    # 1000 amount
    success, result = await client.execute_trade(symbol, 1000, "call", duration)
    
    print("\n--- Result ---")
    print(f"Success: {success}")
    print(f"Result Data: {result}")
    
    await client.close()

if __name__ == "__main__":
    asyncio.run(test_trade())
