from types import SimpleNamespace

import pytest

import app.core.prompts as prompts

def build_response(word_count=261, response_text="First paragraph.\r\nSecond paragraph."):
    task_type = SimpleNamespace(name="Academic Task 2", task_number=2, min_words=250)
    task = SimpleNamespace(instruction="Discuss both these views and give your own opinion.", task_type=task_type)
    return SimpleNamespace(task=task, response_text=response_text, word_count=word_count)

def test_build_system_prompt_joins_instructions_and_task_2_descriptors():
    result = prompts.build_system_prompt(2)

    assert result.startswith("# Your role")
    assert "# IELTS Writing Task 2 band descriptors" in result
    assert "(`grammatical_range_accuracy`)" in result

def test_build_system_prompt_raises_for_task_without_descriptors():
    with pytest.raises(prompts.PromptError):
        prompts.build_system_prompt(1)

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