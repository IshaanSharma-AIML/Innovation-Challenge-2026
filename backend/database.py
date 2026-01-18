# database.py
import mysql.connector
from mysql.connector import Error, pooling
from typing import Optional, Dict, Any
import urllib.parse
from sqlalchemy import create_engine

from config import MYSQL_HOST, MYSQL_USER, MYSQL_PASSWORD, MYSQL_DATABASE, MYSQL_PORT, DB_TIMEZONE, DB_SSL_DISABLED

# Connection pool
_db_pool = None

def _get_ssl_config() -> Dict[str, Any]:
    """Get SSL configuration for Aurora DB connections"""
    if DB_SSL_DISABLED:
        return {}
    
    # Check if we're connecting to Aurora
    is_aurora = ".rds.amazonaws.com" in MYSQL_HOST or ".aurora." in MYSQL_HOST
    
    if is_aurora:
        return {
            'ssl_verify_cert': False,
            'ssl_verify_identity': False
        }
    return {}

def _ensure_timezone(conn) -> None:
    """Ensure the MySQL connection uses the configured timezone"""
    try:
        cursor = conn.cursor()
        # Check current timezone first
        cursor.execute("SELECT @@session.time_zone as tz, @@global.time_zone as global_tz, @@system_time_zone as system_tz")
        result = cursor.fetchone()
        current_tz = result[0] if result else None
        
        # Only set if not already the desired timezone
        if current_tz != DB_TIMEZONE:
            cursor.execute(f"SET time_zone = '{DB_TIMEZONE}'")
            # Verify timezone is set correctly
            cursor.execute("SELECT @@session.time_zone as tz")
            verify_result = cursor.fetchone()
            if verify_result and verify_result[0] != DB_TIMEZONE:
                print(f"[WARNING] Timezone not set to {DB_TIMEZONE}. Session: {verify_result[0]}")
            elif current_tz != DB_TIMEZONE:
                print(f"[DB] Timezone changed from {current_tz} to {DB_TIMEZONE}")
        cursor.close()
    except Exception as e:
        print(f"[WARNING] Failed to set timezone: {e}")

def get_db_connection():
    """Get a database connection from the pool"""
    global _db_pool
    
    try:
        ssl_config = _get_ssl_config()
        
        # Base connection parameters
        connection_params = {
            'host': MYSQL_HOST,
            'user': MYSQL_USER,
            'password': MYSQL_PASSWORD,
            'database': MYSQL_DATABASE,
            'port': MYSQL_PORT,
            'charset': 'utf8mb4',
            'collation': 'utf8mb4_unicode_ci'
        }
        
        # Add SSL configuration if needed
        connection_params.update(ssl_config)

        # Initialize connection pool if not exists
        if _db_pool is None:
            try:
                # Create a test connection to verify credentials
                test_conn = mysql.connector.connect(**connection_params)
                test_cursor = test_conn.cursor()
                test_cursor.execute(f"SET time_zone = '{DB_TIMEZONE}'")
                test_cursor.close()
                test_conn.close()
                
                pool_params = connection_params.copy()
                pool_params.update({
                    'pool_name': "mypool",
                    'pool_size': 10,
                    'pool_reset_session': False,
                    'autocommit': False
                })
                
                _db_pool = pooling.MySQLConnectionPool(**pool_params)
                print("[DB] Connection pool initialized successfully")
                
                # Initialize connections in the pool with timezone
                init_conns = []
                for _ in range(min(3, 10)):
                    try:
                        conn = _db_pool.get_connection()
                        _ensure_timezone(conn)
                        init_conns.append(conn)
                    except:
                        break
                
                # Return connections to pool
                for conn in init_conns:
                    try:
                        conn.close()
                    except:
                        pass
            except ImportError:
                print("[DB] Connection pooling not available, using single connections")
                _db_pool = "no_pool"
        
        # Use connection pool if available
        if _db_pool != "no_pool" and _db_pool is not None:
            try:
                conn = _db_pool.get_connection()
                _ensure_timezone(conn)
                return conn
            except Error as e:
                print(f"[DB] Error getting connection from pool: {e}")
                # Fallback to single connection
                conn = mysql.connector.connect(**connection_params)
                _ensure_timezone(conn)
                return conn
        else:
            # Fallback: single connection
            connection = mysql.connector.connect(**connection_params)
            _ensure_timezone(connection)
            return connection
    except Error as e:
        print(f"Error connecting to MySQL/Aurora: {e}")
        return None

def create_sqlalchemy_engine(db_host: str, db_user: str, db_password: str, db_name: str, db_port: str = "3306"):
    """Create SQLAlchemy engine for DatabaseAnalyzer"""
    # URL encode the password to handle special characters
    encoded_password = urllib.parse.quote_plus(db_password)
    
    # Determine database type based on port
    if db_port == "5432" or db_port == 5432:
        # PostgreSQL connection
        connection_string = f"postgresql+psycopg2://{db_user}:{encoded_password}@{db_host}:{db_port}/{db_name}"
    else:
        # MySQL connection (default)
        connection_string = f"mysql+pymysql://{db_user}:{encoded_password}@{db_host}:{db_port}/{db_name}?charset=utf8mb4"
    
    return create_engine(connection_string)