import json

from ...app.knowledge import Chunk, lexical_terms


class PgKnowledge:
    def __init__(self, db):
        self.db = db
        with db.connection() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS knowledge_chunks (
                owner TEXT, source TEXT, part INTEGER, model TEXT NOT NULL, content TEXT NOT NULL,
                embedding vector NOT NULL, lexemes tsvector NOT NULL, PRIMARY KEY(owner,source,part))""")
            conn.execute("CREATE INDEX IF NOT EXISTS knowledge_terms ON knowledge_chunks USING gin(lexemes)")

    def replace(self, owner, source, model, chunks, vectors):
        with self.db.connection() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(?, 707))", (json.dumps([owner,source]),))
            conn.execute("DELETE FROM knowledge_chunks WHERE owner=? AND source=?", (owner,source))
            for chunk, vector in zip(chunks, vectors, strict=True):
                conn.execute("""INSERT INTO knowledge_chunks VALUES (?,?,?,?,?,?::vector,to_tsvector('simple',?))""",
                             (owner, source, chunk.number, model, chunk.text, json.dumps(vector), lexical_terms(chunk.text)))

    def candidates(self, owner, model, query, vector):
        # Both retrieval channels see the same snapshot and the same tenant/model filters.
        terms = " | ".join(dict.fromkeys(lexical_terms(query).split()))
        with self.db.connection() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            semantic = conn.execute("""SELECT source,part,content FROM knowledge_chunks
                WHERE owner=? AND model=? AND vector_dims(embedding)=?
                ORDER BY embedding <=> ?::vector,source,part LIMIT 20""",
                (owner,model,len(vector),json.dumps(vector))).fetchall()
            lexical = conn.execute("""SELECT source,part,content FROM knowledge_chunks
                WHERE owner=? AND model=? AND lexemes @@ to_tsquery('simple',?)
                ORDER BY ts_rank(lexemes,to_tsquery('simple',?)) DESC,source,part LIMIT 20""",
                (owner,model,terms,terms)).fetchall() if terms else []
        return [[Chunk(*row) for row in channel] for channel in (semantic,lexical)]
