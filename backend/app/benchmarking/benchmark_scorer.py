import ast
import re
from typing import Any


class BenchmarkScorer:
    """Score fixed benchmark tasks without external judges or code execution."""

    @staticmethod
    def _normalise_text(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()

    @staticmethod
    def _score_exact_numeric(
        test: dict[str, Any],
        response: str,
    ) -> dict[str, Any]:
        expected = test.get("expected_answer")
        if expected is None:
            return {
                "score": 0.0,
                "passed": False,
                "details": {"reason": "missing_expected_answer"},
            }

        try:
            expected_number = float(str(expected).replace(",", ""))
        except ValueError:
            return {
                "score": 0.0,
                "passed": False,
                "details": {"reason": "invalid_expected_number"},
            }

        found_numbers = [
            float(match.group(0).replace(",", ""))
            for match in re.finditer(
                r"(?<![A-Za-z])[-+]?\d[\d,]*(?:\.\d+)?",
                response,
            )
        ]
        matched = any(
            abs(value - expected_number) < 1e-9
            for value in found_numbers
        )
        return {
            "score": 1.0 if matched else 0.0,
            "passed": matched,
            "details": {
                "expected": expected_number,
                "observed_numbers": found_numbers,
            },
        }

    def _score_rubric(
        self,
        test: dict[str, Any],
        response: str,
    ) -> dict[str, Any]:
        rubric = test.get("rubric") or []
        normalized_response = self._normalise_text(response)
        criteria = []

        for item in rubric:
            alternatives = [
                self._normalise_text(str(value))
                for value in item.get("any_of", [])
            ]
            matched = next(
                (
                    value
                    for value in alternatives
                    if value and value in normalized_response
                ),
                None,
            )
            criteria.append({
                "label": item.get("label"),
                "matched": matched is not None,
                "matched_phrase": matched,
            })

        score = (
            sum(item["matched"] for item in criteria) / len(criteria)
            if criteria else 0.0
        )
        return {
            "score": score,
            "passed": score >= 1.0,
            "details": {"criteria": criteria},
        }

    @staticmethod
    def _evaluate_expression(
        node: ast.AST,
        variable: str,
        value: int,
    ) -> Any:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, bool)):
            return node.value
        if isinstance(node, ast.Name) and node.id == variable:
            return value
        if isinstance(node, ast.BinOp):
            left = BenchmarkScorer._evaluate_expression(
                node.left, variable, value
            )
            right = BenchmarkScorer._evaluate_expression(
                node.right, variable, value
            )
            if isinstance(node.op, ast.Mod):
                return left % right
            if isinstance(node.op, ast.BitAnd):
                return left & right
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            left = BenchmarkScorer._evaluate_expression(
                node.left, variable, value
            )
            right = BenchmarkScorer._evaluate_expression(
                node.comparators[0], variable, value
            )
            if isinstance(node.ops[0], ast.Eq):
                return left == right
            if isinstance(node.ops[0], ast.NotEq):
                return left != right
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not BenchmarkScorer._evaluate_expression(
                node.operand, variable, value
            )
        raise ValueError("Unsupported expression in benchmark code.")

    @staticmethod
    def _code_source(response: str) -> str:
        fenced = re.search(
            r"```(?:python)?\s*(.*?)```",
            response,
            re.IGNORECASE | re.DOTALL,
        )
        return fenced.group(1).strip() if fenced else response.strip()

    def _score_code_contract(
        self,
        test: dict[str, Any],
        response: str,
    ) -> dict[str, Any]:
        function_name = test.get("function_name")
        argument_name = test.get("argument_name")

        try:
            tree = ast.parse(self._code_source(response))
            function = next(
                node
                for node in tree.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == function_name
            )
            arguments = function.args.args
            if len(arguments) != 1 or arguments[0].arg != argument_name:
                raise ValueError("Unexpected function signature.")

            returns = [
                node for node in function.body
                if isinstance(node, ast.Return)
            ]
            if len(returns) != 1 or returns[0].value is None:
                raise ValueError("Expected one direct return expression.")

            cases = [-11, -4, -3, -1, 0, 1, 2, 3, 4, 10]
            observed = [
                bool(self._evaluate_expression(
                    returns[0].value,
                    argument_name,
                    value,
                ))
                for value in cases
            ]
            expected = [value % 2 == 0 for value in cases]
            passed = observed == expected
            return {
                "score": 1.0 if passed else 0.0,
                "passed": passed,
                "details": {
                    "function": function_name,
                    "cases_checked": len(cases),
                    "supported_expression": True,
                },
            }
        except (
            SyntaxError,
            StopIteration,
            ValueError,
            TypeError,
            ZeroDivisionError,
        ) as error:
            return {
                "score": 0.0,
                "passed": False,
                "details": {
                    "reason": str(error),
                    "supported_expression": False,
                },
            }

    def score(
        self,
        test: dict[str, Any],
        response: str | None,
    ) -> dict[str, Any]:
        response = response or ""
        method = test.get("evaluation_method")

        if not response.strip():
            return {
                "score": 0.0,
                "passed": False,
                "details": {"reason": "empty_response"},
            }

        if method == "exact_numeric":
            return self._score_exact_numeric(test, response)
        if method == "rubric":
            return self._score_rubric(test, response)
        if method == "code_contract":
            return self._score_code_contract(test, response)

        return {
            "score": 0.0,
            "passed": False,
            "details": {"reason": f"unsupported_evaluation_method:{method}"},
        }


benchmark_scorer = BenchmarkScorer()
