#!/usr/bin/env python3
"""
Extract a working session from a successful local connection
Then upload session.json to Render as a secret file
"""

import asyncio
import os
import json
import base64
from pyquotex.stable_api import Quotex
from dotenv import load_dotenv

load_dotenv()

async def extract_session():
    print("Connecting to Quotex to extract session...")
    
    client = Quotex(
        email=os.getenv("EMAIL"),
        password=os.getenv("PASSWORD"),
        lang="en"
    )
    
    try:
        await client.connect()
        print("✓ Connected!")
        
        # Try different ways to extract session data
        session_data = {}
        
        # Method 1: Check for session attribute
        if hasattr(client, 'session'):
            session_data['session'] = str(client.session)
            print("✓ Found session attribute")
        
        # Method 2: Check for cookies
        if hasattr(client, 'api') and hasattr(client.api, 'cookies'):
            session_data['cookies'] = dict(client.api.cookies)
            print("✓ Found cookies")
        
        # Method 3: Check for token
        if hasattr(client, 'token'):
            session_data['token'] = client.token
            print("✓ Found token")
        
        # Method 4: Check for ssid
        if hasattr(client, 'ssid'):
            session_data['ssid'] = client.ssid
            print("✓ Found ssid")
        
        # Method 5: Try to get all client attributes
        try:
            for attr in dir(client):
                if not attr.startswith('_') and attr not in ['connect', 'close', 'buy']:
                    val = getattr(client, attr, None)
                    if isinstance(val, (str, int, float, bool, dict)):
                        session_data[attr] = val
        except:
            pass
        
        if session_data:
            # Save to file
            with open('session.json', 'w') as f:
                json.dump(session_data, f, indent=2, default=str)
            print(f"\n✓ Session saved to session.json")
            print(f"Session contains: {list(session_data.keys())}")
            
            # Also create base64 for environment variable
            session_str = json.dumps(session_data, default=str)
            session_b64 = base64.b64encode(session_str.encode()).decode()
            
            with open('SESSION_DATA.txt', 'w') as f:
                f.write(session_b64)
            
            print(f"\n✓ Base64 session saved to SESSION_DATA.txt")
            print(f"\nAdd this to Render environment variables:")
            print(f"SESSION_DATA={session_b64[:100]}...")
            print(f"\nOr upload session.json as a secret file in Render")
        else:
            print("\n✗ Could not extract session data")
            print("The pyquotex library might not expose session information")
            
        await client.close()
        
    except Exception as e:
        print(f"✗ Error: {e}")
        if client:
            await client.close()

if __name__ == "__main__":
    asyncio.run(extract_session())