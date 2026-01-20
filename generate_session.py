"""
Generate session.json for Render deployment.

Run this locally to create a valid session that can be used as an environment variable.
"""
import asyncio
import json
import os
from pyquotex.stable_api import Quotex
from pyquotex.config import credentials

async def generate_session():
    """Generate and save Quotex session"""
    print("=" * 60)
    print("🔐 Quotex Session Generator")
    print("=" * 60)
    
    # Get credentials
    email, password = credentials()
    
    print(f"\n📧 Email: {email}")
    print("🔒 Password: ********")
    print("\n🔄 Connecting to Quotex...")
    
    # Create client
    client = Quotex(email=email, password=password, lang="en")
    
    try:
        # Connect
        check, reason = await client.connect()
        
        if not check:
            print(f"\n❌ Connection failed: {reason}")
            print("\nTroubleshooting:")
            print("1. Check your email and password in .env file")
            print("2. Ensure you have internet connection")
            print("3. Try running: pip install --upgrade pyquotex")
            return
        
        print(f"✅ {reason}")
        
        # Wait a bit for session to stabilize
        await asyncio.sleep(2)
        
        # Check if session.json was created
        if not os.path.exists('session.json'):
            print("\n⚠️  Warning: session.json not found")
            print("Creating manual session...")
            
            session_data = {
                "token": client.api.session_data.get("token", ""),
                "cookies": client.api.session_data.get("cookies", ""),
                "user_agent": client.api.session_data.get("user_agent", "")
            }
            
            with open('session.json', 'w') as f:
                json.dump(session_data, f, indent=2)
        
        # Read and display session
        with open('session.json', 'r') as f:
            session = json.load(f)
        
        print("\n" + "=" * 60)
        print("✅ SESSION GENERATED SUCCESSFULLY!")
        print("=" * 60)
        
        print("\n📋 Session JSON (copy this):")
        print("-" * 60)
        session_json = json.dumps(session, indent=2)
        print(session_json)
        print("-" * 60)
        
        print("\n📝 Instructions for Render:")
        print("1. Go to your Render service dashboard")
        print("2. Navigate to 'Environment'")
        print("3. Add a new environment variable:")
        print("   Key: SESSION_DATA")
        print("   Value: <paste the JSON above>")
        print("4. Save and redeploy your service")
        
        print("\n💾 Session also saved to: session.json")
        
        # Test the session
        print("\n🧪 Testing session...")
        balance = await client.get_balance()
        if balance:
            print(f"   ✅ Balance: ${balance:.2f}")
        else:
            print("   ⚠️  Could not fetch balance (session might need refresh)")
        
        # Close connection
        await client.close()
        print("\n🔌 Connection closed")
        
    except Exception as e:
        print(f"\n❌ Error: {e}")
        print("\nPlease check:")
        print("1. Your Quotex credentials are correct")
        print("2. PyQuotex library is installed: pip install git+https://github.com/cleitonleonel/pyquotex.git")
        print("3. You have a stable internet connection")
    
    print("\n" + "=" * 60)

if __name__ == "__main__":
    asyncio.run(generate_session())
