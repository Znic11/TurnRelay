"""Owner-scoped ingestion, reciprocal-rank fusion, and cross-encoder reranking."""
from dataclasses import dataclass
import re


def lexical_terms(text):
    # PostgreSQL's simple dictionary does not segment Chinese. Index overlapping Han bigrams.
    terms = []
    for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text.lower()):
        if ord(word[0]) >= 0x3400 and len(word) > 1:
            terms.extend(word[i:i+2] for i in range(len(word)-1))
        else:
            terms.append(word)
    return " ".join(terms)


@dataclass(frozen=True)
class Chunk:
    source: str
    number: int
    text: str


class KnowledgeBase:
    def __init__(self, store, models):
        self.store, self.models = store, models

    def ingest(self, owner, source, text):
        chunks = [Chunk(source, i, text[start:start+900]) for i, start in enumerate(range(0, len(text), 800))
                  if not start or start + 100 < len(text)]
        vectors = []
        for start in range(0, len(chunks), 16):
            vectors.extend(self.models.embed([c.text for c in chunks[start:start+16]]))
        self.store.replace(owner, source, self.models.embedding_model, chunks, vectors)
        return len(chunks)

    def search(self, owner, query):
        vector, = self.models.embed([query])
        ranks = self.store.candidates(owner, self.models.embedding_model, query, vector)
        scores = {}
        for ranking in ranks:
            for rank, item in enumerate(ranking, 1):
                scores[item] = scores.get(item, 0) + 1/(60+rank)
        candidates = sorted(scores, key=lambda c: (-scores[c], c.source, c.number))[:20]
        if not candidates:
            return []
        indices = self.models.rerank(query, [c.text for c in candidates], min(3, len(candidates)))
        return [candidates[i] for i in indices]
