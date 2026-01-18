# routes/websocket_routes.py
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from websocket_manager import add_websocket_connection, remove_websocket_connection

router = APIRouter(tags=["websocket"])

@router.websocket("/ws/{project_id}")
async def websocket_endpoint(websocket: WebSocket, project_id: str):
    await websocket.accept()
    await add_websocket_connection(project_id, websocket)
    try:
        while True:
            # Keep the connection alive; optionally handle pings
            await websocket.receive_text()
    except WebSocketDisconnect:
        await remove_websocket_connection(project_id, websocket)
    except Exception:
        await remove_websocket_connection(project_id, websocket)