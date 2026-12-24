from typing import Any


BENCHMARK_TASKS: dict[str, dict[str, Any]] = {
    "reasoning": {
        "name": "Reasoning",
        "description": "Tests logical reasoning and problem solving.",
        "capability": "reasoning",
        "prompts": [
            {
                "id": "reasoning_001",
                "prompt": (
                    "A shop sells an item for 120 GBP after applying "
                    "a 20% discount. What was its original price? "
                    "Explain your calculation."
                ),
                "expected_answer": "150",
                "evaluation_method": "exact_numeric",
                "weight": 1.0,
            },
            {
                "id": "reasoning_002",
                "prompt": (
                    "All roses are flowers. Some flowers fade quickly. "
                    "Can we conclude that some roses fade quickly? "
                    "Explain your answer."
                ),
                "expected_answer": (
                    "No. The premises do not establish that any roses "
                    "are among the flowers that fade quickly."
                ),
                "evaluation_method": "rubric",
                "weight": 1.0,
                "rubric": [
                    {
                        "label": "rejects the unsupported conclusion",
                        "any_of": [
                            "cannot conclude",
                            "cannot be concluded",
                            "does not follow",
                            "not enough information",
                        ],
                    },
                    {
                        "label": "explains that the premises do not connect roses to fading",
                        "any_of": [
                            "not establish that any roses",
                            "does not establish that any roses",
                            "not say that roses",
                            "not tell us that roses",
                            "no information about roses",
                        ],
                    },
                ],
            },
        ],
    },
    "coding": {
        "name": "Coding",
        "description": "Tests code generation and programming logic.",
        "capability": "coding",
        "prompts": [
            {
                "id": "coding_001",
                "prompt": (
                    "Write a Python function named is_even(n) "
                    "that returns True if an integer is even "
                    "and False otherwise. Return only the code."
                ),
                "expected_answer": (
                    "def is_even(n):\n"
                    "    return n % 2 == 0"
                ),
                "evaluation_method": "code_contract",
                "function_name": "is_even",
                "argument_name": "n",
                "weight": 1.0,
            },
        ],
    },
    "summarisation": {
        "name": "Summarisation",
        "description": "Tests information compression and accuracy.",
        "capability": None,
        "prompts": [
            {
                "id": "summary_001",
                "prompt": (
                    "Summarise this passage in two sentences:\n\n"
                    "Artificial intelligence systems can automate "
                    "complex tasks, analyse large datasets and assist "
                    "with decision-making. However, their reliability "
                    "depends on data quality, evaluation and appropriate "
                    "human oversight."
                ),
                "expected_answer": (
                    "AI can automate tasks, analyse data and support "
                    "decisions. Its reliability depends on data quality, "
                    "evaluation and human oversight."
                ),
                "evaluation_method": "rubric",
                "weight": 1.0,
                "rubric": [
                    {
                        "label": "mentions task automation",
                        "any_of": ["automate tasks", "automates tasks", "automation"],
                    },
                    {
                        "label": "mentions data analysis",
                        "any_of": ["analyse data", "analyze data", "data analysis"],
                    },
                    {
                        "label": "mentions decision support",
                        "any_of": ["support decisions", "decision support", "assist with decisions"],
                    },
                    {
                        "label": "mentions data quality",
                        "any_of": ["data quality"],
                    },
                    {
                        "label": "mentions evaluation",
                        "any_of": ["evaluation", "evaluate"],
                    },
                    {
                        "label": "mentions human oversight",
                        "any_of": ["human oversight", "human review"],
                    },
                ],
            },
        ],
    },
}
