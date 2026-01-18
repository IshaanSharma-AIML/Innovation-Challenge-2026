from fastapi import APIRouter, HTTPException, Depends
from typing import Optional
from models import ConversationCreate
from auth import get_current_user
from database import get_db_connection
from rbac import check_permission, Permission, get_current_user_with_role
import uuid
from datetime import datetime, timezone, timedelta
import mysql.connector  # Added import
from mysql.connector import Error  # Changed from copy import Error

router = APIRouter(prefix="/api", tags=["conversations"])


# =========================================================
# DASHBOARD STATS
# =========================================================
@router.get("/dashboard/stats")
async def get_dashboard_stats(current_user: dict = Depends(get_current_user)):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    cursor = conn.cursor(dictionary=True)
    user_id = current_user["user_id"]

    try:
        # Get projects count
        cursor.execute(
            "SELECT COUNT(*) AS count FROM projects WHERE user_id = %s",
            (user_id,)
        )
        projects_result = cursor.fetchone()
        projects = projects_result["count"] if projects_result else 0

        # Get conversations count
        cursor.execute("""
            SELECT COUNT(*) AS count
            FROM conversations
            WHERE user_id = %s
              AND status = 'active'
              AND COALESCE(is_archived, 0) = 0
        """, (user_id,))
        conversations_result = cursor.fetchone()
        conversations = conversations_result["count"] if conversations_result else 0

        # Get queries count
        cursor.execute("""
            SELECT COUNT(*) AS count
            FROM messages m
            JOIN conversations c ON m.conversation_id = c.id
            WHERE c.user_id = %s
              AND c.status = 'active'
              AND COALESCE(c.is_archived, 0) = 0
              AND COALESCE(m.is_archived, 0) = 0
              AND m.role = 'human'
        """, (user_id,))
        queries_result = cursor.fetchone()
        queries = queries_result["count"] if queries_result else 0

        return {
            "success": True,
            "data": {
                "projects": projects,
                "databases": projects,  # Assuming same as projects for now
                "conversations": conversations,
                "queries": queries
            }
        }
    except Error as e:
        print(f"Database error in get_dashboard_stats: {e}")
        raise HTTPException(status_code=500, detail="Database query failed")
    finally:
        cursor.close()
        conn.close()


# =========================================================
# CREATE CONVERSATION
# =========================================================
# =========================================================
# GET CONVERSATIONS (HISTORY) - FIXED VERSION
# =========================================================
# =========================================================
# GET SINGLE CONVERSATION WITH MESSAGES
# =========================================================
@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    current_user: dict = Depends(get_current_user)
):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)

    try:
        print(f"\n🔍 GET SINGLE CONVERSATION: {conversation_id}")
        
        # 1. Get conversation details - EXCLUDE SOFT DELETED (restore earlier logic)
        cursor.execute("""
            SELECT 
                c.id,
                c.title,
                c.project_id,
                c.user_id,
                c.status,
                c.is_archived,
                c.created_at,
                c.updated_at
            FROM conversations c
            WHERE c.id = %s 
              AND c.user_id = %s
              AND c.status != 'deleted'  -- Exclude deleted
              AND (c.is_archived IS NULL OR c.is_archived = 0)  -- Exclude archived
        """, (conversation_id, current_user["user_id"]))

        conversation = cursor.fetchone()
        
        if not conversation:
            print(f" Conversation not found or has been deleted")
            raise HTTPException(status_code=404, detail="Conversation not found")
        
        print(f" Found conversation: {conversation['title']}")
        
        # 2. Get messages for this conversation (exclude archived messages)
        cursor.execute("""
SELECT 
  m.id,
  m.conversation_id,
  m.role,
  m.content,
  m.query_type,
  m.created_at,
  v.id AS visualization_id,
  v.chart_type,
  v.chart_data,
  v.title AS visualization_title
FROM messages m
LEFT JOIN visualizations v 
  ON v.message_id = m.id
  AND COALESCE(v.is_archived, 0) = 0
WHERE m.conversation_id = %s
  AND COALESCE(m.is_archived, 0) = 0
ORDER BY m.created_at ASC;

        """, (conversation_id,))
        
        messages = cursor.fetchall()
        print(f" Found {len(messages)} messages")
        
        return {
            "success": True,
            "data": {
                "conversation": conversation,
                "messages": messages
            }
        }
        
    except HTTPException:
        raise
    except Exception as e:
        print(f"ERROR getting conversation: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to fetch conversation: {str(e)}")
    finally:
        cursor.close()
        conn.close()


