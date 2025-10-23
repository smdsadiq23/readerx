from abc import ABC, abstractmethod

class BaseParser(ABC):
    key = "base"

    @abstractmethod
    def parse(self, pdf_path: str, cfg: dict) -> dict:
        """Return dict: { 'meta': {...}, 'rows': [ {...}, ... ] }"""
        ...
