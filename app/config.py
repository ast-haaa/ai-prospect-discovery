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
    ai_relevance_enabled: bool
    serper_key: SecretStr | None
    brave_key: SecretStr | None
    firecrawl_key: SecretStr | None
    apollo_key: SecretStr | None
    apollo_enabled: bool
    contact_enrichment_enabled: bool
    max_enrichment_candidates: int
    max_search_requests: int
    max_scrape_requests: int
    max_llm_calls: int
    discovery_timeout_seconds: float
    enrichment_cache_ttl: float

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
        relevance_enabled = value("AI_RELEVANCE_ENABLED", "true").lower()
        if relevance_enabled not in {"true", "false"}:
            raise ValueError("AI_RELEVANCE_ENABLED must be true or false.")
        enrichment_enabled = value("CONTACT_ENRICHMENT_ENABLED", "false").lower()
        if enrichment_enabled not in {"true", "false"}:
            raise ValueError("CONTACT_ENRICHMENT_ENABLED must be true or false.")

        def bounded_int(name: str, default: str, minimum: int, maximum: int) -> int:
            try:
                parsed = int(value(name, default))
            except ValueError as exc:
                raise ValueError(f"{name} must be an integer.") from exc
            if not minimum <= parsed <= maximum:
                raise ValueError(f"{name} must be between {minimum} and {maximum}.")
            return parsed

        def bounded_float(name: str, default: str, minimum: float, maximum: float) -> float:
            try:
                parsed = float(value(name, default))
            except ValueError as exc:
                raise ValueError(f"{name} must be numeric.") from exc
            if not minimum <= parsed <= maximum:
                raise ValueError(f"{name} must be between {minimum} and {maximum}.")
            return parsed

        serper_key = key("SERPER_API_KEY")
        brave_key = key("BRAVE_API_KEY")
        apollo_enabled = value("APOLLO_ENABLED", "false").lower()
        if apollo_enabled not in {"true", "false"}:
            raise ValueError("APOLLO_ENABLED must be true or false.")
        return cls(
            key("GEMINI_API_KEY"),
            model,
            provider,
            key(f"{provider.upper()}_API_KEY"),
            relevance_enabled == "true",
            serper_key,
            brave_key,
            key("FIRECRAWL_API_KEY"),
            key("APOLLO_API_KEY"),
            apollo_enabled == "true",
            enrichment_enabled == "true",
            bounded_int("MAX_ENRICHMENT_CANDIDATES", "4", 1, 20),
            bounded_int("MAX_SEARCH_REQUESTS_PER_DISCOVERY", "8", 1, 50),
            bounded_int("MAX_SCRAPE_REQUESTS_PER_DISCOVERY", "2", 0, 20),
            bounded_int("MAX_LLM_CALLS_PER_DISCOVERY", "2", 1, 10),
            bounded_float("DISCOVERY_TIMEOUT_SECONDS", "30", 5, 120),
            bounded_float("ENRICHMENT_CACHE_TTL", "3600", 60, 86400),
        )
