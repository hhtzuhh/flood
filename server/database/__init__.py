"""
Database Package

DuckDB spatial database integration:
- Connection management
- Schema initialization
- Repository classes for data access
"""

from server.database.connection import get_db, init_database

__all__ = ["get_db", "init_database"]
