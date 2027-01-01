"""Async HTTP client and hardware advisor for the local Ollama service."""

import asyncio
import json
import os
import shutil
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2
import psutil

from app.ai.configuration import (
    OLLAMA_DEFAULT_BASE_URL,
    OLLAMA_DEFAULT_CONNECT_TIMEOUT_SECONDS,
    OLLAMA_MAX_RESPONSE_BYTES,
    OLLAMA_MAX_STREAM_CHARS,
    OLLAMA_PROVIDER_ID,
    OLLAMA_WINDOWS_DOWNLOAD_URL,
    is_ollama_local_model_tag,
    validate_ollama_base_url,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import (
    AIConnectionTestResult,
    AIGenerationRequest,
    AIGenerationResult,
    AIModelDeleteResult,
    AIModelInfo,
    AIModelPullProgress,
    AIModelPullResult,
    AIStreamChunk,
    AIUsageStats,
    HardwareProfile,
    ModelRecommendation,
)
from app.ai.providers.ollama.schemas import (
    OllamaChatResponse,
    OllamaPullProgressWire,
    OllamaTagsResponse,
    OllamaVersionResponse,
)
from app.ai.response_normalizer import normalize_generation_result
from app.core.constants import AIErrorCode, ProviderConnectionStatus
from app.core.logging import redact_sensitive_text
from app.utils.datetime_utils import utc_now


def detect_ollama_installation() -> tuple[bool, str | None]:
    """Detect whether the Ollama binary exists locally without spawning a shell."""
    on_path = shutil.which("ollama")
    if on_path:
        return True, str(Path(on_path).resolve())

    if os.name == "nt":
        candidates: list[Path] = []
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            candidates.append(Path(local_app_data) / "Programs" / "Ollama" / "ollama.exe")
        program_files = os.environ.get("ProgramFiles")
        if program_files:
            candidates.append(Path(program_files) / "Ollama" / "ollama.exe")
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return True, str(candidate.resolve())
            except OSError:
                continue

    return False, None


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
        connect_timeout_seconds: float = OLLAMA_DEFAULT_CONNECT_TIMEOUT_SECONDS,
        default_temperature: float | None = None,
        default_max_tokens: int | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = validate_ollama_base_url(base_url, field_name="ollama_base_url")
        self.timeout_seconds = timeout_seconds
        self.connect_timeout_seconds = connect_timeout_seconds
        self.default_temperature = default_temperature
        self.default_max_tokens = default_max_tokens
        self._transport = transport

    def _validated_base_url(self) -> str:
        return validate_ollama_base_url(self.base_url, field_name="ollama_base_url")

    def _build_client(self, timeout_seconds: float | None = None) -> httpx2.AsyncClient:
        effective_timeout = timeout_seconds or self.timeout_seconds
        connect_limit = min(self.connect_timeout_seconds, effective_timeout)
        timeout = httpx2.Timeout(
            connect=connect_limit,
            read=effective_timeout,
            write=min(15.0, effective_timeout),
            pool=connect_limit,
        )
        return httpx2.AsyncClient(
            base_url=self._validated_base_url(),
            timeout=timeout,
            transport=self._transport,
            trust_env=False,
        )

    def _connection_failed_error(
        self,
        *,
        model_id: str | None = None,
        during_inference: bool = False,
        during_pull: bool = False,
    ) -> AIProviderError:
        installed, exe_path = detect_ollama_installation()
        if during_inference:
            message = (
                f"Ollama service stopped or disconnected during inference at {self.base_url}. "
                "Verify Ollama is still running and retry."
            )
        elif during_pull:
            message = (
                f"Model download was interrupted: lost connection to Ollama at {self.base_url}."
            )
        elif not installed:
            message = (
                f"Ollama is not installed locally and cannot be reached at {self.base_url}. "
                f"Download and install Ollama from {OLLAMA_WINDOWS_DOWNLOAD_URL}."
            )
        else:
            exe_note = f" ({exe_path})" if exe_path else ""
            message = (
                f"Ollama is installed{exe_note}, but the local service is not running at "
                f"{self.base_url}. Start the Ollama desktop app or run 'ollama serve'."
            )
        return AIProviderError(
            AIErrorCode.CONNECTION_FAILED,
            message,
            provider_id=OLLAMA_PROVIDER_ID,
            model_id=model_id,
            details={
                "base_url": self.base_url,
                "ollama_installed": installed,
                "ollama_executable": exe_path,
                "install_url": OLLAMA_WINDOWS_DOWNLOAD_URL,
            },
        )

    def _parse_bounded_json(
        self,
        resp: httpx2.Response,
        *,
        endpoint: str,
        model_id: str | None = None,
    ) -> Any:
        raw_bytes = resp.content
        if len(raw_bytes) > OLLAMA_MAX_RESPONSE_BYTES:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"Ollama response from {endpoint} exceeded {OLLAMA_MAX_RESPONSE_BYTES} byte safety limit.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            )
        try:
            return json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"Ollama returned malformed JSON from {endpoint}.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc

    def _map_http_error(
        self,
        status_code: int,
        body_text: str,
        *,
        model_id: str | None = None,
    ) -> AIProviderError:
        message = redact_sensitive_text(body_text.strip())
        try:
            parsed = json.loads(body_text)
            if isinstance(parsed, dict) and isinstance(parsed.get("error"), str):
                message = redact_sensitive_text(parsed["error"].strip())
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

        if any(
            marker in lowered
            for marker in (
                "system memory",
                "not enough memory",
                "out of memory",
                "insufficient memory",
                "vram",
                "cannot allocate",
                "allocate",
            )
        ):
            return AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                f"Insufficient local system memory (RAM/VRAM) for Ollama model '{model_id or 'requested'}': "
                f"{message}. Choose a smaller quantized model in Settings or close other memory-heavy apps.",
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
        effective_temp = (
            request.temperature if request.temperature is not None else self.default_temperature
        )
        effective_max_tokens = (
            request.max_tokens if request.max_tokens is not None else self.default_max_tokens
        )
        if effective_temp is not None:
            options["temperature"] = effective_temp
        if effective_max_tokens is not None:
            options["num_predict"] = effective_max_tokens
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

                raw_tags = self._parse_bounded_json(tags_resp, endpoint="/api/tags")
                try:
                    tags_data = OllamaTagsResponse.model_validate(raw_tags)
                except Exception as exc:
                    raise AIProviderError(
                        AIErrorCode.INVALID_RESPONSE,
                        "Ollama returned malformed model list from /api/tags.",
                        provider_id=OLLAMA_PROVIDER_ID,
                    ) from exc

                version: str | None = None
                try:
                    ver_resp = await client.get("/api/version")
                    if ver_resp.status_code == 200 and len(ver_resp.content) <= 65536:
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
            raise self._connection_failed_error() from exc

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
        installed, exe_path = detect_ollama_installation()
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
                    else "Connected to local Ollama, but no local models are installed yet. Pull a local model before inference."
                ),
                latency_ms=latency_ms,
                available_models_count=len(models),
                tested_at=tested_at,
                details={
                    "base_url": self.base_url,
                    "ollama_version": version,
                    "ollama_installed": True,
                    "ollama_executable": exe_path,
                    "installed_models": [m.id for m in models],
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
                details={
                    "error_code": exc.ai_error_code.value,
                    "base_url": self.base_url,
                    "ollama_installed": installed,
                    "ollama_executable": exe_path,
                    "install_url": OLLAMA_WINDOWS_DOWNLOAD_URL,
                },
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
                payload = self._parse_bounded_json(show_resp, endpoint="/api/show", model_id=model_id)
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
            raise self._connection_failed_error(model_id=model_id) from exc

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
        except asyncio.CancelledError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Ollama request timed out waiting for model '{model_id}'.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc
        except httpx2.TransportError as exc:
            raise self._connection_failed_error(model_id=model_id, during_inference=True) from exc

        if resp.status_code >= 400:
            raise self._map_http_error(resp.status_code, resp.text, model_id=model_id)

        raw_json = self._parse_bounded_json(resp, endpoint="/api/chat", model_id=model_id)
        try:
            parsed = OllamaChatResponse.model_validate(raw_json)
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "Ollama returned malformed payload from /api/chat.",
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
        total_chars = 0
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
                emitted_any = False
                done_emitted = False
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

                    delta = parsed.message.content if parsed.message else ""
                    if done_emitted and not delta:
                        continue
                    total_chars += len(delta)
                    if total_chars > OLLAMA_MAX_STREAM_CHARS:
                        raise AIProviderError(
                            AIErrorCode.INVALID_RESPONSE,
                            f"Ollama streaming response exceeded {OLLAMA_MAX_STREAM_CHARS} character safety limit.",
                            provider_id=OLLAMA_PROVIDER_ID,
                            model_id=model_id,
                        )

                    emitted_any = True
                    is_done = bool(parsed.done) and not done_emitted
                    if is_done:
                        done_emitted = True
                    usage = None
                    if is_done and (parsed.prompt_eval_count is not None or parsed.eval_count is not None):
                        usage = AIUsageStats(
                            prompt_tokens=parsed.prompt_eval_count,
                            completion_tokens=parsed.eval_count,
                            total_tokens=(parsed.prompt_eval_count or 0) + (parsed.eval_count or 0),
                        )
                    yield AIStreamChunk(
                        provider_id=OLLAMA_PROVIDER_ID,
                        model=parsed.model or model_id,
                        delta=delta,
                        done=is_done,
                        finish_reason=parsed.done_reason,
                        usage=usage,
                    )
                if not emitted_any:
                    raise AIProviderError(
                        AIErrorCode.INVALID_RESPONSE,
                        "Ollama stream ended without emitting any chunks.",
                        provider_id=OLLAMA_PROVIDER_ID,
                        model_id=model_id,
                    )
        except (AIProviderError, asyncio.CancelledError):
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Ollama stream timed out for model '{model_id}'.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=model_id,
            ) from exc
        except httpx2.TransportError as exc:
            raise self._connection_failed_error(model_id=model_id, during_inference=True) from exc

    async def pull_model(
        self,
        model_id: str,
        *,
        confirm_download: bool = False,
    ) -> AIModelPullResult:
        """Pull a local Ollama model only when confirm_download=True."""
        normalized = model_id.strip()
        if not normalized:
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                "Model identifier cannot be empty.",
                provider_id=OLLAMA_PROVIDER_ID,
            )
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
        except asyncio.CancelledError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Timed out downloading Ollama model '{normalized}'. You can also run 'ollama pull {normalized}'.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            ) from exc
        except httpx2.TransportError as exc:
            raise self._connection_failed_error(model_id=normalized, during_pull=True) from exc

        if resp.status_code >= 400:
            raise self._map_http_error(resp.status_code, resp.text, model_id=normalized)

        data = self._parse_bounded_json(resp, endpoint="/api/pull", model_id=normalized)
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

    async def pull_model_stream(
        self,
        model_id: str,
        *,
        confirm_download: bool = False,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[AIModelPullProgress]:
        """Stream NDJSON download progress from POST /api/pull with safe immediate cancellation."""
        normalized = model_id.strip()
        if not normalized:
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                "Model identifier cannot be empty.",
                provider_id=OLLAMA_PROVIDER_ID,
            )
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

        pull_timeout = max(600.0, self.timeout_seconds)
        saw_success = False
        try:
            async with (
                self._build_client(timeout_seconds=pull_timeout) as client,
                client.stream("POST", "/api/pull", json={"model": normalized, "stream": True}) as resp,
            ):
                if resp.status_code >= 400:
                    body_bytes = await resp.aread()
                    raise self._map_http_error(
                        resp.status_code,
                        body_bytes.decode("utf-8", errors="replace"),
                        model_id=normalized,
                    )
                line_iter = resp.aiter_lines().__aiter__()
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        yield AIModelPullProgress(
                            provider_id=OLLAMA_PROVIDER_ID,
                            model=normalized,
                            status="cancelled",
                            done=True,
                            cancelled=True,
                        )
                        return

                    next_task = asyncio.create_task(line_iter.__anext__())
                    cancel_task = (
                        asyncio.create_task(cancel_event.wait())
                        if cancel_event is not None
                        else None
                    )
                    try:
                        if cancel_task is not None:
                            done_tasks, pending_tasks = await asyncio.wait(
                                {next_task, cancel_task},
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            for pending in pending_tasks:
                                pending.cancel()
                            if cancel_task in done_tasks:
                                yield AIModelPullProgress(
                                    provider_id=OLLAMA_PROVIDER_ID,
                                    model=normalized,
                                    status="cancelled",
                                    done=True,
                                    cancelled=True,
                                )
                                return
                            line = next_task.result()
                        else:
                            line = await next_task
                    except StopAsyncIteration:
                        break
                    except asyncio.CancelledError:
                        next_task.cancel()
                        if cancel_task is not None:
                            cancel_task.cancel()
                        raise
                    else:
                        if cancel_task is not None and not cancel_task.done():
                            cancel_task.cancel()

                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        raw_frame = json.loads(stripped)
                        wire = OllamaPullProgressWire.model_validate(raw_frame)
                    except Exception as exc:
                        raise AIProviderError(
                            AIErrorCode.INVALID_RESPONSE,
                            "Ollama emitted malformed NDJSON progress while downloading model.",
                            provider_id=OLLAMA_PROVIDER_ID,
                            model_id=normalized,
                        ) from exc

                    if wire.error:
                        raise self._map_http_error(500, wire.error, model_id=normalized)

                    percent = 0.0
                    if wire.total and wire.total > 0 and wire.completed is not None:
                        percent = round(min(100.0, max(0.0, (wire.completed / wire.total) * 100.0)), 1)
                    is_done = wire.status.strip().lower() == "success"
                    if is_done:
                        saw_success = True
                        percent = 100.0
                    yield AIModelPullProgress(
                        provider_id=OLLAMA_PROVIDER_ID,
                        model=normalized,
                        status=wire.status or "downloading",
                        digest=wire.digest,
                        total_bytes=wire.total,
                        completed_bytes=wire.completed,
                        percent=percent,
                        done=is_done,
                        cancelled=False,
                    )
        except (AIProviderError, asyncio.CancelledError):
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Timed out downloading Ollama model '{normalized}'.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            ) from exc
        except httpx2.TransportError as exc:
            raise self._connection_failed_error(model_id=normalized, during_pull=True) from exc

        if not saw_success:
            raise AIProviderError(
                AIErrorCode.PROVIDER_UNAVAILABLE,
                f"Model download stream for '{normalized}' ended before Ollama confirmed completion.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            )

    async def delete_model(
        self,
        model_id: str,
        *,
        confirm_delete: bool = False,
    ) -> AIModelDeleteResult:
        """Delete a locally installed Ollama model only when confirm_delete=True."""
        normalized = model_id.strip()
        if not normalized:
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                "Model identifier cannot be empty.",
                provider_id=OLLAMA_PROVIDER_ID,
            )
        if not confirm_delete:
            raise AIProviderError(
                AIErrorCode.UNSUPPORTED_CAPABILITY,
                "Deleting a local Ollama model requires explicit user confirmation (confirm_delete=true).",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            )
        if not is_ollama_local_model_tag(normalized):
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Invalid local model tag '{normalized}'.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            )

        try:
            async with self._build_client(timeout_seconds=min(30.0, self.timeout_seconds)) as client:
                resp = await client.request("DELETE", "/api/delete", json={"model": normalized})
        except asyncio.CancelledError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Timed out deleting Ollama model '{normalized}'.",
                provider_id=OLLAMA_PROVIDER_ID,
                model_id=normalized,
            ) from exc
        except httpx2.TransportError as exc:
            raise self._connection_failed_error(model_id=normalized) from exc

        if resp.status_code >= 400:
            raise self._map_http_error(resp.status_code, resp.text, model_id=normalized)

        return AIModelDeleteResult(
            provider_id=OLLAMA_PROVIDER_ID,
            model=normalized,
            deleted=True,
            message=f"Deleted local Ollama model '{normalized}'.",
        )
