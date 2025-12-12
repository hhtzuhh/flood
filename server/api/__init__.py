"""
API Routes Package

Contains all REST API endpoint definitions organized by domain:
- flood_routes: Flood detection endpoints
- buildings_routes: USA Structures building queries
- agent_routes: Gemini AI agent interactions
"""

from server.api.routes import router

__all__ = ["router"]
