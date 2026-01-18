-- Rollback Migration: Remove RBAC (if needed)
-- WARNING: This will remove RBAC features. Only use if you need to rollback.

-- Step 1: Drop audit log table
DROP TABLE IF EXISTS role_audit_log;

-- Step 2: Drop project access table
DROP TABLE IF EXISTS project_access;

-- Step 3: Drop user_roles table (if exists)
DROP TABLE IF EXISTS user_roles;

-- Step 4: Drop roles table
DROP TABLE IF EXISTS roles;

-- Step 5: Remove role columns from users table
ALTER TABLE users 
DROP COLUMN IF EXISTS role,
DROP COLUMN IF EXISTS is_active,
DROP COLUMN IF EXISTS last_login;

-- Step 6: Drop indexes if they exist
DROP INDEX IF EXISTS idx_role ON users;
DROP INDEX IF EXISTS idx_is_active ON users;

-- Verification
-- SELECT * FROM users LIMIT 5;
-- SHOW TABLES;
