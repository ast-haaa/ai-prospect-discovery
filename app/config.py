import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values
from pydantic import SecretStr


@dataclass(frozen=True)
class Settings:
    gemini_key: SecretStr | None
    gemini_model: str
    search_provider: str
    search_key: SecretStr | None

    @classmethod
    def load(cls) -> "Settings":
        local = dotenv_values(Path(".env"), interpolate=False)

        def value(name: str, default: str = "") -> str:
            return os.environ.get(name, local.get(name) or default).strip()

        def key(name: str) -> SecretStr | None:
            secret = value(name)
            if secret and not re.fullmatch(r"[!-~]{1,512}", secret):
                raise ValueError(f"{name} has invalid characters or length.")
            return SecretStr(secret) if secret else None

        model = value("GEMINI_MODEL", "gemini-3.1-flash-lite")
        if not re.fullmatch(r"gemini-[a-z0-9.-]{1,80}", model):
            raise ValueError("GEMINI_MODEL must be a Gemini model ID.")
        provider = value("SEARCH_PROVIDER", "serper")
        if provider not in {"serper", "brave"}:
            raise ValueError("SEARCH_PROVIDER must be serper or brave.")
        return cls(
            key("GEMINI_API_KEY"), model, provider, key(f"{provider.upper()}_API_KEY")
        )
