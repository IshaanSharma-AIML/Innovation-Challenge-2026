# utils/helpers.py
import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Tuple, Dict, Any


def is_greeting(prompt: str) -> bool:
    """Check if the prompt is a greeting"""
    greetings = ['hi', 'hello', 'hey', 'good morning', 'good afternoon', 'good evening', 'greetings']
    prompt_lower = prompt.strip().lower()
    return any(prompt_lower.startswith(greet) for greet in greetings)

def is_thanks_message(prompt: str) -> bool:
    """Detect if the message is a thanks/thank you message"""
    thanks_patterns = [
        r'\b(?:thanks?|thank\s+you|thx|ty|grateful|appreciate)\b',
        r'\b(?:good|great|excellent|awesome|perfect|nice|wonderful|amazing)\s+(?:job|work|help|assistance|support)\b',
        r'\b(?:that\s+)?(?:was|is)\s+(?:helpful|useful|great|good|perfect)\b',
        r'\b(?:exactly|precisely|perfectly)\s+(?:what\s+)?(?:i\s+)?(?:needed|wanted|was\s+looking\s+for)\b'
    ]
    prompt_lower = prompt.strip().lower()
    return any(re.search(pattern, prompt_lower) for pattern in thanks_patterns)

def is_database_structure_query(prompt: str) -> bool:
    """Detect if the prompt is asking about database structure (primary keys, foreign keys, indexes, etc.)"""
    structure_keywords = [
        r'\b(?:primary\s+key|pk)\b',
        r'\b(?:foreign\s+key|fk|references)\b',
        r'\b(?:index|indexes|indices)\b',
        r'\b(?:constraint|constraints)\b',
        r'\b(?:table\s+structure|schema\s+structure|database\s+structure)\b',
        r'\b(?:show\s+table|describe\s+table|desc\s+table)\b',
        r'\b(?:columns?\s+in|fields?\s+in)\b',
        r'\b(?:what\s+(?:are|is)\s+the\s+(?:primary|foreign|key|index))\b',
        r'\b(?:list\s+(?:primary|foreign|keys?|indexes?|constraints?))\b',
        r'\b(?:relationship|relationships|relations)\b',
    ]
    prompt_lower = prompt.strip().lower()
    return any(re.search(pattern, prompt_lower) for pattern in structure_keywords)

def is_empty_or_meaningless(prompt: str) -> bool:
    """Detect if the message is empty, very short, or meaningless"""
    prompt_clean = prompt.strip()
    
    # Check if empty or very short
    if len(prompt_clean) < 3:
        return True
    
    # Check for meaningless patterns
    meaningless_patterns = [
        r'^\s*[.!?,\s]*\s*$',  # Only punctuation and spaces
        r'^\s*(?:ok|k|yes|no|maybe|sure|alright|fine|good|bad|nice|cool|wow|omg|lol|haha|hehe)\s*$',
        r'^\s*(?:test|testing|hello|hi|hey)\s*$',  # Simple test messages
        r'^\s*[a-zA-Z]{1,2}\s*$',  # Single letters or very short words
    ]
    
    prompt_lower = prompt_clean.lower()
    return any(re.search(pattern, prompt_lower) for pattern in meaningless_patterns)

def generate_conversation_title(first_message: str = None) -> str:
    """Generate a conversation title from the first message or current timestamp"""
    if first_message and first_message.strip():
        title = (first_message.strip()[:60] + '...') if len(first_message.strip()) > 60 else first_message.strip()
    else:
        ist_tz = timezone(timedelta(hours=5, minutes=30))
        title = f"Conversation {datetime.now(ist_tz).strftime('%Y-%m-%d %H:%M')}"
    return title

def get_ist_time() -> datetime:
    """Get current time in IST timezone"""
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    return datetime.now(ist_tz)

