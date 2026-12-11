"""Kubernetes manifests rendered from the Ansible roles (plan M13 infra tests).

* every template renders to valid objects (kubeconform, strict, pinned K8s version)
* rollout policy: maxUnavailable 0, probes, resources, non-root, preStop, PDBs, HPAs
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from _repo import ROOT
from k8s_render import all_rendered, group_vars, render, write_all

pytestmark = pytest.mark.infra

SERVICES = ["payment-mock", "bot-detector", "booking-api", "queue-service", "web"]


def _k8s_version() -> str:
    for line in (ROOT / "deploy" / "versions.env").read_text().splitlines():
        if line.startswith("K8S_SCHEMA_VERSION="):
            return line.split("=", 1)[1]
    raise AssertionError("K8S_SCHEMA_VERSION missing from versions.env")


def test_every_template_renders() -> None:
    docs = list(all_rendered())
    kinds = {doc["kind"] for _, doc in docs}
    assert {"Deployment", "Service", "HorizontalPodAutoscaler", "PodDisruptionBudget",
            "StatefulSet", "Job", "Ingress", "CronJob", "DaemonSet", "Role",
            "RoleBinding", "ServiceAccount", "ConfigMap"} <= kinds  # fmt: skip


def test_kubeconform_strict(tmp_path: Path) -> None:
    binary = shutil.which("kubeconform")
    if binary is None:
        pytest.skip("kubeconform not installed")
    files = write_all(tmp_path)
    cache = ROOT / "reports" / "kubeconform-cache"
    cache.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [binary, "-strict", "-summary", "-kubernetes-version", _k8s_version(),
         "-cache", str(cache), *map(str, files)],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stdout + result.stderr


def _deployment(name: str) -> dict[str, Any]:
    (doc,) = render("app_service", "deployment.yaml.j2", {"app_name": name})
    return doc


@pytest.mark.parametrize("name", SERVICES)
def test_rollout_policy(name: str) -> None:
    dep = _deployment(name)
    strategy = dep["spec"]["strategy"]
    assert strategy["type"] == "RollingUpdate"
    assert strategy["rollingUpdate"] == {"maxSurge": 1, "maxUnavailable": 0}
    pod = dep["spec"]["template"]["spec"]
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert pod["terminationGracePeriodSeconds"] >= 20
    (container,) = pod["containers"]
    assert container["readinessProbe"]["httpGet"]["path"]
    assert container["livenessProbe"]["httpGet"]["path"]
    assert container["lifecycle"]["preStop"]["exec"]["command"] == ["sleep", "5"]
    res = container["resources"]
    assert res["requests"]["cpu"] and res["requests"]["memory"]
    assert res["limits"]["cpu"] and res["limits"]["memory"]
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]
    env = {e["name"]: e for e in container["env"]}
    assert env["POD_NAME"]["valueFrom"]["fieldRef"]["fieldPath"] == "metadata.name"
    assert container["image"] == f"docker.io/example/tatkalguard-{name}:abc1234"
    assert pod["imagePullSecrets"] == [{"name": "dockerhub-pull"}]


def test_secrets_are_referenced_never_inlined() -> None:
    for name in SERVICES:
        for e in _deployment(name)["spec"]["template"]["spec"]["containers"][0]["env"]:
            if "PASSWORD" in e["name"] or e["name"] in ("ADMISSION_SIGNING_KEY", "ADMIN_API_KEY"):
                assert "secretKeyRef" in e["valueFrom"], e
            if e["name"] in ("DATABASE_URL", "REDIS_URL"):
                assert "$(" in e["value"], e  # composed in the pod from Secret-backed vars


def test_bot_detector_model_init_container() -> None:
    pod = _deployment("bot-detector")["spec"]["template"]["spec"]
    (init,) = pod["initContainers"]
    assert init["image"] == "docker.io/example/tatkalguard-bot-model:def5678"
    mounts = {m["name"]: m["mountPath"] for m in pod["containers"][0]["volumeMounts"]}
    assert mounts["model"] == "/app/model"
    assert pod["containers"][0]["image"].endswith("tatkalguard-bot-detector:abc1234")
    labels = _deployment("bot-detector")["spec"]["template"]["metadata"]["labels"]
    assert labels["tatkalguard/model"] == "def5678"  # a model-only change rolls the pods


def test_web_read_only_root_has_writable_nginx_dirs() -> None:
    pod = _deployment("web")["spec"]["template"]["spec"]
    mounts = {m["mountPath"]: m["name"] for m in pod["containers"][0]["volumeMounts"]}
    assert {"/tmp", "/etc/nginx/conf.d", "/var/cache/nginx"} <= set(mounts)
    volumes = {v["name"]: v for v in pod["volumes"]}
    for name in mounts.values():
        assert volumes[name]["emptyDir"] == {}


def test_local_registry_has_no_pull_secret() -> None:
    (doc,) = render("app_service", "deployment.yaml.j2", {"app_name": "web", "registry": "local"})
    assert "imagePullSecrets" not in doc["spec"]["template"]["spec"]


def test_pdb_and_hpa_for_every_service() -> None:
    services = group_vars()["services"]
    for name in SERVICES:
        (hpa,) = render("app_service", "hpa.yaml.j2", {"app_name": name})
        assert hpa["spec"]["minReplicas"] == services[name]["hpa"]["min"]
        assert hpa["spec"]["maxReplicas"] == services[name]["hpa"]["max"]
        metric = hpa["spec"]["metrics"][0]["resource"]
        assert metric["target"]["averageUtilization"] == 60
        assert hpa["spec"]["behavior"]["scaleDown"]["stabilizationWindowSeconds"] == 300
        if services[name]["replicas"] > 1:
            (pdb,) = render("app_service", "pdb.yaml.j2", {"app_name": name})
            assert pdb["spec"]["minAvailable"] == 1


def test_resources_match_plan_table() -> None:
    expected = {
        "booking-api": ("200m", "1", "256Mi", "512Mi", 2, 10),
        "queue-service": ("100m", "500m", "128Mi", "256Mi", 2, 6),
        "bot-detector": ("100m", "500m", "256Mi", "512Mi", 2, 6),
        "payment-mock": ("50m", "250m", "64Mi", "128Mi", 1, 3),
        "web": ("50m", "250m", "32Mi", "64Mi", 2, 4),
    }
    services = group_vars()["services"]
    for name, (cpu_r, cpu_l, mem_r, mem_l, hmin, hmax) in expected.items():
        r = services[name]["resources"]
        assert (r["cpu_request"], r["cpu_limit"], r["mem_request"], r["mem_limit"]) == (
            cpu_r, cpu_l, mem_r, mem_l,
        )  # fmt: skip
        assert (services[name]["hpa"]["min"], services[name]["hpa"]["max"]) == (hmin, hmax)


def test_ingress_is_path_based_without_host() -> None:
    (ing,) = render("ingress", "ingress.yaml.j2")
    rule = ing["spec"]["rules"][0]
    assert "host" not in rule
    assert rule["http"]["paths"][0]["backend"]["service"] == {
        "name": "web",
        "port": {"number": 8080},
    }


@pytest.mark.parametrize("flag", ["true", "false"])
def test_simulator_trust_is_one_switch(flag: str) -> None:
    for name, keys in (("booking-api", {"TRUST_SIM_CLIENT_IP", "SIM_LABEL_LOGGING"}),
                       ("queue-service", {"TRUST_SIM_CLIENT_IP"})):  # fmt: skip
        (doc,) = render("app_service", "deployment.yaml.j2",
                        {"app_name": name, "simulator_flag": flag})  # fmt: skip
        env = {
            e["name"]: e.get("value")
            for e in doc["spec"]["template"]["spec"]["containers"][0]["env"]
        }
        assert {k: env[k] for k in keys} == dict.fromkeys(keys, flag)
