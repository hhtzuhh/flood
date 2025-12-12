# Flood Detection System

Real-time flood detection system using satellite imagery and AI segmentation.

## Features

- **Sentinel-2 Imagery**: Fetches 6-band satellite imagery from Sentinel Hub
- **Prithvi AI**: IBM/NASA flood segmentation model via HuggingFace
- **USA Structures**: FEMA building footprint integration
- **Real-time Updates**: WebSocket-based live flood monitoring
- **Gemini AI Agents**: Evacuation and rescue planning assistance

## Quick Start

```bash
# Install UV (if not installed)
curl -LsSf https://astral.sh/uv/install.sh | sh

# Create virtual environment and install dependencies
uv venv .venv
source .venv/bin/activate
uv pip install -e .

# Set up environment variables
cp .env.example .env
# Edit .env with your API credentials

# Run the flood detection (MVP)
python run_flood_detection.py

# Run the server (coming soon)
uvicorn server.main:app --reload
```

## Environment Variables

```bash
SENTINEL_HUB_CLIENT_ID=xxx      # Sentinel Hub OAuth client ID
SENTINEL_HUB_CLIENT_SECRET=xxx  # Sentinel Hub OAuth client secret
GEMINI_API_KEY=xxx              # Google AI Studio API key
```

## Architecture

```
Sentinel Hub API --> FastAPI Server --> DuckDB (spatial)
                          |
                    WebSocket Manager --> Web Frontend
                          |
                    Gemini AI Agents --> Evacuation Plans
```

## Project Structure

```
flood/
├── run_flood_detection.py  # Original MVP script
├── server/                 # FastAPI server
│   ├── main.py            # Entry point
│   ├── api/               # REST endpoints
│   ├── websocket/         # Real-time handlers
│   ├── services/          # Business logic
│   └── database/          # DuckDB integration
├── frontend/              # Web dashboard
└── outputs/               # Detection results
```

## License

MIT
