from app.services.prospect_service import ground_intent, semantic_search_terms
from app.services.query_service import Intent, Location


def test_company_role_search_extracts_general_professional_roles():
    base = Intent(
        audience="CTO",
        interest=None,
        profession="CTO",
        industry="fintech",
        location=Location(city="London", state=None, country="UK"),
        target_type="individual",
    )
    grounded = ground_intent("CTO at fintech companies in London UK", base)
    assert grounded.profession == "cto"
    assert grounded.location.city == "London"


def test_semantic_search_terms_do_not_quote_complete_combinations():
    text = semantic_search_terms(
        "SaaS founder Bengaluru",
        "India",
    )
    assert text.lower() == "saas founder bengaluru india"
    assert '"saas' not in text