def parse_query_result(result_str: str) -> List[Dict[str, Any]]:
    """
    Parse query result string into structured format (list of dicts).
    Handles different result formats from SQLDatabase.run()
    """
    if not result_str:
        return []
    
    # Log the raw result format for debugging
    print(f"[DEBUG] Parsing query result, type: {type(result_str)}, length: {len(str(result_str)) if result_str else 0}")
    
    # Try to parse as Python tuple/list format first (common SQLDatabase output)
    result_str_clean = str(result_str).strip()
    if result_str_clean.startswith('[') and result_str_clean.endswith(']'):
        try:
            # Use eval with safe namespace to parse Python data structures
            from decimal import Decimal
            from datetime import datetime, date
            eval_namespace = {
                'Decimal': Decimal,
                'datetime': datetime,
                'date': date,
                '__builtins__': {}
            }
            parsed_data = eval(result_str_clean, eval_namespace)
            
            if isinstance(parsed_data, list) and len(parsed_data) > 0:
                # Convert tuples/lists to dictionaries
                result_list = []
                first_item = parsed_data[0]
                if isinstance(first_item, (tuple, list)):
                    # Multi-column result
                    if len(first_item) > 0:
                        # For single column, use generic name
                        if len(first_item) == 1:
                            column_name = 'value'  # Default
                            # Try to infer from context
                            result_str_lower = str(result_str).lower()
                            if 'department' in result_str_lower:
                                column_name = 'department_name'
                            elif 'employee' in result_str_lower:
                                column_name = 'employee_name'
                            elif 'name' in result_str_lower:
                                column_name = 'name'
                            
                            for row in parsed_data:
                                if isinstance(row, (tuple, list)) and len(row) > 0:
                                    result_list.append({column_name: row[0]})
                        else:
                            # Multiple columns - use column_0, column_1, etc.
                            for row in parsed_data:
                                if isinstance(row, (tuple, list)):
                                    row_dict = {}
                                    for i, value in enumerate(row):
                                        # Convert Decimal and datetime objects
                                        if hasattr(value, 'to_eng_string'):  # Decimal
                                            row_dict[f'column_{i}'] = float(value)
                                        elif hasattr(value, 'isoformat'):  # datetime
                                            row_dict[f'column_{i}'] = str(value)
                                        else:
                                            row_dict[f'column_{i}'] = value
                                    result_list.append(row_dict)
                    else:
                        result_list.append({'value': None})
                else:
                    # Single value per row
                    for row in parsed_data:
                        result_list.append({'value': row})
                
                print(f"[DEBUG] Parsed as Python tuple/list: {len(result_list)} records")
                return result_list
        except Exception as e:
            print(f"[DEBUG] Python tuple/list parse failed: {str(e)}")
            pass
    
    # Parse tabular format (common SQLDatabase output)
    lines = result_str.strip().split('\n')
    print(f"[DEBUG] Split into {len(lines)} lines")
    
    if len(lines) < 1:
        print(f"[DEBUG] No lines found, returning empty list")
        return []
    
    # First line is usually headers
    headers = []
    if len(lines) > 0:
        # Try tab-separated first (most common for SQLDatabase)
        headers = [h.strip() for h in lines[0].split('\t') if h.strip()]
        if not headers or len(headers) < 2:
            # Try comma-separated
            headers = [h.strip() for h in lines[0].split(',') if h.strip()]
        if not headers or len(headers) < 2:
            # Try pipe-separated
            headers = [h.strip() for h in lines[0].split('|') if h.strip()]
    
    if not headers:
        print(f"[DEBUG] No headers found, returning raw result")
        return [{"raw_result": result_str}]
    
    print(f"[DEBUG] Found {len(headers)} headers: {headers}")
    
    result_list = []
    for line_idx, line in enumerate(lines[1:], start=1):
        if not line.strip():
            continue
        
        # Try tab-separated first
        values = [v.strip() for v in line.split('\t')]
        if not values or len(values) < len(headers):
            # Try comma-separated
            values = [v.strip() for v in line.split(',')]
        if not values or len(values) < len(headers):
            # Try pipe-separated
            values = [v.strip() for v in line.split('|')]
        
        # Handle cases where values might have empty strings
        values = [v if v else None for v in values]
        
        # Match values to headers
        if len(values) >= len(headers):
            row_dict = {}
            for i, header in enumerate(headers):
                row_dict[header] = values[i] if i < len(values) else None
            result_list.append(row_dict)
        elif len(values) > 0:
            # Partial match - still add what we have
            row_dict = {}
            for i, header in enumerate(headers):
                if i < len(values):
                    row_dict[header] = values[i]
                else:
                    row_dict[header] = None
            result_list.append(row_dict)
    
    print(f"[DEBUG] Parsed {len(result_list)} records from tabular format")
    return result_list if result_list else [{"raw_result": result_str}]

def format_results_for_llm(results: Any) -> str:
    """
    Format structured results (list of dicts) back to string format for LLM.
    """
    if not results:
        return "No results"
    
    if isinstance(results, str):
        return results
    
    if isinstance(results, list):
        if len(results) == 0:
            return "No results"
        
        # Format as table-like structure
        if isinstance(results[0], dict):
            # Get all unique keys
            all_keys = set()
            for row in results:
                all_keys.update(row.keys())
            headers = sorted(list(all_keys))
            
            # Format as rows
            formatted_lines = []
            for row in results:
                row_values = [str(row.get(h, '')) for h in headers]
                formatted_lines.append('\t'.join(row_values))
            
            header_line = '\t'.join(headers)
            return header_line + '\n' + '\n'.join(formatted_lines)
        else:
            # If list of non-dicts, join them
            return '\n'.join(str(r) for r in results)
    
    return str(results)

