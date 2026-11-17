from types import SimpleNamespace

import pytest

import app.core.prompts as prompts

def build_response(word_count=261, response_text="First paragraph.\r\nSecond paragraph."):
    task_type = SimpleNamespace(name="Academic Task 2", task_number=2, min_words=250)
    task = SimpleNamespace(instruction="Discuss both these views and give your own opinion.", task_type=task_type)
    return SimpleNamespace(task=task, response_text=response_text, word_count=word_count)

@pytest.mark.parametrize("task_type_id", [2, 4])
def test_build_system_prompt_for_task_2_uses_task_2_descriptors_only(task_type_id):
    result = prompts.build_system_prompt(task_type_id)

    assert result.startswith("# Your role")
    assert "# IELTS Writing Task 2 band descriptors" in result
    assert "(`grammatical_range_accuracy`)" in result
    assert "Task 1 band descriptors" not in result
    assert "# Task guidance" not in result

def test_build_system_prompt_for_academic_task_1_includes_academic_guidance():
    result = prompts.build_system_prompt(1)

    assert "# IELTS Writing Task 1 band descriptors" in result
    assert "## Task Achievement (`task_response`)" in result
    assert "# Task guidance: Academic Writing Task 1" in result
    assert "The visual is not included" in result
    assert "General Training Writing Task 1" not in result

def test_build_system_prompt_for_general_task_1_includes_letter_guidance():
    result = prompts.build_system_prompt(3)

    assert "# IELTS Writing Task 1 band descriptors" in result
    assert "# Task guidance: General Training Writing Task 1" in result
    assert "Academic Writing Task 1" not in result

def test_every_task_type_is_gradable():
    assert prompts.gradable_task_type_ids() == [1, 2, 3, 4]

def test_build_system_prompt_raises_for_task_type_without_prompts():
    with pytest.raises(prompts.PromptError):
        prompts.build_system_prompt(99)

def test_build_student_prompt_includes_database_values():
    result = prompts.build_student_prompt(build_response())

    assert "Task type: Academic Task 2" in result
    assert "Minimum words: 250" in result
    assert "<task_question>\nDiscuss both these views and give your own opinion.\n</task_question>" in result

def test_build_student_prompt_keeps_student_writing_exactly_as_stored():
    result = prompts.build_student_prompt(build_response(response_text="First  paragraph.\r\nSecond paragraph. "))

    assert "<student_writing>\nFirst  paragraph.\r\nSecond paragraph. \n</student_writing>" in result

@pytest.mark.parametrize(
    ("word_count", "expected"),
    [
        (261, "Student's word count: 261 (meets the minimum)"),
        (250, "Student's word count: 250 (meets the minimum)"),
        (199, "Student's word count: 199 (51 words under the minimum)")
    ]
)
def test_build_student_prompt_describes_word_count_against_minimum(word_count, expected):
    result = prompts.build_student_prompt(build_response(word_count=word_count))

    assert expected in result

@pytest.mark.parametrize(("word_count", "expected"), [
    (250, None),
    (230, "Task Response will be lowered by 1 band"),
    (160, "Task Response will be limited to band 5 at most"),
    (60, "check lexical_resource and grammatical_range_accuracy against the Band 3 descriptors"),
])
def test_build_student_prompt_tells_gemini_the_length_penalty(word_count, expected):
    result = prompts.build_student_prompt(build_response(word_count=word_count))
    details = result.split("</task_details>")[0]

    if expected is None:
        assert "Length penalty" not in details
    else:
        assert "Length penalty: This response is under the minimum" in details
        assert expected in details