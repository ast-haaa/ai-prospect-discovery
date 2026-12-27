from app.services.search_quality import EvaluationRecord, confusion


def test_search_quality_metrics_are_computed_not_fabricated() -> None:
    records = [
        (EvaluationRecord(True, True, True, True, True), True),
        (EvaluationRecord(False, True, False, None, True), True),
        (EvaluationRecord(True, False, True, False, None), False),
        (EvaluationRecord(False, True, True, True, True), False),
    ]
    report = confusion(records)
    assert report["precision"] == 0.5
    assert report["recall"] == 0.5
    assert report["false_positive_rate"] == 0.5
    assert report["location_accuracy"] == 0.75
    assert report["entity_type_accuracy"] == 0.75
