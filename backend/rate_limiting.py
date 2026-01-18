# rate_limiting.py
import time
from functools import wraps
from typing import Callable, Any

from config import MAX_RETRIES, INITIAL_DELAY, MAX_DELAY, BACKOFF_FACTOR

def retry_with_exponential_backoff(max_retries: int = MAX_RETRIES, 
                                   initial_delay: int = INITIAL_DELAY, 
                                   max_delay: int = MAX_DELAY, 
                                   backoff_factor: int = BACKOFF_FACTOR):
    """
    Decorator to retry function calls with exponential backoff for rate limit errors (429).
    
    Args:
        max_retries: Maximum number of retry attempts
        initial_delay: Initial delay in seconds before first retry
        max_delay: Maximum delay in seconds between retries
        backoff_factor: Multiplier for exponential backoff
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            delay = initial_delay
            last_exception = None
            
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    error_str = str(e).lower()
                    last_exception = e
                    
                    # Check if it's a rate limit error (429)
                    is_rate_limit = (
                        "429" in error_str or
                        "rate limit" in error_str or
                        "quota exceeded" in error_str or
                        "resource exhausted" in error_str or
                        "too many requests" in error_str
                    )
                    
                    if not is_rate_limit or attempt >= max_retries:
                        # Not a rate limit error, or max retries reached
                        raise
                    
                    # It's a rate limit error and we have retries left
                    print(f"[WARNING] Rate limit error (429) on attempt {attempt + 1}/{max_retries + 1}. Retrying in {delay} seconds...")
                    time.sleep(delay)
                    
                    # Calculate next delay with exponential backoff
                    delay = min(delay * backoff_factor, max_delay)
            
            # If we get here, all retries failed
            raise last_exception
        
        return wrapper
    return decorator

def invoke_llm_with_retry_sync(llm, messages, max_retries: int = MAX_RETRIES, 
                               initial_delay: int = INITIAL_DELAY, max_delay: int = MAX_DELAY):
    """
    Invoke LLM synchronously with retry logic for rate limit errors (429).
    
    Args:
        llm: The LLM instance to invoke
        messages: Messages to send to the LLM
        max_retries: Maximum number of retry attempts
        initial_delay: Initial delay in seconds before first retry
        max_delay: Maximum delay in seconds between retries
    
    Returns:
        LLM response
    """
    delay = initial_delay
    last_exception = None
    
    for attempt in range(max_retries + 1):
        try:
            return llm.invoke(messages)
        except Exception as e:
            error_str = str(e).lower()
            last_exception = e
            
            # Check if it's a rate limit error (429)
            is_rate_limit = (
                "429" in error_str or
                "rate limit" in error_str or
                "quota exceeded" in error_str or
                "resource exhausted" in error_str or
                "too many requests" in error_str
            )
            
            if not is_rate_limit or attempt >= max_retries:
                # Not a rate limit error, or max retries reached
                raise
            
            # It's a rate limit error and we have retries left
            wait_time = min(delay * (2 ** attempt), max_delay)
            print(f"[WARNING] GROQ API rate limit (429) on attempt {attempt + 1}/{max_retries + 1}. Waiting {wait_time} seconds before retry...")
            time.sleep(wait_time)
    
    # If we get here, all retries failed
    raise last_exception