import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

class Config:
    """Application configuration class"""
    
    # Quotex credentials
    QUOTEX_EMAIL = os.getenv('QUOTEX_EMAIL')
    QUOTEX_PASSWORD = os.getenv('QUOTEX_PASSWORD')
    
    # Trading settings
    TRADE_AMOUNT = float(os.getenv('TRADE_AMOUNT', 10))
    DEMO_MODE = os.getenv('DEMO_MODE', 'true').lower() == 'true'
    
    # Browser settings (for cloud deployment)
    HEADLESS = os.getenv('HEADLESS', 'true').lower() == 'true'
    BROWSER_ARGS = [
        '--no-sandbox',
        '--disable-setuid-sandbox',
        '--disable-dev-shm-usage',
        '--disable-accelerated-2d-canvas',
        '--disable-gpu',
        '--window-size=1920x1080',
        '--disable-blink-features=AutomationControlled'
    ]
    
    # Logging
    LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO')
    
    # API settings
    API_PORT = int(os.getenv('API_PORT', 8080))
    WEBHOOK_URL = os.getenv('WEBHOOK_URL', '')
    
    @classmethod
    def validate(cls):
        """Validate required configuration"""
        if not cls.QUOTEX_EMAIL:
            raise ValueError("QUOTEX_EMAIL environment variable must be set")
        if not cls.QUOTEX_PASSWORD:
            raise ValueError("QUOTEX_PASSWORD environment variable must be set")
        return True
    
    @classmethod
    def display_config(cls):
        """Display current configuration (without sensitive data)"""
        return {
            'demo_mode': cls.DEMO_MODE,
            'trade_amount': cls.TRADE_AMOUNT,
            'headless': cls.HEADLESS,
            'log_level': cls.LOG_LEVEL,
            'api_port': cls.API_PORT
        }