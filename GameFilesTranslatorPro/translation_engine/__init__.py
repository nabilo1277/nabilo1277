from .translator import TranslationEngine, TranslationError

try:
    from .text_protector import TextProtector, ProtectedTranslator
except ImportError:
    TextProtector = ProtectedTranslator = None   # اختيارية: لا تُسقط الحزمة

__all__ = ["TranslationEngine", "TranslationError", "TextProtector", "ProtectedTranslator"]
