from dataclasses import asdict
import json
from typing import Annotated
from pydantic import StringConstraints
from .registry import Arguments, ToolHandler


class SearchArgs(Arguments):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,max_length=500)]


class KnowledgeSearch(ToolHandler[SearchArgs]):
    name = "knowledge_search"
    description = "Search this user's document collection. Cite the returned source and chunk number in the answer."
    arguments = SearchArgs

    def __init__(self, knowledge):
        self.knowledge = knowledge

    def run(self, owner, args, operation):
        return json.dumps([asdict(row) for row in self.knowledge.search(owner,args.query)], ensure_ascii=False)
