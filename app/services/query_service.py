from typing import Annotated, Literal
from unicodedata import category, normalize

from pydantic import Field, StringConstraints, field_validator

from app.schemas import ContractModel

IntentText = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class Location(ContractModel):
    city: IntentText | None
    state: IntentText | None
    country: IntentText | None

    @field_validator("city", "state", "country")
    @classmethod
    def plain_text(cls, value: str | None) -> str | None:
        return validate_phrase(value)


class Intent(ContractModel):
    audience: IntentText | None
    interest: IntentText | None
    profession: IntentText | None
    industry: IntentText | None
    location: Location
    target_type: Literal["individual", "business", "unsupported"]
    region: IntentText | None = None
    location_aliases: list[Annotated[str, StringConstraints(max_length=100)]] = Field(default_factory=list)
    role_synonyms: list[Annotated[str, StringConstraints(max_length=100)]] = Field(default_factory=list)
    industry_synonyms: list[Annotated[str, StringConstraints(max_length=100)]] = Field(default_factory=list)
    explicit_requirements: list[Annotated[str, StringConstraints(max_length=300)]] = Field(default_factory=list)
    inferred_preferences: list[Annotated[str, StringConstraints(max_length=300)]] = Field(default_factory=list)
    target_entity: Literal["individual", "company", "organization", "unknown"] = "unknown"
    target_count: Annotated[int, Field(ge=1, le=20)] = 10

    @field_validator("audience", "interest", "profession", "industry")
    @classmethod
    def plain_text(cls, value: str | None) -> str | None:
        return validate_phrase(value)


def validate_phrase(value: str | None) -> str | None:
    if value is None:
        return None
    value = normalize("NFKC", value)
    if not any(char.isalpha() for char in value) or any(
        category(char)[0] not in "LMN" and char not in " .,'’-&" for char in value
    ):
        raise ValueError("Expected a plain-language phrase.")
    if len(value) > 100 or any(
        len(word) >= 7 and word.isdecimal() for word in value.split()
    ):
        raise ValueError("Unexpected intent value.")
    return " ".join(value.split())
