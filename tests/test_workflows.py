from pathlib import Path

import allure
import pytest
import yaml

pytestmark = [allure.epic("Infrastructure"), allure.feature("Release")]

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _jobs(workflow: str) -> dict:
    return yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))["jobs"]


def test_pages_writers_queue_instead_of_cancelling_each_other():
    for job in (_jobs("ci.yml")["allure"], _jobs("docs.yml")["deploy"]):
        assert job["concurrency"] == {"group": "github-pages", "queue": "max"}


def test_only_the_report_job_waits_for_pages():
    jobs = _jobs("ci.yml")

    assert "continue-on-error" not in jobs["allure"]
    assert [name for name, job in jobs.items() if "concurrency" in job] == ["allure"]


def test_report_is_built_from_the_primary_build_results():
    jobs = _jobs("ci.yml")

    def artifact(job: str, action: str) -> dict:
        return next(
            step["with"]
            for step in jobs[job]["steps"]
            if step.get("uses", "").startswith(action) and step["with"]["name"] == "allure-results"
        )

    uploaded = artifact("primary-build", "actions/upload-artifact@")
    downloaded = artifact("allure", "actions/download-artifact@")
    assert jobs["allure"]["needs"] == "primary-build"
    assert uploaded["path"] == downloaded["path"] == "allure-results"


@pytest.mark.parametrize("name", ["pip_publish.yml", "dockerhub.yml"])
def test_a_release_is_published_only_by_a_tag_and_only_after_the_gate(name):
    workflow = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    jobs = workflow["jobs"]

    # YAML 1.1 reads the key `on` as true.
    assert workflow[True] == {"push": {"tags": ["v*.*.*"]}}
    assert jobs["publish"]["needs"] == "checks"
    gate = jobs["checks"]["steps"][0]["env"]["TEST_WORKFLOW"]
    assert (WORKFLOWS / gate).is_file()


def test_the_package_and_the_image_wait_for_the_same_checks():
    assert _jobs("dockerhub.yml")["checks"] == _jobs("pip_publish.yml")["checks"]


def test_a_release_build_sees_the_tags_and_reuses_the_pushed_one():
    steps = _jobs("pip_publish.yml")["publish"]["steps"]

    def inputs(action: str) -> dict:
        return next(s["with"] for s in steps if s.get("uses", "").startswith(action))

    assert inputs("actions/checkout@")["fetch-depth"] == 0
    assert inputs("softprops/action-gh-release@")["tag_name"] == "${{ github.ref_name }}"


def test_users_run_the_published_image_instead_of_building_it():
    compose = yaml.safe_load((WORKFLOWS.parents[1] / "docker-compose.yml").read_text("utf-8"))
    push = next(
        s for s in _jobs("dockerhub.yml")["publish"]["steps"] if "push" in s.get("with", {})
    )

    assert "build" not in compose["services"]["dinary"]
    assert compose["services"]["dinary"]["image"] == "andgineer/dinary:latest"
    assert "${{ secrets.DOCKER_HUB_USERNAME }}/dinary:latest" in push["with"]["tags"].splitlines()
