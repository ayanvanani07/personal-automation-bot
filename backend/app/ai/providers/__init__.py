"""Cloud and local AI provider adapters (Phase 4)."""

from app.ai.providers.gemini import GeminiClient, GeminiProvider
from app.ai.providers.ollama import (
    OllamaClient,
    OllamaProvider,
    detect_hardware_and_recommendations,
)

__all__ = [
    "GeminiClient",
    "GeminiProvider",
    "OllamaClient",
    "OllamaProvider",
    "detect_hardware_and_recommendations",
]
