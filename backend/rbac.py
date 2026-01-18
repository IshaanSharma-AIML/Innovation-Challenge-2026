# rbac.py - Role-Based Access Control System
from fastapi import HTTPException, Depends
from typing import List, Dict, Any, Optional
from enum import Enum
import json

from auth import get_current_user
from database import get_db_connection

# Define permission types
class Permission(str, Enum):
    # Project permissions
    PROJECT_CREATE = "projects:create"
    PROJECT_READ = "projects:read"
    PROJECT_UPDATE = "projects:update"
    PROJECT_DELETE = "projects:delete"
    PROJECT_MANAGE_ALL = "projects:manage_all"
    PROJECT_MANAGE_OWN = "projects:manage_own"
    
    # Conversation permissions
    CONVERSATION_CREATE = "conversations:create"
    CONVERSATION_READ = "conversations:read"
    CONVERSATION_UPDATE = "conversations:update"
    CONVERSATION_DELETE = "conversations:delete"
    CONVERSATION_MANAGE_ALL = "conversations:manage_all"
    CONVERSATION_MANAGE_OWN = "conversations:manage_own"
    
    # Message permissions
    MESSAGE_CREATE = "messages:create"
    MESSAGE_READ = "messages:read"
    MESSAGE_UPDATE = "messages:update"
    MESSAGE_DELETE = "messages:delete"
    MESSAGE_MANAGE_ALL = "messages:manage_all"
    MESSAGE_MANAGE_OWN = "messages:manage_own"
    
    # User permissions
    USER_CREATE = "users:create"
    USER_READ = "users:read"
    USER_UPDATE = "users:update"
    USER_DELETE = "users:delete"
    USER_MANAGE_ALL = "users:manage_all"
    USER_READ_OWN = "users:read_own"
    
    # Analytics permissions
    ANALYTICS_READ = "analytics:read"
    ANALYTICS_READ_OWN = "analytics:read_own"
    ANALYTICS_EXPORT = "analytics:export"
    
    # System permissions
    SYSTEM_CONFIGURE = "system:configure"
    SYSTEM_MANAGE_ROLES = "system:manage_roles"
    SYSTEM_VIEW_LOGS = "system:view_logs"

# Role definitions with permissions
ROLE_PERMISSIONS = {
    "admin": [
        Permission.PROJECT_CREATE,
        Permission.PROJECT_READ,
        Permission.PROJECT_UPDATE,
        Permission.PROJECT_DELETE,
        Permission.PROJECT_MANAGE_ALL,
        Permission.CONVERSATION_CREATE,
        Permission.CONVERSATION_READ,
        Permission.CONVERSATION_UPDATE,
        Permission.CONVERSATION_DELETE,
        Permission.CONVERSATION_MANAGE_ALL,
        Permission.MESSAGE_CREATE,
        Permission.MESSAGE_READ,
        Permission.MESSAGE_UPDATE,
        Permission.MESSAGE_DELETE,
        Permission.MESSAGE_MANAGE_ALL,
        Permission.USER_CREATE,
        Permission.USER_READ,
        Permission.USER_UPDATE,
        Permission.USER_DELETE,
        Permission.USER_MANAGE_ALL,
        Permission.ANALYTICS_READ,
        Permission.ANALYTICS_EXPORT,
        Permission.SYSTEM_CONFIGURE,
        Permission.SYSTEM_MANAGE_ROLES,
        Permission.SYSTEM_VIEW_LOGS,
    ],
    "manager": [
        Permission.PROJECT_CREATE,
        Permission.PROJECT_READ,
        Permission.PROJECT_UPDATE,
        Permission.PROJECT_DELETE,
        Permission.PROJECT_MANAGE_OWN,
        Permission.CONVERSATION_CREATE,
        Permission.CONVERSATION_READ,
        Permission.CONVERSATION_UPDATE,
        Permission.CONVERSATION_DELETE,
        Permission.CONVERSATION_MANAGE_OWN,
        Permission.MESSAGE_CREATE,
        Permission.MESSAGE_READ,
        Permission.MESSAGE_UPDATE,
        Permission.MESSAGE_DELETE,
        Permission.MESSAGE_MANAGE_OWN,
        Permission.USER_READ,
        Permission.ANALYTICS_READ,
        Permission.ANALYTICS_EXPORT,
    ],
    "user": [
        Permission.PROJECT_CREATE,
        Permission.PROJECT_READ,
        Permission.PROJECT_UPDATE,
        Permission.PROJECT_DELETE,
        Permission.PROJECT_MANAGE_OWN,
        Permission.CONVERSATION_CREATE,
        Permission.CONVERSATION_READ,
        Permission.CONVERSATION_UPDATE,
        Permission.CONVERSATION_DELETE,
        Permission.CONVERSATION_MANAGE_OWN,
        Permission.MESSAGE_CREATE,
        Permission.MESSAGE_READ,
        Permission.MESSAGE_UPDATE,
        Permission.MESSAGE_DELETE,
        Permission.MESSAGE_MANAGE_OWN,
        Permission.USER_READ_OWN,
        Permission.ANALYTICS_READ_OWN,
    ],
    "viewer": [
        Permission.PROJECT_READ,
        Permission.CONVERSATION_READ,
        Permission.MESSAGE_READ,
        Permission.USER_READ_OWN,
        Permission.ANALYTICS_READ_OWN,
    ],
}

