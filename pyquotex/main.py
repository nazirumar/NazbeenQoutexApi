import asyncio
import logging
import signal
import sys
from datetime import datetime
from config.settings import Config
from pyquotex.stable_api import Quotex

# Configure logging
logging.basicConfig(
    level=getattr(logging, Config.LOG_LEVEL),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

# Global client variable for cleanup
client = None
running = True

def signal_handler(sig, frame):
    """Handle shutdown signals gracefully"""
    global running
    logger.info("Shutdown signal received. Cleaning up...")
    running = False

async def initialize_client():
    """Initialize and connect to Quotex client"""
    global client
    
    try:
        # Validate configuration
        Config.validate()
        logger.info("Configuration validated successfully")
        logger.info(f"Config: {Config.display_config()}")
        
        # Initialize Quotex client
        client = Quotex(
            email=Config.QUOTEX_EMAIL,
            password=Config.QUOTEX_PASSWORD,
            headless=Config.HEADLESS,
            browser_args=Config.BROWSER_ARGS
        )
        
        logger.info("Connecting to Quotex...")
        check, reason = await client.connect()
        
        if not check:
            logger.error(f"Connection failed: {reason}")
            return None
        
        logger.info("Successfully connected to Quotex")
        
        # Switch to demo/real account
        if Config.DEMO_MODE:
            client.change_account("PRACTICE")
            logger.info("Switched to DEMO account")
        else:
            client.change_account("REAL")
            logger.warning("Switched to REAL account - Trading with real money!")
        
        # Get account balance
        balance = client.get_balance()
        logger.info(f"Current balance: ${balance}")
        
        return client
        
    except Exception as e:
        logger.error(f"Failed to initialize client: {str(e)}", exc_info=True)
        return None

async def trading_strategy():
    """
    Main trading strategy logic
    Replace this with your actual trading strategy
    """
    global client, running
    
    logger.info("Starting trading strategy...")
    
    while running:
        try:
            # Example: Get current balance
            balance = client.get_balance()
            logger.info(f"Balance check: ${balance}")
            
            # Your trading logic here
            # Example trading logic (commented out for safety):
            
            # # Check asset availability
            # asset = "EURUSD_otc"
            # 
            # # Place a trade
            # status, buy_info = await client.buy(
            #     amount=Config.TRADE_AMOUNT,
            #     asset=asset,
            #     direction="call",  # or "put"
            #     duration=60  # seconds
            # )
            # 
            # if status:
            #     logger.info(f"Trade placed successfully: {buy_info}")
            # else:
            #     logger.error(f"Trade failed: {buy_info}")
            
            # Wait before next iteration
            await asyncio.sleep(10)
            
        except Exception as e:
            logger.error(f"Error in trading strategy: {str(e)}", exc_info=True)
            await asyncio.sleep(5)
    
    logger.info("Trading strategy stopped")

async def main():
    """Main application entry point"""
    global client, running
    
    # Set up signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    logger.info("="*50)
    logger.info("PyQuotex Trading Bot Starting...")
    logger.info(f"Start time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info("="*50)
    
    try:
        # Initialize client
        client = await initialize_client()
        
        if client is None:
            logger.error("Failed to initialize client. Exiting...")
            return
        
        # Run trading strategy
        await trading_strategy()
        
    except KeyboardInterrupt:
        logger.info("Bot stopped by user (KeyboardInterrupt)")
    except Exception as e:
        logger.error(f"Critical error in main loop: {str(e)}", exc_info=True)
    finally:
        # Cleanup
        if client:
            try:
                await client.close()
                logger.info("Client connection closed successfully")
            except Exception as e:
                logger.error(f"Error closing client: {str(e)}")
        
        logger.info("="*50)
        logger.info("PyQuotex Trading Bot Stopped")
        logger.info(f"Stop time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        logger.info("="*50)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Application terminated by user")
    except Exception as e:
        logger.error(f"Application crashed: {str(e)}", exc_info=True)
        sys.exit(1)