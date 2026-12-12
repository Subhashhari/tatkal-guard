"""Scheduled pre-scaling manifests (plan M14 infra tests) and Ansible variable loading."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any

import pytest
from k8s_render import ANSIBLE, group_vars, render

pytestmark = pytest.mark.infra


def _cronjobs(extra: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    return {doc["metadata"]["name"]: doc for doc in render("prescale", "cronjobs.yaml.j2", extra)}


def test_schedules_follow_surge_yml() -> None:
    jobs = _cronjobs()
    assert {name: job["spec"]["schedule"] for name, job in jobs.items()} == {
        "prescale-up-tatkal-ac": "55 9 * * *",  # 10:00 opening, 5 min lead
        "prescale-down-tatkal-ac": "30 10 * * *",  # 30 min after opening
        "prescale-up-tatkal-non-ac": "55 10 * * *",
        "prescale-down-tatkal-non-ac": "30 11 * * *",
    }
    for job in jobs.values():
        spec = job["spec"]
        assert spec["timeZone"] == "Asia/Kolkata"
        assert spec["concurrencyPolicy"] == "Forbid"
        assert spec["startingDeadlineSeconds"] == 120


@pytest.mark.parametrize(
    ("opens", "lead", "duration", "up", "down"),
    [
        ("00:02", 5, 30, "57 23 * * *", "32 0 * * *"),  # lead wraps to the previous day
        ("23:45", 5, 30, "40 23 * * *", "15 0 * * *"),  # end wraps to the next day
        ("10:00", 0, 60, "0 10 * * *", "0 11 * * *"),
    ],
)
def test_schedule_arithmetic_wraps_midnight(
    opens: str, lead: int, duration: int, up: str, down: str
) -> None:
    jobs = _cronjobs(
        {
            "surge_windows": [{"name": "w", "open": opens}],
            "prescale_lead_minutes": lead,
            "surge_duration_minutes": duration,
        }
    )
    assert jobs["prescale-up-w"]["spec"]["schedule"] == up
    assert jobs["prescale-down-w"]["spec"]["schedule"] == down


def test_job_pod_is_locked_down_and_runs_the_ops_image() -> None:
    job = _cronjobs()["prescale-up-tatkal-ac"]
    pod = job["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    assert pod["serviceAccountName"] == "prescale"
    assert pod["securityContext"]["runAsNonRoot"] is True
    (container,) = pod["containers"]
    assert container["image"] == "docker.io/example/tatkalguard-ops:abc1234"
    assert container["args"][:3] == ["tatkal_ops.prescale", "--mode", "up"]
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    assert container["resources"]["limits"]


def test_rbac_is_least_privilege() -> None:
    docs = {doc["kind"]: doc for doc in render("prescale", "rbac.yaml.j2")}
    targets = sorted(n for n, cfg in group_vars()["services"].items() if "surge_min" in cfg["hpa"])
    rules = docs["Role"]["rules"]
    assert {(tuple(r["apiGroups"]), tuple(r["resources"])) for r in rules} == {
        (("autoscaling",), ("horizontalpodautoscalers",)),
        (("apps",), ("deployments/scale",)),
    }
    for rule in rules:
        assert rule["verbs"] == ["get", "patch"]
        assert sorted(rule["resourceNames"]) == targets
    binding = docs["RoleBinding"]
    assert binding["roleRef"] == {
        "apiGroup": "rbac.authorization.k8s.io",
        "kind": "Role",
        "name": "prescale",
    }
    assert binding["subjects"] == [
        {"kind": "ServiceAccount", "name": "prescale", "namespace": "tatkalguard"}
    ]
    assert "ClusterRole" not in docs and "ClusterRoleBinding" not in docs


def test_targets_configmap_matches_hpa_bounds() -> None:
    import yaml

    (cm,) = render("prescale", "configmap.yaml.j2")
    targets = yaml.safe_load(cm["data"]["targets.yaml"])["targets"]
    services = group_vars()["services"]
    assert {t["deployment"]: (t["base_min"], t["surge_min"]) for t in targets} == {
        name: (cfg["hpa"]["min"], cfg["hpa"]["surge_min"])
        for name, cfg in services.items()
        if "surge_min" in cfg["hpa"]
    }
    booking = next(t for t in targets if t["deployment"] == "booking-api")
    assert (booking["base_min"], booking["surge_min"]) == (2, 6)


def test_ansible_loads_the_group_vars() -> None:
    """Regression: group_vars must sit beside the inventory or Ansible silently ignores them."""
    binary = shutil.which("ansible-inventory")
    if binary is None:
        pytest.skip("ansible-inventory not installed")
    env = {**os.environ, "ANSIBLE_CONFIG": str(ANSIBLE / "ansible.cfg")}
    result = subprocess.run(
        [binary, "-i", str(ANSIBLE / "inventory" / "hosts.yml"), "--host", "localhost"],
        capture_output=True, text=True, check=True, env=env,
    )  # fmt: skip
    host_vars = json.loads(result.stdout)
    for key in ("namespace", "services", "service_order", "surge_windows", "vault_addr"):
        assert key in host_vars, key
