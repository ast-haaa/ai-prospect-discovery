from dataclasses import dataclass


@dataclass(frozen=True)
class EvaluationRecord:
    relevant: bool
    location_correct: bool
    entity_type_correct: bool
    contact_attribution_correct: bool | None = None
    duplicate_correct: bool | None = None


def confusion(records: list[tuple[EvaluationRecord, bool]]) -> dict[str, int | float]:
    tp = fp = tn = fn = 0
    location_correct = location_total = 0
    entity_correct = entity_total = 0
    contact_correct = contact_total = 0
    duplicate_correct = duplicate_total = 0
    for label, predicted in records:
        if label.relevant and predicted:
            tp += 1
        elif not label.relevant and predicted:
            fp += 1
        elif not label.relevant and not predicted:
            tn += 1
        else:
            fn += 1
        location_total += 1
        location_correct += int(label.location_correct)
        entity_total += 1
        entity_correct += int(label.entity_type_correct)
        if label.contact_attribution_correct is not None:
            contact_total += 1
            contact_correct += int(label.contact_attribution_correct)
        if label.duplicate_correct is not None:
            duplicate_total += 1
            duplicate_correct += int(label.duplicate_correct)

    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    false_positive_rate = fp / (fp + tn) if fp + tn else 0.0
    return {
        "precision": precision,
        "recall": recall,
        "false_positive_rate": false_positive_rate,
        "location_accuracy":
            location_correct / location_total if location_total else 0.0,
        "entity_type_accuracy":
            entity_correct / entity_total if entity_total else 0.0,
        "contact_attribution_accuracy":
            contact_correct / contact_total if contact_total else None,
        "contact_coverage":
            contact_correct / contact_total if contact_total else None,
        "duplicate_detection_accuracy":
            duplicate_correct / duplicate_total if duplicate_total else None,
    }
