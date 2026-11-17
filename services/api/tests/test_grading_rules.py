import pytest

import app.core.grading_rules as rules
from app.schemas.grading import GeminiCriteria, GeminiCriterionGrade, GeminiGrade

CRITERIA_FIELDS = ["task_response", "coherence_cohesion", "lexical_resource", "grammatical_range_accuracy"]
REDUCE = rules.LengthRule(reduce_by=1)
CAP_5 = rules.LengthRule(max_band=5)
CAP_4 = rules.LengthRule(max_band=4, check_band_3=True)


def grade(task_band, other_band=6):
    def criterion(band):
        return GeminiCriterionGrade(annotations=[], comment="Comment.", band=band)

    return GeminiGrade(
        criteria=GeminiCriteria(
            task_response=criterion(task_band),
            coherence_cohesion=criterion(other_band),
            lexical_resource=criterion(other_band),
            grammatical_range_accuracy=criterion(other_band)
        ),
        feedback_summary="Summary."
    )


def bands(result):
    return [getattr(result.criteria, field).band for field in CRITERIA_FIELDS]


# WHICH RULE APPLIES

@pytest.mark.parametrize("task_number, word_count, expected", [
    # Task 1, minimum 150
    (1, 400, rules.NO_PENALTY), (1, 150, rules.NO_PENALTY),
    (1, 149, REDUCE), (1, 120, REDUCE),
    (1, 119, CAP_5), (1, 90, CAP_5),
    (1, 89, CAP_4), (1, 21, CAP_4),
    # Task 2, minimum 250
    (2, 600, rules.NO_PENALTY), (2, 250, rules.NO_PENALTY),
    (2, 249, REDUCE), (2, 200, REDUCE),
    (2, 199, CAP_5), (2, 150, CAP_5),
    (2, 149, CAP_4), (2, 21, CAP_4),
])
def test_length_rule_boundaries(task_number, word_count, expected):
    assert rules.length_rule(task_number, word_count) == expected


@pytest.mark.parametrize("word_count, distinct, expected", [
    (20, 20, True),       # 20 words or fewer
    (1, 1, True),
    (21, 21, False),
    (7000, 1, True),      # one word pasted thousands of times
    (300, 20, True),      # a few words repeated
    (300, 21, False),
])
def test_minimal_response(word_count, distinct, expected):
    assert rules.is_minimal_response(word_count, distinct) is expected


# APPLYING A RULE

@pytest.mark.parametrize("rule, task_band, expected", [
    (rules.NO_PENALTY, 7, 7),
    (REDUCE, 7, 6),
    (REDUCE, 2, 1),
    (REDUCE, 1, 1),       # never below band 1
    (REDUCE, 0, 0),       # band 0 (e.g. memorised) is left alone
    (CAP_5, 7, 5),
    (CAP_5, 4, 4),        # already under the cap
    (CAP_4, 6, 4),
    (CAP_4, 3, 3),
])
def test_apply_length_rule_changes_task_response_only(rule, task_band, expected):
    result = rules.apply_length_rule(grade(task_band), rule)

    assert bands(result) == [expected, 6, 6, 6]
    assert result.criteria.task_response.comment == "Comment."


def test_apply_length_rule_leaves_the_original_grade_unchanged():
    original = grade(7)

    rules.apply_length_rule(original, REDUCE)

    assert original.criteria.task_response.band == 7


# GRADES THAT SKIP GEMINI

def test_blank_response_grade_awards_band_zero_without_annotations():
    result = rules.build_blank_response_grade()

    assert bands(result) == [0, 0, 0, 0]
    assert all(getattr(result.criteria, field).annotations == [] for field in CRITERIA_FIELDS)


@pytest.mark.parametrize("word_count, wording", [(12, "20 words or fewer"), (7000, "repeats a very small number of words")])
def test_minimal_response_grade_awards_band_one(word_count, wording):
    result = rules.build_minimal_response_grade(word_count)

    assert bands(result) == [1, 1, 1, 1]
    assert wording in result.criteria.lexical_resource.comment


# WHAT GEMINI IS TOLD

def test_no_length_note_when_the_minimum_is_met():
    assert rules.describe_length_rule(2, rules.NO_PENALTY) is None


@pytest.mark.parametrize("task_number, rule, expected", [
    (2, REDUCE, "Task Response will be lowered by 1 band"),
    (1, CAP_5, "Task Achievement will be limited to band 5 at most"),
    (2, CAP_4, "Task Response will be limited to band 4 at most"),
])
def test_length_note_names_the_penalty(task_number, rule, expected):
    note = rules.describe_length_rule(task_number, rule)

    assert expected in note
    assert "Do not lower any band for length yourself" in note
    assert ("Band 3 descriptors" in note) is rule.check_band_3