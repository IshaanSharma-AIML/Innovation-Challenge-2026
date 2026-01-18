from fastapi import APIRouter, HTTPException, Depends, Request
from typing import Optional
from models import AnalysisRequest
from auth import get_current_user
from database import get_db_connection
from database_analyzer import DatabaseAnalyzer
from cache_manager import get_analyzer_cache, set_analyzer_cache
from security import validate_user_question, validate_content_safety
from rbac import check_permission, Permission, get_current_user_with_role
from utils.helpers import (
    is_greeting, is_thanks_message, is_empty_or_meaningless,
    generate_conversation_title, correct_grammar_and_spelling
)
import uuid
from datetime import datetime, timezone, timedelta
import mysql.connector
from mysql.connector import Error

router = APIRouter(prefix="/api", tags=["analysis"])
def assert_conversation_is_active(cursor, conversation_id, user_id):
    cursor.execute("""
        SELECT 1
        FROM conversations
        WHERE id = %s
          AND user_id = %s
          AND status = 'active'
          AND COALESCE(is_archived, 0) = 0
    """, (conversation_id, user_id))

    if not cursor.fetchone():
        raise HTTPException(
            status_code=409,
            detail="Conversation is deleted or invalid"
        )




# =========================================================
# MAIN ANALYSIS ENDPOINT
# =========================================================
@router.post("/analyze-data")
async def analyze_data(
    request: AnalysisRequest,
    http_request: Request,
    current_user: dict = Depends(check_permission(Permission.MESSAGE_CREATE))
):
    try:
        print(f"[DEBUG] Analyze request received: {request.naturalLanguageQuery}")
        print(f"[DEBUG] Project ID: {request.projectId}")
        print(f"[DEBUG] User ID: {current_user['user_id']}")

        # 0️⃣ Correct grammar and spelling errors in user message
        original_query = request.naturalLanguageQuery
        corrected_query = correct_grammar_and_spelling(original_query)
        request.naturalLanguageQuery = corrected_query
        
        # 1️⃣ Open DB FIRST
        conn = get_db_connection()
        if not conn:
            raise HTTPException(status_code=500, detail="Database connection failed")

        cursor = conn.cursor(dictionary=True)

        # 2️⃣ Conversation lifecycle (backend is source of truth)
        user_id = current_user.get("user_id") or current_user.get("id")
        user_role = current_user.get("role", "user")
        
        if request.conversationId:
            conversation_id = request.conversationId
            is_first_message = False

            # Verify conversation belongs to user (unless admin)
            # If conversation doesn't exist, create a new one (graceful fallback)
            if user_role != "admin":
                cursor.execute("""
                    SELECT user_id FROM conversations 
                    WHERE id = %s AND status = 'active'
                """, (conversation_id,))
                conv = cursor.fetchone()
                if not conv:
                    # Conversation doesn't exist - create new one (restore earlier logic)
                    print(f"[DEBUG] Conversation {conversation_id} not found, creating new conversation")
                    conversation_id = str(uuid.uuid4())
                    is_first_message = True
                elif conv["user_id"] != user_id:
                    raise HTTPException(status_code=403, detail="Access denied. You can only access your own conversations.")
                else:
                    # Conversation exists and belongs to user - verify it's active
                    try:
                        assert_conversation_is_active(
                            cursor,
                            conversation_id,
                            user_id
                        )
                    except HTTPException:
                        # If conversation is deleted/invalid, create new one
                        print(f"[DEBUG] Conversation {conversation_id} is invalid, creating new conversation")
                        conversation_id = str(uuid.uuid4())
                        is_first_message = True
            else:
                # Admin can access any conversation, but still check if it exists
                cursor.execute("""
                    SELECT user_id FROM conversations 
                    WHERE id = %s AND status = 'active'
                """, (conversation_id,))
                conv = cursor.fetchone()
                if not conv:
                    # Conversation doesn't exist - create new one
                    print(f"[DEBUG] Conversation {conversation_id} not found, creating new conversation")
                    conversation_id = str(uuid.uuid4())
                    is_first_message = True
        else:
            conversation_id = str(uuid.uuid4())
            is_first_message = True

        print(f"[DEBUG] Using conversation_id: {conversation_id} (is_first_message={is_first_message})")

        # 3️⃣ Fetch project (restore earlier logic)
        print(f"[DEBUG] Fetching project: {request.projectId} for user: {user_id}")
        cursor.execute("""
            SELECT *
            FROM projects
            WHERE id = %s AND user_id = %s
        """, (request.projectId, user_id))
        
        project = cursor.fetchone()

        if not project:
            print(f"[DEBUG] Project not found: {request.projectId} for user: {user_id}")
            raise HTTPException(status_code=404, detail="Project not found")

        project_name = project.get("name", "your project")

        # 4️⃣ Greeting / empty / thanks
        if (
            is_greeting(request.naturalLanguageQuery)
            or is_thanks_message(request.naturalLanguageQuery)
            or is_empty_or_meaningless(request.naturalLanguageQuery)
        ):
            response_text = (
                f"👋 Hello! Welcome to {project_name}!"
                if is_greeting(request.naturalLanguageQuery)
                else "You're welcome!"
            )

            result = await store_conversation_and_messages(
                conn=conn,
                conversation_id=conversation_id,
                user_id=user_id,
                project_id=request.projectId,
                user_message=request.naturalLanguageQuery,
                ai_response=response_text,
                query_type="GENERAL",
                is_first_message=is_first_message,
            )

            return {
                "success": True,
                "data": {
                    "conversationId": conversation_id,
                    "analysis": response_text,
                    "accuracy": 100.0,  # Greeting messages are always accurate
                },
            }

        # 5️⃣ Analyzer
        analyzer_cache_key = f"analyzer_{request.projectId}_{project['db_host']}_{project['db_name']}"
        analyzer = get_analyzer_cache(analyzer_cache_key)

        if not analyzer:
            analyzer = DatabaseAnalyzer(
                project["db_host"],
                project["db_user"],
                project["db_password"],
                project["db_name"],
                project.get("db_port", "3306"),
            )
            set_analyzer_cache(analyzer_cache_key, analyzer)

        _, analysis, accuracy_score = analyzer.execute_query(
            request.naturalLanguageQuery,
            project.get("project_info", ""),
            user_role  # Pass user role for role-based query restrictions
        )

        if is_first_message:
            analysis = f"👋 Hello! Welcome to {project_name}!\n\n{analysis}"

        # 6️⃣ Store messages
        result = await store_conversation_and_messages(
            conn=conn,
            conversation_id=conversation_id,
            user_id=user_id,
            project_id=request.projectId,
            user_message=request.naturalLanguageQuery,
            ai_response=analysis,
            query_type="DATABASE",
            is_first_message=is_first_message,
            conversation_title=request.naturalLanguageQuery,
        )

        return {
            "success": True,
            "data": {
                "conversationId": conversation_id,
                "analysis": analysis,
                "accuracy": round(accuracy_score * 100, 1),  # Convert to percentage (0-100)
            },
        }

    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        try:
            cursor.close()
            conn.close()
        except:
            pass



