"""
API Routes - Main Router

Aggregates all API endpoints into a single router.
Mount this on the main app with a prefix like /api.
"""

import logging

from fastapi import APIRouter

from server.api.flood_routes import router as flood_router
from server.api.health_routes import router as health_router
from server.api.simulation_routes import router as simulation_router
from server.api.agent_routes import router as agent_router

logger = logging.getLogger("flood.api")

# Main API router
router = APIRouter()

# Include sub-routers
router.include_router(health_router, prefix="/health", tags=["Health"])
router.include_router(flood_router, prefix="/flood", tags=["Flood Detection"])
router.include_router(simulation_router, prefix="/simulation", tags=["Simulation"])
router.include_router(agent_router, prefix="/agents", tags=["AI Agents"])

# Future routers
# router.include_router(buildings_router, prefix="/buildings", tags=["Buildings"])
