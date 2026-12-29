"""Async HTTP client and hardware advisor for the local Ollama service."""

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx2
import psutil

from app.ai.configuration import (
    OLLAMA_DEFAULT_BASE_URL,
    OLLAMA_PROVIDER_ID,
    is_ollama_local_model_tag,
    validate_http_base_url,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import (
    AIConnectionTestResult,
    AIGenerationRequest,
    AIGenerationResult,
    AIModelInfo,
    AIModelPullResult,
    AIStreamChunk,
    AIUsageStats,
    HardwareProfile,
    ModelRecommendation,
)
from app.ai.providers.ollama.schemas import (
    OllamaChatResponse,
    OllamaTagsResponse,
    OllamaVersionResponse,
)
from app.ai.response_normalizer import normalize_generation_result
from app.core.constants import AIErrorCode, ProviderConnectionStatus
from app.utils.datetime_utils import utc_now


def detect_hardware_and_recommendations(
    disk_path: str = ".",
) -> tuple[HardwareProfile, list[ModelRecommendation]]:
    """Inspect host RAM/CPU/disk with psutil and build conservative local model advice."""
    mem = psutil.virtual_memory()
    total_ram_gb = round(mem.total / (1024**3), 1)
    available_ram_gb = round(mem.available / (1024**3), 1)
    disk_free_gb = round(psutil.disk_usage(disk_path).free / (1024**3), 1)
    cpu_cores = psutil.cpu_count(logical=True) or 1

    if total_ram_gb < 8.0:
        tier = "low_memory"
    elif total_ram_gb < 16.0:
        tier = "standard_memory"
    else:
        tier = "high_memory"

    profile = HardwareProfile(
        total_ram_gb=total_ram_gb,
        available_ram_gb=available_ram_gb,
        disk_free_gb=disk_free_gb,
        cpu_cores_logical=cpu_cores,
        tier=tier,
    )

    catalog: list[tuple[str, str, float, float, str]] = [
        (
            "llama3.2:1b",
            "Llama 3.2 1B (CPU-friendly compact)",
            4.0,
            1.3,
            "Lightweight general model suitable for low-RAM machines without a dedicated GPU.",
        ),
        (
            "qwen2.5:1.5b",
            "Qwen 2.5 1.5B (Compact JSON/instruction)",
            4.0,
            1.0,
            "Fast compact model well suited for simple text and structured formatting on 4-8 GB RAM.",
        ),
        (
            "llama3.2:3b",
            "Llama 3.2 3B (Balanced desktop)",
            8.0,
            2.0,
            "Balanced local model for 8-15 GB RAM desktops running CPU or shared GPU memory.",
        ),
        (
            "qwen2.5:7b",
            "Qwen 2.5 7B (Higher quality local)",
            16.0,
            4.7,
            "Higher accuracy for structured outputs on systems with at least 16 GB system RAM.",
        ),
        (
            "llama3.1:8b",
            "Llama 3.1 8B (Full desktop)",
            16.0,
            4.9,
            "Capable general assistant model recommended only for machines with 16+ GB RAM.",
        ),
    ]

    recommendations = [
        ModelRecommendation(
            model=model,
            title=title,
            min_ram_gb=min_ram,
            approximate_download_gb=dl_gb,
            rationale=rationale,
            install_command=f"ollama pull {model}",
            recommended_for_host=(total_ram_gb >= min_ram and disk_free_gb >= dl_gb + 2.0),
        )
        for model, title, min_ram, dl_gb, rationale in catalog
    ]
    return profile, recommendations


class OllamaClient:
    """Async HTTP client communicating with a local Ollama daemon."""

    def __init__(
        self,
        *,
        base_url: str = OLLAMA_DEFAULT_BASE_URL,
        timeout_seconds: float = 60.0,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = validate_http_base_url(base_url, field_name="ollama_base_url")
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _build_client(self, timeout_seconds: float | None = None) -> httpx2.AsyncClient:
        effective_timeout = timeout_seconds or self.timeout_seconds
        timeout = httpx2.Timeout(
            connect=min(10.0, effective_timeout),
            read=effective_timeout,
            write=min(15.0, effective_timeout),
            pool=min(10.0, effective_timeout),
        )
        return httpx2.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            transport=self._transport,
        )

    def _map_http_error(
        self,
        status_code: int,
        body_text: str,
        *,
        model_id: str | None = None,
    ) -> AIProviderError:
        message = body_text.strip()
        try:
            parsed = json.loads(body_text)
            if isinstance(parsed, dict) and isinstance(parsed.get("error"), str):
                message = parsed["error"].strip()
        except json.JSONDecodeError:
            pass

        lowered = message.lower()
        if status_code == 404 or "not found" in lowered:
            hint = (
                f" Run 'ollama pull {model_id}' or approve download from Settings."
                if model_id
                else ""
            )
            return AIProviderError(
                AIErrorCode.MODEL_NOT_FOUND,
                f"Ollama model '{model_id or 'requested'}' is not installed locally.{hint}",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            )

        if any(marker in lowered for marker in ("system memory", "out of memory", "vram", "allocate")):
            return AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                f"Insufficient local memory for Ollama model '{model_id or 'requested'}': "
                f"{message}. Choose a smaller quantized model in Settings.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            )

        return AIProviderError(
            AIErrorCode.PROVIDER_UNAVAILABLE,
            f"Ollama returned HTTP {status_code}: {message or 'Unexpected server error.'}",
            provider_id=OLLAMA_PROVIDER_ID,
            model_id=model_id,
        )

    def _build_messages(self, request: AIGenerationRequest) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        if request.system_prompt and request.system_prompt.strip():
            messages.append({"role": "system", "content": request.system_prompt.strip()})
        for turn in request.messages:
            messages.append({"role": turn.role, "content": turn.content})
        if request.prompt and request.prompt.strip():
            messages.append({"role": "user", "content": request.prompt.strip()})
        return messages

    def _build_chat_payload(
        self,
        request: AIGenerationRequest,
        *,
        model_id: str,
        stream: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": self._build_messages(request),
            "stream": stream,
        }
        options: dict[str, Any] = {}
        if request.temperature is not None:
            options["temperature"] = request.temperature
        if request.max_tokens is not None:
            options["num_predict"] = request.max_tokens
        if options:
            payload["options"] = options

        if request.response_format == "json":
            payload["format"] = request.json_schema if request.json_schema else "json"
        return payload

    async def list_models(self) -> tuple[list[AIModelInfo], str | None]:
        """Fetch locally installed Ollama models and optional daemon version."""
        try:
            async with self._build_client(timeout_seconds=min(15.0, self.timeout_seconds)) as client:
                tags_resp = await client.get("/api/tags")
                if tags_resp.status_code >= 400:
                    raise self._map_http_error(tags_resp.status_code, tags_resp.text)

                try:
                    tags_data = OllamaTagsResponse.model_validate(tags_resp.json())
                except Exception as exc:
                    raise AIProviderError(
                        AIErrorCode.INVALID_RESPONSE,
                        "Ollama returned malformed JSON from /api/tags.",
                        provider_id=OLLAMA_PROVIDER_ID,
                    ) from exc

                version: str | None = None
                try:
                    ver_resp = await client.get("/api/version")
                    if ver_resp.status_code == 200:
                        version = OllamaVersionResponse.model_validate(ver_resp.json()).version
                except (httpx2.HTTPError, ValueError):
                    version = None
        except AIProviderError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Timed out connecting to Ollama at {self.base_url}.",
                provider_id=OLLAMA_PROVIDER_ID,
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                f"Unable to reach local Ollama server at {self.base_url}. "
                "Verify Ollama is installed and running ('ollama serve').",
                provider_id=OLLAMA_PROVIDER_ID,
            ) from exc

        models: list[AIModelInfo] = []
        for entry in tags_data.models:
            if not is_ollama_local_model_tag(entry.name):
                continue
            details = entry.details
            models.append(
                AIModelInfo(
                    id=entry.name,
                    name=entry.name,
                    provider_id=OLLAMA_PROVIDER_ID,
                    description=(
                        f"{details.family} {details.parameter_size or ''}".strip()
                        if details.family
                        else "Local Ollama model"
                    ),
                    parameter_size=details.parameter_size,
                    quantization=details.quantization_level,
                    size_bytes=entry.size,
                    is_free_tier_verified=True,
                    supports_streaming=True,
                    supports_structured_output=True,
                    details={
                        "format": details.format,
                        "family": details.family,
                        "digest": entry.digest,
                    },
                )
            )
        return models, version

    async def test_connection(self) -> AIConnectionTestResult:
        """Probe local Ollama connectivity and model inventory."""
        started = time.perf_counter()
        tested_at = utc_now()
        try:
            models, version = await self.list_models()
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            return AIConnectionTestResult(
                provider_id=OLLAMA_PROVIDER_ID,
                success=True,
                status=ProviderConnectionStatus.CONNECTED,
                message=(
                    f"Connected to local Ollama ({len(models)} local model(s) installed)."
                    if models
                    else "Connected to local Ollama, but no local models are installed yet."
                ),
                latency_ms=latency_ms,
                available_models_count=len(models),
                tested_at=tested_at,
                details={
                    "base_url": self.base_url,
                    "ollama_version": version,
                    "local_models": [m.id for m in models],
                },
            )
        except AIProviderError as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            return AIConnectionTestResult(
                provider_id=OLLAMA_PROVIDER_ID,
                success=False,
                status=ProviderConnectionStatus.DISCONNECTED,
                message=exc.message,
                latency_ms=latency_ms,
                available_models_count=0,
                tested_at=tested_at,
                details={"error_code": exc.ai_error_code.value, "base_url": self.base_url},
            )

    async def get_model_details(self, model_id: str) -> AIModelInfo:
        """Fetch metadata for a specific installed local model."""
        if not is_ollama_local_model_tag(model_id):
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Ollama cloud model '{model_id}' is blocked; only local Ollama models are allowed.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            )
        models, _ = await self.list_models()
        for model in models:
            if model.id == model_id:
                return model

        try:
            async with self._build_client(timeout_seconds=min(15.0, self.timeout_seconds)) as client:
                show_resp = await client.post("/api/show", json={"model": model_id})
                if show_resp.status_code >= 400:
                    raise self._map_http_error(show_resp.status_code, show_resp.text, model_id=model_id)
                payload = show_resp.json()
        except AIProviderError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Timed out retrieving details for Ollama model '{model_id}'.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                f"Unable to reach local Ollama server at {self.base_url}.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "Ollama returned malformed JSON from /api/show.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc

        details = payload.get("details") if isinstance(payload, dict) else {}
        if not isinstance(details, dict):
            details = {}
        return AIModelInfo(
            id=model_id,
            name=model_id,
            provider_id=OLLAMA_PROVIDER_ID,
            parameter_size=details.get("parameter_size"),
            quantization=details.get("quantization_level"),
            is_free_tier_verified=True,
            details=details,
        )

    async def generate(self, request: AIGenerationRequest, *, model_id: str) -> AIGenerationResult:
        """Execute a unary chat/text completion against local Ollama /api/chat."""
        if not is_ollama_local_model_tag(model_id):
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Ollama cloud model '{model_id}' is blocked; only local Ollama models are allowed.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            )

        payload = self._build_chat_payload(request, model_id=model_id, stream=False)
        started = time.perf_counter()
        try:
            async with self._build_client(timeout_seconds=request.timeout_seconds) as client:
                resp = await client.post("/api/chat", json=payload)
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Ollama request timed out waiting for model '{model_id}'.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                f"Failed to connect to local Ollama at {self.base_url}.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc

        if resp.status_code >= 400:
            raise self._map_http_error(resp.status_code, resp.text, model_id=model_id)

        try:
            raw_json = resp.json()
            parsed = OllamaChatResponse.model_validate(raw_json)
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "Ollama returned malformed JSON from /api/chat.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc

        if parsed.error:
            raise self._map_http_error(500, parsed.error, model_id=model_id)
        if parsed.message is None:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "Ollama response did not contain a message payload.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            )

        latency_ms = (time.perf_counter() - started) * 1000
        return normalize_generation_result(
            provider_id=OLLAMA_PROVIDER_ID,
            model=parsed.model or model_id,
            raw_content=parsed.message.content,
            response_format=request.response_format,
            finish_reason=parsed.done_reason or ("stop" if parsed.done else None),
            prompt_tokens=parsed.prompt_eval_count,
            completion_tokens=parsed.eval_count,
            latency_ms=latency_ms,
        )

    async def generate_stream(
        self,
        request: AIGenerationRequest,
        *,
        model_id: str,
    ) -> AsyncIterator[AIStreamChunk]:
        """Stream NDJSON response chunks from local Ollama /api/chat."""
        if not is_ollama_local_model_tag(model_id):
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Ollama cloud model '{model_id}' is blocked; only local Ollama models are allowed.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            )

        payload = self._build_chat_payload(request, model_id=model_id, stream=True)
        try:
            async with (
                self._build_client(timeout_seconds=request.timeout_seconds) as client,
                client.stream("POST", "/api/chat", json=payload) as resp,
            ):
                    if resp.status_code >= 400:
                        body_bytes = await resp.aread()
                        raise self._map_http_error(
                            resp.status_code,
                            body_bytes.decode("utf-8", errors="replace"),
                            model_id=model_id,
                        )
                    async for line in resp.aiter_lines():
                        stripped = line.strip()
                        if not stripped:
                            continue
                        try:
                            chunk_raw = json.loads(stripped)
                            parsed = OllamaChatResponse.model_validate(chunk_raw)
                        except Exception as exc:
                            raise AIProviderError(
                                AIErrorCode.INVALID_RESPONSE,
                                "Ollama emitted malformed NDJSON chunk while streaming.",
                                provider_id=OLLAMA_PROVIDER_ID,
                                model_id=model_id,
                            ) from exc

                        if parsed.error:
                            raise self._map_http_error(500, parsed.error, model_id=model_id)

                        usage = None
                        if parsed.done:
                            total = None
                            if parsed.prompt_eval_count is not None or parsed.eval_count is not None:
                                total = (parsed.prompt_eval_count or 0) + (parsed.eval_count or 0)
                            usage = AIUsageStats(
                                prompt_tokens=parsed.prompt_eval_count,
                                completion_tokens=parsed.eval_count,
                                total_tokens=total,
                            )
                        yield AIStreamChunk(
                            provider_id=OLLAMA_PROVIDER_ID,
                            model=parsed.model or model_id,
                            delta=parsed.message.content if parsed.message else "",
                            done=parsed.done,
                            finish_reason=parsed.done_reason,
                            usage=usage,
                        )
        except AIProviderError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Ollama stream timed out for model '{model_id}'.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                f"Lost connection to local Ollama server at {self.base_url}.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc

    async def pull_model(
        self,
        model_id: str,
        *,
        confirm_download: bool = False,
    ) -> AIModelPullResult:
        """Pull a local Ollama model only when confirm_download=True."""
        normalized = model_id.strip()
        if not confirm_download:
            raise AIProviderError(
                AIErrorCode.UNSUPPORTED_CAPABILITY,
                "Downloading a local Ollama model requires explicit user confirmation (confirm_download=true).",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            )
        if not is_ollama_local_model_tag(normalized):
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Ollama cloud model '{normalized}' is blocked; only local Ollama models can be downloaded.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            )

        pull_timeout = max(300.0, self.timeout_seconds)
        try:
            async with self._build_client(timeout_seconds=pull_timeout) as client:
                resp = await client.post(
                    "/api/pull",
                    json={"model": normalized, "stream": False},
                )
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Timed out downloading Ollama model '{normalized}'. You can also run 'ollama pull {normalized}'.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                f"Unable to reach local Ollama server at {self.base_url}.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            ) from exc

        if resp.status_code >= 400:
            raise self._map_http_error(resp.status_code, resp.text, model_id=normalized)

        try:
            data = resp.json()
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "Ollama returned malformed JSON from /api/pull.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            ) from exc

        if isinstance(data, dict) and data.get("error"):
            raise self._map_http_error(500, str(data["error"]), model_id=normalized)

        status_text = str(data.get("status", "success")) if isinstance(data, dict) else "success"
        return AIModelPullResult(
            provider_id=OLLAMA_PROVIDER_ID,
            model=normalized,
            status=status_text,
            message=f"Model '{normalized}' download completed ({status_text}).",
            completed=status_text.lower() == "success",
        )
