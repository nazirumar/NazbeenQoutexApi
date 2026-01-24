import os
import json
import logging
from typing import Optional, Dict

logger = logging.getLogger(__name__)

class SessionHandler:
    """Handles session loading and injection for Quotex API"""
    
    @staticmethod
    def get_session_path(filename: str = "session.json") -> Optional[str]:
        """Find the session file in current or parent directory"""
        paths = [
            filename,
            os.path.join("..", filename),
            os.path.join(os.path.dirname(__file__), filename),
            os.path.join(os.path.dirname(os.path.dirname(__file__)), filename)
        ]
        
        for path in paths:
            if os.path.exists(path):
                return path
        return None

    @staticmethod
    def inject_session(client, session_file: str = "session.json") -> bool:
        """Inject session data into the Quotex client and global_value"""
        session_path = SessionHandler.get_session_path(session_file)
        
        if not session_path:
            return False
            
        try:
            with open(session_path, 'r') as f:
                session_data = json.load(f)
            
            if session_data.get('token') and session_data.get('cookies'):
                print(f"🔄 [INFO] Found existing session in {session_path}. Injecting...")
                
                # Inject data into Quotex instance
                client.session_data = session_data
                
                # Ensure global_value has the SSID
                try:
                    # Generic import to handle different project structures
                    import pyquotex.pyquotex.global_value as global_value
                except ImportError:
                    try:
                        import pyquotex.global_value as global_value
                    except ImportError:
                        from pyquotex.pyquotex import global_value
                
                global_value.SSID = session_data['token']
                
                print(f"✅ [SESSION] Session injected successfully.")
                return True
                
        except Exception as e:
            print(f"⚠️ [WARNING] Failed to inject session: {e}")
            
        return False
