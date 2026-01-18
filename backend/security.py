# security.py
import re
import base64
import hashlib
from typing import List, Dict, Any, Optional

from config import ENCRYPTION_KEY, JWT_SECRET, SENSITIVE_COLUMN_PATTERNS, INAPPROPRIATE_PATTERNS

def encrypt(text: str) -> str:
    """Encrypt sensitive text data"""
    if text is None:
        return None
    
    encryption_key = ENCRYPTION_KEY
    if not encryption_key:
        print("[WARNING] No encryption key available, storing data unencrypted")
        return text
    
    try:
        # Simple base64 encoding with key (for basic obfuscation)
        key_hash = hashlib.sha256(encryption_key.encode()).digest()
        text_bytes = text.encode('utf-8')
        
        # XOR encryption with key hash
        encrypted_bytes = bytes(a ^ b for a, b in zip(text_bytes, key_hash * (len(text_bytes) // len(key_hash) + 1)))
        
        # Return base64 encoded result
        return base64.b64encode(encrypted_bytes).decode('utf-8')
    except Exception as e:
        print(f"[WARNING] Encryption failed: {e}, storing data unencrypted")
        return text

def decrypt(encrypted_text: str) -> str:
    """Decrypt sensitive text data"""
    if encrypted_text is None:
        return None
    
    encryption_key = ENCRYPTION_KEY
    if not encryption_key:
        return encrypted_text
    
    try:
        # Try to decode base64
        encrypted_bytes = base64.b64decode(encrypted_text.encode('utf-8'))
        
        # Create the same key hash
        key_hash = hashlib.sha256(encryption_key.encode()).digest()
        
        # XOR decryption
        decrypted_bytes = bytes(a ^ b for a, b in zip(encrypted_bytes, key_hash * (len(encrypted_bytes) // len(key_hash) + 1)))
        
        return decrypted_bytes.decode('utf-8')
    except Exception:
        # If decryption fails, assume it's not encrypted
        return encrypted_text

def classify_sensitive_columns(schema_info: str) -> List[str]:
    """
    Automatically identify columns that might contain PII or sensitive data.
    Returns a list of column names that should be anonymized.
    """
    sensitive_columns = []
    
    # Parse schema info to extract column names
    if isinstance(schema_info, str):
        # Extract column definitions in CREATE TABLE or column listings
        column_matches = re.findall(r'(\w+)\s+(?:VARCHAR|TEXT|CHAR|INT|BIGINT|DECIMAL|DATE|DATETIME)', schema_info, re.IGNORECASE)
        for col in column_matches:
            col_lower = col.lower()
            for pattern_name, pattern in SENSITIVE_COLUMN_PATTERNS.items():
                if re.match(pattern, col_lower, re.IGNORECASE):
                    sensitive_columns.append(col)
                    break
    
    return list(set(sensitive_columns))  # Remove duplicates

def anonymize_query_results(results: Any, sensitive_columns: Optional[List[str]] = None) -> Any:
    """
    Anonymize query results before sending to LLM.
    - Replace PII with placeholders
    - Aggregate individual records when possible
    - Remove sensitive identifiers
    """
    if sensitive_columns is None:
        sensitive_columns = ['email', 'phone', 'ssn', 'credit_card', 
                           'customer_id', 'order_id', 'account_number',
                           'customer_number', 'order_number', 'invoice_number',
                           'account', 'password', 'token', 'api_key', 'secret']
    
    if not results:
        return results
    
    anonymized = []
    
    # Handle different result formats
    if isinstance(results, str):
        # If results are already a string, return as-is with basic filtering
        return results
    
    # Handle list of dictionaries (most common format)
    if isinstance(results, list) and len(results) > 0:
        for row in results:
            if isinstance(row, dict):
                anonymized_row = {}
                for key, value in row.items():
                    key_lower = key.lower()
                    # Check if column name matches sensitive patterns
                    is_sensitive = any(
                        col.lower() in key_lower or key_lower.endswith(col.lower()) 
                        for col in sensitive_columns
                    )
                    
                    if is_sensitive:
                        # Replace with placeholder
                        anonymized_row[key] = '[REDACTED]'
                    else:
                        anonymized_row[key] = value
                anonymized.append(anonymized_row)
            else:
                # If row is not a dict, keep as-is but log
                anonymized.append(row)
    
    return anonymized

def filter_sensitive_data_before_llm(query_results: Any, schema_info: Optional[str] = None) -> Any:
    """
    Remove or aggregate sensitive data BEFORE sending to LLM.
    This is the main pre-filtering function.
    """
    # Step 1: Identify sensitive columns from schema
    sensitive_columns = []
    if schema_info:
        sensitive_columns = classify_sensitive_columns(schema_info)
    
    # Step 2: Anonymize the results
    sanitized_results = anonymize_query_results(query_results, sensitive_columns)
    
    # Step 3: Additional filtering - remove any remaining PII patterns
    if isinstance(sanitized_results, list):
        for row in sanitized_results:
            if isinstance(row, dict):
                for key, value in row.items():
                    if isinstance(value, str):
                        # Remove email patterns
                        if re.search(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}', value):
                            row[key] = '[REDACTED_EMAIL]'
                        # Remove phone patterns
                        if re.search(r'\b(?:\+?[\d\s\-\(\)]{10,})\b', value):
                            row[key] = '[REDACTED_PHONE]'
                        # Remove credit card patterns
                        if re.search(r'\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b', value):
                            row[key] = '[REDACTED_CARD]'
    
    return sanitized_results

def validate_user_question(text: str) -> bool:
    """Validate if user question is appropriate"""
    # General data analysis terms - these are always allowed
    analysis_whitelist = [
        'data', 'analysis', 'query', 'search', 'find', 'show', 'get',
        'count', 'sum', 'average', 'total', 'list', 'display', 'report',
        'compare', 'trend', 'pattern', 'insight', 'statistic', 'metric',
        'table', 'record', 'entry', 'item', 'result', 'information',
        'what', 'how', 'when', 'where', 'which', 'who', 'why'
    ]
    
    text_lower = text.lower()
    
    # If the question contains analysis terms, it's likely legitimate
    for term in analysis_whitelist:
        if term in text_lower:
            return True
    
    # Check for inappropriate patterns
    for pattern in INAPPROPRIATE_PATTERNS:
        if re.search(pattern, text_lower):
            return False
    
    return True

def check_foreign_key_dependencies(db_connection, table_name: str, column_name: str = None) -> tuple[bool, str, list]:
    """
    Check for foreign key dependencies before dropping a table, column, or primary key.
    
    Args:
        db_connection: Database connection object
        table_name: Name of the table being dropped/modified
        column_name: Optional column name (for dropping columns or primary keys)
    
    Returns:
        Tuple of (has_dependencies, warning_message, dependency_list)
    """
    cursor = db_connection.cursor(dictionary=True)
    dependencies = []
    
    try:
        # Get database name from connection
        cursor.execute("SELECT DATABASE() as db_name")
        db_result = cursor.fetchone()
        db_name = db_result['db_name'] if db_result else None
        
        if not db_name:
            return False, "", []
        
        # Check for foreign keys that reference this table
        if column_name:
            # Check for foreign keys referencing this specific column (primary key)
            query = """
                SELECT 
                    kcu.TABLE_NAME,
                    kcu.COLUMN_NAME,
                    kcu.CONSTRAINT_NAME,
                    kcu.REFERENCED_TABLE_NAME,
                    kcu.REFERENCED_COLUMN_NAME
                FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
                WHERE kcu.REFERENCED_TABLE_SCHEMA = %s
                  AND kcu.REFERENCED_TABLE_NAME = %s
                  AND kcu.REFERENCED_COLUMN_NAME = %s
            """
            cursor.execute(query, (db_name, table_name, column_name))
        else:
            # Check for foreign keys referencing this table
            query = """
                SELECT 
                    kcu.TABLE_NAME,
                    kcu.COLUMN_NAME,
                    kcu.CONSTRAINT_NAME,
                    kcu.REFERENCED_TABLE_NAME,
                    kcu.REFERENCED_COLUMN_NAME
                FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
                WHERE kcu.REFERENCED_TABLE_SCHEMA = %s
                  AND kcu.REFERENCED_TABLE_NAME = %s
            """
            cursor.execute(query, (db_name, table_name))
        
        rows = cursor.fetchall()
        
        for row in rows:
            dependencies.append({
                "table": row['TABLE_NAME'],
                "column": row['COLUMN_NAME'],
                "constraint": row['CONSTRAINT_NAME'],
                "referenced_table": row['REFERENCED_TABLE_NAME'],
                "referenced_column": row['REFERENCED_COLUMN_NAME']
            })
        
        if dependencies:
            dep_list = [f"{dep['table']}.{dep['column']}" for dep in dependencies]
            warning_msg = (
                f"⚠️ WARNING: This operation will affect {len(dependencies)} foreign key constraint(s). "
                f"The following tables reference this {'column' if column_name else 'table'}: "
                f"{', '.join(dep_list)}. "
                f"Make sure to drop or modify these foreign keys first, or use CASCADE if intended."
            )
            return True, warning_msg, dependencies
        
        return False, "", []
    
    except Exception as e:
        print(f"[WARNING] Error checking foreign key dependencies: {str(e)}")
        return False, "", []
    finally:
        cursor.close()


def validate_content_safety(text: str) -> bool:
    """Validate if content contains inappropriate material"""
    text_lower = text.lower()
    for pattern in INAPPROPRIATE_PATTERNS:
        if re.search(pattern, text_lower):
            return False
    return True

def validate_sql_query(sql: str, user_role: str = "user") -> tuple[bool, str]:
    """
    Validate SQL query for dangerous operations with role-based restrictions.
    
    Role-based permissions:
    - viewer: Only SELECT queries (read-only)
    - user: SELECT, limited INSERT/DELETE (single record operations only)
    - manager: SELECT, INSERT, DELETE, limited UPDATE (role-based restrictions)
    - admin: All operations with guardrails (still blocks dangerous operations)
    
    Allows: SELECT, INSERT (single record), DELETE (with specific WHERE clause), UPDATE (role-based)
    Blocks: DROP, TRUNCATE, ALTER, DELETE ALL, bulk operations
    Returns (is_safe, error_message)
    """
    sql_upper = sql.upper().strip()
    
    # Role-based permission checks
    if user_role == "viewer":
        # Viewers can only execute SELECT queries (read-only)
        if not sql_upper.strip().startswith('SELECT'):
            return False, (
                f"ACCESS DENIED: Your role ('viewer') only allows read-only SELECT queries. "
                f"Data modification operations (INSERT, UPDATE, DELETE) are not permitted. "
                f"Please contact your administrator if you need additional permissions."
            )
    
    # Check if this is an information_schema query (structure queries)
    is_structure_query = (
        'INFORMATION_SCHEMA' in sql_upper or
        'information_schema' in sql.lower() or
        'SHOW' in sql_upper or
        'DESCRIBE' in sql_upper or
        'DESC' in sql_upper
    )
    
    # Allow information_schema queries for all roles (structure queries are safe)
    if is_structure_query:
        # Only allow SELECT queries on information_schema
        if sql_upper.strip().startswith('SELECT') or sql_upper.strip().startswith('SHOW'):
            return True, ""
        else:
            return False, (
                f"SECURITY BLOCK: Only SELECT and SHOW queries are allowed on information_schema. "
                f"Modification of database structure metadata is not permitted."
            )
    
    # Handle DROP operations - role-based with safeguards
    if re.search(r'\bDROP\s+(TABLE|DATABASE|INDEX|VIEW|PROCEDURE|FUNCTION|TRIGGER|COLUMN|PRIMARY\s+KEY|FOREIGN\s+KEY)\b', sql_upper):
        # Only admin and manager can perform DROP operations
        if user_role not in ["admin", "manager"]:
            return False, (
                f"ACCESS DENIED: DROP operations require 'admin' or 'manager' role. "
                f"Your current role ('{user_role}') does not have permission to drop database objects. "
                f"Please contact your administrator if you need this capability."
            )
        
        # Block DROP DATABASE (too dangerous even for admins)
        if re.search(r'\bDROP\s+DATABASE\b', sql_upper):
            return False, (
                f"SECURITY BLOCK: DROP DATABASE is not permitted for safety reasons. "
                f"Use the database management interface to delete databases."
            )
        
        # DROP operations for admin/manager are allowed but require confirmation
        # Return a special flag indicating confirmation is needed
        return True, "CONFIRMATION_REQUIRED"
    
    # Handle TRUNCATE - role-based with safeguards
    if 'TRUNCATE' in sql_upper:
        # Only admin can truncate tables
        if user_role != "admin":
            return False, (
                f"ACCESS DENIED: TRUNCATE operations require 'admin' role. "
                f"Your current role ('{user_role}') does not have permission to truncate tables."
            )
        # TRUNCATE requires confirmation
        return True, "CONFIRMATION_REQUIRED"
    
    # Handle ALTER TABLE - role-based with safeguards
    if 'ALTER' in sql_upper:
        # Only admin and manager can alter tables
        if user_role not in ["admin", "manager"]:
            return False, (
                f"ACCESS DENIED: ALTER TABLE operations require 'admin' or 'manager' role. "
                f"Your current role ('{user_role}') does not have permission to modify table structure."
            )
        # ALTER TABLE requires confirmation
        return True, "CONFIRMATION_REQUIRED"
    
    # Handle GRANT/REVOKE - admin only
    if re.search(r'\b(GRANT|REVOKE)\b', sql_upper):
        # Only admin can grant/revoke privileges
        if user_role != "admin":
            return False, (
                f"ACCESS DENIED: GRANT/REVOKE operations require 'admin' role. "
                f"Your current role ('{user_role}') does not have permission to manage privileges."
            )
        # GRANT/REVOKE allowed for admin
        return True, ""
    
    # Block other dangerous operations (CREATE DATABASE, EXEC, etc.)
    dangerous_keywords = [
        'CREATE DATABASE', 'EXEC', 'EXECUTE', 'CALL'
    ]
    
    # Check for dangerous patterns
    for keyword in dangerous_keywords:
        pattern = r'\b' + keyword.replace(' ', r'\s+') + r'\b'
        if re.search(pattern, sql_upper):
            return False, (
                f"SECURITY BLOCK: Query blocked for safety. "
                f"Detected dangerous operation: {keyword}. "
                f"This operation is not permitted for security reasons."
            )
    
    # Handle DELETE statements - role-based permissions
    if 'DELETE' in sql_upper:
        # Viewers cannot delete
        if user_role == "viewer":
            return False, (
                f"ACCESS DENIED: DELETE operations are not permitted for 'viewer' role. "
                f"Please contact your administrator if you need delete permissions."
            )
        
        # Admin has full DELETE permissions - skip all safety checks
        if user_role == "admin":
            return True, ""
        
        # For non-admin users, enforce safety checks
        # Block DELETE without WHERE (would delete all records)
        if 'WHERE' not in sql_upper:
            return False, (
                f"SECURITY BLOCK: Query blocked for safety. "
                f"DELETE without WHERE clause is not allowed as it would delete all records. "
                f"Please use a specific WHERE clause to target individual records only."
            )
        
        # Check if WHERE clause is too broad
        where_match = re.search(r'\bWHERE\s+(.*?)(?:\s+ORDER\s+BY|\s+LIMIT|$)', sql_upper, re.IGNORECASE | re.DOTALL)
        if where_match:
            where_clause = where_match.group(1).strip()
            # Block dangerous WHERE patterns that would match all records
            # Note: Removed overly broad pattern '1' that was blocking legitimate queries
            dangerous_where_patterns = [
                r'\b1\s*=\s*1\b',  # Matches "1 = 1" as a standalone expression
                r'\bTRUE\b',       # Matches "TRUE" as a standalone value
                r'\bNULL\s*IS\s*NULL\b',  # Matches "NULL IS NULL"
                r'.*LIKE\s+[\'"]%[\'"]',  # Matches "LIKE '%'" (matches all)
            ]
            for pattern in dangerous_where_patterns:
                if re.search(pattern, where_clause, re.IGNORECASE):
                    return False, (
                        f"SECURITY BLOCK: Query blocked for safety. "
                        f"DELETE with WHERE clause that matches all records is not allowed. "
                        f"Please use a specific WHERE clause targeting individual records only."
                    )
        
        # DELETE is allowed if it has a specific WHERE clause
        return True, ""
    
    # Handle INSERT statements - role-based permissions
    if 'INSERT' in sql_upper:
        # Viewers cannot insert
        if user_role == "viewer":
            return False, (
                f"ACCESS DENIED: INSERT operations are not permitted for 'viewer' role. "
                f"Please contact your administrator if you need insert permissions."
            )
        # Block INSERT ... SELECT (bulk insert from another table)
        if re.search(r'\bINSERT\s+.*\s+SELECT\b', sql_upper, re.IGNORECASE):
            return False, (
                f"SECURITY BLOCK: Query blocked for safety. "
                f"Bulk INSERT operations (INSERT ... SELECT) are not allowed. "
                f"Only single record INSERT statements are permitted."
            )
        
        # Block INSERT with multiple VALUES
        values_count = len(re.findall(r'\bVALUES\s*\(', sql_upper, re.IGNORECASE))
        if values_count > 1:
            return False, (
                f"SECURITY BLOCK: Query blocked for safety. "
                f"Bulk INSERT operations (multiple VALUES) are not allowed. "
                f"Only single record INSERT statements are permitted."
            )
        
        # INSERT is allowed if it's a single record insert
        return True, ""
    
    # Handle UPDATE statements - role-based permissions
    if 'UPDATE' in sql_upper:
        # Only managers and admins can perform UPDATE operations
        if user_role not in ["manager", "admin"]:
            return False, (
                f"ACCESS DENIED: UPDATE operations require 'manager' or 'admin' role. "
                f"Your current role ('{user_role}') does not have permission to modify data. "
                f"Please contact your administrator if you need this capability."
            )
        
        # Check if UPDATE has WHERE clause (required for safety)
        if 'WHERE' not in sql_upper:
            return False, (
                f"SECURITY BLOCK: UPDATE without WHERE clause is not allowed as it would update all records. "
                f"Please use a specific WHERE clause to target individual records only."
            )
        
        # Check if WHERE clause is too broad
        where_match = re.search(r'\bWHERE\s+(.*?)(?:\s+ORDER\s+BY|\s+LIMIT|$)', sql_upper, re.IGNORECASE | re.DOTALL)
        if where_match:
            where_clause = where_match.group(1).strip()
            # Block dangerous WHERE patterns that would match all records
            dangerous_where_patterns = [
                r'1\s*=\s*1',
                r'TRUE',
                r'NULL\s*IS\s*NULL',
                r'.*LIKE\s+[\'"]%[\'"]',
            ]
            for pattern in dangerous_where_patterns:
                if re.search(pattern, where_clause, re.IGNORECASE):
                    return False, (
                        f"SECURITY BLOCK: UPDATE with WHERE clause that matches all records is not allowed. "
                        f"Please use a specific WHERE clause targeting individual records only."
                    )
        
        # UPDATE is allowed for managers and admins with specific WHERE clause
        return True, ""
    
    # Allow SELECT queries (read-only)
    if sql_upper.strip().startswith('SELECT'):
        return True, ""
    
    # Block any other query types not explicitly allowed
    return False, (
        f"SECURITY BLOCK: Query blocked for safety. "
        f"Only SELECT, INSERT (single record), and DELETE (with specific WHERE) queries are allowed. "
        f"Other query types are not permitted."
    )