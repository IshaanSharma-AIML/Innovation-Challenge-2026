# main.py

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from config import ALL_ALLOWED_ORIGINS, print_config
from routes import (
    auth_routes,
    project_routes,
    analysis_routes,
    conversation_routes,
    websocket_routes,
    visualization_routes,
    admin_routes,
)

# -------------------------------------------------------------------
# Create FastAPI app
# -------------------------------------------------------------------
app = FastAPI(
    title="Chatbot API",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# -------------------------------------------------------------------
# Configure CORS
# -------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALL_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# -------------------------------------------------------------------
# Print configuration on startup
# -------------------------------------------------------------------
print_config()

# -------------------------------------------------------------------
# Include routers
# -------------------------------------------------------------------
app.include_router(auth_routes.router)
app.include_router(project_routes.router)
app.include_router(analysis_routes.router)
app.include_router(conversation_routes.router)
app.include_router(websocket_routes.router)
app.include_router(visualization_routes.router)
app.include_router(admin_routes.router)

# -------------------------------------------------------------------
# Health check endpoints
# -------------------------------------------------------------------
@app.get("/")
async def root():
    return {
        "message": "Python Backend is running!",
        "status": "healthy"
    }


@app.get("/api/health")
async def health_check():
    from datetime import datetime, timezone, timedelta

    ist_tz = timezone(timedelta(hours=5, minutes=30))
    return {
        "status": "healthy",
        "backend": "python",
        "timestamp": datetime.now(ist_tz).isoformat(),
    }


@app.post("/api/test-analyze")
async def test_analyze():
    """Simple test endpoint to verify the backend is working"""
    from datetime import datetime, timezone, timedelta

    ist_tz = timezone(timedelta(hours=5, minutes=30))
    return {
        "success": True,
        "message": "Test endpoint working",
        "timestamp": datetime.now(ist_tz).isoformat(),
    }

# -------------------------------------------------------------------
# Run server (IMPORTANT: reload needs string path)
# -------------------------------------------------------------------
if __name__ == "__main__":
    uvicorn.run(
        "main:app",     # 👈 MUST be string for reload
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info",
    )