def remove_sql_blocks_and_tables(text: str, table_names: List[str] = None) -> str:
    """Remove SQL code blocks and table names from text while preserving markdown tables"""
    # Remove SQL code blocks (```sql ... ```) but preserve markdown tables
    text = re.sub(r"```sql[\s\S]*?```", "", text, flags=re.IGNORECASE)
    
    # Split text into lines to preserve markdown table structure
    lines = text.split('\n')
    processed_lines = []
    
    for line in lines:
        # Check if this line is part of a markdown table (contains |)
        if '|' in line and not line.strip().startswith('```'):
            # For markdown table lines, only remove SQL code blocks, not table names
            line = re.sub(r"`([^`]+)`", r"\1", line)  # Remove backticks but keep content
            processed_lines.append(line)
        else:
            # For non-table lines, remove table names more aggressively
            line = re.sub(r"`[^`]+`", "", line)
            # Remove known table names (case-insensitive) but not if they're part of data
            if table_names:
                for tbl in table_names:
                    line = re.sub(rf"\b{re.escape(tbl)}\b", "", line, flags=re.IGNORECASE)
            processed_lines.append(line)
    
    text = '\n'.join(processed_lines)
    
    # Remove any '[REDACTED_TABLE]' tokens
    text = text.replace('[REDACTED_TABLE]', '')
    
    # Only collapse whitespace outside of markdown tables
    lines = text.split('\n')
    final_lines = []
    for line in lines:
        if '|' in line:
            # This is a markdown table line, preserve it as-is
            final_lines.append(line)
        else:
            # For non-table lines, normalize whitespace
            line = re.sub(r'\s+', ' ', line).strip()
            if line:
                final_lines.append(line)
    
    return '\n'.join(final_lines)
def get_last_10_messages(conversation_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    """
    Get last N messages for a conversation for context
    """
    from database import get_db_connection
    from datetime import datetime, timezone, timedelta
    
    conn = get_db_connection()
    if not conn:
        return []
    
    try:
        cursor = conn.cursor(dictionary=True)
        
        # Ensure IST timezone
        cursor.execute("SET time_zone = '+05:30'")
        
        cursor.execute("""
            SELECT id, conversation_id, user_id, role, content, query_type, 
                   generated_sql, UNIX_TIMESTAMP(CONVERT_TZ(created_at, @@session.time_zone, '+05:30')) as created_at_ts
            FROM messages
            WHERE conversation_id = %s
            AND COALESCE(is_archived, 0) = 0
            ORDER BY created_at ASC  # Get oldest first for context
            LIMIT %s
        """, (conversation_id, limit))
        
        messages = cursor.fetchall()
        
        # Convert timestamps
        ist_tz = timezone(timedelta(hours=5, minutes=30))
        for msg in messages:
            if msg.get('created_at_ts'):
                dt = datetime.fromtimestamp(msg['created_at_ts'], tz=ist_tz)
                msg['created_at'] = dt.isoformat()
                msg.pop('created_at_ts', None)
        
        cursor.close()
        return messages  # Already in chronological order (oldest to newest)
    except Exception as e:
        print(f"[ERROR] Failed to get messages: {str(e)}")
        return []
    finally:
        conn.close()


def correct_grammar_and_spelling(text: str) -> str:
    """
    Correct grammar and spelling errors in user input using LLM.
    This helps non-technical users by fixing typos before processing their queries.
    
    Args:
        text: The input text that may contain typos or grammar errors
        
    Returns:
        Corrected text, or original text if correction fails
    """
    # Skip correction for very short messages or empty text
    if not text or len(text.strip()) < 3:
        return text
    
    # Skip correction for greetings and simple messages
    if is_greeting(text) or is_thanks_message(text) or is_empty_or_meaningless(text):
        return text
    
    try:
        # Import LLM wrapper and rate limiting
        from utils.llm_wrapper import create_groq_llm_wrapper
        from rate_limiting import invoke_llm_with_retry_sync
        
        # Create LLM instance for grammar correction (use lower temperature for consistent corrections)
        llm = create_groq_llm_wrapper(temperature=0.1, max_tokens=512)
        
        # Create correction prompt
        correction_prompt = f"""Please correct any grammar and spelling errors in the following user message. 
Keep the meaning and intent exactly the same. Only fix typos, spelling mistakes, and basic grammar errors.
Do not change the structure or add any explanations. Return only the corrected text.

User message:
{text}

Corrected message:"""
        
        messages = [
            {"role": "system", "content": "You are a helpful assistant that corrects grammar and spelling errors while preserving the original meaning and intent."},
            {"role": "user", "content": correction_prompt}
        ]
        
        # Invoke LLM with retry logic
        response = invoke_llm_with_retry_sync(llm, messages)
        corrected_text = response.content.strip() if hasattr(response, 'content') else str(response).strip()
        
        # Clean up the response - remove any markdown formatting or quotes
        corrected_text = re.sub(r'^["\']|["\']$', '', corrected_text)  # Remove surrounding quotes
        corrected_text = re.sub(r'^```[\w]*\n?|```$', '', corrected_text, flags=re.MULTILINE)  # Remove code blocks
        corrected_text = corrected_text.strip()
        
        # If correction resulted in empty or very different text, return original
        if not corrected_text or len(corrected_text) < len(text) * 0.5:  # If more than 50% shorter, might be error
            print(f"[DEBUG] Grammar correction returned suspiciously short text, using original")
            return text
        
        # Log correction for debugging
        if corrected_text.lower() != text.lower():
            print(f"[DEBUG] Grammar correction: '{text}' -> '{corrected_text}'")
        
        return corrected_text
        
    except Exception as e:
        # If correction fails, return original text
        print(f"[WARNING] Grammar correction failed: {str(e)}, using original text")
        return text

