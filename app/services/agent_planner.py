from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.services.query_service import Intent

Strategy = Literal[
    "person_first",
    "company_first",
    "regional",
    "directory",
    "official_website",
]


class SearchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategies: list[Strategy] = Field(min_length=1, max_length=5)
    platforms: list[Literal[
        "LinkedIn", "X", "YouTube", "Instagram", "Facebook", "Threads"
    ]] = Field(min_length=1, max_length=6)
    query_variants: list[Annotated[str, StringConstraints(min_length=3, max_length=300)]] = Field(
        min_length=1,
        max_length=8,
    )
    geographic_scope: list[Annotated[str, StringConstraints(max_length=100)]] = Field(
        default_factory=list,
        max_length=20,
    )
    provider_order: list[Literal["serper", "brave"]] = Field(
        min_length=1,
        max_length=2,
    )
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    target_count: Annotated[int, Field(ge=1, le=20)]
    max_rounds: Annotated[int, Field(ge=1, le=3)]


class AgentPlanner:
    def __init__(self, gemini) -> None:
        self.gemini = gemini

    async def plan(self, query: str, intent: Intent) -> SearchPlan:
        return await self.gemini.plan_search(query, intent)

    @staticmethod
    def deterministic_fallback(query: str, intent: Intent) -> SearchPlan:
        role = intent.profession or intent.audience or "professional"
        industry = intent.industry or intent.interest
        location = (
            intent.location.city
            or intent.location.state
            or intent.location.country
            or intent.region
            or ""
        )
        role_terms = [
            role,
            *intent.role_synonyms[:3],
        ]
        industry_terms = [
            industry,
            *intent.industry_synonyms[:3],
        ]
        variants = []
        for role_term in dict.fromkeys(role_terms):
            for industry_term in dict.fromkeys(industry_terms):
                if role_term and industry_term:
                    variants.append(
                        f"{role_term} {industry_term} {location}".strip()
                    )
                if len(variants) >= 4:
                    break
            if len(variants) >= 4:
                break
        variants.extend([
            f"{role} {location}".strip(),
            f"{industry} companies leadership {location}".strip(),
        ])
        variants = list(dict.fromkeys(variants))[:8]
        return SearchPlan(
            strategies=["person_first", "company_first", "regional"],
            platforms=["LinkedIn", "X"],
            query_variants=variants,
            geographic_scope=(
                intent.location_aliases
                or ([location] if location else [])
            ),
            provider_order=["serper", "brave"],
            reason="Deterministic fallback plan used after AI planner failure.",
            target_count=min(intent.target_count, 20),
            max_rounds=2,
        )
