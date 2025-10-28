# readerx/parsers/registry.py
from readerx.parsers.so import SOParser
from readerx.parsers.item import ItemParser

_PARSER_MAP = {
    "so": SOParser(),
    "item": ItemParser()
}

def get_parser_for(doc_kind_code: str):
    key = (doc_kind_code or "").lower()
    if key not in _PARSER_MAP:
        raise Exception(f"No parser registered for '{doc_kind_code}'.")
    return _PARSER_MAP[key]
