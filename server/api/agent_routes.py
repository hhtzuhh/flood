"""
Agent Routes

API endpoints for AI agent interactions (Gemini chat).
Provides flood-aware conversational AI for emergency response assistance.
"""

import logging
from typing import Any, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from server.services.gemini_service import get_gemini_service

logger = logging.getLogger("flood.api.agent")
router = APIRouter()


# =============================================================================
# Request/Response Models
# =============================================================================

class ChatRequest(BaseModel):
    """Request for chat interaction."""

    message: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="User's message to the AI assistant",
    )
    session_id: Optional[str] = Field(
        default=None,
        description="Session ID for history tracking. Generated if not provided.",
    )
    detection_id: Optional[str] = Field(
        default=None,
        description="Flood detection ID for context",
    )
    include_history: bool = Field(
        default=True,
        description="Whether to include chat history in context",
    )


class ChatResponse(BaseModel):
    """Response from chat interaction."""

    response: str
    session_id: str
    detection_id: Optional[str] = None
    model: Optional[str] = None
    timestamp: Optional[str] = None
    error: bool = False


class HistoryResponse(BaseModel):
    """Chat history response."""

    session_id: str
    messages: list[dict[str, Any]]
    count: int


# =============================================================================
# Endpoints
# =============================================================================

@router.post("/chat", response_model=ChatResponse)
async def chat_with_agent(request: ChatRequest) -> ChatResponse:
    """
    Chat with the flood response AI assistant.

    The assistant is aware of current flood detection data and can provide:
    - Situation analysis
    - Evacuation recommendations
    - Building impact assessment
    - Resource allocation suggestions

    Provide a detection_id to give the assistant context about a specific
    flood event. Chat history is tracked per session_id for multi-turn
    conversations.

    Args:
        request: Chat message and context

    Returns:
        AI response with metadata
    """
    service = get_gemini_service()

    # Generate session ID if not provided
    session_id = request.session_id or str(uuid4())

    logger.info(f"Chat request from session {session_id}: {request.message[:50]}...")

    result = await service.chat(
        message=request.message,
        session_id=session_id,
        detection_id=request.detection_id,
        include_history=request.include_history,
    )

    return ChatResponse(**result)


@router.get("/history/{session_id}", response_model=HistoryResponse)
async def get_chat_history(
    session_id: str,
    limit: int = Query(default=50, ge=1, le=100),
) -> HistoryResponse:
    """
    Get chat history for a session.

    Args:
        session_id: Session to get history for
        limit: Maximum messages to return (1-100)

    Returns:
        List of chat messages
    """
    service = get_gemini_service()
    history = service.get_history(session_id, limit)

    return HistoryResponse(
        session_id=session_id,
        messages=history,
        count=len(history),
    )


@router.delete("/history/{session_id}")
async def clear_chat_history(session_id: str) -> dict[str, Any]:
    """
    Clear chat history for a session.

    Args:
        session_id: Session to clear

    Returns:
        Success status
    """
    service = get_gemini_service()
    success = service.clear_history(session_id)

    if success:
        return {"status": "cleared", "session_id": session_id}
    else:
        raise HTTPException(status_code=500, detail="Failed to clear history")


@router.get("/status")
async def get_agent_status() -> dict[str, Any]:
    """
    Get AI agent service status.

    Returns:
        Service availability and configuration
    """
    service = get_gemini_service()

    return {
        "available": service.is_available,
        "model": service._settings.gemini_model if service.is_available else None,
        "note": "Set GEMINI_API_KEY in .env to enable" if not service.is_available else None,
    }


@router.get("/prompts")
async def get_agent_prompts() -> dict[str, Any]:
    """
    Get available agent prompt types.

    Future extension point for multi-agent support.

    Returns:
        List of available agent types and their purposes
    """
    return {
        "agents": [
            {
                "type": "flood_assistant",
                "description": "General flood response assistance (current)",
                "available": True,
            },
            {
                "type": "situation_analysis",
                "description": "Detailed flood situation assessment",
                "available": False,
                "planned": True,
            },
            {
                "type": "evacuation_planner",
                "description": "Evacuation route and priority planning",
                "available": False,
                "planned": True,
            },
            {
                "type": "rescue_coordinator",
                "description": "Rescue operation coordination",
                "available": False,
                "planned": True,
            },
            {
                "type": "damage_assessor",
                "description": "Building damage and cost estimation",
                "available": False,
                "planned": True,
            },
        ],
        "note": "Additional agent types planned for future releases",
    }
