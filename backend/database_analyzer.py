# database_analyzer.py
import re
import json
import base64
import matplotlib
matplotlib.use('Agg')  # Use non-interactive backend
import matplotlib.pyplot as plt
import seaborn as sns
import pandas as pd
import numpy as np
from decimal import Decimal
from datetime import datetime, date
from typing import Dict, List, Any, Optional, Tuple
from io import BytesIO
from sqlalchemy import text
from langchain_community.utilities import SQLDatabase

# Import create_sql_query_chain - try multiple paths for compatibility
create_sql_query_chain = None
import_error_details = []
try:
    # LangChain 0.1.0+ standard path
    from langchain.chains.sql_database.query import create_sql_query_chain  # type: ignore
    print("[DEBUG] Successfully imported create_sql_query_chain from langchain.chains.sql_database.query")
except ImportError as e:
    import_error_details.append(f"langchain.chains.sql_database.query: {str(e)}")
    try:
        # Alternative path in langchain-community
        from langchain_community.chains.sql_database.query import create_sql_query_chain  # type: ignore
        print("[DEBUG] Successfully imported create_sql_query_chain from langchain_community.chains.sql_database.query")
    except ImportError as e2:
        import_error_details.append(f"langchain_community.chains.sql_database.query: {str(e2)}")
        try:
            # Fallback for older versions
            from langchain.chains import create_sql_query_chain  # type: ignore
            print("[DEBUG] Successfully imported create_sql_query_chain from langchain.chains")
        except ImportError as e3:
            import_error_details.append(f"langchain.chains: {str(e3)}")
            # If all imports fail, create_sql_query_chain will be None
            print("[WARNING] Could not import create_sql_query_chain from any known location.")
            print("[WARNING] Import attempts failed:")
            for error_detail in import_error_details:
                print(f"  - {error_detail}")
            print("[WARNING] Please ensure langchain-community is installed: pip install langchain-community")

from config import GROQ_API_KEY, GROQ_MODEL, CHART_COLORS
from database import create_sqlalchemy_engine
from security import validate_sql_query, validate_content_safety, check_foreign_key_dependencies
from utils.llm_wrapper import create_groq_llm_wrapper
from utils.helpers import parse_query_result, format_results_for_llm, remove_sql_blocks_and_tables, is_database_structure_query
from rate_limiting import invoke_llm_with_retry_sync

