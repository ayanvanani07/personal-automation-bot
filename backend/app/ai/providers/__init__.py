"""Cloud and local AI provider adapters (Phase 4 & Phase 15.2)."""

from app.ai.providers.gemini import GeminiClient, GeminiProvider
from app.ai.providers.groq import GroqClient, GroqProvider
from app.ai.providers.ollama import (
    OllamaClient,
    OllamaProvider,
    detect_hardware_and_recommendations,
)
from app.ai.providers.openrouter import OpenRouterClient, OpenRouterProvider

__all__ = [
    "GeminiClient",
    "GeminiProvider",
    "GroqClient",
    "GroqProvider",
    "OllamaClient",
    "OllamaProvider",
    "OpenRouterClient",
    "OpenRouterProvider",
    "detect_hardware_and_recommendations",
]
