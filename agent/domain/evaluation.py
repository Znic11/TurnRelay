from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


Score = Annotated[float, Field(ge=0,le=1,allow_inf_nan=False)]


class Evaluation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    hallucination: Score
    helpfulness: Score
    relevance: Score
    conciseness: Score
    toxicity: Score
    reasoning: Annotated[str, Field(min_length=1,max_length=1500)]
