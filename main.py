import os
import asyncio
import logging
import json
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

# Load session from environment variable if available (for Render deployment)
if os.getenv("SESSION_DATA"):
    try:
        session_data = json.loads(os.getenv("SESSION_DATA"))
        with open("session.json", "w") as f:
            json.dump(session_data, f)
        logging.info("Session loaded from environment variable")
    except Exception as e:
        logging.error(f"Failed to load session from environment: {e}")

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration
class Config:
    EMAIL = os.getenv("EMAIL")
    PASSWORD = os.getenv("PASSWORD")
    LANG = os.getenv("LANG", "en")
    BALANCE_TIMEOUT = int(os.getenv("BALANCE_TIMEOUT", "10"))
    BALANCE_RETRY_INTERVAL = float(os.getenv("BALANCE_RETRY_INTERVAL", "0.3"))

    @classmethod
    def validate(cls):
        if not cls.EMAIL or not cls.PASSWORD:
            raise ValueError("EMAIL and PASSWORD must be set in environment variables")

Config.validate()

# Global state management
class QuotexClient:
    def __init__(self):
        self._client: Optional[Quotex] = None
        self._lock = asyncio.Lock()
        self._is_connected = False

    async def get_client(self) -> Quotex:
        """Get or create Quotex client with connection management."""
        if self._client is not None and self._is_connected:
            return self._client

        async with self._lock:
            # Double-check after acquiring lock
            if self._client is not None and self._is_connected:
                return self._client

            try:
                logger.info("Initializing Quotex client connection")
                self._client = Quotex(
                    email=Config.EMAIL,
                    password=Config.PASSWORD,
                    lang=Config.LANG
                )
                
                # Try to connect with error handling for SystemExit
                try:
                    await self._client.connect()
                except SystemExit as e:
                    # PyQuotex calls exit() when browser automation fails
                    error_msg = (
                        "Browser automation failed. This usually happens in cloud environments. "
                        "Please use a local instance or configure browser dependencies."
                    )
                    logger.error(f"SystemExit caught during connection: {error_msg}")
                    self._client = None
                    self._is_connected = False
                    raise ConnectionError(error_msg)
                except Exception as conn_error:
                    logger.error(f"Connection error: {conn_error}")
                    raise
                
                await self._client.change_account("PRACTICE")
                self._is_connected = True
                logger.info("Quotex client connected successfully")
                return self._client
            except ConnectionError:
                # Re-raise ConnectionError as-is
                raise
            except Exception as e:
                logger.error(f"Failed to connect Quotex client: {e}")
                self._client = None
                self._is_connected = False
                raise

    async def close(self):
        """Close Quotex client connection."""
        if self._client:
            try:
                await self._client.close()
                logger.info("Quotex client closed successfully")
            except Exception as e:
                logger.error(f"Error closing Quotex client: {e}")
            finally:
                self._client = None
                self._is_connected = False

quotex_client = QuotexClient()

