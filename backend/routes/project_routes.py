# routes/project_routes.py
from fastapi import APIRouter, HTTPException, Depends
from typing import Optional
from models import ProjectCreate, ProjectUpdate
from auth import get_current_user
from database import get_db_connection
from cache_manager import get_cache, set_cache, delete_cache
from rbac import (
    check_permission, 
    Permission, 
    get_current_user_with_role,
    check_resource_ownership,
    require_manager
)
import uuid
import time

router = APIRouter(prefix="/api/projects", tags=["projects"])

@router.post("")
async def create_project(
    project_data: ProjectCreate, 
    current_user: dict = Depends(check_permission(Permission.PROJECT_CREATE))
):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    cursor = conn.cursor(dictionary=True)
    try:
        # Insert project with actual database structure
        project_id = str(uuid.uuid4())  # Generate UUID for project ID
        cursor.execute(
            """INSERT INTO projects (id, user_id, name, description, project_info, db_host, db_user, db_password, db_name, db_port, db_info, bot_name, bot_avatar, is_active) 
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)""",
            (project_id, current_user["user_id"], project_data.projectName, None, project_data.projectInfo,
             project_data.dbHost, project_data.dbUser, 
             project_data.dbPassword, project_data.databaseName,
             project_data.dbPort, project_data.dbInfo, project_data.botName, project_data.botAvatar)
        )
        conn.commit()
        
        # Invalidate cache for this user's projects
        cache_key = f"projects_{current_user['user_id']}"
        delete_cache(cache_key)
        
        return {"success": True, "project_id": project_id, "message": "Project created successfully"}
    except Exception as e:
        if "Duplicate entry" in str(e):
            raise HTTPException(status_code=400, detail="A project with this name already exists for this user.")
        else:
            raise HTTPException(status_code=500, detail=f"Failed to create project: {str(e)}")
    finally:
        cursor.close()
        conn.close()

@router.get("")
async def get_projects(current_user: dict = Depends(check_permission(Permission.PROJECT_READ))):
    # Check cache first
    cache_key = f"projects_{current_user['user_id']}"
    cached_data = get_cache(cache_key)
    
    if cached_data is not None:
        return {"success": True, "projects": cached_data, "cached": True}
    
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    try:
        cursor = conn.cursor(dictionary=True)
        user_role = current_user.get("role", "user")
        user_id = current_user.get("user_id") or current_user.get("id")
        
        # Admin and managers with manage_all can see all projects
        from rbac import has_permission
        if user_role == "admin" or has_permission(user_role, Permission.PROJECT_MANAGE_ALL):
            cursor.execute("SELECT id, user_id, name, project_info, db_info, bot_name, bot_avatar, created_at, updated_at FROM projects ORDER BY updated_at DESC")
        else:
            # Regular users see only their own projects
            cursor.execute("SELECT id, user_id, name, project_info, db_info, bot_name, bot_avatar, created_at, updated_at FROM projects WHERE user_id = %s ORDER BY updated_at DESC", (user_id,))
        
        projects = cursor.fetchall()
        
        # Map column names but DO NOT decrypt sensitive data
        for project in projects:
            project["project_name"] = project["name"]  # Map 'name' to 'project_name' for frontend
            project["db_port"] = "3306"  # Default port since it's not in your table
        
        cursor.close()
        
        # Cache the result
        set_cache(cache_key, projects)
        
        return {"success": True, "projects": projects, "cached": False}
    finally:
        conn.close()

@router.get("/{project_id}")
async def get_project(project_id: str, current_user: dict = Depends(check_permission(Permission.PROJECT_READ))):
    # Check cache first
    user_id = current_user.get("user_id") or current_user.get("id")
    cache_key = f"project_{project_id}_{user_id}"
    cached_data = get_cache(cache_key)
    
    if cached_data is not None:
        return {"success": True, "project": cached_data, "cached": True}
    
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    try:
        cursor = conn.cursor(dictionary=True)
        user_role = current_user.get("role", "user")
        
        # Get project
        cursor.execute("SELECT * FROM projects WHERE id = %s", (project_id,))
        project = cursor.fetchone()
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Check access: admin/managers can access all, others only their own
        if user_role != "admin" and project["user_id"] != user_id:
            # Check if user has manage_all permission
            from rbac import has_permission
            if not has_permission(user_role, Permission.PROJECT_MANAGE_ALL):
                raise HTTPException(status_code=403, detail="Access denied. You don't have permission to access this project.")
        
        # Map column names but DO NOT decrypt sensitive data
        project["project_name"] = project["name"]  # Map 'name' to 'project_name' for frontend
        project["db_port"] = project.get("db_port", "3306")  # Use actual port from database
        
        cursor.close()
        
        # Cache the result
        set_cache(cache_key, project)
        
        return {"success": True, "project": project, "cached": False}
    finally:
        conn.close()

