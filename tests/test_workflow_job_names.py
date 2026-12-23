"""Every pull-request job reports its check under its own name.

scripts/merge_when_green.py keeps only the latest run of each check name, so
two jobs sharing one name let a newer success hide the other job's failure.

Offline: reads tracked workflow files with the repository's YAML-subset
reader. A matrix, reusable-workflow or templated job name expands to check
names this module does not compute, so it fails here until it is handled.
"""
import unittest

from tests.test_pr_workflow_contract import WORKFLOW_DIR, _parse

PR_TRIGGERS = {"pull_request", "pull_request_target"}


def duplicate_check_names(workflows):
    """Map each shared check name to its jobs, given {file name: YAML text}."""
    owners = {}
    for filename, text in sorted(workflows.items()):
        document = _parse(text)
        on = document["on"]
        if not PR_TRIGGERS & set([on] if isinstance(on, str) else on):
            continue
        for job_id, job in document["jobs"].items():
            name = job.get("name", job_id)
            if "uses" in job or "matrix" in job.get("strategy", {}) or "${{" in str(name):
                raise ValueError("%s job %s: expanded check names are not handled"
                                 % (filename, job_id))
            owners.setdefault(str(name), []).append("%s:%s" % (filename, job_id))
    return {name: jobs for name, jobs in owners.items() if len(jobs) > 1}


def workflow(job_id, *job_lines, trigger="pull_request"):
    lines = ["on:", "  %s:" % trigger, "jobs:", "  %s:" % job_id,
             "    runs-on: ubuntu-24.04"]
    return "\n".join(lines + ["    " + line for line in job_lines]) + "\n"


class PullRequestCheckNames(unittest.TestCase):
    def test_job_check_names_are_unique_across_pull_request_workflows(self):
        workflows = {p.name: p.read_text(encoding="utf-8")
                     for p in WORKFLOW_DIR.glob("*.y*ml")}
        self.assertIn("pr_offline_checks.yml", workflows)
        self.assertEqual(duplicate_check_names(workflows), {})

    def test_a_shared_job_id_is_reported(self):
        self.assertEqual(
            duplicate_check_names({"a.yml": workflow("contract"),
                                   "b.yml": workflow("contract")}),
            {"contract": ["a.yml:contract", "b.yml:contract"]})

    def test_a_job_name_replaces_the_job_id(self):
        self.assertEqual(
            duplicate_check_names({"a.yml": workflow("contract"),
                                   "b.yml": workflow("other", "name: contract")}),
            {"contract": ["a.yml:contract", "b.yml:other"]})
        self.assertEqual(
            duplicate_check_names({"a.yml": workflow("contract", "name: first"),
                                   "b.yml": workflow("contract", "name: second")}),
            {})

    def test_only_pull_request_workflows_count(self):
        self.assertEqual(
            duplicate_check_names({"a.yml": workflow("contract"),
                                   "b.yml": workflow("contract", trigger="schedule")}),
            {})

    def test_names_this_module_cannot_expand_fail(self):
        for job_lines in (("strategy:", "  matrix:", "    shard:", "      - 1"),
                          ("uses: ./.github/workflows/reused.yml",),
                          ("name: contract ${{ github.ref }}",)):
            with self.subTest(job_lines=job_lines), self.assertRaises(ValueError):
                duplicate_check_names({"a.yml": workflow("contract", *job_lines)})


if __name__ == "__main__":
    unittest.main()
