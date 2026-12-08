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


def test_rollback_uses_the_previous_app_and_model_without_migrations() -> None:
    plays = yaml.safe_load((PLAYBOOKS / "rollback.yml").read_text())
    choose, redeploy, record = plays
    facts = next(t for t in choose["tasks"] if "ansible.builtin.set_fact" in t)
    chosen = facts["ansible.builtin.set_fact"]
    assert "data.app_previous" in chosen["rollback_to_app"]
    assert "data.model_previous" in chosen["rollback_to_model"]
    assert "data.app_current" in chosen["rollback_from_app"]
    guard = next(t for t in choose["tasks"] if "ansible.builtin.assert" in t)
    assert any("app_previous" in cond for cond in guard["ansible.builtin.assert"]["that"])
    assert redeploy["ansible.builtin.import_playbook"] == "deploy.yml"
    assert redeploy["vars"]["skip_migrations"] is True
    assert "rollback_to_app" in redeploy["vars"]["image_tag"]
    assert "rollback_to_model" in redeploy["vars"]["model_tag"]
    assert record["ansible.builtin.import_playbook"] == "event.yml"
    assert record["vars"]["event"] == "rollback_triggered"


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
