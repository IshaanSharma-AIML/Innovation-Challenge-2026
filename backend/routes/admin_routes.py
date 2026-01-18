# routes/admin_routes.py - Admin routes for role management
from fastapi import APIRouter, HTTPException, Depends
from typing import List, Optional
from models import UserRegister
from auth import hash_password, generate_user_id
from database import get_db_connection
from rbac import require_admin, get_current_user_with_role, Permission, check_permission
import uuid
from datetime import datetime

router = APIRouter(prefix="/api/admin", tags=["admin"])

# Available roles
AVAILABLE_ROLES = ["admin", "manager", "user", "viewer"]

@router.get("/users")
async def list_users(
    current_user: dict = Depends(require_admin),
    page: int = 1,
    limit: int = 50,
    role: Optional[str] = None
):
    """List all users (admin only)"""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        offset = (page - 1) * limit
        
        # Build query
        query = "SELECT id, name, email, role, is_active, created_at, last_login FROM users WHERE 1=1"
        params = []
        
        if role:
            query += " AND role = %s"
            params.append(role)
        
        query += " ORDER BY created_at DESC LIMIT %s OFFSET %s"
        params.extend([limit, offset])
        
        cursor.execute(query, params)
        users = cursor.fetchall()
        
        # Get total count
        count_query = "SELECT COUNT(*) as total FROM users WHERE 1=1"
        count_params = []
        if role:
            count_query += " AND role = %s"
            count_params.append(role)
        
        cursor.execute(count_query, count_params)
        total = cursor.fetchone()["total"]
        
        return {
            "success": True,
            "data": {
                "users": users,
                "pagination": {
                    "page": page,
                    "limit": limit,
                    "total": total,
                    "pages": (total + limit - 1) // limit
                }
            }
        }
    finally:
        cursor.close()
        conn.close()

@router.get("/users/{user_id}")
async def get_user(
    user_id: str,
    current_user: dict = Depends(require_admin)
):
    """Get user details (admin only)"""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        cursor.execute("""
            SELECT id, name, email, role, is_active, created_at, updated_at, last_login
            FROM users WHERE id = %s
        """, (user_id,))
        
        user = cursor.fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        
        return {"success": True, "data": user}
    finally:
        cursor.close()
        conn.close()

