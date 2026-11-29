import re
from unicodedata import category, normalize

from app.services.profile_extractor import Evidence
from app.services.query_service import Intent

ALIASES = (
    ("us", "usa", "united states", "united states of america", "u s", "u s a"),
    ("uk", "united kingdom", "great britain", "u k"),
    ("dc", "district of columbia", "washington dc", "washington d c", "d c"),
    ("dubai", "دبي"),
    ("united arab emirates", "uae", "u a e", "الإمارات العربية المتحدة"),
)
COUNTRY_NAMES = {
    "us": "united states",
    "usa": "united states",
    "uk": "united kingdom",
    "uae": "united arab emirates",
}


def country_name(country: str) -> str:
    label = normalized(country)
    return COUNTRY_NAMES.get(label, label)


def normalized(value: str) -> str:
    folded = normalize("NFKC", value).casefold()
    return " ".join(
        "".join(char if category(char)[0] in "LMN" else " " for char in folded).split()
    )


def matches_place(place: str, evidence: str) -> bool:
    label = normalized(place)
    observed = f" {normalized(evidence)} "
    aliases = next((group for group in ALIASES if label in group), (label,))
    return any(f" {alias} " in observed for alias in aliases)


def terms(value: str) -> set[str]:
    return {
        word.removesuffix("s") if len(word) > 4 and not word.endswith("ss") else word
        for word in normalized(value).split()
        if word not in {"the", "and", "for", "of", "in", "a"}
    }


def matches_city(city: str, state: str | None, observed: str) -> bool:
    city_name = normalized(city)
    observed_name = normalized(observed)
    state_name = normalized(state or "")
    if city_name == observed_name:
        return True
    if state_name in {"new york", ""} and {city_name, observed_name} <= {
        "new york",
        "new york city",
        "nyc",
    }:
        return True
    if city_name == "london" and observed_name == "greater london":
        return True
    if city_name in {"dubai", "دبي"} and observed_name in {"dubai", "دبي"}:
        return True
    if state and matches_place("District of Columbia", state):
        district_labels = {"washington", "washington dc", "washington d c"}
        return city_name in district_labels and observed_name in district_labels
    return False


def location_matches(intent: Intent, profile: Evidence) -> bool:
    area = intent.location
    if not profile.location:
        return not (area.city or area.state or area.country)
    if area.state and not matches_place(area.state, profile.location):
        return False
    if area.country and not matches_place(area.country, profile.location):
        # A first-party profile location field containing only Dubai can be
        # geographically resolved, unlike a free-text mention of Dubai.
        if normalized(profile.location) not in {"dubai", "دبي"} or country_name(
            area.country
        ) not in {
            "united arab emirates",
            "الإمارات العربية المتحدة",
        }:
            return False
    if not area.city:
        return True
    city_part = profile.location.split(",", 1)[0]
    if matches_city(area.city, area.state, city_part):
        return True
    if area.country and "," not in profile.location:
        country = normalized(area.country)
        labels = next((group for group in ALIASES if country in group), (country,))
        observed = normalized(city_part)
        return any(
            observed.endswith(f" {label}")
            and matches_city(area.city, area.state, observed.removesuffix(f" {label}"))
            for label in labels
        )
    return False


def score_evidence(intent: Intent, profile: Evidence) -> tuple[str, int]:
    if (
        intent.target_type == "individual"
        and intent.interest
        and not intent.profession
        and not intent.industry
        and terms(profile.name)
        & {"club", "team", "community", "association", "academy", "network"}
    ):
        return "relevance", 0
    if profile.platform == "LinkedIn" and ("/company/" in profile.url) != (
        intent.target_type == "business"
    ):
        return "relevance", 0
    city = intent.location.city
    if (
        intent.target_type == "individual"
        and city
        and matches_place(city, profile.name)
    ):
        display_name = normalized(profile.name)
        indexed_text = f" {normalized(profile.topical_text)} "
        requested_role = terms(intent.profession or "") | terms(intent.audience or "")
        if "owner" in requested_role or f" at {display_name} " in indexed_text:
            return "relevance", 0
    topical = terms(profile.topical_text)
    audience = terms(intent.audience or "")
    role = terms(intent.profession or "") or audience & {"founder", "owner"}
    domain = terms(intent.industry or intent.interest or "")
    if "cofounder" in topical:
        topical.add("founder")
    if role:
        advisor_roles = {"advisor", "adviser", "mentor", "consultant"}
        disqualifiers = advisor_roles | {
            "helping",
            "former",
            "coach",
            "aspiring",
        }
        clauses = [
            terms(re.split(r"\s+(?:at|for)\s+", clause, maxsplit=1, flags=re.I)[0])
            for clause in re.split(r"[|·]", profile.headline)
        ]
        for clause in clauses:
            if "cofounder" in clause:
                clause.add("founder")
        if profile.platform == "LinkedIn":
            current_position = re.match(
                r"^([^.\n]{2,90})\.\s+[^.\n]{2,100}\.\s+"
                r"[A-Za-z]{3,9}\s+\d{4}\s*[-–—]\s*present\b",
                profile.hit.snippet,
                re.I,
            )
            if current_position:
                clauses.append(terms(current_position[1]))
        own_role = any(
            role <= clause and not (clause & (disqualifiers - role))
            for clause in clauses
        )
        if not own_role or not (audience | domain) <= topical:
            return "audience", 0
    elif not (audience and (audience | domain) <= topical):
        return "audience", 0
    if not location_matches(intent, profile):
        return "location", 0
    place_count = sum(bool(place) for place in intent.location.model_dump().values())
    return "accepted", 1 + place_count + len(topical & (audience | role | domain))


def relevance(intent: Intent, profile: Evidence) -> int:
    return score_evidence(intent, profile)[1]
