# 🚀 Quotex Trading API

A production-ready FastAPI application for Quotex trading platform integration with WebSocket support for real-time data streaming.

## ✨ Features

- 🔌 **REST API** for candles and trade execution
- 📡 **WebSocket endpoint** for real-time candle streaming
- 💰 **Account management** (balance, profile)
- 📊 **Historical data** retrieval
- 🔒 **Secure** environment variable configuration
- 🌐 **CORS enabled** for cross-origin requests
- 📚 **Auto-generated documentation** (Swagger/ReDoc)

## 📦 Installation

### Local Development

1. **Clone the repository**
   ```bash
   git clone https://github.com/YOUR_USERNAME/quotex-api.git
   cd quotex-api
   ```

2. **Create virtual environment**
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Setup environment variables**
   
   Create a `.env` file:
   ```env
   EMAIL=your_quotex_email@example.com
   PASSWORD=your_quotex_password
   LANG=en
   BALANCE_TIMEOUT=10
   BALANCE_RETRY_INTERVAL=0.3
   ALLOWED_ORIGINS=*
   ```

5. **Run the server**
   ```bash
   uvicorn main:app --reload --port 8000
   ```

6. **Access the API**
   - API: http://localhost:8000
   - Swagger Docs: http://localhost:8000/api/docs
   - ReDoc: http://localhost:8000/api/redoc

## ⚠️ Cloud Deployment Note

**Important**: PyQuotex requires browser automation which doesn't work on most cloud platforms (Render, Railway, Heroku free tier) without significant configuration.

**Recommended**: Run this API locally or on a VPS with full browser support.

For details, see [CLOUD_DEPLOYMENT.md](CLOUD_DEPLOYMENT.md).

## 🌐 API Endpoints

### REST API

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Health check |
| GET | `/api/v1/balance` | Get account balance |
| POST | `/api/v1/candles` | Get historical candles |
| POST | `/api/v1/trade` | Execute a trade |

### WebSocket

| Endpoint | Description |
|----------|-------------|
| `ws://localhost:8000/ws/candles/{pair}/{timeframe}` | Real-time candle streaming |

## 📖 Usage Examples

### Get Balance
```bash
curl http://localhost:8000/api/v1/balance
```

### Get Candles
```bash
curl -X POST http://localhost:8000/api/v1/candles \
  -H "Content-Type: application/json" \
  -d '{
    "pair": "EURUSD_otc",
    "timeframe": 60,
    "limit": 50
  }'
```

### Execute Trade
```bash
curl -X POST http://localhost:8000/api/v1/trade \
  -H "Content-Type: application/json" \
  -d '{
    "pair": "EURUSD_otc",
    "amount": 10,
    "direction": "call",
    "duration": 60
  }'
```

### WebSocket (Python)
```python
import asyncio
import websockets
import json

async def stream_candles():
    async with websockets.connect("ws://localhost:8000/ws/candles/EURUSD_otc/60") as ws:
        async for message in ws:
            data = json.loads(message)
            print(data)

asyncio.run(stream_candles())
```

## 🤖 Running the Trading Bot

The included `runner.py` demonstrates how to use the API for automated trading:

```bash
python runner.py
```

Features:
- ✅ Engulfing pattern detection at key levels
- ✅ Support/resistance level identification
- ✅ Automated trade execution
- ✅ Real-time signal generation

## 🚢 Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for detailed instructions on deploying to:
- Render.com (recommended)
- Heroku
- Railway
- Your own server

Quick deploy to Render:
```bash
# Push to GitHub
git add .
git commit -m "Deploy to Render"
git push origin main

# Then connect your repo in Render dashboard
```

## 📚 Project Structure

```
quotex-api/
├── main.py                 # FastAPI application
├── runner.py              # Trading bot example
├── requirements.txt       # Python dependencies
├── .env                   # Environment variables (not in git)
├── .gitignore            # Git ignore file
├── render.yaml           # Render deployment config
├── Procfile              # Process file for deployment
├── README.md             # This file
├── DEPLOYMENT.md         # Deployment guide
└── pyquotex/             # Quotex library
```

## 🔧 Configuration

Environment variables:

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `EMAIL` | Yes | - | Quotex account email |
| `PASSWORD` | Yes | - | Quotex account password |
| `LANG` | No | `en` | Language (en, pt, es) |
| `BALANCE_TIMEOUT` | No | `10` | Balance fetch timeout (seconds) |
| `BALANCE_RETRY_INTERVAL` | No | `0.3` | Retry interval (seconds) |
| `ALLOWED_ORIGINS` | No | `*` | CORS allowed origins |

## 🐛 Troubleshooting

### Connection Issues
```python
# Check if server is running
curl http://localhost:8000/health
```

### WebSocket Errors
- Ensure you're using `ws://` for local, `wss://` for production
- Check that the asset pair is valid (e.g., `EURUSD_otc`)
- Verify the timeframe is in seconds (60 = 1 minute)

### Trade Execution Fails
- Verify account has sufficient balance
- Check if the asset is open for trading
- Ensure amount meets minimum requirements

## 📄 License

This project is licensed under the MIT License.

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## ⚠️ Disclaimer

This software is for educational purposes only. Trading involves risk. Always do your own research and trade responsibly.

## 📞 Support

For issues and questions:
- Open an issue on GitHub
- Check the [DEPLOYMENT.md](DEPLOYMENT.md) guide
- Review the API documentation at `/api/docs`

---

Made with ❤️ for automated trading
