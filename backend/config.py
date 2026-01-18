# config.py
import os
from dotenv import load_dotenv
from typing import List

# Load environment variables
load_dotenv()

# JWT Configuration
JWT_SECRET = os.getenv("JWT_SECRET")
ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", JWT_SECRET)

# GROQ Configuration
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL")

# Database Configuration (MySQL/Aurora)
MYSQL_HOST = os.getenv("MYSQL_HOST")
MYSQL_USER = os.getenv("MYSQL_USER")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
DB_TIMEZONE = os.getenv("DB_TIMEZONE", "+05:30")
DB_SSL_DISABLED = os.getenv("DB_SSL_DISABLED", "false").lower() == "true"

# CORS Configuration
FRONTEND_ORIGINS_ENV = os.getenv("FRONTEND_ORIGIN", "")
ALLOWED_ORIGINS = [origin.strip() for origin in FRONTEND_ORIGINS_ENV.split(",") if origin.strip()]

# Localhost origins for development
LOCALHOST_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:3001",
    "http://localhost:4070",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:3001",
    "http://127.0.0.1:4070",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]

# All allowed origins
ALL_ALLOWED_ORIGINS = list({*ALLOWED_ORIGINS, *LOCALHOST_ORIGINS})

# Cache Configuration
CACHE_TTL_SECONDS = 30
ANALYZER_CACHE_TTL_SECONDS = 300

# Rate Limiting Configuration
MAX_RETRIES = 3
INITIAL_DELAY = 1
MAX_DELAY = 60
BACKOFF_FACTOR = 2

# Security Configuration
SENSITIVE_COLUMN_PATTERNS = {
    'email': r'.*email.*',
    'phone': r'.*(phone|mobile|tel|telephone).*',
    'ssn': r'.*(ssn|social.*security).*',
    'credit_card': r'.*(card|credit|payment.*card).*',
    'id': r'.*(_id|id)$',
    'name': r'.*name$',
    'address': r'.*(address|street|city|zip|postal).*',
    'account': r'.*(account|account_number).*',
    'customer': r'.*(customer_id|customer_number).*',
    'order': r'.*(order_id|order_number|invoice).*',
    'password': r'.*(password|passwd|pwd).*',
    'token': r'.*(token|api_key|secret).*',
}

# Validation Configuration
INAPPROPRIATE_PATTERNS = [
    r'\b(?:porn|xxx|adult\s+content|nsfw|explicit\s+content)\b',
    r'\b(?:cocaine|heroin|marijuana|weed)\b',
    r'\b(?:kill\s+someone|murder|assault\s+someone)\b',
    r'\b(?:hack\s+into|crack\s+password|steal\s+data)\b',
    r'\b(?:illegal\s+activities|unauthorized\s+access)\b'
]

# Chart Configuration
CHART_COLORS = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd', 
                '#8c564b', '#e377c2', '#7f7f7f', '#bcbd22', '#17becf']

# Print configuration
def print_config():
    print(f"[CORS] Enabled for origins: {ALL_ALLOWED_ORIGINS}")
    if not ALLOWED_ORIGINS:
        print("[CORS] FRONTEND_ORIGIN not set; defaulting to localhost origins only. Set FRONTEND_ORIGIN for deployed environments.")
    
    if not JWT_SECRET:
        print("[WARNING] JWT_SECRET not found in environment variables")
    
    if not GROQ_API_KEY:
        print("[WARNING] GROQ_API_KEY not found in environment variables")
    
    if not GROQ_MODEL:
        print("[WARNING] GROQ_MODEL not found in environment variables")