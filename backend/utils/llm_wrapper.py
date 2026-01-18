# utils/llm_wrapper.py
from groq import Groq
from typing import List, Dict, Any

from config import GROQ_API_KEY, GROQ_MODEL
from rate_limiting import invoke_llm_with_retry_sync

def create_groq_llm_wrapper(model: str = None, temperature: float = 0.0, max_tokens: int = None):
    """Create a GROQ LLM wrapper compatible with langchain interface
    
    Optimized for full Groq potential:
    - Uses max_tokens for better control (default: 8192 for most models)
    - Optimized temperature for SQL generation (0.0) and analysis (0.3)
    - Better prompt handling for improved accuracy
    """
    groq_api_key = GROQ_API_KEY
    if not groq_api_key:
        raise ValueError("GROQ_API_KEY environment variable is required")
    
    # Get model from parameter, then env variable, or raise error if not set
    groq_model = model or GROQ_MODEL
    if not groq_model:
        raise ValueError("GROQ_MODEL environment variable is required. Please set it in your .env file.")
    
    groq_client = Groq(api_key=groq_api_key)
    
    # Set optimal max_tokens based on model (Groq models support up to 8192 or 32768)
    # Default to 8192 for most models, or use provided value
    if max_tokens is None:
        # For models like llama-3.1-70b, mixtral-8x7b, use higher limits
        if any(model_name in groq_model.lower() for model_name in ['70b', 'mixtral', 'llama-3.1']):
            default_max_tokens = 8192
        else:
            default_max_tokens = 8192
        max_tokens = default_max_tokens
    
    class GroqLLMWrapper:
        def __init__(self, client, model, temperature, max_tokens):
            self.client = client
            self.model = model
            self.temperature = temperature
            self.max_tokens = max_tokens
            # LangChain compatibility attributes
            self.model_name = model
            self._llm_type = "groq"
            self._identifying_params = {
                "model": model,
                "temperature": temperature,
                "max_tokens": max_tokens
            }
        
        def invoke(self, messages: List[Dict[str, str]]):
            # Convert langchain message format to Groq format
            groq_messages = []
            for msg in messages:
                role = msg.get("role", "user")
                content = msg.get("content", "")
                if role == "system":
                    groq_messages.append({"role": "system", "content": content})
                elif role == "user" or role == "human":
                    groq_messages.append({"role": "user", "content": content})
                elif role == "assistant" or role == "ai":
                    groq_messages.append({"role": "assistant", "content": content})
            
            # Create API call parameters - optimized for full Groq potential
            api_params = {
                "model": self.model,
                "messages": groq_messages,
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
                # Additional optimizations
                "top_p": 0.95,  # Nucleus sampling for better quality
                "stream": False,  # Set to True if streaming is needed
            }
            
            # For compound models, handle tool calls if needed
            response = self.client.chat.completions.create(**api_params)
            
            # Handle compound model responses (may include tool calls)
            message = response.choices[0].message
            content = message.content
            
            # If there are tool calls, compound model handles them automatically
            if not content and hasattr(message, 'tool_calls') and message.tool_calls:
                content = "Processing with tools..."
            
            # Return a response object compatible with langchain
            class Response:
                def __init__(self, content):
                    self.content = content
            
            return Response(content if content else "No response generated")
        
        def bind(self, **kwargs):
            """
            LangChain compatibility method: bind additional parameters to the LLM.
            Returns a new instance with bound parameters.
            """
            # Create a new instance with updated parameters
            new_temperature = kwargs.get('temperature', self.temperature)
            new_model = kwargs.get('model', self.model)
            new_max_tokens = kwargs.get('max_tokens', self.max_tokens)
            
            # Return a new wrapper with bound parameters
            bound_wrapper = GroqLLMWrapper(self.client, new_model, new_temperature, new_max_tokens)
            return bound_wrapper
        
        def __call__(self, messages):
            """Make the wrapper callable like a LangChain LLM"""
            return self.invoke(messages)
    
    return GroqLLMWrapper(groq_client, groq_model, temperature, max_tokens)