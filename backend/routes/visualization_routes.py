from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional
import json
from auth import get_current_user
from database import get_db_connection
from mysql.connector import Error

router = APIRouter(prefix="/api", tags=["visualizations"])


@router.get("/visualizations")
async def get_visualizations(
    project_id: str,
    conversation_id: Optional[str] = Query(None),
    limit: int = Query(50),
    offset: int = Query(0),
    current_user: dict = Depends(get_current_user)
):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        user_id = current_user.get("user_id") or current_user.get("id")
        
        # Build query dynamically based on whether conversation_id is provided
        if conversation_id:
            cursor.execute("""
                SELECT
                    v.id,
                    v.message_id,
                    v.conversation_id,
                    v.title,
                    v.chart_type,
                    v.chart_data,
                    v.query_used,
                    v.data_summary,
                    v.created_at
                FROM visualizations v
                WHERE v.project_id = %s
                  AND v.conversation_id = %s
                  AND v.user_id = %s
                  AND COALESCE(v.is_archived, 0) = 0
                ORDER BY v.created_at DESC
                LIMIT %s OFFSET %s
            """, (
                project_id,
                conversation_id,
                user_id,
                limit,
                offset
            ))
        else:
            # Get all visualizations for the project
            cursor.execute("""
                SELECT
                    v.id,
                    v.message_id,
                    v.conversation_id,
                    v.title,
                    v.chart_type,
                    v.chart_data,
                    v.query_used,
                    v.data_summary,
                    v.created_at
                FROM visualizations v
                WHERE v.project_id = %s
                  AND v.user_id = %s
                  AND COALESCE(v.is_archived, 0) = 0
                ORDER BY v.created_at DESC
                LIMIT %s OFFSET %s
            """, (
                project_id,
                user_id,
                limit,
                offset
            ))

        rows = cursor.fetchall()
        
        # Parse chart_data if it's a JSON string
        for row in rows:
            if row.get("chart_data") and isinstance(row["chart_data"], str):
                try:
                    # Try to parse as JSON first
                    parsed_data = json.loads(row["chart_data"])
                    row["chart_data"] = parsed_data
                except (json.JSONDecodeError, TypeError):
                    # If not JSON, keep as is (might be base64 string or other format)
                    pass

        return {
            "success": True,
            "data": rows
        }

    except Exception as e:
        print(" get_visualizations error:", e)
        raise HTTPException(status_code=500, detail="Failed to load visualizations")

    finally:
        cursor.close()
        conn.close()
