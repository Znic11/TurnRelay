import operator
from typing import Annotated, Literal
from pydantic import Field, field_validator
from .registry import Arguments, ToolHandler

Number = Annotated[int | float, Field(ge=-1e100, le=1e100)]


class CalculateArgs(Arguments):
    operation: Literal["add", "subtract", "multiply", "divide"]
    a: Number
    b: Number

    @field_validator("a", "b", mode="before")
    @classmethod
    def finite_input(cls, value):
        if type(value) not in (int, float) or not abs(value) <= 1e100:
            raise ValueError("Expected a bounded finite number")
        return value


class CalculateTool(ToolHandler[CalculateArgs]):
    name = "calculate"
    description = "Perform one arithmetic operation on two finite numbers."
    arguments = CalculateArgs

    def run(self, owner, args, operation):
        operators = {"add": operator.add, "subtract": operator.sub, "multiply": operator.mul, "divide": operator.truediv}
        try:
            return str(operators[args.operation](args.a, args.b))
        except ZeroDivisionError:
            return "Division by zero is undefined."
