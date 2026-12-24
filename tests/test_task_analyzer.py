import pytest

from app.intelligence.task_analyzer import TaskAnalyzer


def test_task_analyzer_extracts_vision_and_coding_capabilities():
    result = TaskAnalyzer().analyze(
        "Analyse this image, extract text, and write a Python script."
    )

    assert "image_analysis" in result["task_categories"]
    assert "text_extraction" in result["task_categories"]
    assert "coding" in result["task_categories"]
    assert result["required_capabilities"] == ["vision", "coding"]
    assert "python" in result["expected_outputs"]
    assert result["complexity"] == "high"


def test_task_analyzer_detects_report_and_json_output():
    result = TaskAnalyzer().analyze(
        "Generate a report and return the results in JSON format."
    )

    assert result["expected_outputs"] == ["json", "report"]


@pytest.mark.parametrize("task", ["", "   ", None, 42])
def test_task_analyzer_rejects_empty_or_non_text_input(task):
    with pytest.raises(ValueError):
        TaskAnalyzer().analyze(task)
