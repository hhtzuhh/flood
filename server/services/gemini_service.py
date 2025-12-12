"""
Gemini AI Service

Simple chat integration with Google's Gemini API for flood response assistance.
Injects flood context into conversations to provide relevant recommendations.

Features:
- Flood context injection (current detection, buildings, etc.)
- Chat history persistence
- Structured prompts for emergency response

Future Extensions:
- Multi-agent support (situation_analysis, evacuation_planner, etc.)
- Structured JSON outputs
- Tool calling for data queries

Requires:
    GEMINI_API_KEY environment variable set
"""

import json
import logging
from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

from server.config import get_settings
from server.database import get_db

logger = logging.getLogger("flood.services.gemini")

# Check if google-generativeai is available
try:
    import google.generativeai as genai
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False
    logger.warning("google-generativeai not installed, Gemini features disabled")


# System prompt for flood response assistant
FLOOD_ASSISTANT_PROMPT = """You are an AI assistant specialized in flood emergency response and evacuation planning.

Your role is to help emergency responders and citizens by:
1. Analyzing current flood situation data
2. Providing evacuation recommendations
3. Identifying high-risk areas and vulnerable buildings
4. Suggesting rescue priorities
5. Estimating potential damage and resource needs

When responding:
- Be concise and actionable
- Prioritize safety and human life
- Use the provided flood data to give specific recommendations
- If data is insufficient, clearly state what additional information is needed
- Format responses for easy reading with bullet points when appropriate

Current Context:
{context}

Remember: Lives depend on accurate, timely information. Be direct and helpful."""


