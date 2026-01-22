import os
import asyncio
import logging
import json
import socket
import base64
from contextlib import asynccontextmanager
from typing import Optional, Any, Dict, Union
from datetime import datetime

from fastapi import FastAPI, HTTPException, status, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, validator
from pyquotex.stable_api import Quotex
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Load session from environment variable if available
if os.getenv("SESSION_DATA"):
    try:
        session_b64 = os.getenv("SESSION_DATA")
        session_json = base64.b64decode(session_b64).decode('utf-8')
        session_data = json.loads(session_json)
        
        with open("session.json", "w") as f:
            json.dump(session_data, f)
        logging.info("✓ Session loaded from SESSION_DATA environment variable")
    except Exception as e:
        logging.error(f"Failed to load session from environment: {e}")

# Configure logging with UTF-8 encoding
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('quotex_api.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Fix Windows console encoding
import sys
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except:
        pass

# Configuration
class Config:
    EMAIL = os.getenv("EMAIL")
    PASSWORD = os.getenv("PASSWORD")
    LANG = os.getenv("LANG", "en")
    BALANCE_TIMEOUT = int(os.getenv("BALANCE_TIMEOUT", "10"))
    BALANCE_RETRY_INTERVAL = float(os.getenv("BALANCE_RETRY_INTERVAL", "0.3"))
    
    # Auto-reconnect settings
    RECONNECT_DELAY = 5
    MAX_RECONNECT_ATTEMPTS = 3
    KEEP_ALIVE_INTERVAL = 30
    NETWORK_CHECK_INTERVAL = 10

    @classmethod
    def validate(cls):
        if not cls.EMAIL or not cls.PASSWORD:
            raise ValueError("EMAIL and PASSWORD must be set in environment variables")

Config.validate()

# Network utility
def check_internet_connection():
    """Check if internet connection is available."""
    try:
        socket.create_connection(("8.8.8.8", 53), timeout=3)
        return True
    except OSError:
        return False

# Global state management with auto-reconnect
class QuotexClient:
    def __init__(self):
        self._client: Optional[Quotex] = None
        self._lock = asyncio.Lock()
        self._is_connected = False
        self._keep_alive_task = None
        self._network_monitor_task = None
        self._is_shutting_down = False
        self._last_connection_attempt = None

    async def get_client(self) -> Quotex:
        """Get or create Quotex client with connection management."""
        if self._client is not None and self._is_connected:
            return self._client

        async with self._lock:
            # Double-check after acquiring lock
            if self._client is not None and self._is_connected:
                return self._client

            await self._connect()
            return self._client

    async def _connect(self):
        """Internal connection method with retry logic and session support."""
        attempt = 0
        
        while not self._is_shutting_down and attempt < Config.MAX_RECONNECT_ATTEMPTS:
            attempt += 1
            try:
                # Check internet connection first
                if not check_internet_connection():
                    logger.warning(f"No internet connection detected (attempt {attempt})")
                    await asyncio.sleep(Config.NETWORK_CHECK_INTERVAL)
                    continue

                logger.info(f"[RECONNECT] Connecting to Quotex (attempt {attempt}/{Config.MAX_RECONNECT_ATTEMPTS})")
                self._last_connection_attempt = datetime.utcnow()
                
                # Check if we have session data to restore
                # Check both local and Render secret file locations
                session_file = "session.json"
                if not os.path.exists(session_file) and os.path.exists("/etc/secrets/session.json"):
                    session_file = "/etc/secrets/session.json"
                
                has_session = os.path.exists(session_file)
                
                if has_session:
                    logger.info(f"Found session file at: {session_file}")
                    try:
                        with open(session_file, "r") as f:
                            session_data = json.load(f)
                        
                        # Create client with basic config
                        self._client = Quotex(
                            email=Config.EMAIL,
                            password=Config.PASSWORD,
                            lang=Config.LANG
                        )
                        
                        # Restore session attributes from nested structure
                        restored_items = []
                        if "session_data" in session_data and isinstance(session_data["session_data"], dict):
                            inner_session = session_data["session_data"]
                            
                            # Set cookies if available
                            if "cookies" in inner_session and inner_session["cookies"]:
                                self._client.cookies = inner_session["cookies"]
                                restored_items.append("cookies")
                            
                            # Set token if available
                            if "token" in inner_session and inner_session["token"]:
                                self._client.token = inner_session["token"]
                                restored_items.append("token")
                            
                            # Set user agent if available
                            if "user_agent" in inner_session and inner_session["user_agent"]:
                                self._client.user_agent = inner_session["user_agent"]
                                restored_items.append("user_agent")
                        
                        if restored_items:
                            logger.info(f"✓ Restored: {', '.join(restored_items)}")
                        
                        # Mark as connected and verify
                        self._is_connected = True
                        
                        # Verify the session works
                        try:
                            await self._client.change_account("PRACTICE")
                            balance = await self._client.get_balance()
                            
                            if balance is not None:
                                logger.info(f"✓ Session verified - Balance: ${balance}")
                                
                                # Start monitoring tasks
                                if self._keep_alive_task is None or self._keep_alive_task.done():
                                    self._keep_alive_task = asyncio.create_task(self._keep_alive())
                                
                                if self._network_monitor_task is None or self._network_monitor_task.done():
                                    self._network_monitor_task = asyncio.create_task(self._monitor_network())
                                
                                logger.info("[SUCCESS] Quotex client connected via session!")
                                return
                            else:
                                logger.warning("Session verification failed - session may be expired")
                                self._is_connected = False
                                # Try to remove expired session file
                                try:
                                    if session_file == "session.json":
                                        os.remove(session_file)
                                        logger.info("Removed expired session file")
                                except:
                                    pass
                                has_session = False
                                
                        except Exception as e:
                            logger.warning(f"Session verification error: {e}")
                            self._is_connected = False
                            # Session is expired or invalid
                            try:
                                if session_file == "session.json":
                                    os.remove(session_file)
                            except:
                                pass
                            has_session = False
                            
                    except Exception as e:
                        logger.error(f"Failed to restore session: {e}")
                        has_session = False
                
                # If no session or session failed, try browser login
                if not has_session:
                    logger.info("No valid session - attempting browser login...")
                    logger.warning("⚠️  Browser login may fail in cloud environments")
                    logger.info("💡 Run extract_session.py locally and upload session.json to Render")
                    
                    self._client = Quotex(
                        email=Config.EMAIL,
                        password=Config.PASSWORD,
                        lang=Config.LANG
                    )
                    
                    try:
                        connect_result = await asyncio.wait_for(
                            self._client.connect(),
                            timeout=60.0
                        )
                        
                        if not connect_result:
                            raise Exception("Browser connection returned False")
                        
                        logger.info("✓ Browser login successful!")
                        
                        # Save the session for next time
                        try:
                            new_session = {
                                "email": Config.EMAIL,
                                "lang": Config.LANG,
                                "session_data": {
                                    "cookies": getattr(self._client, 'cookies', ''),
                                    "token": getattr(self._client, 'token', ''),
                                    "user_agent": getattr(self._client, 'user_agent', '')
                                }
                            }
                            
                            with open("session.json", "w") as f:
                                json.dump(new_session, f, indent=2)
                            logger.info("✓ Session saved for future use")
                        except Exception as e:
                            logger.warning(f"Could not save session: {e}")
                        
                    except asyncio.TimeoutError:
                        logger.error("Browser login timeout after 60 seconds")
                        raise ConnectionError("Connection timeout - browser automation failed")
                        
                    except SystemExit as e:
                        error_msg = (
                            "Browser automation failed in cloud environment.\n"
                            "SOLUTION: Run 'python extract_session.py' locally, then upload session.json to Render.\n"
                            "Add SESSION_DATA environment variable or use Secret Files."
                        )
                        logger.error(error_msg)
                        raise ConnectionError(error_msg)
                
                await self._client.change_account("PRACTICE")
                self._is_connected = True
                
                logger.info("[SUCCESS] Quotex client connected!")
                
                # Start monitoring tasks
                if self._keep_alive_task is None or self._keep_alive_task.done():
                    self._keep_alive_task = asyncio.create_task(self._keep_alive())
                
                if self._network_monitor_task is None or self._network_monitor_task.done():
                    self._network_monitor_task = asyncio.create_task(self._monitor_network())
                
                return
                
            except ConnectionError:
                raise
                
            except Exception as e:
                logger.error(f"[ERROR] Connection attempt {attempt}/{Config.MAX_RECONNECT_ATTEMPTS} failed: {e}")
                self._client = None
                self._is_connected = False
                
                if attempt < Config.MAX_RECONNECT_ATTEMPTS:
                    logger.info(f"[WAITING] {Config.RECONNECT_DELAY}s before retry...")
                    await asyncio.sleep(Config.RECONNECT_DELAY)
                else:
                    error_msg = (
                        f"Failed to connect after {Config.MAX_RECONNECT_ATTEMPTS} attempts.\n"
                        "If in cloud: Upload session.json or set SESSION_DATA environment variable.\n"
                        "Run 'python extract_session.py' locally to get valid session."
                    )
                    logger.error(error_msg)
                    raise ConnectionError(error_msg)

    async def _keep_alive(self):
        """Periodic health check to maintain connection."""
        logger.info("[MONITOR] Keep-alive monitor started")
        
        while not self._is_shutting_down and self._is_connected:
            try:
                await asyncio.sleep(Config.KEEP_ALIVE_INTERVAL)
                
                if self._client and self._is_connected:
                    balance = await self._client.get_balance()
                    if balance is not None:
                        logger.debug(f"[KEEPALIVE] OK - Balance: ${balance}")
                    else:
                        logger.warning("[KEEPALIVE] Failed - no balance returned")
                        await self._handle_disconnect("Keep-alive check failed")
                        
            except asyncio.CancelledError:
                logger.info("Keep-alive task cancelled")
                break
            except Exception as e:
                logger.error(f"[ERROR] Keep-alive error: {e}")
                await self._handle_disconnect(f"Keep-alive exception: {e}")

    async def _monitor_network(self):
        """Monitor network connectivity."""
        logger.info("[MONITOR] Network monitor started")
        
        while not self._is_shutting_down:
            try:
                await asyncio.sleep(Config.NETWORK_CHECK_INTERVAL)
                
                if not check_internet_connection():
                    logger.warning("[NETWORK] Connection lost!")
                    await self._handle_disconnect("Network connection lost")
                else:
                    logger.debug("[NETWORK] Connection OK")
                    
            except asyncio.CancelledError:
                logger.info("Network monitor task cancelled")
                break
            except Exception as e:
                logger.error(f"Network monitor error: {e}")

    async def _handle_disconnect(self, reason: str):
        """Handle disconnection and attempt reconnection."""
        if not self._is_connected:
            return
            
        logger.warning(f"[DISCONNECT] {reason}")
        self._is_connected = False
        
        async with self._lock:
            try:
                if self._client:
                    try:
                        await self._client.close()
                    except:
                        pass
                    self._client = None
                
                logger.info("[RECONNECT] Attempting to reconnect...")
                await self._connect()
                logger.info("[SUCCESS] Reconnection successful!")
                
            except Exception as e:
                logger.error(f"[ERROR] Reconnection failed: {e}")

    async def execute_with_retry(self, operation, *args, **kwargs):
        """Execute an operation with automatic retry on connection failure."""
        max_attempts = 3
        
        for attempt in range(max_attempts):
            try:
                client = await self.get_client()
                result = await operation(client, *args, **kwargs)
                return result
                
            except Exception as e:
                logger.error(f"Operation failed (attempt {attempt + 1}/{max_attempts}): {e}")
                
                if attempt < max_attempts - 1:
                    self._is_connected = False
                    await asyncio.sleep(Config.RECONNECT_DELAY)
                else:
                    raise

    async def close(self):
        """Close Quotex client connection."""
        logger.info("[SHUTDOWN] Shutting down Quotex client...")
        self._is_shutting_down = True
        self._is_connected = False
        
        # Cancel monitoring tasks
        if self._keep_alive_task:
            self._keep_alive_task.cancel()
            try:
                await self._keep_alive_task
            except asyncio.CancelledError:
                pass
                
        if self._network_monitor_task:
            self._network_monitor_task.cancel()
            try:
                await self._network_monitor_task
            except asyncio.CancelledError:
                pass
            
        if self._client:
            try:
                await self._client.close()
                logger.info("[SUCCESS] Quotex client closed successfully")
            except Exception as e:
                logger.error(f"Error closing client: {e}")
            finally:
                self._client = None

quotex_client = QuotexClient()

# Lifespan context manager
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application startup and shutdown."""
    logger.info("[STARTUP] Application starting up...")
    logger.info("[STARTUP] Ready to accept connections (lazy connect enabled)")
    
    yield
    
    logger.info("[SHUTDOWN] Application shutting down...")
    await quotex_client.close()

# Initialize FastAPI app
app = FastAPI(
    title="Quotex Trading API",
    description="Production-ready API with session-based auth for Quotex trading platform",
    version="2.2.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json"
)

# Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("ALLOWED_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)

# Request/Response Models
class HealthResponse(BaseModel):
    status: str
    connected: bool
    last_connection_attempt: Optional[str]
    timestamp: datetime
    service: str = "quotex-api"

class BalanceResponse(BaseModel):
    balance: float
    currency: str = "USD"
    account_type: str = "PRACTICE"
    timestamp: datetime

class CandleRequest(BaseModel):
    pair: str = Field(..., description="Trading pair (e.g., 'EURUSD')")
    timeframe: int = Field(..., ge=1, le=1440, description="Timeframe in seconds")
    limit: int = Field(default=50, ge=1, le=1000, description="Number of candles")

    @validator('pair')
    def validate_pair(cls, v):
        if not v or len(v) < 3:
            raise ValueError("Invalid trading pair")
        return v

class CandleResponse(BaseModel):
    pair: str
    timeframe: int
    candles: list
    count: int
    timestamp: datetime

class TradeRequest(BaseModel):
    pair: str = Field(..., description="Trading pair")
    amount: float = Field(..., gt=0, description="Trade amount")
    direction: str = Field(..., description="Trade direction: 'call' or 'put'")
    duration: int = Field(..., gt=0, le=3600, description="Trade duration in seconds")

    @validator('direction')
    def validate_direction(cls, v):
        if v.lower() not in ['call', 'put']:
            raise ValueError("Direction must be 'call' or 'put'")
        return v.lower()

class TradeResponse(BaseModel):
    success: bool
    trade_id: Optional[str] = None
    result: Optional[Any] = None
    message: Optional[str] = None
    timestamp: datetime

class TradeResultResponse(BaseModel):
    trade_id: str
    status: str
    profit: float
    result_data: Optional[Any] = None
    timestamp: datetime

class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None
    timestamp: datetime

# Exception handler
@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc):
    return JSONResponse(
        status_code=exc.status_code,
        content=jsonable_encoder(
            ErrorResponse(
                error=exc.detail,
                detail=None,
                timestamp=datetime.utcnow()
            )
        )
    )

# Health check endpoint
@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["Health"],
    summary="Health check endpoint"
)
async def health_check():
    """Check if the API service is running and connected."""
    return HealthResponse(
        status="healthy" if quotex_client._is_connected else "degraded",
        connected=quotex_client._is_connected,
        last_connection_attempt=quotex_client._last_connection_attempt.isoformat() if quotex_client._last_connection_attempt else None,
        timestamp=datetime.utcnow()
    )

# Balance endpoint
@app.get(
    "/api/v1/balance",
    response_model=BalanceResponse,
    tags=["Account"],
    summary="Get account balance"
)
async def get_balance():
    """Retrieve current account balance with auto-reconnect."""
    async def _get_balance(client):
        attempts = int(Config.BALANCE_TIMEOUT / Config.BALANCE_RETRY_INTERVAL)
        for attempt in range(attempts):
            balance = await client.get_balance()
            if balance is not None:
                logger.info(f"Balance retrieved: ${balance}")
                return float(balance)
            await asyncio.sleep(Config.BALANCE_RETRY_INTERVAL)
        raise TimeoutError("Balance request timed out")
    
    try:
        balance = await quotex_client.execute_with_retry(_get_balance)
        return BalanceResponse(
            balance=balance,
            timestamp=datetime.utcnow()
        )
    except Exception as e:
        logger.error(f"Balance retrieval error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve balance: {str(e)}"
        )

# Candles endpoint
@app.post(
    "/api/v1/candles",
    response_model=CandleResponse,
    tags=["Market Data"],
    summary="Get candlestick data"
)
async def get_candles(request: CandleRequest):
    """Retrieve OHLC candlestick data with auto-reconnect."""
    async def _get_candles(client):
        logger.info(f"Fetching candles: {request.pair} @ {request.timeframe}s, limit: {request.limit}")
        candles = await client.get_candle_v2(request.pair, request.timeframe)
        
        if candles is None:
            candles = []
        
        if len(candles) > request.limit:
            candles = candles[-request.limit:]
        
        logger.info(f"Returning {len(candles)} candles for {request.pair}")
        return candles
    
    try:
        candles = await quotex_client.execute_with_retry(_get_candles)
        return CandleResponse(
            pair=request.pair,
            timeframe=request.timeframe,
            candles=candles,
            count=len(candles),
            timestamp=datetime.utcnow()
        )
    except Exception as e:
        logger.error(f"Candle retrieval error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve candles: {str(e)}"
        )

# Trade endpoint
@app.post(
    "/api/v1/trade",
    response_model=TradeResponse,
    tags=["Trading"],
    summary="Place a trade"
)
async def place_trade(request: TradeRequest):
    """Execute a trade with auto-reconnect."""
    async def _place_trade(client):
        trade_amount = int(request.amount) if request.amount == int(request.amount) else request.amount
        
        currency = "Unknown"
        try:
            if hasattr(client, 'api') and hasattr(client.api, 'profile'):
                currency = getattr(client.api.profile, 'currency_code', 'Unknown')
        except Exception:
            pass

        logger.info(
            f"Placing trade: {request.pair} | "
            f"{request.direction} | ${trade_amount} | "
            f"Currency: {currency} | {request.duration}s"
        )
        return await client.buy(
            asset=request.pair,
            amount=trade_amount,
            direction=request.direction,
            duration=request.duration
        )
    
    try:
        result = await quotex_client.execute_with_retry(_place_trade)
        
        success = False
        trade_id = None
        result_data = None
        message = None

        if result is not None:
            if isinstance(result, tuple):
                success = result[0] if len(result) > 0 else False
                result_data = result[1] if len(result) > 1 else None

                if isinstance(result_data, dict):
                    trade_id = result_data.get("id") or result_data.get("trade_id")
                    message = result_data.get("message", "Trade executed")
                elif isinstance(result_data, str):
                    message = result_data
            elif isinstance(result, dict):
                success = result.get("isSuccessful", False)
                trade_id = result.get("id")
                result_data = result
                message = result.get("message", "Trade executed")

        if success:
            logger.info(f"[TRADE SUCCESS] Trade ID: {trade_id}")
        else:
            logger.warning(f"[TRADE FAILED] {result_data}")

        return TradeResponse(
            success=success,
            trade_id=trade_id,
            result=result_data,
            message=message or ("Trade placed successfully" if success else "Trade failed"),
            timestamp=datetime.utcnow()
        )

    except Exception as e:
        logger.error(f"Trade execution error: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to execute trade: {str(e)}"
        )

# Trade result endpoint
@app.get(
    "/api/v1/trade/status/{trade_id}",
    response_model=TradeResultResponse,
    tags=["Trading"],
    summary="Get trade status/result"
)
async def get_trade_status(trade_id: str):
    """Check the status of a specific trade."""
    async def _get_trade_status(client):
        logger.info(f"Checking trade status: {trade_id}")
        
        if hasattr(client, 'get_result'):
            result, data = await client.get_result(trade_id)
            if result is not None:
                profit = 0.0
                if isinstance(data, dict):
                    profit = float(data.get("profitAmount", 0))
                
                status_mapped = result.lower()
                return status_mapped, profit, data
            
        return "open", 0.0, None

    try:
        status_val, profit, data = await quotex_client.execute_with_retry(_get_trade_status)
        return TradeResultResponse(
            trade_id=trade_id,
            status=status_val,
            profit=profit,
            result_data=data,
            timestamp=datetime.utcnow()
        )
    except Exception as e:
        logger.error(f"Trade status check error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to check trade status: {str(e)}"
        )

# Root endpoint
@app.get("/", tags=["General"])
async def root():
    """API information endpoint."""
    return {
        "service": "Quotex Trading API",
        "version": "2.2.0",
        "status": "running",
        "connected": quotex_client._is_connected,
        "features": ["session-auth", "auto-reconnect", "network-monitoring", "keep-alive"],
        "docs": "/api/docs",
        "health": "/health"
    }

if __name__ == "__main__":
    import uvicorn
    
    port_env = os.getenv("PORT", "8000").strip()
    try:
        port = int(port_env)
    except (ValueError, AttributeError):
        logger.warning(f"Invalid PORT '{port_env}', using default 8000")
        port = 8000
    
    logger.info(f"Starting server on port {port}")
    
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=port,
        log_level="info",
        access_log=True
    )