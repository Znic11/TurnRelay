import math
import httpx
from ...domain import Problem


class RetrievalModels:
    def __init__(self, http, base, key, embedding_model, reranker):
        self.http, self.base = http, base.rstrip("/")
        self.headers = {"Authorization": "Bearer " + key}
        self.embedding_model, self.reranker = embedding_model, reranker

    def post(self, endpoint, body):
        try:
            response = self.http.post(self.base + endpoint, json=body, headers=self.headers)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise Problem("retrieval_unavailable") from exc

    def embed(self, texts):
        data = self.post("/embeddings", {"model": self.embedding_model, "input": texts})
        try:
            rows = sorted(data["data"], key=lambda row:row["index"])
            if [r["index"] for r in rows] != list(range(len(texts))):
                raise ValueError
            vectors = [r["embedding"] for r in rows]
            for vector in vectors:
                if (not vector or len(vector) != len(vectors[0]) or not any(vector) or
                        any(type(v) not in (float,int) or not math.isfinite(v) for v in vector)):
                    raise ValueError
            return vectors
        except (IndexError, KeyError, TypeError, ValueError):
            raise Problem("invalid_retrieval_output") from None

    def rerank(self, query, documents, top):
        data = self.post("/rerank", {"model": self.reranker, "query": query, "documents": documents, "top_n": top})
        try:
            indices = [r["index"] for r in data["results"]]
            if (len(indices) != top or len(set(indices)) != top
                    or any(type(i) is not int or not 0 <= i < len(documents) for i in indices)):
                raise ValueError
            return indices
        except (KeyError, TypeError, ValueError):
            raise Problem("invalid_retrieval_output") from None
