
import re
from typing import Any


class TaskAnalyzer:
    """
    Analyses natural-language tasks and identifies
    their categories, required capabilities,
    expected outputs and estimated complexity.

    This is the initial rule-based implementation.
    It does not use an LLM yet.
    """

    TASK_RULES = {
        "image_analysis": {
            "keywords": [
                "analyse image",
                "analyze image",
                "analyse this image",
                "analyze this image",
                "describe image",
                "describe this image",
                "image analysis",
                "understand this picture",
                "visual analysis",
                "what is in this picture",
                "what is in this image",
            ],
            "capabilities": ["vision"],
        },

        "text_extraction": {
            "keywords": [
                "extract text",
                "read text from image",
                "read text in image",
                "ocr",
                "recognise text",
                "recognize text",
                "scan document",
                "extract information from document",
            ],
            "capabilities": ["vision"],
        },

        "coding": {
            "keywords": [
                "write code",
                "write a script",
                "create a script",
                "generate code",
                "program",
                "debug code",
                "fix this code",
                "python script",
                "javascript code",
                "build an application",
                "develop an application",
            ],
            "capabilities": ["coding"],
        },


	"reasoning": {
    	   "keywords": [
        	"compare",
        	"evaluate",
        	"investigate",
        	"solve",
        	"calculate",
        	"reason",
        	"explain why",
        	"make a decision",
        	"assess",
        	"analyse the results",
        	"analyze the results",
        	"analyse the data",
        	"analyze the data",
        	"analyse the evidence",
        	"analyze the evidence",
    	    ],
    	    "capabilities": ["reasoning"],
	},


        "audio_analysis": {
            "keywords": [
                "analyse audio",
                "analyze audio",
                "transcribe audio",
                "transcribe speech",
                "speech recognition",
                "understand audio",
                "process audio",
            ],
            "capabilities": ["audio"],
        },

        "image_generation": {
            "keywords": [
                "generate an image",
                "create an image",
                "make an image",
                "draw an image",
                "generate artwork",
                "create artwork",
            ],
            "capabilities": ["image_generation"],
        },

        "video_generation": {
            "keywords": [
                "generate a video",
                "create a video",
                "make a video",
                "video generation",
                "animate this image",
            ],
            "capabilities": ["video_generation"],
        },

        "embeddings": {
            "keywords": [
                "generate embeddings",
                "create embeddings",
                "vector embeddings",
                "semantic search",
                "embedding model",
            ],
            "capabilities": ["embeddings"],
        },
    }

    OUTPUT_RULES = {
        "python": [
            "python script",
            "python code",
        ],
        "javascript": [
            "javascript",
            "javascript code",
        ],
        "json": [
            "json",
            "json format",
        ],
        "report": [
            "write a report",
            "generate a report",
            "create a report",
        ],
        "summary": [
            "summarise",
            "summarize",
            "give me a summary",
            "summarise this",
            "summarize this",
        ],
        "image": [
            "generate an image",
            "create an image",
            "make an image",
        ],
        "video": [
            "generate a video",
            "create a video",
            "make a video",
        ],
    }

    COMPLEXITY_SIGNALS = {
        "high": [
            "complete system",
            "full application",
            "entire application",
            "end to end",
            "end-to-end",
            "production ready",
            "production-ready",
            "multiple agents",
            "complex architecture",
            "integrate multiple",
        ],
        "medium": [
            "build",
            "develop",
            "implement",
            "integrate",
            "compare",
            "analyse",
            "analyze",
            "investigate",
            "debug",
        ],
    }

    @staticmethod
    def _normalise(text: str) -> str:
        text = text.lower().strip()
        text = re.sub(r"\s+", " ", text)
        return text

    @staticmethod
    def _contains_phrase(text: str, phrase: str) -> bool:
        pattern = (
            r"(?<!\w)"
            + re.escape(phrase)
            + r"(?!\w)"
        )

        return re.search(pattern, text) is not None

    def analyze(self, task: str) -> dict[str, Any]:
        if not isinstance(task, str) or not task.strip():
            raise ValueError("Task description cannot be empty.")

        normalised = self._normalise(task)

        categories = []
        required_capabilities = []
        matched_signals = {}

        # Identify task categories and capabilities.
        for category, rule in self.TASK_RULES.items():

            matches = [
                keyword
                for keyword in rule["keywords"]
                if self._contains_phrase(normalised, keyword)
            ]

            if matches:
                categories.append(category)
                matched_signals[category] = matches

                for capability in rule["capabilities"]:
                    if capability not in required_capabilities:
                        required_capabilities.append(capability)

        # Identify expected output formats.
        expected_outputs = []

        for output, keywords in self.OUTPUT_RULES.items():

            if any(
                self._contains_phrase(normalised, keyword)
                for keyword in keywords
            ):
                expected_outputs.append(output)

        # Estimate complexity from explicit task signals.
        complexity = "low"

        if any(
            self._contains_phrase(normalised, keyword)
            for keyword in self.COMPLEXITY_SIGNALS["high"]
        ):
            complexity = "high"

        elif any(
            self._contains_phrase(normalised, keyword)
            for keyword in self.COMPLEXITY_SIGNALS["medium"]
        ):
            complexity = "medium"

        # A multi-category task is generally more complex.
        if len(categories) >= 3:
            complexity = "high"
        elif len(categories) == 2 and complexity == "low":
            complexity = "medium"

        # This is a heuristic, not a measured confidence score.
        if not categories:
            confidence = "low"
        elif len(categories) >= 2:
            confidence = "medium"
        else:
            confidence = "medium"

        return {
            "original_task": task,
            "normalised_task": normalised,
            "task_categories": categories,
            "required_capabilities": required_capabilities,
            "expected_outputs": expected_outputs,
            "complexity": complexity,
            "analysis_confidence": confidence,
            "matched_signals": matched_signals,
            "analysis_method": "rule_based",
            "requires_llm_analysis": True,
        }


task_analyzer = TaskAnalyzer()