class DatabaseAnalyzer:
    def __init__(self, db_host: str, db_user: str, db_password: str, db_name: str, db_port: str = "3306"):
        print(f"[DEBUG] DatabaseAnalyzer: Initializing connection...")
        
        # Create SQLAlchemy engine
        self.engine = create_sqlalchemy_engine(db_host, db_user, db_password, db_name, db_port)
        
        # Initialize SQLDatabase
        self.db = SQLDatabase(self.engine, sample_rows_in_table_info=3)
        
        # Initialize GROQ LLM wrapper
        if not GROQ_API_KEY:
            raise ValueError("GROQ_API_KEY environment variable is required")
        
        if not GROQ_MODEL:
            raise ValueError("GROQ_MODEL environment variable is required. Please set it in your .env file.")
        
        # Use optimized temperature: 0.0 for SQL generation (precision), 0.3 for analysis (creativity)
        # We'll use 0.0 for SQL queries and create a separate instance for analysis
        self.llm = create_groq_llm_wrapper(GROQ_MODEL, 0.0, max_tokens=8192)
        # Separate LLM instance for analysis with slightly higher temperature for better explanations
        self.analysis_llm = create_groq_llm_wrapper(GROQ_MODEL, 0.3, max_tokens=8192)
        
        # SQL pattern cache for consistency
        self.sql_patterns = {
            "monthly_sales": "SELECT DATE_FORMAT(created_at, '%Y-%m') AS month, SUM(CAST(JSON_UNQUOTE(JSON_EXTRACT(grandtotal, '$.paid_amount')) AS DECIMAL(10,2))) AS sales_amount FROM {table} WHERE created_at IS NOT NULL GROUP BY month ORDER BY month",
            "monthly_sales_analysis": "SELECT DATE_FORMAT(created_at, '%Y-%m') AS month, SUM(CAST(JSON_UNQUOTE(JSON_EXTRACT(grandtotal, '$.paid_amount')) AS DECIMAL(10,2))) AS sales_amount FROM {table} WHERE created_at IS NOT NULL GROUP BY month ORDER BY month",
            "sales_analysis": "SELECT DATE_FORMAT(created_at, '%Y-%m') AS month, SUM(CAST(JSON_UNQUOTE(JSON_EXTRACT(grandtotal, '$.paid_amount')) AS DECIMAL(10,2))) AS sales_amount FROM {table} WHERE created_at IS NOT NULL GROUP BY month ORDER BY month",
            "daily_sales": "SELECT DATE_FORMAT(created_at, '%Y-%m-%d') AS day, SUM(CAST(JSON_UNQUOTE(JSON_EXTRACT(grandtotal, '$.paid_amount')) AS DECIMAL(10,2))) AS sales_amount FROM {table} WHERE created_at IS NOT NULL GROUP BY day ORDER BY day",
            "yearly_sales": "SELECT DATE_FORMAT(created_at, '%Y') AS year, SUM(CAST(JSON_UNQUOTE(JSON_EXTRACT(grandtotal, '$.paid_amount')) AS DECIMAL(10,2))) AS sales_amount FROM {table} WHERE created_at IS NOT NULL GROUP BY year ORDER BY year",
            "count_by_category": "SELECT category, COUNT(*) AS record_count FROM {table} GROUP BY category ORDER BY record_count DESC",
            "total_revenue": "SELECT SUM(CAST(JSON_UNQUOTE(JSON_EXTRACT(grandtotal, '$.paid_amount')) AS DECIMAL(10,2))) AS total_revenue FROM {table}",
            "average_order": "SELECT AVG(CAST(JSON_UNQUOTE(JSON_EXTRACT(grandtotal, '$.paid_amount')) AS DECIMAL(10,2))) AS avg_order_value FROM {table}",
            "top_products": "SELECT product_name, COUNT(*) AS order_count, SUM(CAST(JSON_UNQUOTE(JSON_EXTRACT(grandtotal, '$.paid_amount')) AS DECIMAL(10,2))) AS total_sales FROM {table} GROUP BY product_name ORDER BY total_sales DESC LIMIT 10"
        }
        
        # Set system prompt
        self.system_prompt = """You are an expert SQL query generator specializing in MySQL/MariaDB syntax. Your primary role is to generate accurate, syntactically correct SQL queries.

CRITICAL SQL GENERATION RULES:
1. **MOST IMPORTANT: Use the EXACT table names and column names that the user specifies in their question**
   - If the user says "countries table", use "countries" - DO NOT change to "locations" or any other table
   - If the user says "drop column country_id", use "country_id" - DO NOT change to another column name
   - DO NOT "correct" or "fix" the user's table/column names even if you think they're wrong
   - Follow the user's request exactly - the database will validate and return an error if names are wrong
2. ALWAYS use MySQL/MariaDB syntax - never PostgreSQL, SQLite, or other database syntax
3. Table and column names: Use the EXACT names from the user's question FIRST, then verify against schema
   - If user specifies a table/column, use it exactly as specified
   - If the table/column doesn't exist in schema, use the user's name anyway - let the database error handle it
3. String literals: Always use single quotes 'text', never double quotes
4. Date functions: Use DATE_FORMAT(date_column, '%Y-%m-%d') for formatting, CURDATE() for current date, NOW() for current datetime
5. JSON handling: Use JSON_EXTRACT(column, '$.field') and JSON_UNQUOTE() for JSON columns
6. Data types: Use CAST(value AS DECIMAL(10,2)) for money, CAST(value AS INT) for integers
7. Aggregations: Use COUNT(*), SUM(), AVG(), MAX(), MIN() with GROUP BY when needed
8. WHERE clauses: Use proper comparison operators (=, !=, <, >, <=, >=, LIKE, IN, BETWEEN)
9. JOINs: Use INNER JOIN, LEFT JOIN, RIGHT JOIN with ON clause (e.g., JOIN table2 ON table1.id = table2.id)
10. ORDER BY: Always include ORDER BY for predictable results
11. LIMIT: ONLY use LIMIT when the user explicitly requests a specific number (e.g., "top 5", "first 10", "limit to 3"). For "list", "show all", "get all", or "provide list" queries, DO NOT add LIMIT - return ALL records.
12. Aliases: Use AS keyword for column aliases (e.g., SELECT COUNT(*) AS total_count)

COMMON SQL ERRORS TO AVOID:
- Do NOT use double quotes for strings (use single quotes)
- Do NOT use PostgreSQL functions like STRFTIME, CURRENT_DATE (use DATE_FORMAT, CURDATE)
- Do NOT forget to escape single quotes in strings (use '' for a single quote)
- Do NOT use table aliases without defining them
- Do NOT mix column names with table prefixes incorrectly
- Do NOT forget WHERE clause when filtering data

SECURITY RULES:
- Do not include SQL queries or table names in user-facing responses
- Do not show raw query results or technical details to users
- Provide natural language explanations and insights with accurate data

CONTENT MODERATION RULES:
- Never generate, describe, or reference adult content, pornography, or sexually explicit material
- Never provide information about illegal activities, drugs, violence, or harmful content
- Never share inappropriate, offensive, or NSFW (Not Safe For Work) content
- If asked about inappropriate topics, politely redirect to project-related questions
- Maintain professional, family-friendly language at all times
- Focus on legitimate data analysis and insights relevant to the project context

JSON DATA HANDLING:
- If a column contains JSON data (like grandtotal), use JSON_EXTRACT() to get specific fields
- For revenue calculations, use: CAST(JSON_UNQUOTE(JSON_EXTRACT(grandtotal, '$.paid_amount')) AS DECIMAL(10,2))
- Always check if columns contain JSON before using them in calculations

Your role is to generate syntactically correct MySQL/MariaDB SQL queries that accurately answer user questions."""
        
        if create_sql_query_chain is None:
            raise ImportError(
                "create_sql_query_chain could not be imported. "
                "Please install langchain-community: pip install langchain-community"
            )
        self.chain = create_sql_query_chain(self.llm, self.db)
        
        # Store last SQL query for column name inference
        self._last_sql_query = None

    def detect_question_pattern(self, question: str) -> Optional[str]:
        """Detect the type of question to use consistent SQL patterns"""
        question_lower = question.lower()
        
        # Sales analysis patterns (highest priority)
        if any(word in question_lower for word in ['sales analysis', 'sales data', 'monthly sales', 'sales breakdown']):
            return "monthly_sales_analysis"
        
        # Monthly sales patterns
        if any(word in question_lower for word in ['monthly', 'month', 'by month', 'each month']):
            if any(word in question_lower for word in ['sales', 'revenue', 'income', 'earnings']):
                return "monthly_sales"
        
        # Sales analysis patterns
        if any(word in question_lower for word in ['analysis', 'breakdown', 'trends', 'performance']):
            if any(word in question_lower for word in ['sales', 'revenue', 'income', 'earnings']):
                return "sales_analysis"
        
        # Daily sales patterns
        if any(word in question_lower for word in ['daily', 'day', 'by day', 'each day']):
            if any(word in question_lower for word in ['sales', 'revenue', 'income', 'earnings']):
                return "daily_sales"
        
        # Yearly sales patterns
        if any(word in question_lower for word in ['yearly', 'year', 'by year', 'each year', 'annual']):
            if any(word in question_lower for word in ['sales', 'revenue', 'income', 'earnings']):
                return "yearly_sales"
        
        # Count patterns
        if any(word in question_lower for word in ['count', 'number of', 'how many', 'total count']):
            if any(word in question_lower for word in ['category', 'type', 'group']):
                return "count_by_category"
        
        # Total revenue patterns
        if any(word in question_lower for word in ['total', 'sum', 'overall', 'grand total']):
            if any(word in question_lower for word in ['revenue', 'sales', 'income', 'earnings']):
                return "total_revenue"
        
        # Average patterns
        if any(word in question_lower for word in ['average', 'avg', 'mean']):
            if any(word in question_lower for word in ['order', 'sale', 'transaction']):
                return "average_order"
        
        # Top products patterns
        if any(word in question_lower for word in ['top', 'best', 'highest', 'most popular', 'leading']):
            if any(word in question_lower for word in ['product', 'item', 'service']):
                return "top_products"
        
        return None

    def _handle_structure_query(self, question: str, user_role: str = "user") -> Tuple[Optional[List[Dict]], str, float]:
        """
        Handle database structure queries (primary keys, foreign keys, indexes, table structure).
        Uses information_schema to retrieve database structure information.
        """
        try:
            question_lower = question.lower()
            
            # Extract database name from engine
            db_name = self.engine.url.database
            
            # Determine what structure information is being requested
            with self.engine.connect() as connection:
                from sqlalchemy import text
                
                if any(keyword in question_lower for keyword in ['primary key', 'pk']):
                    # Get primary keys
                    query = text(f"""
                        SELECT 
                            TABLE_NAME,
                            COLUMN_NAME,
                            ORDINAL_POSITION,
                            CONSTRAINT_NAME
                        FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
                        WHERE TABLE_SCHEMA = :db_name
                            AND CONSTRAINT_NAME = 'PRIMARY'
                        ORDER BY TABLE_NAME, ORDINAL_POSITION
                    """)
                    result = connection.execute(query, {"db_name": db_name})
                    rows = result.fetchall()
                    
                    structure_data = []
                    for row in rows:
                        structure_data.append({
                            "table": row[0],
                            "column": row[1],
                            "position": row[2],
                            "constraint": row[3]
                        })
                    
                    if structure_data:
                        analysis = "## Primary Keys\n\n"
                        current_table = None
                        for item in structure_data:
                            if current_table != item["table"]:
                                if current_table is not None:
                                    analysis += "\n"
                                analysis += f"### Table: `{item['table']}`\n"
                                current_table = item["table"]
                            analysis += f"- **{item['column']}** (Position: {item['position']})\n"
                    else:
                        analysis = "No primary keys found in the database."
                    
                    return structure_data, analysis, 1.0
                
                elif any(keyword in question_lower for keyword in ['foreign key', 'fk', 'reference', 'relationship']):
                    # Get foreign keys
                    query = text(f"""
                        SELECT 
                            TABLE_NAME,
                            COLUMN_NAME,
                            REFERENCED_TABLE_NAME,
                            REFERENCED_COLUMN_NAME,
                            CONSTRAINT_NAME
                        FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
                        WHERE TABLE_SCHEMA = :db_name
                            AND REFERENCED_TABLE_NAME IS NOT NULL
                        ORDER BY TABLE_NAME, CONSTRAINT_NAME
                    """)
                    result = connection.execute(query, {"db_name": db_name})
                    rows = result.fetchall()
                    
                    structure_data = []
                    for row in rows:
                        structure_data.append({
                            "table": row[0],
                            "column": row[1],
                            "referenced_table": row[2],
                            "referenced_column": row[3],
                            "constraint": row[4]
                        })
                    
                    if structure_data:
                        analysis = "## Foreign Keys\n\n"
                        current_table = None
                        for item in structure_data:
                            if current_table != item["table"]:
                                if current_table is not None:
                                    analysis += "\n"
                                analysis += f"### Table: `{item['table']}`\n"
                                current_table = item["table"]
                            analysis += f"- **{item['column']}** → `{item['referenced_table']}`.{item['referenced_column']}\n"
                    else:
                        analysis = "No foreign keys found in the database."
                    
                    return structure_data, analysis, 1.0
                
                elif any(keyword in question_lower for keyword in ['index', 'indexes', 'indices']):
                    # Get indexes (excluding primary keys)
                    query = text(f"""
                        SELECT 
                            TABLE_NAME,
                            INDEX_NAME,
                            COLUMN_NAME,
                            NON_UNIQUE,
                            SEQ_IN_INDEX
                        FROM INFORMATION_SCHEMA.STATISTICS
                        WHERE TABLE_SCHEMA = :db_name
                            AND INDEX_NAME != 'PRIMARY'
                        ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX
                    """)
                    result = connection.execute(query, {"db_name": db_name})
                    rows = result.fetchall()
                    
                    structure_data = []
                    for row in rows:
                        structure_data.append({
                            "table": row[0],
                            "index": row[1],
                            "column": row[2],
                            "non_unique": row[3] == 1,
                            "sequence": row[4]
                        })
                    
                    if structure_data:
                        analysis = "## Indexes\n\n"
                        current_table_index = None
                        for item in structure_data:
                            table_index = f"{item['table']}.{item['index']}"
                            if current_table_index != table_index:
                                if current_table_index is not None:
                                    analysis += "\n"
                                unique_text = "UNIQUE" if not item["non_unique"] else "NON-UNIQUE"
                                analysis += f"### Table: `{item['table']}` - Index: `{item['index']}` ({unique_text})\n"
                                current_table_index = table_index
                            analysis += f"- {item['column']} (Position: {item['sequence']})\n"
                    else:
                        analysis = "No indexes found in the database (excluding primary keys)."
                    
                    return structure_data, analysis, 1.0
                
                else:
                    # General table structure query
                    query = text(f"""
                        SELECT 
                            TABLE_NAME,
                            COLUMN_NAME,
                            DATA_TYPE,
                            IS_NULLABLE,
                            COLUMN_DEFAULT,
                            CHARACTER_MAXIMUM_LENGTH,
                            NUMERIC_PRECISION,
                            COLUMN_KEY,
                            EXTRA
                        FROM INFORMATION_SCHEMA.COLUMNS
                        WHERE TABLE_SCHEMA = :db_name
                        ORDER BY TABLE_NAME, ORDINAL_POSITION
                    """)
                    result = connection.execute(query, {"db_name": db_name})
                    rows = result.fetchall()
                    
                    structure_data = []
                    current_table = None
                    analysis = "## Database Structure\n\n"
                    
                    for row in rows:
                        table_name = row[0]
                        if current_table != table_name:
                            if current_table is not None:
                                analysis += "\n"
                            analysis += f"### Table: `{table_name}`\n\n"
                            current_table = table_name
                        
                        col_name = row[1]
                        data_type = row[2]
                        is_nullable = row[3]
                        default = row[4]
                        max_length = row[5]
                        precision = row[6]
                        column_key = row[7]  # PRI, UNI, MUL
                        extra = row[8]  # auto_increment, etc.
                        
                        # Format data type
                        if max_length:
                            type_str = f"{data_type}({max_length})"
                        elif precision:
                            type_str = f"{data_type}({precision})"
                        else:
                            type_str = data_type
                        
                        # Build column description
                        col_info = f"- **{col_name}**: `{type_str}`"
                        if column_key == 'PRI':
                            col_info += " [PRIMARY KEY]"
                        elif column_key == 'UNI':
                            col_info += " [UNIQUE]"
                        elif column_key == 'MUL':
                            col_info += " [INDEXED]"
                        
                        if is_nullable == 'NO':
                            col_info += " NOT NULL"
                        
                        if default:
                            col_info += f" DEFAULT {default}"
                        
                        if extra:
                            col_info += f" {extra.upper()}"
                        
                        analysis += col_info + "\n"
                        
                        structure_data.append({
                            "table": table_name,
                            "column": col_name,
                            "data_type": data_type,
                            "is_nullable": is_nullable,
                            "default": default,
                            "column_key": column_key,
                            "extra": extra
                        })
                    
                    return structure_data, analysis, 1.0
                    
        except Exception as e:
            error_msg = f"Error retrieving database structure: {str(e)}"
            print(f"[ERROR] {error_msg}")
            return None, error_msg, 0.2

    def execute_query(self, question: str, project_context: str = "", user_role: str = "user") -> Tuple[Optional[List[Dict]], str, float]:
        """Execute a natural language query against the database
        
        Returns:
            Tuple of (results, analysis_text, accuracy_score)
            accuracy_score: float between 0.0 and 1.0 (100%)
        """
        try:
            # Initialize accuracy tracking
            accuracy_factors = {
                'sql_generated': False,  # Did we generate SQL?
                'sql_valid': False,  # Is SQL syntactically valid?
                'query_executed': False,  # Did query execute successfully?
                'has_results': False,  # Did we get results?
                'corrections_needed': 0,  # Number of correction attempts
                'response_quality': 0.0  # Quality of final response
            }
            
            # Check if this is a database structure query (primary keys, foreign keys, indexes, etc.)
            if is_database_structure_query(question):
                print(f"[DEBUG] Detected database structure query: {question}")
                return self._handle_structure_query(question, user_role)
            
            # Step 1: Check if we can use a predefined pattern for consistency
            pattern = self.detect_question_pattern(question)
            schema_info = self.db.table_info
            
            if pattern and pattern in self.sql_patterns:
                # Use predefined pattern for maximum consistency
                print(f"[DEBUG] Using predefined pattern: {pattern}")
                prompt = (
                    f"Database Schema:\n{schema_info}\n\n"
                    f"User Question: {question}\n\n"
                    f"Use this SQL pattern as a template:\n{self.sql_patterns[pattern]}\n\n"
                    "CRITICAL: Generate a VALID MySQL/MariaDB query by:\n"
                    "1. **MOST IMPORTANT: Use the EXACT table name that the user specified in their question**\n"
                    "   - If user says 'countries table', use 'countries' - DO NOT change to another table\n"
                    "   - DO NOT 'correct' the user's table name even if you think another table would be better\n"
                    "2. Using EXACT column names from the user's request - DO NOT change column names\n"
                    "3. If the user's table/column doesn't match the schema exactly, use the user's exact names anyway\n"
                    "4. The database will validate and return an error if the table/column doesn't exist\n"
                    "3. Using MySQL syntax: single quotes for strings, DATE_FORMAT() for dates\n"
                    "4. Using JSON_EXTRACT() and JSON_UNQUOTE() for JSON columns\n"
                    "5. Using CAST() for proper data type conversion\n"
                    "6. Ensuring the query is syntactically correct\n\n"
                    f"SECURITY REQUIREMENTS - STRICTLY ENFORCED (Role-Based):\n"
                    f"User Role: {user_role}\n\n"
                    "- ALL users: SELECT, INSERT (single record), DELETE (with WHERE) allowed\n"
                    f"- {user_role.upper()} role: DROP/ALTER operations are {'ALLOWED' if user_role in ['admin', 'manager'] else 'BLOCKED'}\n"
                    f"- {user_role.upper()} role: UPDATE operations are {'ALLOWED' if user_role in ['manager', 'admin'] else 'BLOCKED'}\n"
                    f"- {user_role.upper()} role: TRUNCATE operations are {'ALLOWED' if user_role == 'admin' else 'BLOCKED'}\n"
                    f"- {user_role.upper()} role: GRANT/REVOKE operations are {'ALLOWED' if user_role == 'admin' else 'BLOCKED'}\n"
                    "- NEVER generate DROP DATABASE (blocked even for admins)\n"
                    "- NEVER generate DELETE without WHERE clause\n"
                    "- NEVER generate DELETE/UPDATE with WHERE matching all records (WHERE 1=1, etc.)\n"
                    "- NEVER generate bulk INSERT operations\n"
                    "- NEVER generate CREATE DATABASE, EXEC, EXECUTE, or CALL\n"
                    "- For DROP/ALTER: Generate if user role allows it\n"
                    "- If operation is not allowed by role, explain why it's not permitted\n\n"
                    "Return ONLY the SQL query in a ```sql ... ``` block."
                )
            else:
                # Use the detailed prompt for other questions
                prompt = (
                    f"Database Schema:\n{schema_info}\n\n"
                    f"User Question: {question}\n\n"
                    "Generate a VALID MySQL/MariaDB SQL query to answer this question.\n\n"
                    "CRITICAL REQUIREMENTS - FOLLOW USER'S EXACT REQUEST:\n"
                    "1. **MOST IMPORTANT: Use the EXACT table name and column name that the user specified in their question**\n"
                    "   - If user says 'countries table', use 'countries' - DO NOT change to 'locations' or any other table\n"
                    "   - If user says 'drop column country_id', use 'country_id' - DO NOT change to another column\n"
                    "   - DO NOT 'correct' or 'fix' the user's table/column names even if you think they're wrong\n"
                    "   - Generate the SQL exactly as the user requested, using their exact table/column names\n"
                    "2. ONLY use tables and columns that EXIST in the schema above - DO NOT invent or assume tables/columns exist\n"
                    "3. If the user's specified table/column doesn't exist in the schema, generate the query anyway with the user's exact names\n"
                    "   - The database will return an error if the table/column doesn't exist\n"
                    "   - DO NOT change the table/column name to a 'similar' one that exists in the schema\n"
                    "4. If the schema shows 'employees' table, use 'employees' - DO NOT create a 'salaries' table if it's not in the schema\n"
                    "5. If salary data exists, it's likely in the 'employees' table directly (e.g., employees.salary), NOT in a separate 'salaries' table\n"
                    "6. Check the schema carefully - if you see 'employees' table with columns like 'salary', 'department_id', use those directly\n"
                    "7. Use EXACT table and column names from the user's request FIRST, then verify against schema\n"
                    "6. Use MySQL/MariaDB syntax ONLY (not PostgreSQL, SQLite, etc.)\n"
                    "7. Use single quotes for strings: 'text' (never double quotes)\n"
                    "8. Use proper JOIN syntax: INNER JOIN table2 ON table1.id = table2.id (ONLY if both tables exist in schema)\n"
                    "9. If joining tables, verify BOTH tables exist in the schema before using JOIN\n"
                    "10. Use DATE_FORMAT() for dates, CURDATE() for current date\n"
                    "11. Use JSON_EXTRACT() and JSON_UNQUOTE() for JSON columns\n"
                    "12. Use CAST(value AS DECIMAL(10,2)) for money, CAST(value AS INT) for integers\n"
                    "13. Include WHERE clauses when filtering data\n"
                    "14. Include ORDER BY for predictable results\n"
                    "15. Use LIMIT if the question asks for a specific number of results\n"
                    "16. Only SELECT columns that directly answer the user's question AND exist in the schema\n"
                    "17. Use aggregate functions (COUNT, SUM, AVG, MAX, MIN) with GROUP BY when needed\n"
                    "18. If asking about salary and schema shows 'employees.salary', use 'employees.salary' directly, NOT a join to a non-existent 'salaries' table\n\n"
                    "SECURITY REQUIREMENTS - STRICTLY ENFORCED (Role-Based):\n"
                    f"User Role: {user_role}\n\n"
                    "- ALL users: SELECT queries are always allowed\n"
                    "- ALL users: INSERT (single record only) is allowed (except viewers)\n"
                    "- ALL users: DELETE with specific WHERE clause is allowed (except viewers)\n"
                    f"- {user_role.upper()} role: UPDATE operations are {'allowed' if user_role in ['manager', 'admin'] else 'NOT allowed'}\n"
                    f"- {user_role.upper()} role: DROP operations are {'allowed' if user_role in ['admin', 'manager'] else 'NOT allowed'}\n"
                    f"- {user_role.upper()} role: ALTER TABLE operations are {'allowed' if user_role in ['admin', 'manager'] else 'NOT allowed'}\n"
                    f"- {user_role.upper()} role: TRUNCATE operations are {'allowed' if user_role == 'admin' else 'NOT allowed'}\n"
                    f"- {user_role.upper()} role: GRANT/REVOKE operations are {'allowed' if user_role == 'admin' else 'NOT allowed'}\n\n"
                    "IMPORTANT RULES:\n"
                    "- NEVER generate DROP DATABASE (blocked even for admins for safety)\n"
                    "- NEVER generate DELETE without WHERE clause (would delete all records)\n"
                    "- NEVER generate DELETE with WHERE clause matching all records (WHERE 1=1, WHERE TRUE, etc.)\n"
                    "- NEVER generate UPDATE without WHERE clause (would update all records)\n"
                    "- NEVER generate bulk INSERT operations (INSERT ... SELECT or multiple VALUES)\n"
                    "- NEVER generate CREATE DATABASE, EXEC, EXECUTE, or CALL statements\n"
                    "- For DELETE: Only use specific WHERE clauses targeting individual records (e.g., WHERE id = 123)\n"
                    "- For DROP/ALTER: Generate if user role allows it (admin/manager for DROP/ALTER, admin only for TRUNCATE/GRANT)\n"
                    "- If operation is allowed by role, generate it; if not allowed, explain why it's not permitted\n\n"
                    "SCHEMA VALIDATION CHECKLIST:\n"
                    "- Before using any table name, verify it exists in the schema\n"
                    "- Before using any column name, verify it exists in that table in the schema\n"
                    "- If schema shows 'employees' table, check what columns it has (e.g., employee_id, name, salary, department_id)\n"
                    "- DO NOT assume related tables exist (like 'salaries', 'employee_salaries', etc.) unless they're in the schema\n\n"
                    "Return ONLY the SQL query in a ```sql ... ``` block. Make sure the query is syntactically correct and will execute without errors."
                )
            
            messages = []
            # Combine all system instructions into a single system message
            combined_system_content = self.system_prompt
            if project_context:
                combined_system_content = f"{self.system_prompt}\n\n{project_context}"
            messages.append({"role": "system", "content": combined_system_content})
            messages.append({"role": "user", "content": prompt})
            
            response = invoke_llm_with_retry_sync(self.llm, messages)

            # Step 2: Extract SQL queries
            content_str = response.content if isinstance(response.content, str) else str(response.content)
            sql_blocks = re.findall(r"```sql\s*(.*?)```", content_str, re.DOTALL | re.IGNORECASE)
            
            if not sql_blocks:
                accuracy_factors['sql_generated'] = False
                accuracy_score = 0.2  # Low score for no SQL generated
                return None, "Please try rephrasing your question or provide more specific details about what you'd like to analyze.", accuracy_score
            
            accuracy_factors['sql_generated'] = True

            results = []
            successful_queries = 0
            raw_results_list = []  # Store raw results for anonymization
            
            for i, sql in enumerate(sql_blocks, 1):
                sql = sql.strip()
                if sql:
                    try:
                        # Store SQL query for column name inference
                        self._last_sql_query = sql
                        
                        # Remove unwanted LIMIT clauses for "list" queries
                        question_lower = question.lower()
                        is_list_query = any(phrase in question_lower for phrase in [
                            'list of', 'list all', 'show all', 'get all', 'provide list', 
                            'all ', 'every ', 'complete list', 'full list'
                        ])
                        # Check if user explicitly requested a limit
                        has_explicit_limit = any(phrase in question_lower for phrase in [
                            'top ', 'first ', 'limit to', 'only ', 'just ', 'max ', 'maximum '
                        ])
                        
                        if is_list_query and not has_explicit_limit:
                            # Remove LIMIT clause if present
                            sql = re.sub(r'\s+LIMIT\s+\d+\s*$', '', sql, flags=re.IGNORECASE)
                            print(f"[DEBUG] Removed LIMIT clause for list query")
                        
                        # CRITICAL: Validate SQL query for dangerous operations BEFORE execution (with role-based restrictions)
                        is_safe, error_msg = validate_sql_query(sql, user_role)
                        
                        if not is_safe:
                            print(f"[SECURITY] {error_msg}")
                            print(f"[SECURITY] Blocked SQL: {sql[:200]}...")
                            accuracy_factors['sql_valid'] = False
                            raise Exception(error_msg)
                        
                        # Note: If error_msg is "CONFIRMATION_REQUIRED", this query needs UI confirmation
                        # The frontend will handle showing the confirmation dialog
                        if error_msg == "CONFIRMATION_REQUIRED":
                            print(f"[WARNING] Query requires confirmation before execution: {sql[:200]}...")
                        
                        accuracy_factors['sql_valid'] = True
                        print(f"[SQL GENERATED] Query {i}: {sql}")
                        print(f"[DEBUG] Executing query {i}...")
                        
                        # Check if this is a DDL statement (doesn't return rows)
                        sql_upper = sql.upper().strip()
                        is_ddl_statement = any(keyword in sql_upper for keyword in [
                            'CREATE', 'ALTER', 'DROP', 'TRUNCATE', 'GRANT', 'REVOKE'
                        ])
                        
                        # Check if this is a data modification statement (needs commit)
                        is_modification_statement = any(keyword in sql_upper for keyword in [
                            'INSERT', 'UPDATE', 'DELETE'
                        ])
                        
                        # Execute query directly with SQLAlchemy for better structured results
                        with self.engine.connect() as connection:
                            if is_ddl_statement:
                                # DDL statements (CREATE, ALTER, DROP, etc.) don't return rows
                                # Use transaction with auto-commit for DDL statements
                                with connection.begin():  # Begin transaction
                                    connection.execute(text(sql))
                                    # Transaction auto-commits on successful exit
                                
                                # Create success response for DDL statements
                                parsed_result = [{"status": "success", "message": "Operation completed successfully"}]
                                result = "Operation completed successfully"
                                columns = ["status", "message"]
                                
                                print(f"[DEBUG] Query {i} executed (DDL): {sql_upper.split()[0]} operation completed successfully")
                            elif is_modification_statement:
                                # DML modification statements (INSERT, UPDATE, DELETE) need commit
                                rows_affected = 0
                                with connection.begin():  # Begin transaction with auto-commit
                                    result_proxy = connection.execute(text(sql))
                                    # Capture rowcount before transaction ends
                                    if hasattr(result_proxy, 'rowcount'):
                                        rows_affected = result_proxy.rowcount
                                    else:
                                        rows_affected = 1  # Default for INSERT/UPDATE/DELETE
                                    # Transaction auto-commits on successful exit
                                
                                # Create success response for modification statements
                                parsed_result = [{"status": "success", "message": "Data modified successfully", "rows_affected": rows_affected}]
                                result = f"Operation completed successfully ({rows_affected} row(s) affected)"
                                columns = ["status", "message", "rows_affected"]
                                
                                print(f"[DEBUG] Query {i} executed (DML modification): {sql_upper.split()[0]} operation completed, {rows_affected} row(s) committed")
                            else:
                                # SELECT queries (read-only, don't need commit)
                                result_proxy = connection.execute(text(sql))
                                
                                # Check if result has rows (SELECT queries do, some others don't)
                                try:
                                    columns = list(result_proxy.keys())
                                    rows = result_proxy.fetchall()
                                    
                                    # Convert to list of dictionaries with proper types
                                    parsed_result = []
                                    for row in rows:
                                        row_dict = {}
                                        for idx, col_name in enumerate(columns):
                                            value = row[idx]
                                            # Convert special types to standard Python types
                                            if hasattr(value, 'to_eng_string'):  # Decimal
                                                row_dict[col_name] = float(value)
                                            elif hasattr(value, 'isoformat'):  # datetime/date
                                                row_dict[col_name] = str(value)
                                            else:
                                                row_dict[col_name] = value
                                        parsed_result.append(row_dict)
                                    
                                    # Also create a string representation for backward compatibility
                                    result = str(rows) if rows else ""
                                    
                                    print(f"[DEBUG] Query {i} executed: {len(parsed_result)} records with columns: {columns}")
                                    if parsed_result and len(parsed_result) > 0 and isinstance(parsed_result[0], dict):
                                        print(f"[DEBUG] Query {i} first record keys: {list(parsed_result[0].keys())}")
                                        
                                except Exception as fetch_error:
                                    # Some DML statements (like INSERT without RETURNING) don't return rows
                                    print(f"[DEBUG] Query {i} executed but no rows returned: {str(fetch_error)}")
                                    parsed_result = [{"status": "success", "message": "Query executed successfully"}]
                                    result = "Query executed successfully"
                                    columns = ["status"]
                        
                        print(f"[DEBUG] Query {i} executed: {len(parsed_result)} records with columns: {columns}")
                        if parsed_result and len(parsed_result) > 0 and isinstance(parsed_result[0], dict):
                            print(f"[DEBUG] Query {i} first record keys: {list(parsed_result[0].keys())}")
                        
                        # Update accuracy factors
                        accuracy_factors['query_executed'] = True
                        if len(parsed_result) > 0:
                            accuracy_factors['has_results'] = True
                        
                        raw_results_list.append(parsed_result)
                        
                        results.append({
                            "query": sql,
                            "result": result,  # String representation for backward compatibility
                            "parsed_result": parsed_result,  # Structured data for visualization
                            "status": "success"
                        })
                        successful_queries += 1
                    except Exception as e:
                        error_msg = str(e)
                        print(f"[DEBUG] Query {i} failed: {error_msg}")
                        
                        # Store error in results for display to user
                        error_result = {
                            "query": sql,
                            "result": None,
                            "parsed_result": None,
                            "status": "error",
                            "error": error_msg,
                            "error_type": "execution_error"
                        }
                        results.append(error_result)
                        raw_results_list.append([{"status": "error", "error": error_msg, "query": sql}])
                        
                        # Check if it's a schema error (unknown column/table)
                        schema_error_patterns = [
                            "Unknown column",
                            "Unknown table",
                            "doesn't exist",
                            "Table.*doesn't exist",
                            "Column.*doesn't exist",
                            "1054",  # MySQL error code for unknown column
                            "1146"   # MySQL error code for unknown table
                        ]
                        
                        is_schema_error = any(pattern.lower() in error_msg.lower() for pattern in schema_error_patterns)
                        
                        if is_schema_error:
                            accuracy_factors['corrections_needed'] += 1
                            print(f"[DEBUG] Schema error detected, attempting to fix query...")
                            # Try to generate a corrected query
                            try:
                                correction_prompt = (
                                    f"Database Schema:\n{schema_info}\n\n"
                                    f"Previous SQL query that failed:\n{sql}\n\n"
                                    f"Error: {error_msg}\n\n"
                                    f"User Question: {question}\n\n"
                                    "The previous query failed because it referenced a table or column that doesn't exist in the schema.\n"
                                    "Generate a CORRECTED MySQL/MariaDB query that:\n"
                                    "1. ONLY uses tables and columns that exist in the schema above\n"
                                    "2. If the error mentions a missing table (like 'salaries' or 'S'), check the schema - the data might be in another table (like 'employees')\n"
                                    "3. If the error mentions 'S.salary' or similar, check if 'salary' column exists in the 'employees' table directly\n"
                                    "4. If salary data is needed, use 'employees.salary' directly, NOT a join to a non-existent 'salaries' table\n"
                                    "5. Remove any JOINs to tables that don't exist in the schema\n"
                                    "6. Use the EXACT table and column names from the schema\n"
                                    "7. Ensure all table aliases (like E, D, S) reference tables that actually exist\n"
                                    "8. If you see 'employees E' and 'departments D' in schema, you can use those, but DO NOT use 'salaries S' if 'salaries' table doesn't exist\n\n"
                                    "Return ONLY the corrected SQL query in a ```sql ... ``` block."
                                )
                                correction_messages = [
                                    {"role": "system", "content": self.system_prompt},
                                    {"role": "user", "content": correction_prompt}
                                ]
                                correction_response = invoke_llm_with_retry_sync(self.llm, correction_messages)
                                correction_content = correction_response.content if isinstance(correction_response.content, str) else str(correction_response.content)
                                corrected_sql_blocks = re.findall(r"```sql\s*(.*?)```", correction_content, re.DOTALL | re.IGNORECASE)
                                
                                if corrected_sql_blocks:
                                    corrected_sql = corrected_sql_blocks[0].strip()
                                    print(f"[SQL CORRECTED] Query {i} corrected: {corrected_sql}")
                                    try:
                                        # Execute corrected query directly with SQLAlchemy
                                        with self.engine.connect() as connection:
                                            result_proxy = connection.execute(text(corrected_sql))
                                            columns = list(result_proxy.keys())
                                            rows = result_proxy.fetchall()
                                            
                                            parsed_result = []
                                            for row in rows:
                                                row_dict = {}
                                                for idx, col_name in enumerate(columns):
                                                    value = row[idx]
                                                    if hasattr(value, 'to_eng_string'):  # Decimal
                                                        row_dict[col_name] = float(value)
                                                    elif hasattr(value, 'isoformat'):  # datetime/date
                                                        row_dict[col_name] = str(value)
                                                    else:
                                                        row_dict[col_name] = value
                                                parsed_result.append(row_dict)
                                            
                                            result = str(rows) if rows else ""
                                        
                                        # Update accuracy factors for corrected query
                                        accuracy_factors['query_executed'] = True
                                        if len(parsed_result) > 0:
                                            accuracy_factors['has_results'] = True
                                        
                                        raw_results_list.append(parsed_result)
                                        results.append({
                                            "query": corrected_sql,
                                            "result": result,  # String representation
                                            "parsed_result": parsed_result,  # Structured data
                                            "status": "success"
                                        })
                                        successful_queries += 1
                                        continue  # Successfully corrected, skip error handling
                                    except Exception as e2:
                                        error_msg = str(e2)
                                        print(f"[DEBUG] Corrected query also failed: {error_msg}")
                                        # Store the correction error as well
                                        error_result = {
                                            "query": corrected_sql,
                                            "result": None,
                                            "parsed_result": None,
                                            "status": "error",
                                            "error": f"Corrected query failed: {error_msg}",
                                            "error_type": "correction_failed"
                                        }
                                        results.append(error_result)
                                        raw_results_list.append([{"status": "error", "error": error_msg, "query": corrected_sql}])
                            except Exception as correction_error:
                                print(f"[DEBUG] Failed to generate correction: {str(correction_error)}")
                        
                        # Errors are already added to results, continue to next query
                        continue

            if successful_queries == 0:
                # Collect all error messages for display
                error_messages = []
                for result_item in results:
                    if result_item.get("status") == "error":
                        error_msg = result_item.get("error", "Unknown error")
                        query_preview = result_item.get("query", "")[:100]
                        error_messages.append(f"**Query:** `{query_preview}...`\n**Error:** {error_msg}")
                
                error_details = "\n\n".join(error_messages) if error_messages else "No specific error details available."
                
                # Calculate accuracy for failed queries
                accuracy_score = 0.0
                if accuracy_factors['sql_generated']:
                    accuracy_score = 0.3  # Generated SQL but didn't execute
                if accuracy_factors['sql_valid']:
                    accuracy_score = 0.5  # Valid SQL but execution failed
                
                error_response = (
                    "❌ **Query Execution Failed**\n\n"
                    "I generated SQL queries but none of them executed successfully.\n\n"
                    "**Error Details:**\n"
                    f"{error_details}\n\n"
                    "**Possible Causes:**\n"
                    "- Database structure differences (table/column names don't match)\n"
                    "- SQL syntax issues or database-specific requirements\n"
                    "- Missing permissions or constraints\n"
                    "- Foreign key dependencies preventing the operation\n\n"
                    "**Suggestions:**\n"
                    "- Check if the table/column names exist in your database\n"
                    "- Verify the query syntax matches your database version (MySQL/MariaDB)\n"
                    "- Try asking a simpler question or rephrasing your request\n"
                    "- Contact your database administrator if the issue persists"
                )
                
                return None, error_response, accuracy_score

            # Format raw results for LLM analysis
            print(f"[DEBUG] Formatting {len(raw_results_list)} query result sets for LLM")
            
            # Count total records across all results
            total_records = 0
            for parsed_result in raw_results_list:
                if isinstance(parsed_result, list):
                    total_records += len(parsed_result)
                elif isinstance(parsed_result, dict):
                    total_records += 1
            print(f"[DEBUG] Total records across all query results: {total_records}")
            
            # Use parsed results directly (already structured as list of dicts)
            formatted_results_strings = []
            for idx, item in enumerate(results):
                # Check if this result has an error
                if item.get("status") == "error":
                    error_msg = item.get("error", "Unknown error")
                    formatted_results_strings.append(
                        f"**Query:**\n{item['query']}\n"
                        f"**Status:** ❌ ERROR\n"
                        f"**Error Message:** {error_msg}"
                    )
                    continue
                
                # Get the corresponding parsed result
                parsed_item = raw_results_list[idx] if idx < len(raw_results_list) else []
                record_count = len(parsed_item) if isinstance(parsed_item, list) else 1
                
                # Format the parsed result as a readable string for the LLM
                if isinstance(parsed_item, list) and len(parsed_item) > 0:
                    # Format as table-like structure
                    if isinstance(parsed_item[0], dict):
                        # Get all column names
                        columns = list(parsed_item[0].keys())
                        # Create a formatted table string
                        result_lines = ["\t".join(columns)]  # Header
                        for row in parsed_item:
                            values = [str(row.get(col, '')) for col in columns]
                            result_lines.append("\t".join(values))
                        result_str = "\n".join(result_lines)
                    else:
                        result_str = str(parsed_item)
                else:
                    result_str = str(parsed_item) if parsed_item else "No results"
                
                formatted_results_strings.append(f"**Query:**\n{item['query']}\n**Status:** ✅ SUCCESS\n**Result ({record_count} records):**\n{result_str}")
            
            formatted_results = "\n".join(formatted_results_strings)

            # Check if there are any errors in the results
            has_errors = any(item.get("status") == "error" for item in results)
            
            # Check if any queries were DDL statements (from successful ones only)
            has_ddl = any(
                item.get("status") != "error" and any(keyword in item['query'].upper() for keyword in ['CREATE', 'ALTER', 'DROP', 'TRUNCATE', 'GRANT', 'REVOKE'])
                for item in results
            )
            
            # Step 3: Ask LLM to analyze the results
            if has_errors:
                # For queries with errors, provide detailed error explanation
                analysis_prompt = (
                    f"Given the following SQL query results (some may have errors):\n{formatted_results}\n"
                    f"Original user question: {question}\n\n"
                    "IMPORTANT: Some queries failed with errors. Provide a clear explanation:\n"
                    "1. Show which queries succeeded (if any) and their results\n"
                    "2. Show which queries failed and explain the error messages clearly\n"
                    "3. If possible, suggest what might have gone wrong\n"
                    "4. Provide helpful suggestions on how to fix the errors\n"
                    "Format errors clearly with ❌ emoji and success with ✅ emoji.\n"
                    "Make sure the user understands what happened with each query."
                )
            elif has_ddl:
                # For DDL statements, provide a success confirmation
                analysis_prompt = (
                    f"Given the following SQL operation results:\n{formatted_results}\n"
                    f"Original user question: {question}\n\n"
                    "The SQL operation has been executed successfully. "
                    "Provide a clear confirmation message indicating what was done. "
                    "Be specific about what was changed (e.g., 'Column X was dropped from table Y', 'Table Z was created'). "
                    "If the operation was a structure change (ALTER, DROP), explain what was modified. "
                    "Keep the response concise and informative."
                )
            else:
                # For DML/SELECT statements, provide detailed analysis
                analysis_prompt = (
                    f"Given the following SQL results (as Python lists):\n{formatted_results}\n"
                    f"Original user question: {question}\n\n"
                    f"CRITICAL: The query returned {total_records} total records. You MUST include ALL {total_records} records in your response. Do not skip, omit, or exclude any records.\n\n"
                    "Write a detailed, data-driven answer to the original question. "
                    "Reference specific numbers and findings. Do not invent or assume data. "
                    "IMPORTANT: Only display the columns that the user specifically requested in their question. "
                    "If the user asked for 'employees with department and manager', only show employee name/ID, department, and manager columns - do NOT show email, phone, or other columns unless the user explicitly asked for them. "
                    "If the user asked for a list, show the COMPLETE list with ALL records and only with the columns they requested. "
                    "If the user's question is simple and only requires a direct answer, provide only the answer. Only provide suggestions or next steps if the question is analytical or open-ended. "
                    "Provide accurate information based on the query results, showing only what was requested. "
                    "When showing lists or tables, format them as properly formatted markdown tables with aligned columns. "
                    "Use markdown table syntax with proper alignment (| column1 | column2 | column3 |) and separator rows (|--------|--------|--------|). "
                    "Ensure all data is clearly visible and the table is easy to read. "
                    "Only include columns in the table that match what the user asked for in their original question. "
                    f"VERIFY: After formatting your response, count the records in your table. It must contain exactly {total_records} records."
                )
            
            # Use analysis_llm for better explanations (higher temperature)
            analysis = invoke_llm_with_retry_sync(self.analysis_llm, [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": analysis_prompt}
            ])
            
            # Remove SQL code blocks and table names from the final response
            final_response = remove_sql_blocks_and_tables(analysis.content)
            
            # Calculate response quality based on length and content
            response_length = len(final_response)
            has_numbers = bool(re.search(r'\d+', final_response))
            has_insights = any(word in final_response.lower() for word in ['analysis', 'shows', 'indicates', 'reveals', 'suggests', 'trend', 'pattern'])
            
            # Response quality score (0.0 to 1.0)
            if response_length > 200 and has_numbers and has_insights:
                accuracy_factors['response_quality'] = 1.0
            elif response_length > 100 and (has_numbers or has_insights):
                accuracy_factors['response_quality'] = 0.7
            elif response_length > 50:
                accuracy_factors['response_quality'] = 0.5
            else:
                accuracy_factors['response_quality'] = 0.3
            
            # Calculate final accuracy score
            # Weighted factors:
            # - SQL generated: 20%
            # - SQL valid: 20%
            # - Query executed: 25%
            # - Has results: 20%
            # - Corrections needed: -5% per correction (max -15%)
            # - Response quality: 15%
            accuracy_score = 0.0
            if accuracy_factors['sql_generated']:
                accuracy_score += 0.20
            if accuracy_factors['sql_valid']:
                accuracy_score += 0.20
            if accuracy_factors['query_executed']:
                accuracy_score += 0.25
            if accuracy_factors['has_results']:
                accuracy_score += 0.20
            
            # Penalty for corrections
            correction_penalty = min(accuracy_factors['corrections_needed'] * 0.05, 0.15)
            accuracy_score -= correction_penalty
            
            # Add response quality
            accuracy_score += accuracy_factors['response_quality'] * 0.15
            
            # Ensure score is between 0.0 and 1.0
            accuracy_score = max(0.0, min(1.0, accuracy_score))
            
            # Content validation - check if response contains inappropriate content
            if not validate_content_safety(final_response):
                accuracy_score = max(0.0, accuracy_score - 0.3)  # Penalty for inappropriate content
                final_response = (
                    "I apologize, but I cannot provide information about that topic. "
                    "I'm designed to help with data analysis and insights based on your project. "
                    "Please ask me about your data, request analysis, or ask questions about "
                    "the information in your database."
                )
            
            return results, final_response, accuracy_score
            
        except Exception as e:
            error_message = (
                f"I encountered an error while analyzing your data: {str(e)}\n\n"
                f"**Troubleshooting Tips**:\n"
                f"• Make sure your question is clear and specific\n"
                f"• Try rephrasing your question in simpler terms\n"
                f"• Check if the database contains the data you're looking for\n"
                f"• Contact your system administrator if the problem persists"
            )
            # Low accuracy for errors
            accuracy_score = 0.1
            return None, error_message, accuracy_score

    def generate_visualization(self, question: str, project_context: str = "", user_role: str = "user") -> Tuple[Optional[Dict], str, float]:
        """Generate data visualization based on the question
        
        Returns:
            Tuple of (chart_data, analysis_text, accuracy_score)
        """
        try:
            # First, get the data using the existing query logic
            results, analysis, accuracy_score = self.execute_query(question, project_context, user_role)
            
            if not results or len(results) == 0:
                return None, "No data available for visualization", accuracy_score
            
            # Find the most suitable result for visualization
            print(f"[DEBUG] Visualization: Found {len(results)} results")
            
            best_result = None
            for result in results:
                if result.get('status') == 'success':
                    # Prefer parsed_result if available (new structured format)
                    if result.get('parsed_result') and isinstance(result.get('parsed_result'), list) and len(result.get('parsed_result')) > 0:
                        result['result'] = result['parsed_result']  # Use parsed result for visualization
                        best_result = result
                        print(f"[DEBUG] Found suitable parsed result for visualization")
                        break
                    
                    query_result = result.get('result')
                    if not query_result:
                        continue
                    
                    # Handle both list and string results (backward compatibility)
                    if isinstance(query_result, list) and len(query_result) > 0:
                        best_result = result
                        print(f"[DEBUG] Found suitable list result for visualization")
                        break
                    elif isinstance(query_result, str) and query_result.strip():
                        # Try to parse string result as JSON or Python data structure
                        try:
                            # If it's a JSON string, parse it
                            if query_result.strip().startswith('[') or query_result.strip().startswith('{'):
                                parsed_data = json.loads(query_result)
                                if isinstance(parsed_data, list) and len(parsed_data) > 0:
                                    result['result'] = parsed_data  # Update the result with parsed data
                                    best_result = result
                                    print(f"[DEBUG] Found suitable parsed JSON string result for visualization")
                                    break
                        except json.JSONDecodeError:
                            # If not JSON, try to parse as Python data structure using eval (safe for data)
                            try:
                                if query_result.strip().startswith('[') and query_result.strip().endswith(']'):
                                    # Use eval to parse Python data structures like [(Decimal('1910454.76'),)]
                                    # Provide necessary classes in the eval namespace
                                    eval_namespace = {
                                        'Decimal': Decimal,
                                        'datetime': datetime,
                                        'date': date,
                                        '__builtins__': {}
                                    }
                                    parsed_data = eval(query_result, eval_namespace)
                                    if isinstance(parsed_data, list) and len(parsed_data) > 0:
                                        # Convert to a more standard format for pandas
                                        converted_data = []
                                        for row in parsed_data:
                                            if isinstance(row, (tuple, list)):
                                                # Convert tuple/list to dict with column names
                                                row_dict = {}
                                                for i, value in enumerate(row):
                                                    # Convert Decimal and datetime objects to standard types
                                                    if hasattr(value, 'to_eng_string'):  # Decimal
                                                        row_dict[f'column_{i}'] = float(value)
                                                    elif hasattr(value, 'isoformat'):  # datetime
                                                        row_dict[f'column_{i}'] = str(value)
                                                    else:
                                                        row_dict[f'column_{i}'] = value
                                                converted_data.append(row_dict)
                                            else:
                                                # Single value row
                                                converted_data.append({'value': row})
                                        
                                        result['result'] = converted_data
                                        best_result = result
                                        print(f"[DEBUG] Found suitable parsed Python data result for visualization")
                                        break
                            except Exception as e:
                                print(f"[DEBUG] Skipping unparseable string result: {query_result[:100]}... (Error: {str(e)})")
                                continue
            
            if not best_result:
                print(f"[DEBUG] No suitable result found for visualization")
                return None, "No suitable data found for visualization"
            
            # Convert result to DataFrame
            df = pd.DataFrame(best_result['result'])
            
            if df.empty:
                return None, "No data available for visualization"
            
            # Before improving column names, identify which columns are IDs vs values
            original_cols = list(df.columns)
            id_col_indices = []
            value_col_indices = []
            
            for i, col in enumerate(original_cols):
                col_lower = str(col).lower()
                # Check if it's an ID column
                if 'id' in col_lower and df[col].dtype in ['int64', 'float64', 'int32', 'float32']:
                    id_col_indices.append(i)
                # Check if it's a value/count column
                elif any(keyword in col_lower for keyword in ['count', 'total', 'sum', 'amount', 'employees', 'sales', 'revenue', 'number', 'quantity']):
                    value_col_indices.append(i)
                elif df[col].dtype in ['int64', 'float64', 'int32', 'float32']:
                    # If it's numeric and not identified, check position - first is usually ID, last is usually value
                    if i == 0 and len(original_cols) > 1:
                        id_col_indices.append(i)
                    else:
                        value_col_indices.append(i)
            
            # Convert ID columns to string type so they're treated as categorical
            for idx in id_col_indices:
                col_name = original_cols[idx]
                df[col_name] = df[col_name].astype(str)
            
            # Improve column names for better chart labels
            df = self._improve_dataframe_columns(df, question, id_col_indices=id_col_indices, value_col_indices=value_col_indices)
            
            # Determine the best chart type based on data
            chart_type = self._determine_chart_type(df, question)
            
            # Generate the visualization
            chart_data = self._create_chart(df, chart_type, question)
            
            # Boost accuracy if visualization was successfully created
            if chart_data:
                accuracy_score = min(1.0, accuracy_score + 0.1)
            
            return chart_data, analysis, accuracy_score
            
        except Exception as e:
            print(f"[ERROR] Visualization generation error: {str(e)}")
            return None, f"Failed to generate visualization: {str(e)}", 0.2
    
    def _improve_dataframe_columns(self, df: pd.DataFrame, question: str, 
                                   id_col_indices: List[int] = None, 
                                   value_col_indices: List[int] = None) -> pd.DataFrame:
        """Improve DataFrame column names for better chart labels"""
        try:
            # Get current column names
            current_cols = list(df.columns)
            new_cols = []
            
            # Check if this is a list query (all text columns, no numeric aggregation)
            numeric_cols = df.select_dtypes(include=[np.number]).columns
            question_lower = question.lower()
            
            # Detect list queries more broadly
            is_list_query = (
                any(word in question_lower for word in ['list', 'show', 'display', 'all', 'every', 'each']) and
                len(numeric_cols) == 0
            )
            
            # Also check if column names suggest it's a list
            has_meaningful_names = any(
                any(keyword in str(col).lower() for keyword in ['name', 'first', 'last', 'email', 'phone', 'department', 'title', 'description', 'address', 'city', 'country', 'category', 'type'])
                for col in current_cols
            )
            
            # If it's a list query with meaningful column names, preserve them
            if is_list_query or (len(numeric_cols) == 0 and has_meaningful_names):
                # Keep original column names but make them more readable
                for col in current_cols:
                    col_str = str(col)
                    # If it already looks like a good name (has spaces or is camelCase), keep it mostly as-is
                    if '_' in col_str or col_str[0].isupper():
                        readable_name = col_str.replace('_', ' ').title()
                    else:
                        readable_name = col_str.replace('_', ' ').title()
                    new_cols.append(readable_name)
                df.columns = new_cols
                print(f"[DEBUG] Preserving original column names for list query: {new_cols}")
                return df
            
            # First, check the question context to determine appropriate column names
            question_lower = question.lower()
            
            # For sales analysis questions, use specific naming
            if any(word in question_lower for word in ['sales', 'revenue', 'income']):
                if any(word in question_lower for word in ['monthly', 'month', 'by month']):
                    # Sales + monthly = Month and Sales Amount
                    for i, col in enumerate(current_cols):
                        if i == 0:  # First column is date
                            new_cols.append('Month')
                        elif i == 1:  # Second column is sales
                            new_cols.append('Sales Amount')
                        else:
                            new_cols.append(f'Column {i+1}')
                else:
                    # Sales but not monthly
                    for i, col in enumerate(current_cols):
                        if i == 0:  # First column
                            new_cols.append('Category')
                        elif i == 1:  # Second column is sales
                            new_cols.append('Sales Amount')
                        else:
                            new_cols.append(f'Column {i+1}')
            else:
                # Analyze the data to determine appropriate column names
                for i, col in enumerate(current_cols):
                    col_lower = str(col).lower()
                    
                    # Use provided indices if available to distinguish ID vs value columns
                    if id_col_indices is not None and i in id_col_indices:
                        # This is an ID column - make it categorical
                        new_cols.append('Category')
                    elif value_col_indices is not None and i in value_col_indices:
                        # This is a value column
                        if any(keyword in col_lower for keyword in ['count', 'number', 'quantity', 'records', 'employees']):
                            new_cols.append('Count')
                        elif any(keyword in col_lower for keyword in ['total', 'sum', 'amount', 'sales', 'revenue']):
                            new_cols.append('Total')
                        else:
                            new_cols.append('Value')
                    # Check if it's a date/time column
                    elif any(keyword in col_lower for keyword in ['date', 'time', 'month', 'year', 'day', 'created_at', 'updated_at']):
                        new_cols.append('Date/Time')
                    # Check if it's a sales/revenue column
                    elif any(keyword in col_lower for keyword in ['sales', 'revenue', 'amount', 'total', 'sum', 'paid_amount', 'grandtotal']):
                        new_cols.append('Sales Amount')
                    # Check if it's a count column
                    elif any(keyword in col_lower for keyword in ['count', 'number', 'quantity', 'records', 'employees']):
                        new_cols.append('Count')
                    # Check if it's a category column
                    elif any(keyword in col_lower for keyword in ['category', 'type', 'name', 'product', 'item', 'department']):
                        new_cols.append('Category')
                    # Check if it's a numeric value - but avoid if it's likely an ID
                    elif df[col].dtype in ['int64', 'float64', 'int32', 'float32']:
                        # If it's the first column and there are multiple columns, it's likely an ID
                        if i == 0 and len(current_cols) > 1:
                            new_cols.append('Category')
                        else:
                            new_cols.append('Value')
                    # Default fallback
                    else:
                        new_cols.append(f'Column {i+1}')
            
            # Apply the new column names
            df.columns = new_cols
            
            return df
            
        except Exception as e:
            print(f"[DEBUG] Error improving column names: {str(e)}")
            return df
    
    def _determine_chart_type(self, df: pd.DataFrame, question: str) -> str:
        """Determine the best chart type based on data and question"""
        question_lower = question.lower()
        
        # Check for specific chart type requests
        if any(word in question_lower for word in ['pie', 'pie chart']):
            return 'pie'
        elif any(word in question_lower for word in ['bar', 'bar chart']):
            return 'bar'
        elif any(word in question_lower for word in ['line', 'line chart', 'trend']):
            return 'line'
        elif any(word in question_lower for word in ['scatter', 'scatter plot']):
            return 'scatter'
        elif any(word in question_lower for word in ['histogram']):
            return 'histogram'
        
        # Detect "list" queries - these are typically best shown as pie charts
        list_keywords = ['list', 'show', 'display', 'all', 'every', 'each']
        is_list_query = any(word in question_lower for word in list_keywords)
        
        # For "list of X" queries (e.g., "list of departments"), prefer pie chart
        if is_list_query:
            numeric_cols = df.select_dtypes(include=[np.number]).columns
            categorical_cols = df.select_dtypes(include=['object', 'category']).columns
            # Filter out ID columns
            numeric_cols = [col for col in numeric_cols if 'id' not in str(col).lower()]
            
            # If it's a list query with mostly categorical data and <= 15 items, use pie chart
            if len(categorical_cols) >= 1 and len(numeric_cols) == 0:
                if len(df) <= 15:
                    print(f"[DEBUG] List query detected with {len(df)} items, selecting pie chart")
                    return 'pie'
            # If list query has both categorical and numeric, prefer pie for small datasets
            elif len(categorical_cols) >= 1 and len(numeric_cols) >= 1:
                if len(df) <= 12:
                    print(f"[DEBUG] List query with numeric data, {len(df)} items, selecting pie chart")
                    return 'pie'
        
        # For "distribution" questions, use pie or bar chart (not histogram)
        if any(word in question_lower for word in ['distribution', 'distribute', 'breakdown', 'split', 'proportion', 'percentage']):
            numeric_cols = df.select_dtypes(include=[np.number]).columns
            categorical_cols = df.select_dtypes(include=['object', 'category']).columns
            # Filter out ID columns
            numeric_cols = [col for col in numeric_cols if 'id' not in str(col).lower()]
            if len(categorical_cols) >= 1 and len(numeric_cols) >= 1:
                # For distribution, prefer pie chart if <= 10 categories, else bar
                if len(df) <= 10:
                    return 'pie'
                else:
                    return 'bar'
        
        # Auto-determine based on data structure
        numeric_cols = df.select_dtypes(include=[np.number]).columns
        categorical_cols = df.select_dtypes(include=['object', 'category']).columns
        # Filter out ID columns for better chart selection
        numeric_cols = [col for col in numeric_cols if 'id' not in str(col).lower()]
        if len(numeric_cols) == 0:
            numeric_cols = df.select_dtypes(include=[np.number]).columns
        
        # If we have 2+ numeric columns, use scatter plot
        if len(numeric_cols) >= 2:
            return 'scatter'
        # If we have categorical + numeric data
        elif len(categorical_cols) >= 1 and len(numeric_cols) >= 1:
            # For small datasets (<= 10 items), prefer pie chart
            # For medium datasets (11-20 items), use bar chart
            # For large datasets (> 20 items), use bar chart
            if len(df) <= 10:
                return 'pie'
            else:
                return 'bar'
        # If we have only numeric data, use histogram
        elif len(numeric_cols) >= 1:
            return 'histogram'
        # If we have only categorical data (no numeric), prefer pie chart for small datasets
        elif len(categorical_cols) >= 1:
            if len(df) <= 15:
                print(f"[DEBUG] Categorical-only data with {len(df)} items, selecting pie chart")
                return 'pie'
            else:
                print(f"[DEBUG] Categorical-only data with {len(df)} items, selecting bar chart")
                return 'bar'
        else:
            # Fallback to bar chart
            return 'bar'
    
    def _create_chart(self, df: pd.DataFrame, chart_type: str, question: str) -> Optional[Dict]:
        """Create the actual chart"""
        try:
            plt.style.use('seaborn-v0_8' if 'seaborn-v0_8' in plt.style.available else 'default')
            fig, ax = plt.subplots(figsize=(12, 8))
            
            # Get numeric and categorical columns
            # Exclude ID columns - they're not useful for visualization values
            all_numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
            # Filter out ID columns - keep only value/count/total columns
            numeric_cols = [col for col in all_numeric_cols if 'id' not in str(col).lower()]
            
            # If we filtered out all numeric cols, check if any have value-related names
            if len(numeric_cols) == 0:
                # Look for columns with value-related keywords
                numeric_cols = [col for col in all_numeric_cols if any(keyword in str(col).lower() 
                              for keyword in ['count', 'total', 'sum', 'amount', 'value', 'employees', 'sales', 'revenue', 'number', 'quantity'])]
                # If still none, use all but prefer the last one (usually the aggregated value)
                if len(numeric_cols) == 0:
                    numeric_cols = all_numeric_cols[-1:] if len(all_numeric_cols) > 0 else []
            
            categorical_cols = df.select_dtypes(include=['object', 'category']).columns.tolist()
            
            # If no categorical columns but we have numeric, check if first numeric should be categorical
            if len(categorical_cols) == 0 and len(all_numeric_cols) > 1:
                # Use the first numeric column (usually ID) as categorical label
                categorical_cols = [all_numeric_cols[0]]
                # Remove it from numeric_cols if it's there
                if all_numeric_cols[0] in numeric_cols:
                    numeric_cols.remove(all_numeric_cols[0])
            
            # Debug: print column information
            print(f"[DEBUG] Chart creation - Numeric cols: {numeric_cols}, Categorical cols: {categorical_cols}, Chart type: {chart_type}, DF shape: {df.shape}, DF cols: {list(df.columns)}")
            
            # Helper function to get enough colors for any number of items
            def get_colors_for_items(count):
                if count <= len(CHART_COLORS):
                    return CHART_COLORS[:count]
                else:
                    # Repeat colors if needed
                    return (CHART_COLORS * ((count // len(CHART_COLORS)) + 1))[:count]
            
            if chart_type == 'pie':
                # Pie chart can work with categorical + numeric OR just categorical (equal distribution)
                if len(categorical_cols) > 0:
                    label_col = categorical_cols[0]
                    
                    # Clean the labels - convert to strings and handle array-like values
                    raw_labels = df[label_col].tolist()
                    clean_labels = []
                    for label in raw_labels:
                        label_str = str(label).strip()
                        
                        # Check if it looks like an array representation
                        if label_str.startswith('[') and label_str.endswith(']'):
                            inner = label_str[1:-1].strip()
                            parts = [p.strip().strip("'\"") for p in inner.split() if p.strip()]
                            meaningful_parts = [p for p in parts if not p.isdigit() and len(p) > 2]
                            if meaningful_parts:
                                clean_labels.append(max(meaningful_parts, key=len))
                            else:
                                clean_labels.append(parts[0] if parts else label_str)
                        elif isinstance(label, (list, tuple, np.ndarray)):
                            str_parts = [str(item).strip() for item in label if str(item).strip() and not str(item).strip().isdigit()]
                            if str_parts:
                                clean_labels.append(max(str_parts, key=len))
                            else:
                                clean_labels.append(str(label[0]) if len(label) > 0 else label_str)
                        else:
                            clean_labels.append(label_str)
                    
                    print(f"[DEBUG] Pie chart labels cleaned: {clean_labels[:3]}... (showing first 3)")
                    
                    # If we have numeric columns, use them as values
                    if len(numeric_cols) > 0:
                        value_col = numeric_cols[0]
                        values = np.array(df[value_col].values, dtype=float)
                    else:
                        # No numeric columns - create equal distribution pie chart
                        values = np.array([1.0] * len(df), dtype=float)
                        print(f"[DEBUG] Pie chart: No numeric columns, using equal distribution for {len(df)} categories")
                    
                    # Ensure we have enough colors for all pie slices
                    pie_colors = get_colors_for_items(len(df))
                    
                    # Create pie chart with enhanced styling - use clean labels
                    wedges, texts, autotexts = ax.pie(
                        values,
                        labels=clean_labels,
                        autopct='%1.1f%%', 
                        startangle=90,
                        colors=pie_colors,
                        explode=[0.05] * len(df),
                        shadow=True,
                        textprops={'fontsize': 9, 'fontweight': 'bold'}
                    )
                    
                    # Enhance title
                    title = f'{question[:60]}...' if len(question) > 60 else question
                    ax.set_title(title, fontsize=14, fontweight='bold', pad=20)
                    
                    # Add legend with actual department/category names
                    legend_title = label_col.replace('_', ' ').title()
                    if legend_title.lower() == 'category':
                        question_lower = question.lower()
                        if 'department' in question_lower:
                            legend_title = 'Departments'
                        elif 'employee' in question_lower:
                            legend_title = 'Employees'
                        elif 'product' in question_lower:
                            legend_title = 'Products'
                        elif 'customer' in question_lower:
                            legend_title = 'Customers'
                        else:
                            legend_title = 'Items'
                    
                    ax.legend(wedges, clean_labels, 
                             title=legend_title,
                             loc="center left", 
                             bbox_to_anchor=(1, 0, 0.5, 1),
                             fontsize=9)
                    
                    # Make percentage text more readable
                    for autotext in autotexts:
                        autotext.set_color('white')
                        autotext.set_fontweight('bold')
                        autotext.set_fontsize(8)
                    
                    # Improve label text readability
                    for text in texts:
                        text.set_fontsize(9)
                        text.set_fontweight('bold')
                else:
                    print(f"[WARNING] Cannot create pie chart: no categorical columns found")
                    return None
                    
            elif chart_type == 'bar':
                # For bar charts, we need at least one categorical column for labels
                if len(categorical_cols) > 0:
                    label_col = categorical_cols[0]
                    
                    # If we have numeric columns, use them as values
                    if len(numeric_cols) > 0:
                        value_col = numeric_cols[0]
                        values = np.array(df[value_col].values, dtype=float)
                    else:
                        # No numeric columns - create a count-based bar chart
                        value_counts = df[label_col].value_counts()
                        values = np.array(value_counts.values, dtype=float)
                        df = df.drop_duplicates(subset=[label_col]).reset_index(drop=True)
                        df = df.set_index(label_col).loc[value_counts.index].reset_index()
                    
                    # Ensure we have enough colors for all bars
                    bar_colors = get_colors_for_items(len(df))
                    
                    # Create bar chart with enhanced styling
                    bars = ax.bar(range(len(df)), values,
                                 color=bar_colors, 
                                 alpha=0.8,
                                 edgecolor='black',
                                 linewidth=0.5)
                    
                    # Set x-axis labels
                    ax.set_xticks(range(len(df)))
                    ax.set_xticklabels(df[label_col].values, rotation=45, ha='right')
                    
                    # Add value labels on top of bars
                    for bar in bars:
                        height = bar.get_height()
                        ax.text(bar.get_x() + bar.get_width()/2., height + height*0.01,
                               f'{height:,.0f}' if height >= 1 else f'{height:.2f}',
                               ha='center', va='bottom', fontweight='bold', fontsize=9)
                    
                    # Enhanced labels and title
                    ax.set_xlabel(f"{label_col.replace('_', ' ').title()}", fontsize=12, fontweight='bold')
                    if len(numeric_cols) > 0:
                        ax.set_ylabel(f"{value_col.replace('_', ' ').title()}", fontsize=12, fontweight='bold')
                    else:
                        ax.set_ylabel("Count", fontsize=12, fontweight='bold')
                    title = f'{question[:60]}...' if len(question) > 60 else question
                    ax.set_title(title, fontsize=14, fontweight='bold', pad=20)
                    
                    # Rotate x-axis labels for better readability
                    plt.xticks(rotation=45, ha='right')
                    
                    # Add grid for better readability
                    ax.grid(True, alpha=0.3, axis='y')
                    ax.set_axisbelow(True)
                else:
                    print(f"[WARNING] Cannot create bar chart: no categorical columns found")
                    return None
                    
            elif chart_type == 'line':
                if len(numeric_cols) >= 2:
                    x_col = numeric_cols[0]
                    y_col = numeric_cols[1]
                    
                    # Create line chart with enhanced styling
                    line = ax.plot(df[x_col], df[y_col], 
                                  marker='o', 
                                  linewidth=2.5, 
                                  markersize=6,
                                  color=CHART_COLORS[0],
                                  markerfacecolor=CHART_COLORS[1],
                                  markeredgecolor='black',
                                  markeredgewidth=1)
                    
                    # Add data point labels
                    for i, (x, y) in enumerate(zip(df[x_col], df[y_col])):
                        ax.annotate(f'{y:,.0f}' if y >= 1 else f'{y:.2f}', 
                                   (x, y), 
                                   textcoords="offset points", 
                                   xytext=(0,10), 
                                   ha='center',
                                   fontsize=8,
                                   fontweight='bold')
                    
                    # Enhanced labels and title
                    ax.set_xlabel(f"{x_col.replace('_', ' ').title()}", fontsize=12, fontweight='bold')
                    ax.set_ylabel(f"{y_col.replace('_', ' ').title()}", fontsize=12, fontweight='bold')
                    title = f'{question[:60]}...' if len(question) > 60 else question
                    ax.set_title(title, fontsize=14, fontweight='bold', pad=20)
                    
                    # Add grid and legend
                    ax.grid(True, alpha=0.3)
                    ax.legend([f"{y_col.replace('_', ' ').title()}"], 
                             loc='upper right', fontsize=10)
                else:
                    return None
                    
            elif chart_type == 'scatter':
                if len(numeric_cols) >= 2:
                    x_col = numeric_cols[0]
                    y_col = numeric_cols[1]
                    
                    # Create scatter plot with enhanced styling
                    scatter = ax.scatter(df[x_col], df[y_col], 
                                        c=CHART_COLORS[0], 
                                        alpha=0.7, 
                                        s=60,
                                        edgecolors='black',
                                        linewidth=0.5)
                    
                    # Add trend line if there are enough points
                    if len(df) > 2:
                        z = np.polyfit(df[x_col], df[y_col], 1)
                        p = np.poly1d(z)
                        ax.plot(df[x_col], p(df[x_col]), 
                               color=CHART_COLORS[1], 
                               linestyle='--', 
                               alpha=0.8, 
                               linewidth=2,
                               label='Trend Line')
                    
                    # Enhanced labels and title
                    ax.set_xlabel(f"{x_col.replace('_', ' ').title()}", fontsize=12, fontweight='bold')
                    ax.set_ylabel(f"{y_col.replace('_', ' ').title()}", fontsize=12, fontweight='bold')
                    title = f'{question[:60]}...' if len(question) > 60 else question
                    ax.set_title(title, fontsize=14, fontweight='bold', pad=20)
                    
                    # Add grid and legend
                    ax.grid(True, alpha=0.3)
                    legend_elements = [plt.Line2D([0], [0], marker='o', color='w', 
                                                 markerfacecolor=CHART_COLORS[0], markersize=8,
                                                 label=f"{y_col.replace('_', ' ').title()}")]
                    if len(df) > 2:
                        legend_elements.append(plt.Line2D([0], [0], color=CHART_COLORS[1], 
                                                         linestyle='--', linewidth=2,
                                                         label='Trend Line'))
                    ax.legend(handles=legend_elements, loc='upper right', fontsize=10)
                else:
                    return None
                    
            elif chart_type == 'histogram':
                if len(numeric_cols) > 0:
                    value_col = numeric_cols[0]
                    
                    # Create histogram with enhanced styling
                    n, bins, patches = ax.hist(df[value_col], 
                                              bins=min(20, len(df)//2 + 1), 
                                              alpha=0.7, 
                                              color=CHART_COLORS[0],
                                              edgecolor='black',
                                              linewidth=0.5)
                    
                    # Color bars based on height
                    for i, (bar_height, patch) in enumerate(zip(n, patches)):
                        if bar_height > 0:
                            patch.set_facecolor(CHART_COLORS[i % len(CHART_COLORS)])
                    
                    # Add statistics text box
                    mean_val = df[value_col].mean()
                    std_val = df[value_col].std()
                    median_val = df[value_col].median()
                    
                    stats_text = f'Mean: {mean_val:.2f}\nStd: {std_val:.2f}\nMedian: {median_val:.2f}'
                    ax.text(0.02, 0.98, stats_text, 
                           transform=ax.transAxes, 
                           verticalalignment='top',
                           bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8),
                           fontsize=9, fontweight='bold')
                    
                    # Enhanced labels and title
                    ax.set_xlabel(f"{value_col.replace('_', ' ').title()}", fontsize=12, fontweight='bold')
                    ax.set_ylabel('Frequency', fontsize=12, fontweight='bold')
                    title = f'{question[:60]}...' if len(question) > 60 else question
                    ax.set_title(title, fontsize=14, fontweight='bold', pad=20)
                    
                    # Add grid and legend
                    ax.grid(True, alpha=0.3, axis='y')
                    ax.legend([f"{value_col.replace('_', ' ').title()} Distribution"], 
                             loc='upper right', fontsize=10)
                else:
                    return None
            
            # Ensure proper layout with extra padding for legends
            plt.tight_layout()
            plt.subplots_adjust(right=0.85)  # Make room for legends
            
            # Convert to base64 with high quality
            buffer = BytesIO()
            plt.savefig(buffer, format='png', dpi=300, bbox_inches='tight', 
                       facecolor='white', edgecolor='none')
            buffer.seek(0)
            image_base64 = base64.b64encode(buffer.getvalue()).decode()
            plt.close()
            
            # Create descriptive title
            chart_type_names = {
                'pie': 'Pie Chart',
                'bar': 'Bar Chart', 
                'line': 'Line Chart',
                'scatter': 'Scatter Plot',
                'histogram': 'Histogram'
            }
            
            chart_title = f"{chart_type_names.get(chart_type, 'Chart')}: {question[:80]}{'...' if len(question) > 80 else ''}"
            
            return {
                'type': chart_type,
                'data': image_base64,
                'title': chart_title
            }
            
        except Exception as e:
            print(f"[ERROR] Chart creation error: {str(e)}")
            return None