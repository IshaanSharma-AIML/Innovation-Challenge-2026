-- Migration: Add Role-Based Access Control (RBAC)
-- Run this SQL script on your database to add RBAC support
-- 
-- ⚠️  IMPORTANT: Create a backup before running this migration!
-- Run: ./backend/scripts/backup_database.sh pre_rbac_migration_$(date +%Y%m%d_%H%M%S)

-- Step 1: Add role column to users table (with IF NOT EXISTS check)
-- Check if columns already exist before adding
SET @dbname = DATABASE();
SET @tablename = "users";
SET @columnname = "role";
SET @preparedStatement = (SELECT IF(
  (
    SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
    WHERE
      (table_name = @tablename)
      AND (table_schema = @dbname)
      AND (column_name = @columnname)
  ) > 0,
  "SELECT 'Column role already exists.';",
  "ALTER TABLE users ADD COLUMN role VARCHAR(50) DEFAULT 'user' NOT NULL;"
));
PREPARE alterIfNotExists FROM @preparedStatement;
EXECUTE alterIfNotExists;
DEALLOCATE PREPARE alterIfNotExists;

-- Add is_active column if not exists
SET @columnname = "is_active";
SET @preparedStatement = (SELECT IF(
  (
    SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
    WHERE
      (table_name = @tablename)
      AND (table_schema = @dbname)
      AND (column_name = @columnname)
  ) > 0,
  "SELECT 'Column is_active already exists.';",
  "ALTER TABLE users ADD COLUMN is_active BOOLEAN DEFAULT TRUE NOT NULL;"
));
PREPARE alterIfNotExists FROM @preparedStatement;
EXECUTE alterIfNotExists;
DEALLOCATE PREPARE alterIfNotExists;

-- Add last_login column if not exists
SET @columnname = "last_login";
SET @preparedStatement = (SELECT IF(
  (
    SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
    WHERE
      (table_name = @tablename)
      AND (table_schema = @dbname)
      AND (column_name = @columnname)
  ) > 0,
  "SELECT 'Column last_login already exists.';",
  "ALTER TABLE users ADD COLUMN last_login TIMESTAMP NULL;"
));
PREPARE alterIfNotExists FROM @preparedStatement;
EXECUTE alterIfNotExists;
DEALLOCATE PREPARE alterIfNotExists;

-- Add indexes if they don't exist
CREATE INDEX IF NOT EXISTS idx_role ON users(role);
CREATE INDEX IF NOT EXISTS idx_is_active ON users(is_active);

-- Step 2: Create roles table (for role definitions and permissions)
CREATE TABLE IF NOT EXISTS roles (
    id VARCHAR(36) PRIMARY KEY,
    name VARCHAR(50) UNIQUE NOT NULL,
    description TEXT,
    permissions JSON NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Step 3: Create user_roles table (for many-to-many relationship if needed)
CREATE TABLE IF NOT EXISTS user_roles (
    id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    role_id VARCHAR(36) NOT NULL,
    assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    assigned_by VARCHAR(36),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (role_id) REFERENCES roles(id) ON DELETE CASCADE,
    UNIQUE KEY unique_user_role (user_id, role_id),
    INDEX idx_user_id (user_id),
    INDEX idx_role_id (role_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Step 4: Insert default roles with permissions
INSERT INTO roles (id, name, description, permissions) VALUES
-- Admin role: Full access
('admin-role-id', 'admin', 'Administrator with full system access', JSON_OBJECT(
    'projects', JSON_ARRAY('create', 'read', 'update', 'delete', 'manage_all'),
    'conversations', JSON_ARRAY('create', 'read', 'update', 'delete', 'manage_all'),
    'messages', JSON_ARRAY('create', 'read', 'update', 'delete', 'manage_all'),
    'users', JSON_ARRAY('create', 'read', 'update', 'delete', 'manage_all'),
    'analytics', JSON_ARRAY('read', 'export'),
    'system', JSON_ARRAY('configure', 'manage_roles', 'view_logs')
)),

-- Manager role: Manage projects and data
('manager-role-id', 'manager', 'Manager with project and data management access', JSON_OBJECT(
    'projects', JSON_ARRAY('create', 'read', 'update', 'delete', 'manage_own'),
    'conversations', JSON_ARRAY('create', 'read', 'update', 'delete', 'manage_own'),
    'messages', JSON_ARRAY('create', 'read', 'update', 'delete', 'manage_own'),
    'users', JSON_ARRAY('read'),
    'analytics', JSON_ARRAY('read', 'export'),
    'system', JSON_ARRAY()
)),

-- User role: Standard user access (default)
('user-role-id', 'user', 'Standard user with basic access', JSON_OBJECT(
    'projects', JSON_ARRAY('create', 'read', 'update', 'delete', 'manage_own'),
    'conversations', JSON_ARRAY('create', 'read', 'update', 'delete', 'manage_own'),
    'messages', JSON_ARRAY('create', 'read', 'update', 'delete', 'manage_own'),
    'users', JSON_ARRAY('read_own'),
    'analytics', JSON_ARRAY('read_own'),
    'system', JSON_ARRAY()
)),

-- Viewer role: Read-only access
('viewer-role-id', 'viewer', 'Viewer with read-only access', JSON_OBJECT(
    'projects', JSON_ARRAY('read'),
    'conversations', JSON_ARRAY('read'),
    'messages', JSON_ARRAY('read'),
    'users', JSON_ARRAY('read_own'),
    'analytics', JSON_ARRAY('read_own'),
    'system', JSON_ARRAY()
));

-- Step 5: Update existing users to have 'user' role
UPDATE users SET role = 'user' WHERE role IS NULL OR role = '';

-- Step 6: Create audit log table for role changes
CREATE TABLE IF NOT EXISTS role_audit_log (
    id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    action VARCHAR(50) NOT NULL,
    old_role VARCHAR(50),
    new_role VARCHAR(50),
    changed_by VARCHAR(36) NOT NULL,
    reason TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    INDEX idx_user_id (user_id),
    INDEX idx_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Step 7: Create project access control table (for project-level permissions)
CREATE TABLE IF NOT EXISTS project_access (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    access_level VARCHAR(50) NOT NULL DEFAULT 'read', -- 'read', 'write', 'admin'
    granted_by VARCHAR(36),
    granted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE KEY unique_project_user (project_id, user_id),
    INDEX idx_project_id (project_id),
    INDEX idx_user_id (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Verification queries (run these to verify the migration)
-- SELECT * FROM roles;
-- SELECT id, email, role, is_active FROM users LIMIT 5;
-- SHOW TABLES LIKE '%role%';