# =========================================================
# GET CONVERSATIONS (HISTORY)
# =========================================================



# =========================================================
# GET SINGLE CONVERSATION
# =========================================================
@router.get("/conversations")
async def get_conversations(
    project_id: Optional[str] = None,
    current_user: dict = Depends(get_current_user)
):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)

    try:
        print(f"\n🔍 ========== GET CONVERSATIONS ==========")
        print(f"👤 User ID: {current_user['user_id']}")
        
        # IMPORTANT: Exclude soft-deleted conversations (restore earlier logic)
        query = """
                SELECT
        c.id,
        c.title,
        c.project_id,
        c.created_at,
        c.updated_at,
        (
            SELECT COUNT(*)
            FROM messages m
            WHERE m.conversation_id = c.id
              AND COALESCE(m.is_archived, 0) = 0
        ) AS message_count
    FROM conversations c
    WHERE c.user_id = %s
      AND COALESCE(c.status, 'active') = 'active'
      AND COALESCE(c.is_archived, 0) = 0
    """
        params = [current_user["user_id"]]

        if project_id:
            query += " AND c.project_id = %s"
            params.append(project_id)

        query += """
            ORDER BY COALESCE(c.updated_at, c.created_at) DESC
        """
        
        cursor.execute(query, params)
        conversations = cursor.fetchall()
        
        print(f" Found {len(conversations)} active conversations")
        for conv in conversations:
            print(f"  - {conv['id']}: '{conv['title']}' ({conv['message_count']} messages)")
        
        return {"success": True, "data": conversations}
        
    except Exception as e:
        print(f"ERROR: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Failed to fetch conversations: {str(e)}")
    finally:
        cursor.close()
        conn.close()


# =========================================================
# DELETE CONVERSATION (SOFT DELETE)
# =========================================================
@router.delete("/conversations/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    current_user: dict = Depends(check_permission(Permission.CONVERSATION_DELETE))
):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)

    try:
        user_id = current_user.get("user_id") or current_user.get("id")
        user_role = current_user.get("role", "user")
        
        # Check if conversation exists
        if user_role == "admin":
            cursor.execute("""
                SELECT id, user_id FROM conversations 
                WHERE id = %s AND status = 'active'
            """, (conversation_id,))
        else:
            cursor.execute("""
                SELECT id, user_id FROM conversations 
                WHERE id = %s AND user_id = %s AND status = 'active'
            """, (conversation_id, user_id))
        
        conversation = cursor.fetchone()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        
        # Check ownership (unless admin)
        if user_role != "admin" and conversation["user_id"] != user_id:
            raise HTTPException(status_code=403, detail="Access denied. You can only delete your own conversations.")

        # Soft delete conversation
        if user_role == "admin":
            cursor.execute("""
                UPDATE conversations
                SET status = 'deleted', is_archived = 1, updated_at = NOW()
                WHERE id = %s
            """, (conversation_id,))
        else:
            cursor.execute("""
                UPDATE conversations
                SET status = 'deleted', is_archived = 1, updated_at = NOW()
                WHERE id = %s AND user_id = %s
            """, (conversation_id, user_id))

        # Soft delete associated messages
        cursor.execute("""
            UPDATE messages
            SET is_archived = 1
            WHERE conversation_id = %s
        """, (conversation_id,))

        # Soft delete associated important messages
        cursor.execute("""
            UPDATE important_messages
            SET is_archived = 1
            WHERE message_id IN (
                SELECT id FROM messages WHERE conversation_id = %s
            )
        """, (conversation_id,))

        conn.commit()
        return {"success": True}
    except Error as e:
        conn.rollback()
        print(f"Database error in delete_conversation: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete conversation")
    finally:
        cursor.close()
        conn.close()