def get_user_role(user_id: str) -> str:
    """Get user's role from database"""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT role FROM users WHERE id = %s AND is_active = TRUE", (user_id,))
        user = cursor.fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="User not found or inactive")
        return user.get("role", "user")
    finally:
        cursor.close()
        conn.close()

def get_user_permissions(role: str) -> List[Permission]:
    """Get permissions for a role"""
    return ROLE_PERMISSIONS.get(role, ROLE_PERMISSIONS["user"])

def has_permission(user_role: str, permission: Permission) -> bool:
    """Check if a role has a specific permission"""
    permissions = get_user_permissions(user_role)
    return permission in permissions

def check_permission(permission: Permission):
    """Dependency to check if current user has a permission"""
    async def permission_checker(current_user: dict = Depends(get_current_user)):
        user_id = current_user.get("user_id") or current_user.get("id")
        if not user_id:
            raise HTTPException(status_code=401, detail="User not authenticated")
        
        # Get user role from database
        role = get_user_role(user_id)
        
        # Check permission
        if not has_permission(role, permission):
            raise HTTPException(
                status_code=403,
                detail=f"Access denied. Required permission: {permission.value}"
            )
        
        # Add role to user dict
        current_user["role"] = role
        return current_user
    
    return permission_checker

def require_role(allowed_roles: List[str]):
    """Dependency to require specific role(s)"""
    async def role_checker(current_user: dict = Depends(get_current_user)):
        user_id = current_user.get("user_id") or current_user.get("id")
        if not user_id:
            raise HTTPException(status_code=401, detail="User not authenticated")
        
        role = get_user_role(user_id)
        
        if role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail=f"Access denied. Required role: {', '.join(allowed_roles)}"
            )
        
        current_user["role"] = role
        return current_user
    
    return role_checker

def check_resource_ownership(resource_user_id: str, current_user: dict) -> bool:
    """Check if user owns resource or has manage_all permission"""
    user_role = current_user.get("role") or get_user_role(current_user.get("user_id") or current_user.get("id"))
    
    # Admin can access any resource
    if user_role == "admin":
        return True
    
    # Managers with manage_all can access any resource
    if has_permission(user_role, Permission.PROJECT_MANAGE_ALL) or \
       has_permission(user_role, Permission.CONVERSATION_MANAGE_ALL) or \
       has_permission(user_role, Permission.MESSAGE_MANAGE_ALL):
        return True
    
    # Check if user owns the resource
    current_user_id = current_user.get("user_id") or current_user.get("id")
    return resource_user_id == current_user_id

def get_current_user_with_role(current_user: dict = Depends(get_current_user)):
    """Get current user with role information"""
    user_id = current_user.get("user_id") or current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="User not authenticated")
    
    role = get_user_role(user_id)
    current_user["role"] = role
    return current_user

# Convenience dependencies
require_admin = require_role(["admin"])
require_manager = require_role(["admin", "manager"])
require_user = require_role(["admin", "manager", "user"])
