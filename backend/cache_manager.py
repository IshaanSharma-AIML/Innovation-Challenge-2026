# cache_manager.py
import time
from typing import Any, Dict
from functools import lru_cache

from config import CACHE_TTL_SECONDS, ANALYZER_CACHE_TTL_SECONDS

# Simple in-memory caches
_cache: Dict[str, Any] = {}
_cache_ttl: Dict[str, float] = {}  # Time-to-live for cache entries

# Cache for DatabaseAnalyzer instances
_analyzer_cache: Dict[str, Any] = {}
_analyzer_cache_ttl: Dict[str, float] = {}

def get_cache(key: str) -> Any:
    """Get item from cache if it exists and hasn't expired"""
    current_time = time.time()
    
    if key in _cache and key in _cache_ttl:
        if current_time < _cache_ttl[key]:
            return _cache[key]
        else:
            # Cache expired, remove it
            del _cache[key]
            del _cache_ttl[key]
    
    return None

def set_cache(key: str, value: Any, ttl: int = CACHE_TTL_SECONDS) -> None:
    """Set item in cache with TTL"""
    _cache[key] = value
    _cache_ttl[key] = time.time() + ttl

def delete_cache(key: str) -> None:
    """Delete item from cache"""
    if key in _cache:
        del _cache[key]
    if key in _cache_ttl:
        del _cache_ttl[key]

def get_analyzer_cache(key: str) -> Any:
    """Get analyzer from cache if it exists and hasn't expired"""
    current_time = time.time()
    
    if key in _analyzer_cache and key in _analyzer_cache_ttl:
        if current_time < _analyzer_cache_ttl[key]:
            return _analyzer_cache[key]
        else:
            # Cache expired, remove it
            del _analyzer_cache[key]
            del _analyzer_cache_ttl[key]
    
    return None

def set_analyzer_cache(key: str, value: Any, ttl: int = ANALYZER_CACHE_TTL_SECONDS) -> None:
    """Set analyzer in cache with TTL"""
    _analyzer_cache[key] = value
    _analyzer_cache_ttl[key] = time.time() + ttl

def delete_analyzer_cache(key: str) -> None:
    """Delete analyzer from cache"""
    if key in _analyzer_cache:
        del _analyzer_cache[key]
    if key in _analyzer_cache_ttl:
        del _analyzer_cache_ttl[key]

def clear_all_caches() -> None:
    """Clear all caches (useful for testing)"""
    _cache.clear()
    _cache_ttl.clear()
    _analyzer_cache.clear()
    _analyzer_cache_ttl.clear()