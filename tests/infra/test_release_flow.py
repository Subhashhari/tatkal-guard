"""Release verification, rollback and model promotion wiring (plan M16 infra tests)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from _repo import ROOT

pytestmark = pytest.mark.infra

PLAYBOOKS = ROOT / "deploy" / "ansible" / "playbooks"


def test_rollback_restores_the_previous_release_templates_without_migrations() -> None:
    plays = yaml.safe_load((PLAYBOOKS / "rollback.yml").read_text())
    rollback, record = plays
    tasks = {t["name"]: t for t in rollback["tasks"]}
    chosen = tasks["Remember the versions to move from and to"]["ansible.builtin.set_fact"]
    assert "data.app_previous" in chosen["rollback_to_app"]
    assert "data.model_previous" in chosen["rollback_to_model"]
    assert "data.app_current" in chosen["rollback_from_app"]
    guard = tasks["Fail loudly when there is nothing to roll back to"]["ansible.builtin.assert"]
    assert any("app_previous" in cond for cond in guard["that"])
    per_service = tasks["Roll each service back, dependencies first"]
    assert per_service["ansible.builtin.include_role"]["name"] == "rollback_service"
    assert per_service["loop"] == "{{ service_order }}"
    assert "db_migrate" not in (PLAYBOOKS / "rollback.yml").read_text()
    assert record["ansible.builtin.import_playbook"] == "event.yml"
    assert record["vars"]["event"] == "rollback_triggered"


def test_rollback_service_takes_the_template_from_replicaset_history() -> None:
    role = ROOT / "deploy" / "ansible" / "roles" / "rollback_service" / "tasks" / "main.yml"
    tasks = yaml.safe_load(role.read_text())
    find = tasks[0]["kubernetes.core.k8s_info"]
    assert find["kind"] == "ReplicaSet"
    assert "tatkalguard/version=" in find["label_selectors"]
    assert "tatkalguard/model=" in find["label_selectors"]  # bot-detector: the model pair
    restore = next(t for t in tasks if "block" in t)["block"]
    pick = next(t for t in restore if "loop" in t)
    assert "deployment.kubernetes.io/revision" in pick["when"]  # newest revision, not creation
    patch = next(t for t in restore if "kubernetes.core.k8s_json_patch" in t)
    ops = patch["kubernetes.core.k8s_json_patch"]["patch"]
    assert ops[0]["op"] == "replace" and ops[0]["path"] == "/spec/template"
    assert "pod-template-hash" in ops[0]["value"]  # stripped, as kubectl rollout undo does


def test_deploy_playbook_lets_rollback_skip_migrations() -> None:
    (play,) = yaml.safe_load((PLAYBOOKS / "deploy.yml").read_text())
    assert "vars" not in play  # play vars would override the importing playbook's values
    migrate = next(t for t in play["tasks"] if t["name"] == "Run database migrations")
    assert "skip_migrations | default(false)" in migrate["when"]


def test_jenkins_rolls_back_only_after_a_deploy_and_promotes_only_verified_releases() -> None:
    text = (ROOT / "Jenkinsfile").read_text(encoding="utf-8")
    post = text[text.index("  post {") :]
    failure = post[post.index("failure {") : post.index("success {")]
    assert "env.DEPLOY_STARTED == 'true'" in failure
    assert "scripts/ci/rollback.sh" in failure
    assert "release-done.sh" not in failure and "promote-model" not in failure
    for block in ("success {", "unstable {"):
        part = post[post.index(block) :]
        part = part[: part.index("}\n    }") if "}\n    }" in part else len(part)]
        assert "env.RELEASE_VERIFIED == 'true'" in part
        assert "scripts/ci/release-done.sh" in part
    assert "stage('Verify release')" in text
    assert "bash scripts/ci/verify.sh" in text


def _stub(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def stubs(tmp_path: Path) -> dict[str, Path]:
    if shutil.which("bash") is None or os.name == "nt":
        pytest.skip("needs a POSIX bash")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.log"
    _stub(bin_dir / "docker", f'echo "docker $*" >> "{calls}"\n')
    event = tmp_path / "event.sh"
    _stub(event, f'printf "event %s\\n" "$*" >> "{calls}"\n')
    return {"bin": bin_dir, "calls": calls, "event": event, "tmp": tmp_path}


def _promote(stubs: dict[str, Path], **env: str) -> list[str]:
    full = {
        **os.environ,
        "PATH": f"{stubs['bin']}{os.pathsep}{os.environ['PATH']}",
        "TG_EVENT_SCRIPT": str(stubs["event"]),
        "GIT_SHA": "new1234",
        **env,
    }
    subprocess.run(
        ["bash", str(ROOT / "scripts" / "ci" / "promote-model.sh")],
        check=True, env=full, capture_output=True, text=True,
    )  # fmt: skip
    return stubs["calls"].read_text().splitlines()


def test_promote_candidate_locally_retags_champion(stubs: dict[str, Path]) -> None:
    calls = _promote(stubs, MODEL_STATUS="candidate", MODEL_TAG="new1234", REGISTRY="local")
    assert calls == [
        "docker tag local/tatkalguard-bot-model:new1234 local/tatkalguard-bot-model:champion",
        "event model_promoted --to new1234 --model new1234",
    ]


def test_promote_candidate_in_a_registry_keeps_both_platforms(stubs: dict[str, Path]) -> None:
    calls = _promote(stubs, MODEL_STATUS="candidate", MODEL_TAG="new1234", REGISTRY="docker.io/me")
    assert calls[0] == (
        "docker buildx imagetools create -t docker.io/me/tatkalguard-bot-model:champion "
        "docker.io/me/tatkalguard-bot-model:new1234"
    )


def test_rejected_model_is_never_promoted(stubs: dict[str, Path]) -> None:
    gate = stubs["tmp"] / "gate.json"
    gate.write_text(
        json.dumps({"passed": False, "failures": ["human_fpr 0.31 > 0.02", "roc_auc 0.71 < 0.95"]},
                   indent=2),
    )  # fmt: skip
    calls = _promote(stubs, MODEL_STATUS="rejected", MODEL_TAG="champ99", TG_GATE_JSON=str(gate))
    assert calls == [
        "event model_rejected --to new1234 --model champ99 "
        "--reason human_fpr 0.31 > 0.02 --reason roc_auc 0.71 < 0.95"
    ]  # no docker call: the champion stays where it is


@pytest.mark.parametrize(
    ("old", "new", "previous"),
    [
        # app-only release: the model that ran with the old app is what a rollback restores
        (("a1", "m1", "a0", "m0"), ("a2", "m1"), ("a1", "m1")),
        (("a1", "m1", "a0", "m0"), ("a1", "m2"), ("a1", "m1")),  # model-only release
        (("a1", "m1", "a0", "m0"), ("a1", "m1"), ("a0", "m0")),  # same pair redeployed
        ((None, None, None, None), ("a1", "m1"), ("", "")),  # first ever deploy
    ],
)
def test_release_record_shifts_app_and_model_together(
    old: tuple[str | None, ...], new: tuple[str, str], previous: tuple[str, str]
) -> None:
    from jinja2.nativetypes import NativeEnvironment
    from k8s_render import _filters

    tasks = yaml.safe_load(
        (ROOT / "deploy/ansible/roles/release_record/tasks/main.yml").read_text()
    )
    exprs: dict[str, str] = {}
    for task in tasks:
        exprs.update(task.get("ansible.builtin.set_fact", {}))
    env = NativeEnvironment()
    _filters(env)
    keys = ("app_current", "model_current", "app_previous", "model_previous")
    ctx: dict[str, object] = {
        "release_old": {k: v for k, v in zip(keys, old, strict=True) if v is not None},
        "image_tag": new[0],
        "model_tag": new[1],
    }
    for name in ("release_changed", "release_app_previous", "release_model_previous"):
        value = env.from_string(exprs[name].strip()).render(**ctx)
        ctx[name] = value.strip() if isinstance(value, str) else value
    assert (ctx["release_app_previous"], ctx["release_model_previous"]) == previous