# =========================================================
# DELETE MESSAGE (SOFT DELETE)
# =========================================================
@router.put("/messages/{message_id}/important")
async def toggle_message_important(
    message_id: str,
    current_user: dict = Depends(get_current_user)
):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")

    cursor = conn.cursor(dictionary=True)

    try:
        # 1️⃣ Validate message ownership & status
        cursor.execute("""
            SELECT m.id, m.conversation_id
            FROM messages m
            JOIN conversations c ON m.conversation_id = c.id
            WHERE m.id = %s
              AND c.user_id = %s
              AND c.status = 'active'
              AND COALESCE(c.is_archived, 0) = 0
              AND COALESCE(m.is_archived, 0) = 0
        """, (message_id, current_user["user_id"]))

        message = cursor.fetchone()
        if not message:
            raise HTTPException(status_code=404, detail="Message not found")

        # 2️⃣ Check if already important
        cursor.execute("""
            SELECT id, is_archived
            FROM important_messages
            WHERE message_id = %s
              AND user_id = %s
        """, (message_id, current_user["user_id"]))

        existing = cursor.fetchone()

        if existing and existing["is_archived"] == 0:
            # 🔁 UNMARK
            cursor.execute("""
                UPDATE important_messages
                SET is_archived = 1
                WHERE message_id = %s AND user_id = %s
            """, (message_id, current_user["user_id"]))

            conn.commit()
            return {
                "success": True,
                "important": False,
                "messageId": message_id
            }

        if existing and existing["is_archived"] == 1:
            # 🔁 RE-MARK
            cursor.execute("""
                UPDATE important_messages
                SET is_archived = 0
                WHERE message_id = %s AND user_id = %s
            """, (message_id, current_user["user_id"]))

            conn.commit()
            return {
                "success": True,
                "important": True,
                "messageId": message_id
            }

        # 3️⃣ FIRST-TIME MARK
        cursor.execute("""
            INSERT INTO important_messages
            (id, conversation_id, message_id, user_id, title, is_archived, marked_at)
            VALUES (%s, %s, %s, %s, %s, 0, NOW())
        """, (
            str(uuid.uuid4()),
            message["conversation_id"],
            message_id,
            current_user["user_id"],
            "Important message"
        ))

        conn.commit()
        return {
            "success": True,
            "important": True,
            "messageId": message_id
        }

    except Exception as e:
        conn.rollback()
        print(" toggle_message_important error:", e)
        raise HTTPException(status_code=500, detail="Failed to toggle important")

    finally:
        cursor.close()
        conn.close()







# =========================================================
# IMPORTANT MESSAGES
# =========================================================
@router.get("/important-messages")
async def get_important_messages(
    project_id: Optional[str] = None,
    current_user: dict = Depends(get_current_user)
):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)

    try:
        if project_id:
            cursor.execute("""
                SELECT 
                    m.*, 
                    im.title AS important_title,
                    c.title AS conversation_title,
                    c.project_id
                FROM important_messages im
                JOIN messages m ON im.message_id = m.id
                JOIN conversations c ON m.conversation_id = c.id
                WHERE im.user_id = %s
                  AND c.project_id = %s
                  AND c.status = 'active'
                  AND COALESCE(c.is_archived, 0) = 0
                  AND COALESCE(im.is_archived, 0) = 0
                  AND COALESCE(m.is_archived, 0) = 0
                ORDER BY m.created_at DESC
            """, (current_user["user_id"], project_id))
        else:
            cursor.execute("""
                SELECT 
                    m.*, 
                    im.title AS important_title,
                    c.title AS conversation_title,
                    c.project_id
                FROM important_messages im
                JOIN messages m ON im.message_id = m.id
                JOIN conversations c ON m.conversation_id = c.id
                WHERE im.user_id = %s
                  AND c.status = 'active'
                  AND COALESCE(c.is_archived, 0) = 0
                  AND COALESCE(im.is_archived, 0) = 0
                  AND COALESCE(m.is_archived, 0) = 0
                ORDER BY m.created_at DESC
            """, (current_user["user_id"],))

        results = cursor.fetchall()
        return {"success": True, "data": results}

    except Error as e:
        print(f"Database error in get_important_messages: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch important messages")
    finally:
        cursor.close()
        conn.close()

@router.delete("/messages/{message_id}/important")
async def unmark_message_important(
    message_id: str,
    current_user: dict = Depends(get_current_user)
):
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE important_messages
        SET is_archived = 1
        WHERE message_id = %s AND user_id = %s
    """, (message_id, current_user["user_id"]))

    conn.commit()
    cursor.close()
    conn.close()

    return {"success": True}

