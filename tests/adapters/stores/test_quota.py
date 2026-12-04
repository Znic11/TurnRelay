from agent.domain import Problem
from tests.support import AgentFixture


class Tests(AgentFixture):
    def test_quota(self):
        self.store.admit("a", 100, 1)
        with self.assertRaisesRegex(Problem, "rate_limit"):
            self.store.admit("a", 100, 1)
        self.store.admit("a", 101, 1)