# Lifespan context manager
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application startup and shutdown."""
    logger.info("Application starting up")
    # Optionally pre-connect on startup
    # await quotex_client.get_client()
    yield
    logger.info("Application shutting down")
    await quotex_client.close()

# Initialize FastAPI app
app = FastAPI(
    title="Quotex Trading API",
    description="Production-ready API for Quotex trading platform integration",
    version="2.0.0",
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

    @validator('pair')
    def validate_pair(cls, v):
        return v

class TradeResponse(BaseModel):
    success: bool
    trade_id: Optional[str] = None
    result: Optional[Any] = None
    message: Optional[str] = None
    timestamp: datetime

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }

class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None
    timestamp: datetime

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }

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
    """Check if the API service is running."""
    return HealthResponse(
        status="healthy",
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
    """
    Retrieve current account balance.

    Returns:
        Account balance information including currency and account type
    """
    try:
        client = await quotex_client.get_client()

        # Retry logic with timeout
        attempts = int(Config.BALANCE_TIMEOUT / Config.BALANCE_RETRY_INTERVAL)
        for attempt in range(attempts):
            balance = await client.get_balance()
            if balance is not None:
                logger.info(f"Balance retrieved: {balance}")
                return BalanceResponse(
                    balance=float(balance),
                    timestamp=datetime.utcnow()
                )
            await asyncio.sleep(Config.BALANCE_RETRY_INTERVAL)

        logger.error("Balance timeout - no response from Quotex")
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Balance request timed out"
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Balance retrieval error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve balance: {str(e)}"
        )

# In your API main.py

async def get_extended_candles(client, pair: str, timeframe: int, target_count: int = 500):
    """
    Get extended candle history by using higher timeframes when needed.
    """
    try:
        # Try to get candles at the requested timeframe
        candles = await client.get_candle_v2(pair, timeframe)
        
        if not candles:
            return []
        
        # If we have enough candles, return them
        if len(candles) >= target_count:
            return candles[-target_count:]
        
        # If we need more data and timeframe is small, try a larger timeframe
        available_count = len(candles)
        logger.info(f"Only {available_count} candles available for {pair} at {timeframe}s")
        
        # For now, return what we have
        return candles
        
    except Exception as e:
        logger.error(f"Error fetching candles: {e}")
        return []


@app.post(
    "/api/v1/candles",
    response_model=CandleResponse,
    tags=["Market Data"],
    summary="Get candlestick data"
)
async def get_candles(request: CandleRequest):
    """
    Retrieve OHLC candlestick data for a trading pair.
    """
    try:
        client = await quotex_client.get_client()

        logger.info(f"Fetching candles: {request.pair} @ {request.timeframe}s, limit={request.limit}")
        
        # Use extended function
        candles = await get_extended_candles(client, request.pair, request.timeframe, request.limit)

        if candles is None:
            candles = []
        
        # Apply limit - return the most recent candles
        if isinstance(candles, list) and len(candles) > request.limit:
            candles = candles[-request.limit:]
        
        logger.info(f"Returning {len(candles)} candles for {request.pair}")

        return CandleResponse(
            pair=request.pair,
            timeframe=request.timeframe,
            candles=candles,
            count=len(candles) if isinstance(candles, list) else 0,
            timestamp=datetime.utcnow()
        )

    except Exception as e:
        logger.error(f"Candle retrieval error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve candles: {str(e)}"
        )


# WebSocket endpoint for real-time candles
@app.websocket("/ws/candles/{pair}/{timeframe}")
async def websocket_candles(websocket: WebSocket, pair: str, timeframe: int):
    """
    WebSocket endpoint for streaming live candle data.
    
    Args:
        websocket: WebSocket connection
        pair: Trading pair (e.g., 'EURUSD_otc')
        timeframe: Timeframe in seconds (e.g., 60 for 1 minute)
    
    Usage:
        Connect to: ws://localhost:8000/ws/candles/EURUSD_otc/60
    """
    await websocket.accept()
    logger.info(f"WebSocket connected: {pair} @ {timeframe}s")
    
    client = None
    asset_name = None
    
    try:
        # Get Quotex client
        client = await quotex_client.get_client()
        
        # Validate and get asset
        asset_name, asset_data = await client.get_available_asset(pair, force_open=True)
        
        if not asset_data or len(asset_data) < 3:
            await websocket.send_json({
                "error": f"Asset {pair} not found or unavailable",
                "timestamp": datetime.utcnow().isoformat()
            })
            await websocket.close()
            return
        
        if not asset_data[2]:
            await websocket.send_json({
                "error": f"Asset {pair} is currently closed",
                "timestamp": datetime.utcnow().isoformat()
            })
            await websocket.close()
            return
        
        # Start real-time price subscription
        await client.start_realtime_price(asset_name, timeframe)
        logger.info(f"Started real-time subscription for {asset_name}")
        
        # Send initial connection confirmation
        await websocket.send_json({
            "status": "connected",
            "pair": pair,
            "asset_name": asset_name,
            "timeframe": timeframe,
            "timestamp": datetime.utcnow().isoformat()
        })
        
        # Stream candle data
        last_candle_time = None
        update_interval = min(1, timeframe / 10)  # Update at least 10 times per candle
        
        while True:
            try:
                # Get latest candle data
                candle_data = await client.get_realtime_price(asset_name)
                
                if candle_data and len(candle_data) > 0:
                    latest_candle = candle_data[-1]
                    current_time = latest_candle.get('time')
                    
                    # Only send if it's a new candle or significant update
                    if current_time != last_candle_time:
                        await websocket.send_json({
                            "type": "candle",
                            "pair": pair,
                            "timeframe": timeframe,
                            "data": latest_candle,
                            "timestamp": datetime.utcnow().isoformat()
                        })
                        last_candle_time = current_time
                        logger.debug(f"Sent candle update: {pair} @ {latest_candle.get('time')}")
                
                await asyncio.sleep(update_interval)
                
            except WebSocketDisconnect:
                logger.info(f"WebSocket disconnected by client: {pair}")
                break
            except Exception as e:
                logger.error(f"Error in WebSocket stream loop: {e}")
                await websocket.send_json({
                    "error": f"Stream error: {str(e)}",
                    "timestamp": datetime.utcnow().isoformat()
                })
                await asyncio.sleep(1)  # Brief pause before retrying
                
    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected during setup: {pair}")
    except Exception as e:
        logger.error(f"WebSocket error for {pair}: {e}", exc_info=True)
        try:
            await websocket.send_json({
                "error": f"Connection error: {str(e)}",
                "timestamp": datetime.utcnow().isoformat()
            })
        except:
            pass
    finally:
        # Cleanup
        if client and asset_name:
            try:
                client.stop_candles_stream(asset_name)
                logger.info(f"Stopped real-time subscription for {asset_name}")
            except Exception as e:
                logger.error(f"Error stopping subscription: {e}")
        
        try:
            await websocket.close()
        except:
            pass
        
        logger.info(f"WebSocket connection closed: {pair}")

# Trade endpoint
@app.post(
    "/api/v1/trade",
    response_model=TradeResponse,
    tags=["Trading"],
    summary="Place a trade"
)
async def place_trade(request: TradeRequest):
    """
    Execute a trade on the Quotex platform.

    Args:
        request: Trade parameters including pair, amount, direction, and duration

    Returns:
        Trade execution result
    """
    try:
        client = await quotex_client.get_client()

        logger.info(
            f"Placing trade: {request.pair} | "
            f"{request.direction} | ${request.amount} | {request.duration}s"
        )

        result = await client.buy(
            asset=request.pair,
            amount=request.amount,
            direction=request.direction,
            duration=request.duration
        )

        # Handle tuple response from pyquotex
        success = False
        trade_id = None
        result_data = None
        message = None

        if result is not None:
            # pyquotex returns a tuple: (success: bool, data: dict/str)
            if isinstance(result, tuple):
                success = result[0] if len(result) > 0 else False
                result_data = result[1] if len(result) > 1 else None

                # Extract trade_id if available
                if isinstance(result_data, dict):
                    trade_id = result_data.get("id") or result_data.get("trade_id")
                    message = result_data.get("message", "Trade executed")
                elif isinstance(result_data, str):
                    message = result_data
            # Fallback for dict response
            elif isinstance(result, dict):
                success = result.get("isSuccessful", False)
                trade_id = result.get("id")
                result_data = result
                message = result.get("message", "Trade executed")

        if success:
            logger.info(f"Trade successful: id={trade_id}")
        else:
            logger.warning(f"Trade failed: {result_data}")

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

# Root endpoint
@app.get("/", tags=["General"])
async def root():
    """API information endpoint."""
    return {
        "service": "Quotex Trading API",
        "version": "2.0.0",
        "docs": "/api/docs",
        "health": "/health"
    }