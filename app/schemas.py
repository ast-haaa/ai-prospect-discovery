import re
from typing import Annotated, Literal, Self
from unicodedata import category

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

Query = Annotated[str, StringConstraints(min_length=1, max_length=300)]
Platform = Literal[
    "LinkedIn",
    "X",
    "YouTube",
    "Instagram",
    "Facebook",
    "Threads",
    "WhatsApp",
    "Email",
    "Phone",
]


class ContractModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class DiscoveryRequest(ContractModel):
    query: Query

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Query must contain non-whitespace characters.")
        if any(category(char) in {"Cc", "Cs"} for char in value):
            raise ValueError("Query contains a control character or invalid Unicode.")
        return value


class SocialLink(ContractModel):
    platform: Platform
    link: Annotated[str, StringConstraints(min_length=1, max_length=2048)]

    @field_validator("link")
    @classmethod
    def safe_output_link(cls, value: str, info: ValidationInfo) -> str:
        platform = info.data.get("platform")
        if platform == "Email":
            pattern = (
                r"mailto:[A-Za-z0-9!$'*+\-/=?^_{}|~]+(?:\.[A-Za-z0-9!$'*+\-/=?^_{}|~]+)*@"
                r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}"
            )
            # Contact links are plain addresses without URI query headers.
            valid = "?" not in value and bool(re.fullmatch(pattern, value))
        elif platform == "Phone":
            valid = bool(re.fullmatch(r"tel:\+[1-9][0-9]{7,14}", value))
        elif platform == "WhatsApp":
            valid = bool(re.fullmatch(r"https://wa\.me/[1-9][0-9]{7,14}", value))
        else:
            from app.platforms.profiles import PROFILE_RULES

            valid = any(
                rule.platform == platform and rule.canonical_url(value) == value
                for rule in PROFILE_RULES
            )
        if not valid:
            raise ValueError("Expected a canonical link for the selected platform.")
        return value


class Prospect(ContractModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    location: str
    social_link: list[SocialLink]


class DiscoveryResponse(ContractModel):
    success: Literal[True] = True
    query: Query
    total_prospects: Annotated[int, Field(ge=0)]
    prospects: list[Prospect]

    @model_validator(mode="after")
    def verify_count(self) -> Self:
        if self.total_prospects != len(self.prospects):
            raise ValueError("total_prospects must equal the number of prospects.")
        return self
