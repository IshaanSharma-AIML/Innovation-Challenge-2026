# routes/auth_routes.py
from fastapi import APIRouter, HTTPException, Depends
from models import UserRegister, UserLogin
from auth import create_jwt_token, hash_password, verify_password, generate_user_id, get_current_user
from database import get_db_connection
from rbac import get_current_user_with_role

router = APIRouter(prefix="/api/auth", tags=["auth"])

@router.post("/register")
async def register(user_data: UserRegister):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    
    # Check if user already exists
    cursor.execute("SELECT id FROM users WHERE email = %s", (user_data.email,))
    if cursor.fetchone():
        raise HTTPException(status_code=409, detail="A user with this email already exists.")
    
    # Generate UUID for user ID
    user_id = generate_user_id()
    
    # Hash password with bcrypt
    hashed_password = hash_password(user_data.password)
    
    # Insert user with UUID and default role
    cursor.execute(
        "INSERT INTO users (id, name, email, password, role) VALUES (%s, %s, %s, %s, %s)",
        (user_id, user_data.name, user_data.email, hashed_password, "user")
    )
    conn.commit()
    
    token = create_jwt_token(user_id, user_data.email, "user")
    
    cursor.close()
    conn.close()
    
    return {
        "success": True, 
        "message": "User registered successfully.",
        "user": {
            "id": user_id, 
            "email": user_data.email, 
            "name": user_data.name,
            "role": "user"
        },
        "token": token
    }

@router.post("/login")
async def login(user_data: UserLogin):
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    
    # Check user credentials
    cursor.execute("SELECT id, email, name, password, role, is_active FROM users WHERE email = %s", (user_data.email,))
    user = cursor.fetchone()
    
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    # Check if user is active
    if not user.get("is_active", True):
        raise HTTPException(status_code=403, detail="Account is deactivated. Please contact administrator.")
    
    # Verify password with bcrypt
    try:
        is_password_match = verify_password(user_data.password, user["password"])
        if not is_password_match:
            raise HTTPException(status_code=401, detail="Invalid credentials")
    except Exception as e:
        print(f"Password verification error: {e}")
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    # Update last login
    role = user.get("role", "user")
    cursor.execute("UPDATE users SET last_login = NOW() WHERE id = %s", (user["id"],))
    conn.commit()
    
    token = create_jwt_token(user["id"], user["email"], role)
    
    cursor.close()
    conn.close()
    
    return {
        "success": True, 
        "message": "Login successful.",
        "user": {
            "id": user["id"], 
            "email": user["email"], 
            "name": user["name"],
            "role": role
        },
        "token": token
    }

@router.get("/me")
async def get_current_user_info(current_user: dict = Depends(get_current_user_with_role)):
    """Get current user information including role"""
    conn = get_db_connection()
    if not conn:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        user_id = current_user.get("user_id") or current_user.get("id")
        
        cursor.execute("""
            SELECT id, name, email, role, is_active, created_at, last_login
            FROM users 
            WHERE id = %s
        """, (user_id,))
        
        user = cursor.fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        
        return {
            "success": True,
            "user": {
                "id": user["id"],
                "name": user["name"],
                "email": user["email"],
                "role": user.get("role", "user"),
                "is_active": user.get("is_active", True),
                "created_at": user.get("created_at"),
                "last_login": user.get("last_login")
            }
        }
    finally:
        cursor.close()
        conn.close()