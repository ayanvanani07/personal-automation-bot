"""Wire-format schemas for the Google Gemini Developer API (v1beta)."""

from pydantic import BaseModel, ConfigDict, Field


class GeminiModelWire(BaseModel):
    """Single model descriptor returned by GET /v1beta/models."""

    model_config = ConfigDict(extra="ignore")

    name: str
    displayName: str | None = None
    description: str | None = None
    version: str | None = None
    inputTokenLimit: int | None = None
    outputTokenLimit: int | None = None
    temperature: float | None = None
    maxTemperature: float | None = None
    topP: float | None = None
    topK: int | None = None
    supportedGenerationMethods: list[str] = Field(default_factory=list)


class GeminiModelsListResponse(BaseModel):
    """Response contract for GET /v1beta/models."""

    model_config = ConfigDict(extra="ignore")

    models: list[GeminiModelWire] = Field(default_factory=list)
    nextPageToken: str | None = None


class GeminiPartWire(BaseModel):
    """Text part inside a Gemini candidate content object."""

    model_config = ConfigDict(extra="ignore")

    text: str | None = None


class GeminiContentWire(BaseModel):
    """Candidate content container."""

    model_config = ConfigDict(extra="ignore")

    role: str | None = None
    parts: list[GeminiPartWire] = Field(default_factory=list)


class GeminiCandidateWire(BaseModel):
    """Single generated candidate."""

    model_config = ConfigDict(extra="ignore")

    content: GeminiContentWire | None = None
    finishReason: str | None = None
    finishMessage: str | None = None


class GeminiUsageMetadataWire(BaseModel):
    """Token counter summary reported by Gemini."""

    model_config = ConfigDict(extra="ignore")

    promptTokenCount: int | None = None
    candidatesTokenCount: int | None = None
    totalTokenCount: int | None = None


class GeminiPromptFeedbackWire(BaseModel):
    """Optional prompt safety block metadata."""

    model_config = ConfigDict(extra="ignore")

    blockReason: str | None = None


class GeminiGenerateResponse(BaseModel):
    """Response contract for generateContent and streamGenerateContent SSE frames."""

    model_config = ConfigDict(extra="ignore")

    candidates: list[GeminiCandidateWire] = Field(default_factory=list)
    usageMetadata: GeminiUsageMetadataWire | None = None
    promptFeedback: GeminiPromptFeedbackWire | None = None