# =========================================================
# HELPER FUNCTIONS
# =========================================================
async def store_conversation_and_messages(
    conn,
    conversation_id: str,
    user_id: str,
    project_id: str,
    user_message: str,
    ai_response: str,
    query_type: str = "GENERAL",
    is_first_message: bool = False,
    conversation_title: Optional[str] = None
) -> dict:
    """
    Store conversation and messages in database
    Returns dict with message IDs and timestamps
    """
    cursor = conn.cursor(dictionary=True)
    
    try:
        # Create conversation if it's the first message
        if is_first_message:
            # Generate title if not provided
            if not conversation_title or conversation_title.strip() == "":
                title = generate_conversation_title(user_message)
            else:
                title = generate_conversation_title(conversation_title)
            
            # Shorten title if too long
            if len(title) > 60:
                title = title[:57] + "..."
            
            print(f"[DEBUG] Creating new conversation with title: {title}")
            
            # Check if conversation already exists (shouldn't happen, but just in case)
            cursor.execute("SELECT id FROM conversations WHERE id = %s", (conversation_id,))
            existing_conv = cursor.fetchone()
            
            if not existing_conv:
                cursor.execute("""
                    INSERT INTO conversations 
                    (id, user_id, project_id, title, status, is_archived, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, 'active', 0, NOW(), NOW())
                """, (conversation_id, user_id, project_id, title))
                print(f"[DEBUG] Conversation created: {conversation_id}")
        
        # Store user message
        user_message_id = str(uuid.uuid4())
        cursor.execute("""
            INSERT INTO messages 
            (id, conversation_id, user_id, role, content, created_at)
            VALUES (%s, %s, %s, %s, %s, NOW())
        """, (user_message_id, conversation_id, user_id, 'human', user_message))
        
        # Store AI message
        ai_message_id = str(uuid.uuid4())
        if query_type in ["DATABASE", "VISUALIZATION", "ERROR"]:
            cursor.execute("""
                INSERT INTO messages 
                (id, conversation_id, user_id, role, content, query_type, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, NOW())
            """, (ai_message_id, conversation_id, user_id, 'ai', ai_response, query_type))
        else:
            cursor.execute("""
                INSERT INTO messages 
                (id, conversation_id, user_id, role, content, created_at)
                VALUES (%s, %s, %s, %s, %s, NOW())
            """, (ai_message_id, conversation_id, user_id, 'ai', ai_response))
        
        # Update conversation timestamp
        cursor.execute("""
            UPDATE conversations 
            SET updated_at = NOW() 
            WHERE id = %s
        """, (conversation_id,))
        
        conn.commit()
        
        # Get timestamps
        cursor.execute("SELECT created_at FROM messages WHERE id = %s", (user_message_id,))
        user_row = cursor.fetchone()
        user_created_at = user_row['created_at'].isoformat() if user_row and user_row['created_at'] else None
        
        cursor.execute("SELECT created_at FROM messages WHERE id = %s", (ai_message_id,))
        ai_row = cursor.fetchone()
        ai_created_at = ai_row['created_at'].isoformat() if ai_row and ai_row['created_at'] else None
        
        # Set fallback timestamps if needed
        if not user_created_at or not ai_created_at:
            ist_tz = timezone(timedelta(hours=5, minutes=30))
            current_time = datetime.now(ist_tz).isoformat()
            if not user_created_at:
                user_created_at = current_time
            if not ai_created_at:
                ai_created_at = current_time
        
        return {
            "user_message_id": user_message_id,
            "ai_message_id": ai_message_id,
            "user_created_at": user_created_at,
            "ai_created_at": ai_created_at
        }
        
    except Error as e:
        print(f"[ERROR] Database error in store_conversation_and_messages: {str(e)}")
        conn.rollback()
        raise
    finally:
        cursor.close()


