
import asyncio
import os
import sys
from dotenv import load_dotenv

# Ensure we can import from the project
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Import QuotexClient from main.py (assuming it's in the same dir)
from main import QuotexClient, Config

async def debug_history():
    load_dotenv()
    email = os.getenv("EMAIL")
    password = os.getenv("PASSWORD")
    
    print(f"Connecting to Quotex as {email}...")
    client = QuotexClient(email, password)
    
    if not await client.connect():
        print("Failed to connect!")
        return

    print("Fetching history...")
    history = await client.client.get_history()
    
    if not history:
        print("No history found.")
    else:
        print(f"Found {len(history)} items in history.")
        # Print the last 3 items in detail
        for i, item in enumerate(history[:3]):
            print(f"\n--- Item {i} ---")
            for key, value in item.items():
                print(f"{key}: {value} (type: {type(value).__name__})")
            
            # Test my detection logic on this item
            profit = float(item.get('profitAmount', 0))
            amount = float(item.get('amount', 0))
            print(f"\nDetection Test:")
            print(f"Profit (profitAmount): {profit}")
            print(f"Amount: {amount}")
            if profit > amount:
                print("Result: WIN (profit > amount)")
            elif profit == amount:
                print("Result: EQUAL (profit == amount)")
            elif profit > 0:
                print("Result: WIN? (profit > 0 but <= amount)")
            elif profit == 0:
                print("Result: LOSS? (profit == 0)")
            else:
                print("Result: LOSS (profit < 0)")

    await client.close()

if __name__ == "__main__":
    asyncio.run(debug_history())
