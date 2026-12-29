"""Local Ollama AI provider package."""

from app.ai.providers.ollama.client import (
    OllamaClient,
    detect_hardware_and_recommendations,
)
from app.ai.providers.ollama.provider import OllamaProvider

__all__ = ["OllamaClient", "OllamaProvider", "detect_hardware_and_recommendations"]
