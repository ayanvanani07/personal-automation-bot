"""Wire-format schemas for the local Ollama REST API (docs.ollama.com)."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class OllamaModelDetailsWire(BaseModel):
    """Subset of model details returned by Ollama /api/tags and /api/show."""

    model_config = ConfigDict(extra="ignore")

    format: str | None = None
    family: str | None = None
    parameter_size: str | None = None
    quantization_level: str | None = None


class OllamaModelTagWire(BaseModel):
    """Single installed model entry from GET /api/tags."""

    model_config = ConfigDict(extra="ignore")

    name: str
    model: str | None = None
    size: int | None = None
    digest: str | None = None
    details: OllamaModelDetailsWire = Field(default_factory=OllamaModelDetailsWire)


class OllamaTagsResponse(BaseModel):
    """Response contract for GET /api/tags."""

    model_config = ConfigDict(extra="ignore")

    models: list[OllamaModelTagWire] = Field(default_factory=list)


class OllamaVersionResponse(BaseModel):
    """Response contract for GET /api/version."""

    model_config = ConfigDict(extra="ignore")

    version: str | None = None


class OllamaChatMessageWire(BaseModel):
    """Assistant or user message object returned by POST /api/chat."""

    model_config = ConfigDict(extra="ignore")

    role: str = "assistant"
    content: str = ""


class OllamaChatResponse(BaseModel):
    """Response contract for unary and streaming chunks from POST /api/chat."""

    model_config = ConfigDict(extra="ignore")

    model: str = ""
    message: OllamaChatMessageWire | None = None
    done: bool = False
    done_reason: str | None = None
    prompt_eval_count: int | None = None
    eval_count: int | None = None
    error: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class OllamaPullProgressWire(BaseModel):
    """Streaming NDJSON progress chunk emitted by POST /api/pull."""

    model_config = ConfigDict(extra="ignore")

    status: str = ""
    digest: str | None = None
    total: int | None = None
    completed: int | None = None
    error: str | None = None
