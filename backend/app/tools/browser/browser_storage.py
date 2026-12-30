"""Confined storage management for Playwright screenshots and user-approved downloads."""

import re
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.core.constants import BrowserErrorCode
from app.core.security import has_unsafe_path_syntax
from app.tools.browser.exceptions import BrowserAutomationError
from app.tools.browser.schemas import BrowserArtifactItem, BrowserArtifactListResponse

ALLOWED_SCREENSHOT_FORMATS: frozenset[str] = frozenset({"png", "jpeg"})

DANGEROUS_DOWNLOAD_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".exe",
        ".bat",
        ".cmd",
        ".ps1",
        ".psm1",
        ".vbs",
        ".vbe",
        ".js",
        ".jse",
        ".wsf",
        ".wsh",
        ".hta",
        ".msi",
        ".msp",
        ".msc",
        ".scr",
        ".lnk",
        ".com",
        ".pif",
        ".dll",
        ".sys",
        ".reg",
    }
)

SAFE_DOWNLOAD_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pdf",
        ".txt",
        ".md",
        ".csv",
        ".json",
        ".yaml",
        ".yml",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".svg",
        ".zip",
        ".docx",
        ".xlsx",
        ".pptx",
    }
)

_FILENAME_SAFE_RE = re.compile(r"[^a-zA-Z0-9._-]+")


class BrowserStorageService:
    """Enforce confined directory isolation for browser screenshots and downloads."""

    def __init__(self, *, storage_dir: Path, max_download_bytes: int = 25 * 1024 * 1024) -> None:
        self._storage_dir = storage_dir.resolve()
        self._screenshots_dir = (self._storage_dir / "browser" / "screenshots").resolve()
        self._downloads_dir = (self._storage_dir / "browser" / "downloads").resolve()
        self._max_download_bytes = max_download_bytes

    @property
    def screenshots_dir(self) -> Path:
        self._screenshots_dir.mkdir(parents=True, exist_ok=True)
        return self._screenshots_dir

    @property
    def downloads_dir(self) -> Path:
        self._downloads_dir.mkdir(parents=True, exist_ok=True)
        return self._downloads_dir

    @property
    def max_download_bytes(self) -> int:
        return self._max_download_bytes

    def allocate_screenshot_path(self, *, image_format: str = "png", prefix: str = "capture") -> Path:
        fmt = image_format.strip().lower()
        if fmt not in ALLOWED_SCREENSHOT_FORMATS:
            raise BrowserAutomationError(
                BrowserErrorCode.UNSUPPORTED_FILE_TYPE,
                f"Unsupported screenshot format '{fmt}'; allowed: png, jpeg.",
            )
        safe_prefix = _FILENAME_SAFE_RE.sub("_", prefix.strip() or "capture").strip("_.-")[:40] or "capture"
        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        short_id = str(uuid4())[:8]
        filename = f"{safe_prefix}_{stamp}_{short_id}.{fmt}"
        target = (self.screenshots_dir / filename).resolve()
        if target.parent != self.screenshots_dir:
            raise BrowserAutomationError(
                BrowserErrorCode.SCREENSHOT_FAILED,
                "Resolved screenshot path escaped dedicated screenshot directory.",
            )
        return target

    def sanitize_download_filename(self, suggested_name: str) -> tuple[str, str]:
        base = Path(suggested_name or "download.bin").name
        cleaned = _FILENAME_SAFE_RE.sub("_", base).strip("._") or "download.bin"
        ext = Path(cleaned).suffix.lower()
        return cleaned[:160], ext

    def validate_download_extension(self, ext: str, *, allow_unknown_safe_only: bool = True) -> None:
        normalized = ext.strip().lower()
        if normalized in DANGEROUS_DOWNLOAD_EXTENSIONS:
            raise BrowserAutomationError(
                BrowserErrorCode.DOWNLOAD_BLOCKED,
                f"Downloading potentially executable or script file type '{normalized}' is blocked.",
                details={"extension": normalized},
            )
        if allow_unknown_safe_only and normalized not in SAFE_DOWNLOAD_EXTENSIONS:
            raise BrowserAutomationError(
                BrowserErrorCode.UNSUPPORTED_FILE_TYPE,
                f"Download extension '{normalized or 'none'}' is not in the permitted document/archive allowlist.",
                details={"extension": normalized},
            )

    def allocate_download_path(self, suggested_name: str) -> Path:
        cleaned, ext = self.sanitize_download_filename(suggested_name)
        self.validate_download_extension(ext)
        base_dir = self.downloads_dir
        candidate = (base_dir / cleaned).resolve()
        if candidate.parent != base_dir:
            raise BrowserAutomationError(
                BrowserErrorCode.DOWNLOAD_BLOCKED,
                "Invalid download target escaped downloads folder.",
            )
        if not candidate.exists():
            return candidate

        stem = candidate.stem
        suffix = candidate.suffix
        for idx in range(1, 1000):
            alt = (base_dir / f"{stem} ({idx}){suffix}").resolve()
            if not alt.exists():
                return alt
        raise BrowserAutomationError(
            BrowserErrorCode.DOWNLOAD_BLOCKED,
            f"Too many filename collisions for '{cleaned}'.",
        )

    def resolve_artifact_for_read(self, kind: str, filename: str) -> Path:
        if kind not in {"screenshots", "downloads"}:
            raise BrowserAutomationError(
                BrowserErrorCode.UNSUPPORTED_FILE_TYPE,
                f"Unsupported artifact kind '{kind}'.",
            )
        if not filename or "/" in filename or "\\" in filename or ".." in filename or has_unsafe_path_syntax(filename):
            raise BrowserAutomationError(
                BrowserErrorCode.FILESYSTEM_ACCESS_DENIED
                if hasattr(BrowserErrorCode, "FILESYSTEM_ACCESS_DENIED")
                else BrowserErrorCode.DOWNLOAD_BLOCKED,
                "Invalid artifact filename.",
            )
        root = self.screenshots_dir if kind == "screenshots" else self.downloads_dir
        candidate = (root / filename).resolve()
        if candidate.parent != root or not candidate.is_file():
            raise BrowserAutomationError(
                BrowserErrorCode.PAGE_NOT_FOUND,
                f"Artifact '{filename}' was not found.",
            )
        return candidate

    def list_artifacts(self, api_prefix: str = "/api/v1") -> BrowserArtifactListResponse:
        def _collect(directory: Path, kind: str) -> list[BrowserArtifactItem]:
            items: list[BrowserArtifactItem] = []
            if not directory.is_dir():
                return items
            for entry in sorted(directory.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                if not entry.is_file():
                    continue
                stat = entry.stat()
                items.append(
                    BrowserArtifactItem(
                        kind=kind,  # type: ignore[arg-type]
                        filename=entry.name,
                        extension=entry.suffix.lower(),
                        size_bytes=stat.st_size,
                        created_at=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                        artifact_url=f"{api_prefix}/browser/artifacts/{kind}/{entry.name}",
                    )
                )
                if len(items) >= 50:
                    break
            return items

        return BrowserArtifactListResponse(
            screenshots=_collect(self.screenshots_dir, "screenshots"),
            downloads=_collect(self.downloads_dir, "downloads"),
        )