@router.put("/{project_id}")
async def update_project(project_id: str, project_data: ProjectUpdate, current_user: dict = Depends(check_permission(Permission.PROJECT_UPDATE))):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    try:
        cursor = conn.cursor(dictionary=True)
        user_id = current_user.get("user_id") or current_user.get("id")
        user_role = current_user.get("role", "user")
        
        # Get project
        cursor.execute("SELECT * FROM projects WHERE id = %s", (project_id,))
        existing_project = cursor.fetchone()
        if not existing_project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Check access: admin/managers can update all, others only their own
        if user_role != "admin" and existing_project["user_id"] != user_id:
            from rbac import has_permission
            if not has_permission(user_role, Permission.PROJECT_MANAGE_ALL):
                raise HTTPException(status_code=403, detail="Access denied. You can only update your own projects.")
        
        # Prepare update values - use new values if provided, otherwise keep existing values
        def get_value_or_existing(new_value, existing_value):
            if new_value is None:
                return existing_value
            if isinstance(new_value, str) and not new_value.strip():
                return existing_value
            return new_value
        
        update_values = {
            'name': get_value_or_existing(project_data.projectName, existing_project['name']),
            'project_info': get_value_or_existing(project_data.projectInfo, existing_project['project_info']),
            'db_host': get_value_or_existing(project_data.dbHost, existing_project['db_host']),
            'db_user': get_value_or_existing(project_data.dbUser, existing_project['db_user']),
            'db_password': get_value_or_existing(project_data.dbPassword, existing_project['db_password']),
            'db_name': get_value_or_existing(project_data.databaseName, existing_project['db_name']),
            'db_port': get_value_or_existing(project_data.dbPort, existing_project.get('db_port', '3306')),
            'db_info': get_value_or_existing(project_data.dbInfo, existing_project['db_info']),
            'bot_name': get_value_or_existing(project_data.botName, existing_project['bot_name']),
            'bot_avatar': get_value_or_existing(project_data.botAvatar, existing_project['bot_avatar'])
        }
        
        # Update project with preserved values (admin can update any project)
        if user_role == "admin":
            cursor.execute(
                """UPDATE projects SET name = %s, description = %s, project_info = %s, db_host = %s, db_user = %s, 
                   db_password = %s, db_name = %s, db_port = %s, db_info = %s, bot_name = %s, bot_avatar = %s 
                   WHERE id = %s""",
                (update_values['name'], update_values.get('description', None), update_values['project_info'],
                 update_values['db_host'], update_values['db_user'], 
                 update_values['db_password'], update_values['db_name'], update_values['db_port'],
                 update_values['db_info'], update_values['bot_name'], update_values['bot_avatar'],
                 project_id)
            )
        else:
            cursor.execute(
                """UPDATE projects SET name = %s, description = %s, project_info = %s, db_host = %s, db_user = %s, 
                   db_password = %s, db_name = %s, db_port = %s, db_info = %s, bot_name = %s, bot_avatar = %s 
                   WHERE id = %s AND user_id = %s""",
                (update_values['name'], update_values.get('description', None), update_values['project_info'],
                 update_values['db_host'], update_values['db_user'], 
                 update_values['db_password'], update_values['db_name'], update_values['db_port'],
                 update_values['db_info'], update_values['bot_name'], update_values['bot_avatar'],
                 project_id, user_id)
            )
        conn.commit()
        
        # Invalidate cache for this user's projects and this specific project
        projects_cache_key = f"projects_{current_user['user_id']}"
        project_cache_key = f"project_{project_id}_{current_user['user_id']}"
        delete_cache(projects_cache_key)
        delete_cache(project_cache_key)
        
        cursor.close()
        return {"success": True, "message": "Project updated successfully"}
    finally:
        conn.close()

@router.delete("/{project_id}")
async def delete_project(project_id: str, current_user: dict = Depends(check_permission(Permission.PROJECT_DELETE))):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    try:
        cursor = conn.cursor(dictionary=True)
        user_id = current_user.get("user_id") or current_user.get("id")
        user_role = current_user.get("role", "user")
        
        # Get project
        cursor.execute("SELECT id, user_id FROM projects WHERE id = %s", (project_id,))
        project = cursor.fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Check access: admin can delete any, others only their own
        if user_role != "admin" and project["user_id"] != user_id:
            from rbac import has_permission
            if not has_permission(user_role, Permission.PROJECT_MANAGE_ALL):
                raise HTTPException(status_code=403, detail="Access denied. You can only delete your own projects.")
        
        # Delete project (admin can delete any, others only their own)
        if user_role == "admin":
            cursor.execute("DELETE FROM projects WHERE id = %s", (project_id,))
        else:
            cursor.execute("DELETE FROM projects WHERE id = %s AND user_id = %s", (project_id, user_id))
        conn.commit()
        
        # Invalidate cache for this user's projects and this specific project
        projects_cache_key = f"projects_{current_user['user_id']}"
        project_cache_key = f"project_{project_id}_{current_user['user_id']}"
        delete_cache(projects_cache_key)
        delete_cache(project_cache_key)
        
        cursor.close()
        return {"success": True, "message": "Project deleted successfully"}
    finally:
        conn.close()