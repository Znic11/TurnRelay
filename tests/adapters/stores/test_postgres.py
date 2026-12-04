import json
import os
import unittest
from uuid import uuid4
import httpx

from agent.adapters.stores.postgres import PostgresStore
from agent.adapters.stores.knowledge import PgKnowledge
from agent.adapters.models.retrieval import RetrievalModels
from agent.adapters.stores.summaries import SummaryCheckpoints
from agent.adapters.tools.remember import RememberTool, RememberArgs
from agent.app.knowledge import KnowledgeBase
from agent.domain import Problem


@unittest.skipUnless(os.getenv("TURNRELAY_TEST_DATABASE_URL"),"requires disposable PostgreSQL + pgvector")
class PostgresIntegration(unittest.TestCase):
    def setUp(self):
        self.db=PostgresStore(os.environ["TURNRELAY_TEST_DATABASE_URL"])
        self.addCleanup(self.db.close)
        self.owner=uuid4().hex

    def test_checkpoint_lock_summary_quota(self):
        s=self.db
        sid=s.create(self.owner)
        with s.lock(self.owner,sid):
            s.begin(sid,"k","hello",[])
            with self.assertRaisesRegex(Problem,"busy"):
                with s.lock(self.owner,sid):
                    self.fail()
            s.record(sid,"k","assistant",{"text":"hi","calls":[]},"done")
        self.assertEqual(s.summary(sid,"k")["text"],"hi")
        self.assertEqual(len(s.past(sid,"new")),2)
        c=SummaryCheckpoints(s,"postgres")
        c.save(self.owner,sid,7,"summary")
        self.assertEqual(c.load(self.owner,sid),(7,"summary"))
        s.admit(self.owner,1,1)
        with self.assertRaisesRegex(Problem,"rate_limit"):
            s.admit(self.owner,1,1)
        RememberTool(s).run(self.owner,RememberArgs(text="green tea"),(sid,"k","note"))
        self.assertEqual(s.find_notes(self.owner,"tea"),["green tea"])

    def test_semantic_and_lexical_fusion_rerank_and_replace(self):
        def infer(req):
            body=json.loads(req.content)
            if req.url.path.endswith("/embeddings"):
                return httpx.Response(200,json={"data":[{"index":i,"embedding":[0,1] if "AX17" in text else [1,0]}
                      for i,text in enumerate(body["input"])]})
            docs=body["documents"]
            self.assertIn("AX17 型号",docs)
            ids=sorted(range(len(docs)),key=lambda i:"AX17 型号" not in docs[i])[:body["top_n"]]
            return httpx.Response(200,json={"results":[{"index":i} for i in ids]})
        with httpx.Client(transport=httpx.MockTransport(infer)) as h:
            store=PgKnowledge(self.db)
            rag=KnowledgeBase(store,RetrievalModels(h,"https://test.invalid/v1","key","embed","bge-reranker"))
            for i in range(21):
                rag.ingest(self.owner,f"d{i}","其他产品")
            rag.ingest(self.owner,"reference","AX17 型号")
            rag.ingest(self.owner+"other","secret","AX17 secret")
            channels=store.candidates(self.owner,"embed","AX17",[1,0])
            self.assertNotIn("reference",[c.source for c in channels[0]])
            self.assertIn("reference",[c.source for c in channels[1]])
            results=rag.search(self.owner,"question AX17")
            self.assertEqual(results[0].source,"reference")
            self.assertNotIn("secret",[c.source for c in results])
            rag.ingest(self.owner,"reference","replacement")
            self.assertNotIn("reference",[c.source for c in store.candidates(self.owner,"embed","AX17",[1,0])[1]])
