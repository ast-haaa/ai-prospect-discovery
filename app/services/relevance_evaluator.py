from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.services.profile_extractor import Evidence
from app.services.query_service import Intent

if TYPE_CHECKING:
    from app.services.llm_service import GeminiIntent


class EvaluationCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    name: str
    location: str
    platform: str
    headline: str
    topical_text: str
    source_url: str
    source_title: str
    source_snippet: str


class CandidateEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: Annotated[str, StringConstraints(min_length=1, max_length=2048)]
    accepted: bool
    entity_type: Literal[
        "individual",
        "company",
        "accelerator",
        "media_channel",
        "other_organization",
        "unknown",
    ]
    reasons: list[Annotated[str, Field(min_length=1, max_length=300)]]
    missing_or_uncertain: list[Annotated[str, Field(max_length=300)]]
    match_explanation: Annotated[str, Field(min_length=1, max_length=500)]


class CandidateEvaluationBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluations: list[CandidateEvaluation]


class GeminiRelevanceEvaluator:
    def __init__(self, gemini: "GeminiIntent", max_candidates: int = 8) -> None:
        self.gemini = gemini
        self.max_candidates = max_candidates

    async def evaluate(
        self,
        query: str,
        intent: Intent,
        candidates: list[tuple[int, Evidence]],
    ) -> dict[str, CandidateEvaluation]:
        selected = candidates[: self.max_candidates]
        payload = [
            EvaluationCandidate(
                candidate_id=candidate.url,
                name=candidate.name,
                location=candidate.location,
                platform=candidate.platform,
                headline=candidate.headline,
                topical_text=candidate.topical_text,
                source_url=candidate.hit.url,
                source_title=candidate.hit.title,
                source_snippet=candidate.hit.snippet,
            ).model_dump(mode="json")
            for _, candidate in selected
        ]
        batch = await self.gemini.evaluate_candidates(query, intent, payload)
        valid_ids = {candidate.url for _, candidate in selected}
        evaluations = {
            evaluation.candidate_id: evaluation
            for evaluation in batch.evaluations
            if evaluation.candidate_id in valid_ids
        }
        return evaluations