@router.put("/users/{user_id}/role")
async def update_user_role(
    user_id: str,
    new_role: str,
    current_user: dict = Depends(require_admin),
    reason: Optional[str] = None
):
    """Update user role (admin only)"""
    if new_role not in AVAILABLE_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid role. Allowed: {', '.join(AVAILABLE_ROLES)}")
    
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        # Get current role
        cursor.execute("SELECT role FROM users WHERE id = %s", (user_id,))
        user = cursor.fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        
        old_role = user["role"]
        
        # Prevent changing own role (security measure)
        if user_id == current_user.get("user_id") or user_id == current_user.get("id"):
            raise HTTPException(status_code=400, detail="Cannot change your own role")
        
        # Update role
        cursor.execute("""
            UPDATE users 
            SET role = %s, updated_at = NOW() 
            WHERE id = %s
        """, (new_role, user_id))
        
        # Log role change
        audit_id = str(uuid.uuid4())
        cursor.execute("""
            INSERT INTO role_audit_log 
            (id, user_id, action, old_role, new_role, changed_by, reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (
            audit_id,
            user_id,
            "role_change",
            old_role,
            new_role,
            current_user.get("user_id") or current_user.get("id"),
            reason
        ))
        
        conn.commit()
        
        return {
            "success": True,
            "message": f"User role updated from {old_role} to {new_role}",
            "data": {
                "user_id": user_id,
                "old_role": old_role,
                "new_role": new_role
            }
        }
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update role: {str(e)}")
    finally:
        cursor.close()
        conn.close()

@router.put("/users/{user_id}/status")
async def update_user_status(
    user_id: str,
    is_active: bool,
    current_user: dict = Depends(require_admin)
):
    """Activate or deactivate user (admin only)"""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        # Prevent deactivating own account
        if user_id == current_user.get("user_id") or user_id == current_user.get("id"):
            raise HTTPException(status_code=400, detail="Cannot deactivate your own account")
        
        cursor.execute("""
            UPDATE users 
            SET is_active = %s, updated_at = NOW() 
            WHERE id = %s
        """, (is_active, user_id))
        
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="User not found")
        
        conn.commit()
        
        status = "activated" if is_active else "deactivated"
        return {
            "success": True,
            "message": f"User {status} successfully"
        }
    finally:
        cursor.close()
        conn.close()

@router.post("/users")
async def create_user(
    user_data: UserRegister,
    role: str = "user",
    current_user: dict = Depends(require_admin)
):
    """Create new user (admin only)"""
    if role not in AVAILABLE_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid role. Allowed: {', '.join(AVAILABLE_ROLES)}")
    
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        # Check if user already exists
        cursor.execute("SELECT id FROM users WHERE email = %s", (user_data.email,))
        if cursor.fetchone():
            raise HTTPException(status_code=409, detail="User with this email already exists")
        
        # Create user
        user_id = generate_user_id()
        hashed_password = hash_password(user_data.password)
        
        cursor.execute("""
            INSERT INTO users (id, name, email, password, role, is_active)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (user_id, user_data.name, user_data.email, hashed_password, role, True))
        
        conn.commit()
        
        return {
            "success": True,
            "message": "User created successfully",
            "data": {
                "id": user_id,
                "email": user_data.email,
                "name": user_data.name,
                "role": role
            }
        }
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to create user: {str(e)}")
    finally:
        cursor.close()
        conn.close()

@router.get("/roles")
async def list_roles(current_user: dict = Depends(require_admin)):
    """List all available roles and their permissions"""
    from rbac import ROLE_PERMISSIONS
    
    roles_info = []
    for role_name, permissions in ROLE_PERMISSIONS.items():
        roles_info.append({
            "name": role_name,
            "permissions": [p.value for p in permissions],
            "permission_count": len(permissions)
        })
    
    return {
        "success": True,
        "data": {
            "roles": roles_info,
            "available_roles": AVAILABLE_ROLES
        }
    }

@router.get("/audit-log")
async def get_audit_log(
    current_user: dict = Depends(require_admin),
    page: int = 1,
    limit: int = 50,
    user_id: Optional[str] = None
):
    """Get role change audit log (admin only)"""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        offset = (page - 1) * limit
        
        query = """
            SELECT 
                ral.id,
                ral.user_id,
                u.email as user_email,
                u.name as user_name,
                ral.action,
                ral.old_role,
                ral.new_role,
                ral.changed_by,
                changer.email as changed_by_email,
                ral.reason,
                ral.created_at
            FROM role_audit_log ral
            LEFT JOIN users u ON ral.user_id = u.id
            LEFT JOIN users changer ON ral.changed_by = changer.id
            WHERE 1=1
        """
        params = []
        
        if user_id:
            query += " AND ral.user_id = %s"
            params.append(user_id)
        
        query += " ORDER BY ral.created_at DESC LIMIT %s OFFSET %s"
        params.extend([limit, offset])
        
        cursor.execute(query, params)
        logs = cursor.fetchall()
        
        # Get total count
        count_query = "SELECT COUNT(*) as total FROM role_audit_log WHERE 1=1"
        count_params = []
        if user_id:
            count_query += " AND user_id = %s"
            count_params.append(user_id)
        
        cursor.execute(count_query, count_params)
        total = cursor.fetchone()["total"]
        
        return {
            "success": True,
            "data": {
                "logs": logs,
                "pagination": {
                    "page": page,
                    "limit": limit,
                    "total": total,
                    "pages": (total + limit - 1) // limit
                }
            }
        }
    finally:
        cursor.close()
        conn.close()
