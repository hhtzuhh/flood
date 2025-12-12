# Gemini AI Integration Guide

## Overview

This document explains how the Flood Detection Server integrates with Google's Gemini API to provide AI-powered flood response assistance. Use this guide to understand the current implementation and extend it with more sophisticated agent capabilities.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        Flood Detection Server                           │
│                                                                         │
│  ┌─────────────┐    ┌──────────────────┐    ┌─────────────────────┐   │
│  │   Client    │───▶│  /api/agents/*   │───▶│   GeminiService     │   │
│  │  (Frontend) │    │   (REST API)     │    │                     │   │
│  └─────────────┘    └──────────────────┘    │  ┌───────────────┐  │   │
│                              │              │  │ Context       │  │   │
│                              ▼              │  │ Injection     │  │   │
│                     ┌──────────────────┐    │  └───────────────┘  │   │
│                     │     DuckDB       │◀───│         │           │   │
│                     │  - chat_history  │    │         ▼           │   │
│                     │  - detections    │    │  ┌───────────────┐  │   │
│                     └──────────────────┘    │  │ Gemini API    │  │   │
│                                             │  │ (Google)      │  │   │
│                                             │  └───────────────┘  │   │
│                                             └─────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────┘
```

## How It Works

### 1. Request Flow

```
User Message → API Endpoint → GeminiService → Context Injection → Gemini API → Response → Database → Client
```

**Step-by-step:**

1. **Client sends message** to `/api/agents/chat` with optional `detection_id`
2. **GeminiService receives request** and checks for flood context
3. **Context injection**: If `detection_id` provided, flood data is fetched from DuckDB and injected into the system prompt
4. **Gemini API call**: Message sent to `gemini-2.0-flash-exp` model
5. **Response stored**: Both user message and AI response saved to `chat_history` table
6. **Response returned**: AI response sent back to client

### 2. Context Injection

The AI receives flood-specific context to make informed recommendations:

```python
# System prompt structure
SYSTEM_PROMPT = """You are a flood response AI assistant...

Current Flood Detection Context:
- Detection ID: {detection_id}
- Bounding Box: {bbox}
- Flood Area: {flood_area_sqkm} sq km
- Coverage: {flood_coverage_pct}%
- Affected Buildings: {building_count}
- Status: {status}

Your capabilities:
1. Provide evacuation recommendations
2. Identify high-risk areas
3. Suggest rescue priorities
4. Estimate damage and resources needed
"""
```

### 3. Chat History Persistence

All conversations are stored in DuckDB for:
- Session continuity (multi-turn conversations)
- Audit trail
- Analytics

```sql
-- chat_history table schema
CREATE TABLE chat_history (
    id VARCHAR PRIMARY KEY,
    session_id VARCHAR NOT NULL,
    detection_id VARCHAR,           -- Links to flood_detections
    role VARCHAR NOT NULL,          -- 'user' or 'assistant'
    content TEXT NOT NULL,
    model VARCHAR,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## API Endpoints

### 1. Chat with AI Assistant

**Endpoint:** `POST /api/agents/chat`

**Purpose:** Send a message to Gemini and get flood-aware response.

**Request:**
```json
{
    "message": "What areas should evacuate first?",
    "session_id": "user-123-session-1",
    "detection_id": "081cc2fe-742d-4a8e-980f-2f9c54ce0a26"  // Optional
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `message` | string | Yes | User's question or command |
| `session_id` | string | Yes | Unique session identifier for conversation continuity |
| `detection_id` | string | No | UUID of flood detection to provide context |

**Response:**
```json
{
    "response": "Based on the flood detection data...",
    "session_id": "user-123-session-1",
    "detection_id": "081cc2fe-742d-4a8e-980f-2f9c54ce0a26",
    "model": "gemini-2.0-flash-exp",
    "timestamp": "2025-12-12T16:54:20.738114",
    "error": false
}
```

**Example (Python):**
```python
import requests

response = requests.post(
    "http://127.0.0.1:8765/api/agents/chat",
    json={
        "message": "What areas in NYC should prioritize evacuation?",
        "session_id": "emergency-ops-1",
        "detection_id": "081cc2fe-742d-4a8e-980f-2f9c54ce0a26"
    }
)

print(response.json()["response"])
```

**Example (cURL):**
```bash
curl -X POST http://127.0.0.1:8765/api/agents/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "What areas should evacuate?",
    "session_id": "test-1",
    "detection_id": "081cc2fe-742d-4a8e-980f-2f9c54ce0a26"
  }'
```

---

### 2. Get Chat History

**Endpoint:** `GET /api/agents/history/{session_id}`

**Purpose:** Retrieve conversation history for a session.

**Response:**
```json
{
    "session_id": "user-123-session-1",
    "messages": [
        {
            "id": "msg-001",
            "role": "user",
            "content": "What areas should evacuate first?",
            "created_at": "2025-12-12T16:54:20.000000"
        },
        {
            "id": "msg-002",
            "role": "assistant",
            "content": "Based on the flood detection data...",
            "model": "gemini-2.0-flash-exp",
            "created_at": "2025-12-12T16:54:21.000000"
        }
    ],
    "message_count": 2
}
```

**Example:**
```python
history = requests.get(
    "http://127.0.0.1:8765/api/agents/history/emergency-ops-1"
).json()

for msg in history["messages"]:
    print(f"[{msg['role']}]: {msg['content'][:100]}...")
```

---

### 3. Check Gemini Status

**Endpoint:** `GET /api/agents/status`

**Purpose:** Check if Gemini API is configured and available.

**Response:**
```json
{
    "available": true,
    "model": "gemini-2.0-flash-exp",
    "configured": true
}
```

---

## Related Endpoints (Flood Data)

To provide context to Gemini, you may need flood detection data:

### Get Latest Detection
```bash
GET /api/flood/latest
```

### Get Specific Detection
```bash
GET /api/flood/detections/{detection_id}
```

### Get Flood GeoJSON (for maps)
```bash
GET /api/flood/detections/{detection_id}/geojson
```

### List All Detections
```bash
GET /api/flood/detections?limit=10&status=completed
```

---

## Code Structure

```
server/
├── api/
│   └── agent_routes.py      # REST endpoints for /api/agents/*
├── services/
│   └── gemini_service.py    # GeminiService class (core logic)
└── database/
    └── schema.sql           # chat_history table definition
```

### Key Files

**`server/services/gemini_service.py`**
```python
class GeminiService:
    """
    Gemini AI integration for flood response assistance.

    Methods:
        chat(message, session_id, detection_id) -> dict
        get_history(session_id) -> list
        _build_context(detection_id) -> str
        _save_message(session_id, role, content, ...)
    """
```

**`server/api/agent_routes.py`**
```python
# Endpoints:
# POST /chat          - Send message, get response
# GET  /history/{id}  - Get session history
# GET  /status        - Check Gemini availability
```

---

## Extending for Advanced Agents

The current implementation is a simple chat interface. Here's how to extend it for specialized agents:

### Option 1: Agent Types via Request Parameter

```python
# Request
{
    "message": "Analyze the flood situation",
    "session_id": "ops-1",
    "detection_id": "...",
    "agent_type": "situation_analyst"  # NEW
}
```

Implement in `gemini_service.py`:
```python
AGENT_PROMPTS = {
    "situation_analyst": "You analyze flood situations and provide status reports...",
    "evacuation_planner": "You create evacuation plans based on flood data...",
    "rescue_coordinator": "You prioritize rescue operations...",
    "damage_assessor": "You estimate damage and resource requirements..."
}

def chat(self, message, session_id, detection_id=None, agent_type="general"):
    system_prompt = AGENT_PROMPTS.get(agent_type, AGENT_PROMPTS["general"])
    # ... rest of implementation
```

### Option 2: Structured Output

For machine-readable responses (useful for UI automation):

```python
# Request
{
    "message": "List evacuation priorities",
    "output_format": "json"  # NEW
}

# Response
{
    "response": {
        "priorities": [
            {"area": "Battery Park", "urgency": "high", "population": 5000},
            {"area": "Financial District", "urgency": "medium", "population": 12000}
        ],
        "total_affected": 17000
    }
}
```

### Option 3: Multi-Agent Workflow

```python
# Coordinator agent orchestrates specialized agents
async def run_flood_analysis(detection_id):
    # 1. Situation Analysis
    situation = await gemini.chat(
        "Analyze current flood situation",
        agent_type="situation_analyst",
        detection_id=detection_id
    )

    # 2. Evacuation Planning (uses situation analysis)
    evacuation = await gemini.chat(
        f"Based on this situation: {situation}, create evacuation plan",
        agent_type="evacuation_planner"
    )

    # 3. Resource Estimation
    resources = await gemini.chat(
        f"Estimate resources needed for: {evacuation}",
        agent_type="resource_planner"
    )

    return {
        "situation": situation,
        "evacuation_plan": evacuation,
        "resources": resources
    }
```

---

## Environment Setup

### Required Environment Variables

```bash
# .env file
GEMINI_API_KEY=your-api-key-here  # Get from https://aistudio.google.com/
```

### Get Gemini API Key

1. Go to [Google AI Studio](https://aistudio.google.com/)
2. Click "Get API Key"
3. Create new key or use existing
4. Add to `.env` file

### Test Connection

```bash
# Check if Gemini is configured
curl http://127.0.0.1:8765/api/agents/status

# Expected response if configured:
# {"available": true, "model": "gemini-2.0-flash-exp", "configured": true}
```

---

## Database Schema

### chat_history Table

```sql
CREATE TABLE IF NOT EXISTS chat_history (
    id VARCHAR PRIMARY KEY DEFAULT (uuid()),
    session_id VARCHAR NOT NULL,
    detection_id VARCHAR REFERENCES flood_detections(id),
    role VARCHAR NOT NULL,           -- 'user', 'assistant', 'system'
    content TEXT NOT NULL,
    model VARCHAR,                   -- 'gemini-2.0-flash-exp'
    tokens_used INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Index for fast session lookups
CREATE INDEX idx_chat_session ON chat_history(session_id, created_at);
```

### agent_decisions Table (for future use)

```sql
CREATE TABLE IF NOT EXISTS agent_decisions (
    id VARCHAR PRIMARY KEY DEFAULT (uuid()),
    detection_id VARCHAR REFERENCES flood_detections(id),
    agent_type VARCHAR NOT NULL,     -- 'evacuation', 'rescue', 'damage'
    decision_json TEXT NOT NULL,     -- Structured decision data
    confidence FLOAT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## Error Handling

### Common Errors

| Error | Cause | Solution |
|-------|-------|----------|
| `503 Service Unavailable` | Gemini API key not configured | Add `GEMINI_API_KEY` to `.env` |
| `429 Too Many Requests` | Rate limit exceeded | Wait and retry, or upgrade API plan |
| `400 Bad Request` | Invalid request format | Check request JSON structure |

### Error Response Format

```json
{
    "response": "I apologize, but I encountered an error...",
    "error": true,
    "error_message": "Rate limit exceeded",
    "session_id": "...",
    "timestamp": "..."
}
```

---

## Testing

### Quick Test Script

```python
#!/usr/bin/env python3
"""Test Gemini integration end-to-end."""

import requests

BASE_URL = "http://127.0.0.1:8765"

# 1. Check status
status = requests.get(f"{BASE_URL}/api/agents/status").json()
print(f"Gemini available: {status['available']}")

# 2. Get a detection for context
detections = requests.get(f"{BASE_URL}/api/flood/detections?limit=1").json()
detection_id = detections["detections"][0]["id"] if detections["detections"] else None

# 3. Send chat message
response = requests.post(
    f"{BASE_URL}/api/agents/chat",
    json={
        "message": "What is the current flood situation?",
        "session_id": "test-integration",
        "detection_id": detection_id
    }
).json()

print(f"AI Response: {response['response'][:200]}...")

# 4. Verify history
history = requests.get(f"{BASE_URL}/api/agents/history/test-integration").json()
print(f"Messages stored: {history['message_count']}")
```

---

## Next Steps for Agent Development

1. **Define Agent Types**: Decide what specialized agents you need (evacuation, rescue, damage assessment)

2. **Design Output Schemas**: Define structured JSON outputs for each agent type

3. **Implement Agent Router**: Create endpoint to route requests to appropriate agent

4. **Add Validation**: Validate agent outputs against schemas

5. **Build Agent Memory**: Implement long-term memory across sessions

6. **Create Agent UI**: Build frontend components for each agent type

---

## Contact

For questions about this integration:
- Check server logs: `/tmp/flood_server.log`
- API docs: `http://127.0.0.1:8765/docs` (Swagger UI)
- Code: `server/services/gemini_service.py`
