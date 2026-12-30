from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from scripts.ci import closed_pr_caches as cleanup


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/cache-cleanup.yml").read_text()


class ClosedPullRequestCaches(unittest.TestCase):
    def run_with(self, refs, states, failing=()):
        deleted = []

        def api(*args):
            if args[0] == "--paginate":
                return "".join(json.dumps(dict(id=i, ref=ref, size_in_bytes=10**9)) + "\n" for i, ref in enumerate(refs))
            if args[0] == "--method":
                self.assertEqual(args[1], "DELETE")
                number = int(args[2].rsplit("/", 1)[1])
                if number in failing:
                    raise subprocess.CalledProcessError(1, "gh")
                deleted.append(number)
                return ""
            state = states[int(args[0].rsplit("/", 1)[1])]
            if state is None:
                raise subprocess.CalledProcessError(1, "gh")
            return state + "\n"

        out = io.StringIO()
        with patch.object(cleanup, "api", api), redirect_stdout(out):
            cleanup.main("owner/repo")
        return deleted, out.getvalue()

    def test_deletes_only_caches_of_closed_pull_requests(self):
        refs = ["refs/heads/main", "refs/pull/1/merge", "refs/pull/2/merge", "refs/pull/1/merge",
                "refs/heads/refs/pull/1/merge", "refs/pull/1/head", "refs/heads/topic"]
        deleted, out = self.run_with(refs, {1: "closed", 2: "open"})
        self.assertEqual(deleted, [1, 3])
        self.assertIn("Deleted 2 caches of closed pull requests (2.0 GB)", out)

    def test_an_unreadable_pull_request_keeps_its_caches(self):
        deleted, out = self.run_with(["refs/pull/1/merge", "refs/pull/2/merge"], {1: None, 2: "closed"})
        self.assertEqual(deleted, [1])
        self.assertIn("::warning::1 requests failed", out)

    def test_a_cache_that_is_already_gone_does_not_stop_the_rest(self):
        deleted, _ = self.run_with(["refs/pull/1/merge"] * 3, {1: "closed"}, failing={1})
        self.assertEqual(deleted, [0, 2])

    def test_runs_only_from_main(self):
        self.assertNotIn("pull_request:", WORKFLOW)
        self.assertIn("branches: [main]", WORKFLOW)
        self.assertEqual(WORKFLOW.count(": write"), 1)
        self.assertIn("actions: write", WORKFLOW)


if __name__ == "__main__":
    unittest.main()
