# readerx/utils/jsonutil.py
import json

def parse_json_relaxed(val, default=None):
    """Backward-friendly JSON loader (kept for any old cfg values)."""
    if val in (None, ""):
        return default if default is not None else {}
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except json.JSONDecodeError:
        try:
            return json.loads(val.replace("\\", "\\\\"))
        except Exception:
            return default if default is not None else {}