# =========================================================
# VISUALIZATION ENDPOINT (FIXED)
# =========================================================
@router.post("/generate-visualization")
async def generate_visualization(
    request: AnalysisRequest, 
    current_user: dict = Depends(check_permission(Permission.MESSAGE_CREATE))
):
    """
    Generate data visualization based on user query
    """
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        print(f"[DEBUG] Visualization request received: {request.naturalLanguageQuery}")
        print(f"[DEBUG] Project ID: {request.projectId}")
        
        # 0️⃣ Correct grammar and spelling errors in user message
        original_query = request.naturalLanguageQuery
        corrected_query = correct_grammar_and_spelling(original_query)
        request.naturalLanguageQuery = corrected_query
        
        # Fetch project details
        user_id = current_user.get("user_id") or current_user.get("id")
        user_role = current_user.get("role", "user")
        
        # Admin can access any project, others only their own
        if user_role == "admin":
            cursor.execute("""
                SELECT * FROM projects 
                WHERE id = %s
            """, (request.projectId,))
        else:
            cursor.execute("""
                SELECT * FROM projects 
                WHERE id = %s AND user_id = %s
            """, (request.projectId, user_id))
        
        project = cursor.fetchone()
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Check access for non-admin users
        if user_role != "admin" and project["user_id"] != user_id:
            raise HTTPException(status_code=403, detail="Access denied. You don't have permission to access this project.")
        
        # Get conversation ID or create new one
        user_id = current_user.get("user_id") or current_user.get("id")
        user_role = current_user.get("role", "user")
        
        if request.conversationId:
            conversation_id = request.conversationId
            is_first_message = False

            # Verify conversation belongs to user (unless admin)
            # If conversation doesn't exist, create a new one (graceful fallback)
            if user_role != "admin":
                cursor.execute("""
                    SELECT user_id FROM conversations 
                    WHERE id = %s AND status = 'active'
                """, (conversation_id,))
                conv = cursor.fetchone()
                if not conv:
                    # Conversation doesn't exist - create new one (restore earlier logic)
                    print(f"[DEBUG] Conversation {conversation_id} not found, creating new conversation")
                    conversation_id = str(uuid.uuid4())
                    is_first_message = True
                elif conv["user_id"] != user_id:
                    raise HTTPException(status_code=403, detail="Access denied. You can only access your own conversations.")
                else:
                    # Conversation exists and belongs to user - verify it's active
                    try:
                        assert_conversation_is_active(
                            cursor,
                            conversation_id,
                            user_id
                        )
                    except HTTPException:
                        # If conversation is deleted/invalid, create new one
                        print(f"[DEBUG] Conversation {conversation_id} is invalid, creating new conversation")
                        conversation_id = str(uuid.uuid4())
                        is_first_message = True
            else:
                # Admin can access any conversation, but still check if it exists
                cursor.execute("""
                    SELECT user_id FROM conversations 
                    WHERE id = %s AND status = 'active'
                """, (conversation_id,))
                conv = cursor.fetchone()
                if not conv:
                    # Conversation doesn't exist - create new one
                    print(f"[DEBUG] Conversation {conversation_id} not found, creating new conversation")
                    conversation_id = str(uuid.uuid4())
                    is_first_message = True
        else:
            conversation_id = str(uuid.uuid4())
            is_first_message = True

        
        # Get database credentials
        db_host = project["db_host"]
        db_user = project["db_user"]
        db_password = project["db_password"]
        db_name = project["db_name"]
        db_port = project.get("db_port", "3306")
        
        # Initialize database analyzer
        analyzer = None
        analyzer_cache_key = f"analyzer_{request.projectId}_{db_host}_{db_name}"
        analyzer = get_analyzer_cache(analyzer_cache_key)
        
        if not analyzer:
            try:
                analyzer = DatabaseAnalyzer(db_host, db_user, db_password, db_name, db_port)
                set_analyzer_cache(analyzer_cache_key, analyzer)
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Database connection failed: {str(e)}")
        
        # Generate visualization
        project_context = f"Project Goal: {project.get('project_info', '')}\nTechnical Schema Details: {project.get('db_info', '')}"
        
        try:
            chart_data, analysis, accuracy_score = analyzer.generate_visualization(request.naturalLanguageQuery, project_context, user_role)
        except Exception as e:
            print(f"[ERROR] Visualization generation failed: {str(e)}")
            chart_data = None
            analysis = f"Visualization failed: {str(e)}"
            accuracy_score = 0.2
        
        if not chart_data:
            return {
                "success": True,
                "data": {
                    "visualization": None,
                    "analysis": analysis or "No data available for visualization",
                    "queryType": "VISUALIZATION",
                    "accuracy": round(accuracy_score * 100, 1),
                }
            }
        
        # Store conversation and messages
        result = await store_conversation_and_messages(
            conn=conn,
            conversation_id=conversation_id,
            user_id=user_id,
            project_id=request.projectId,
            user_message=request.naturalLanguageQuery,
            ai_response=analysis,
            query_type="VISUALIZATION",
            is_first_message=is_first_message,
            conversation_title=request.naturalLanguageQuery
        )
        
        # Store visualization in visualizations table
        visualization_id = str(uuid.uuid4())
        
        # Create visualizations table if it doesn't exist
        create_table_query = """
        CREATE TABLE IF NOT EXISTS visualizations (
            id VARCHAR(36) PRIMARY KEY,
            conversation_id VARCHAR(36) NOT NULL,
            message_id VARCHAR(36) NOT NULL,
            user_id VARCHAR(36) NOT NULL,
            project_id VARCHAR(36) NOT NULL,
            title VARCHAR(255) NOT NULL,
            chart_type VARCHAR(50) NOT NULL,
            chart_data JSON,
            query_used TEXT NOT NULL,
            data_summary TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            is_archived BOOLEAN DEFAULT FALSE,
            is_favorite BOOLEAN DEFAULT FALSE,
            FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE,
            INDEX idx_conversation (conversation_id),
            INDEX idx_user (user_id),
            INDEX idx_project (project_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
        cursor.execute(create_table_query)
        
        # Insert visualization data
        import json
        chart_data_json = json.dumps(chart_data)
        
        cursor.execute("""
            INSERT INTO visualizations 
            (id, conversation_id, message_id, user_id, project_id, title, chart_type, 
             chart_data, query_used, data_summary, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
        """, (
            visualization_id,
            conversation_id,
            result["ai_message_id"],
            user_id,
            request.projectId,
            chart_data.get('title', 'Data Visualization'),
            chart_data.get('type', 'bar'),
            chart_data_json,
            request.naturalLanguageQuery,
            analysis[:500] if analysis else ''
        ))
        
        conn.commit()
        
        return {
            "success": True,
            "data": {
                "visualization": chart_data,
                "analysis": analysis,
                "queryType": "VISUALIZATION",
                "visualizationId": visualization_id,
                "conversationId": conversation_id,
                "userMessageId": result.get("user_message_id"),
                "aiMessageId": result.get("ai_message_id"),
                "accuracy": round(accuracy_score * 100, 1),
            }
        }
        
    except Exception as e:
        print(f"[ERROR] Visualization endpoint error: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Visualization failed: {str(e)}")
    finally:
        cursor.close()
        conn.close()