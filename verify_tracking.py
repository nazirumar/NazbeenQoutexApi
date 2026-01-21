import asyncio
import httpx
from datetime import datetime

API_BASE_URL = "http://127.0.0.1:8000"

async def test_trade_status():
    async with httpx.AsyncClient() as client:
        print(f"Testing Trade Status Endpoint at {datetime.now()}")
        
        # 1. Test with a non-existent trade ID
        dummy_id = "25ce72fc-36c0-4ade-ad59-0ee5e18efcb8"
        print(f"\nChecking non-existent trade: {dummy_id}")
        try:
            response = await client.get(f"{API_BASE_URL}/api/v1/trade/status/{dummy_id}")
            if response.status_code == 200:
                data = response.json()
                print(f"Response: {data}")
                if data['status'] == 'open' or data['status'] == 'unknown':
                    print("[OK] Correctly handled non-existent trade.")
                else:
                    print(f"[FAIL] Unexpected status: {data['status']}")
            else:
                print(f"[FAIL] Failed to get trade status: {response.status_code}")
                print(response.text)
        except Exception as e:
            print(f"[ERROR] Error: {e}")

        # 2. Test overall API health
        print(f"\nChecking API Health...")
        try:
            response = await client.get(f"{API_BASE_URL}/health")
            print(f"Health: {response.json()}")
        except Exception as e:
            print(f"[ERROR] Error: {e}")

if __name__ == "__main__":
    asyncio.run(test_trade_status())
