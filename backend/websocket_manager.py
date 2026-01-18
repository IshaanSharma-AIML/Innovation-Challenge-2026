# websocket_manager.py
from collections import defaultdict
from typing import Set, Dict, Any
from fastapi import WebSocket

# Track connected websockets per project
project_ws_connections: Dict[str, Set[WebSocket]] = defaultdict(set)

async def add_websocket_connection(project_id: str, websocket: WebSocket) -> None:
    """Add WebSocket connection to project tracking"""
    project_ws_connections[project_id].add(websocket)

async def remove_websocket_connection(project_id: str, websocket: WebSocket) -> None:
    """Remove WebSocket connection from project tracking"""
    if websocket in project_ws_connections[project_id]:
        project_ws_connections[project_id].remove(websocket)
    
    # Clean up empty sets
    if not project_ws_connections[project_id]:
        del project_ws_connections[project_id]

async def broadcast_project_update(project_id: str, event: Dict[str, Any]) -> None:
    """Broadcast an event to all connected clients for a project."""
    if project_id in project_ws_connections:
        websockets = list(project_ws_connections[project_id])
        for ws in websockets:
            try:
                await ws.send_json(event)
            except Exception:
                # Remove broken connection
                await remove_websocket_connection(project_id, ws)

def get_connection_count(project_id: str) -> int:
    """Get number of connected clients for a project"""
    return len(project_ws_connections.get(project_id, set()))