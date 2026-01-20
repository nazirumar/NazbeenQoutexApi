# 🚀 Deploying Quotex API to Render

This guide will help you deploy your Quotex Trading API to Render.com.

## 📋 Prerequisites

- A [Render account](https://render.com) (free tier available)
- Your code pushed to a Git repository (GitHub, GitLab, or Bitbucket)
- Your Quotex account credentials (EMAIL and PASSWORD)

## 🛠️ Deployment Steps

### Step 1: Prepare Your Repository

1. **Initialize Git** (if not already done):
   ```bash
   cd d:/Crypto/NazbeenQoutexApi
   git init
   git add .
   git commit -m "Initial commit - Quotex API"
   ```

2. **Create a GitHub repository** and push your code:
   ```bash
   git remote add origin https://github.com/YOUR_USERNAME/quotex-api.git
   git branch -M main
   git push -u origin main
   ```

   > ⚠️ **Important**: The `.gitignore` file will prevent sensitive data (`.env`, `session.json`) from being committed.

### Step 2: Deploy on Render

#### Option A: Using render.yaml (Recommended)

1. Go to [Render Dashboard](https://dashboard.render.com/)
2. Click **"New"** → **"Blueprint"**
3. Connect your Git repository
4. Render will automatically detect the `render.yaml` file
5. Click **"Apply"**

#### Option B: Manual Setup

1. Go to [Render Dashboard](https://dashboard.render.com/)
2. Click **"New"** → **"Web Service"**
3. Connect your Git repository
4. Configure the service:
   - **Name**: `quotex-api`
   - **Environment**: `Python 3`
   - **Region**: Choose closest to you
   - **Branch**: `main`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Plan**: `Free`

### Step 3: Set Environment Variables

In your Render service settings, add these environment variables:

| Key | Value | Description |
|-----|-------|-------------|
| `EMAIL` | your_email@example.com | Your Quotex account email |
| `PASSWORD` | your_password | Your Quotex account password |
| `LANG` | `en` | Language (en, pt, etc.) |
| `BALANCE_TIMEOUT` | `10` | Balance fetch timeout in seconds |
| `BALANCE_RETRY_INTERVAL` | `0.3` | Retry interval in seconds |
| `ALLOWED_ORIGINS` | `*` | CORS allowed origins |

> 🔒 **Security Note**: Mark `EMAIL` and `PASSWORD` as **secret** in Render.

### Step 4: Deploy!

- Render will automatically build and deploy your application
- The build process takes 2-5 minutes
- Once deployed, you'll get a URL like: `https://quotex-api-xyz.onrender.com`

## 🧪 Testing Your Deployment

Once deployed, test your API:

### 1. Health Check
```bash
curl https://your-app.onrender.com/health
```

Expected response:
```json
{
  "status": "healthy",
  "timestamp": "2026-01-20T03:26:40.000000",
  "service": "quotex-api"
}
```

### 2. Get Balance
```bash
curl https://your-app.onrender.com/api/v1/balance
```

### 3. Get Candles
```bash
curl -X POST https://your-app.onrender.com/api/v1/candles \
  -H "Content-Type: application/json" \
  -d '{"pair": "EURUSD_otc", "timeframe": 60, "limit": 50}'
```

### 4. WebSocket Connection
```javascript
// In browser console or WebSocket client
const ws = new WebSocket('wss://your-app.onrender.com/ws/candles/EURUSD_otc/60');
ws.onmessage = (event) => console.log(JSON.parse(event.data));
```

## 📊 API Documentation

Once deployed, access the interactive API docs at:
- **Swagger UI**: `https://your-app.onrender.com/api/docs`
- **ReDoc**: `https://your-app.onrender.com/api/redoc`

## 🔄 Updating Your Deployment

Render automatically redeploys when you push to your repository:

```bash
git add .
git commit -m "Update API"
git push origin main
```

## ⚠️ Important Notes

### Free Tier Limitations
- **Sleep after inactivity**: Free services spin down after 15 minutes of inactivity
- **Cold start**: First request after sleep takes 30-50 seconds
- **Monthly hours**: 750 hours/month on free tier

### Keeping Service Active
To prevent sleep, you can:
1. Use a service like [UptimeRobot](https://uptimerobot.com/) to ping your API every 10 minutes
2. Upgrade to a paid plan ($7/month) for always-on service

### WebSocket Considerations
- WebSocket connections stay alive on Render
- Long-running connections are supported
- No additional configuration needed

## 🐛 Troubleshooting

### Build Fails
- Check the build logs in Render dashboard
- Ensure all dependencies are in `requirements.txt`
- Verify Python version compatibility

### 500 Errors
- Check application logs in Render dashboard
- Verify environment variables are set correctly
- Ensure Quotex credentials are valid

### WebSocket Connection Fails
- Use `wss://` (not `ws://`) for production
- Check that the service is running
- Verify firewall/network settings

## 📱 Connecting Your Bot

Update your `runner.py` to use the deployed API:

```python
# Change from
API_BASE_URL = "http://localhost:8000"

# To
API_BASE_URL = "https://your-app.onrender.com"
```

For WebSocket in production:
```python
ws_url = "wss://your-app.onrender.com/ws/candles/EURUSD_otc/60"
```

## 🎉 You're Done!

Your Quotex API is now live and accessible from anywhere! 

Need help? Check:
- [Render Documentation](https://render.com/docs)
- [FastAPI Deployment Guide](https://fastapi.tiangolo.com/deployment/)
