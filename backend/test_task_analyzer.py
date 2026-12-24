
from app.intelligence.task_analyzer import task_analyzer


print("\nNADS TASK ANALYZER TEST")
print("-----------------------")


# TEST 1: Image analysis
print("\nTEST 1: Image analysis")

result = task_analyzer.analyze(
    "Analyse this image and describe what you see."
)

print("Categories:", result["task_categories"])
print("Capabilities:", result["required_capabilities"])

assert "image_analysis" in result["task_categories"]
assert "vision" in result["required_capabilities"]


# TEST 2: Coding task
print("\nTEST 2: Coding")

result = task_analyzer.analyze(
    "Write a Python script to process a CSV file."
)

print("Categories:", result["task_categories"])
print("Capabilities:", result["required_capabilities"])
print("Outputs:", result["expected_outputs"])

assert "coding" in result["task_categories"]
assert "coding" in result["required_capabilities"]
assert "python" in result["expected_outputs"]


# TEST 3: Combined task
print("\nTEST 3: Combined image and coding task")

result = task_analyzer.analyze(
    "Analyse this image and write a Python script to extract text."
)

print("Categories:", result["task_categories"])
print("Capabilities:", result["required_capabilities"])
print("Complexity:", result["complexity"])

assert "image_analysis" in result["task_categories"]
assert "text_extraction" in result["task_categories"]
assert "coding" in result["task_categories"]

assert "vision" in result["required_capabilities"]
assert "coding" in result["required_capabilities"]

assert result["complexity"] == "high"


# TEST 4: Output format detection
print("\nTEST 4: Output format")

result = task_analyzer.analyze(
    "Generate a report and return the results in JSON format."
)

print("Outputs:", result["expected_outputs"])

assert "report" in result["expected_outputs"]
assert "json" in result["expected_outputs"]


# TEST 5: Complexity detection
print("\nTEST 5: Complexity")

result = task_analyzer.analyze(
    "Build a complete system with multiple agents."
)

print("Complexity:", result["complexity"])

assert result["complexity"] == "high"


# TEST 6: Empty input validation
print("\nTEST 6: Empty input validation")

try:
    task_analyzer.analyze("   ")
    raise AssertionError("Empty input should have been rejected.")

except ValueError:
    print("Empty input correctly rejected.")


print("\nALL TASK ANALYZER TESTS PASSED")