class GeminiService:
    """
    Gemini AI chat service for flood response assistance.

    Provides contextual chat about flood situations with history persistence.

    Example:
        service = GeminiService()
        response = await service.chat(
            message="What areas should we evacuate first?",
            session_id="user-123",
            detection_id="flood-456"
        )
    """

    def __init__(self):
        """Initialize the Gemini service."""
        self._settings = get_settings()
        self._model = None
        self._initialized = False

        if not GEMINI_AVAILABLE:
            logger.warning("Gemini service unavailable - package not installed")
            return

        if not self._settings.has_gemini_key():
            logger.warning("Gemini service unavailable - API key not configured")
            return

        try:
            genai.configure(api_key=self._settings.gemini_api_key)
            self._model = genai.GenerativeModel(self._settings.gemini_model)
            self._initialized = True
            logger.info(f"Gemini service initialized with model: {self._settings.gemini_model}")
        except Exception as e:
            logger.error(f"Failed to initialize Gemini: {e}")

    @property
    def is_available(self) -> bool:
        """Check if Gemini service is available."""
        return self._initialized

    async def chat(
        self,
        message: str,
        session_id: str,
        detection_id: Optional[str] = None,
        include_history: bool = True,
    ) -> dict[str, Any]:
        """
        Send a chat message and get AI response.

        Args:
            message: User's message
            session_id: Session ID for history tracking
            detection_id: Optional flood detection to provide context
            include_history: Whether to include chat history

        Returns:
            Dict with response and metadata
        """
        if not self.is_available:
            return {
                "response": "Gemini AI is not available. Please check API key configuration.",
                "error": True,
                "session_id": session_id,
            }

        try:
            # Get flood context
            context = self._get_flood_context(detection_id)

            # Get chat history
            history = []
            if include_history:
                history = self._get_chat_history(session_id, limit=10)

            # Build conversation
            system_prompt = FLOOD_ASSISTANT_PROMPT.format(context=context)

            # Create chat with history
            chat = self._model.start_chat(history=self._format_history(history))

            # Send message with system context
            full_message = f"{system_prompt}\n\nUser: {message}"
            response = chat.send_message(full_message)

            # Extract response text
            response_text = response.text

            # Save to history
            self._save_message(session_id, detection_id, "user", message)
            self._save_message(session_id, detection_id, "assistant", response_text)

            logger.info(f"Chat response generated for session {session_id}")

            return {
                "response": response_text,
                "session_id": session_id,
                "detection_id": detection_id,
                "model": self._settings.gemini_model,
                "timestamp": datetime.utcnow().isoformat(),
            }

        except Exception as e:
            logger.error(f"Gemini chat error: {e}", exc_info=True)
            return {
                "response": f"Error generating response: {str(e)}",
                "error": True,
                "session_id": session_id,
            }

    def _get_flood_context(self, detection_id: Optional[str]) -> str:
        """Get flood context for the prompt."""
        if not detection_id:
            return "No specific flood detection selected. Providing general flood response guidance."

        try:
            with get_db() as conn:
                # Get detection info
                detection = conn.execute(
                    """
                    SELECT id, detection_timestamp, bbox_min_lon, bbox_min_lat,
                           bbox_max_lon, bbox_max_lat, flood_area_sqkm,
                           flood_coverage_pct, status
                    FROM flood_detections WHERE id = ?
                    """,
                    [detection_id],
                ).fetchone()

                if not detection:
                    return f"Detection {detection_id} not found."

                # Get building stats
                building_stats = conn.execute(
                    """
                    SELECT
                        COUNT(*) as total,
                        COUNT(CASE WHEN impact_level = 'critical' THEN 1 END) as critical,
                        COUNT(CASE WHEN impact_level = 'severe' THEN 1 END) as severe,
                        COUNT(CASE WHEN impact_level = 'moderate' THEN 1 END) as moderate,
                        COALESCE(SUM(estimated_damage_usd), 0) as total_damage
                    FROM affected_buildings WHERE detection_id = ?
                    """,
                    [detection_id],
                ).fetchone()

                # Get latest deltas
                deltas = conn.execute(
                    """
                    SELECT delta_type, area_change_sqkm, cumulative_area_sqkm, tick_number
                    FROM flood_deltas
                    WHERE detection_id = ?
                    ORDER BY tick_number DESC
                    LIMIT 3
                    """,
                    [detection_id],
                ).fetchall()

            # Format context
            context = f"""
FLOOD DETECTION: {detection[0]}
- Timestamp: {detection[1]}
- Bounding Box: [{detection[2]:.4f}, {detection[3]:.4f}, {detection[4]:.4f}, {detection[5]:.4f}]
- Flood Area: {detection[6] or 'N/A'} sq km
- Coverage: {detection[7] or 'N/A'}%
- Status: {detection[8]}

BUILDING IMPACT:
- Total Affected: {building_stats[0]}
- Critical: {building_stats[1]}
- Severe: {building_stats[2]}
- Moderate: {building_stats[3]}
- Estimated Damage: ${building_stats[4]:,.0f}

RECENT CHANGES:
"""
            for delta in deltas:
                context += f"- Tick {delta[3]}: {delta[0]} ({delta[1]:+.2f} sq km, total: {delta[2]:.2f} sq km)\n"

            return context

        except Exception as e:
            logger.error(f"Error getting flood context: {e}")
            return f"Error loading flood data: {str(e)}"

    def _get_chat_history(self, session_id: str, limit: int = 10) -> list[dict]:
        """Get chat history for session."""
        try:
            with get_db() as conn:
                rows = conn.execute(
                    """
                    SELECT role, content, created_at
                    FROM chat_history
                    WHERE session_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    [session_id, limit],
                ).fetchall()

            # Reverse to get chronological order
            return [
                {"role": row[0], "content": row[1], "timestamp": row[2]}
                for row in reversed(rows)
            ]
        except Exception as e:
            logger.error(f"Error getting chat history: {e}")
            return []

    def _format_history(self, history: list[dict]) -> list[dict]:
        """Format history for Gemini chat."""
        formatted = []
        for msg in history:
            role = "user" if msg["role"] == "user" else "model"
            formatted.append({
                "role": role,
                "parts": [msg["content"]],
            })
        return formatted

    def _save_message(
        self,
        session_id: str,
        detection_id: Optional[str],
        role: str,
        content: str,
    ) -> None:
        """Save message to chat history."""
        try:
            with get_db() as conn:
                conn.execute(
                    """
                    INSERT INTO chat_history (session_id, detection_id, role, content)
                    VALUES (?, ?, ?, ?)
                    """,
                    [session_id, detection_id, role, content],
                )
        except Exception as e:
            logger.error(f"Error saving chat message: {e}")

    def get_history(self, session_id: str, limit: int = 50) -> list[dict]:
        """
        Get full chat history for a session.

        Args:
            session_id: Session to get history for
            limit: Maximum messages to return

        Returns:
            List of chat messages
        """
        return self._get_chat_history(session_id, limit)

    def clear_history(self, session_id: str) -> bool:
        """
        Clear chat history for a session.

        Args:
            session_id: Session to clear

        Returns:
            True if successful
        """
        try:
            with get_db() as conn:
                conn.execute(
                    "DELETE FROM chat_history WHERE session_id = ?",
                    [session_id],
                )
            logger.info(f"Cleared chat history for session {session_id}")
            return True
        except Exception as e:
            logger.error(f"Error clearing chat history: {e}")
            return False


# Singleton instance
_service: Optional[GeminiService] = None


def get_gemini_service() -> GeminiService:
    """Get the Gemini service singleton."""
    global _service
    if _service is None:
        _service = GeminiService()
    return _service
