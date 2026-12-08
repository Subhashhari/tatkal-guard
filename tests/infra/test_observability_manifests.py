"""ELK on Kubernetes manifests (plan M15 infra tests). kubeconform coverage comes from
test_k8s_manifests.test_kubeconform_strict, which renders every role template."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from k8s_render import render

pytestmark = pytest.mark.infra


def _by_kind(role: str, template: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {doc["kind"]: doc for doc in render(role, template, extra)}


def _env(container: dict[str, Any]) -> dict[str, str]:
    return {e["name"]: e.get("value", "") for e in container.get("env", [])}


def test_elasticsearch_single_node_without_mmap_on_a_10gi_pvc() -> None:
    sts = _by_kind("elasticsearch", "elasticsearch.yaml.j2")["StatefulSet"]
    (container,) = sts["spec"]["template"]["spec"]["containers"]
    env = _env(container)
    assert env["discovery.type"] == "single-node"
    assert env["node.store.allow_mmap"] == "false"
    assert env["xpack.security.enabled"] == "false"
    assert env["ES_JAVA_OPTS"] == "-Xms1g -Xmx1g"
    assert container["image"] == "docker.elastic.co/elasticsearch/elasticsearch:8.19.26"
    (claim,) = sts["spec"]["volumeClaimTemplates"]
    assert claim["spec"]["storageClassName"] == "standard"
    assert claim["spec"]["resources"]["requests"]["storage"] == "10Gi"
    assert container["resources"]["limits"]["memory"]


def test_setup_jobs_run_setup_elk_from_the_ops_image() -> None:
    (es_job,) = render("elasticsearch", "setup-job.yaml.j2")
    (kb_job,) = render(
        "elasticsearch",
        "setup-job.yaml.j2",
        {"elk_job_name": "kibana-dashboards-abc1234", "elk_job_args": ["--kibana-url", "x"]},
    )
    for job in (es_job, kb_job):
        (container,) = job["spec"]["template"]["spec"]["containers"]
        assert container["image"] == "docker.io/example/tatkalguard-ops:abc1234"
        assert container["command"] == ["python", "/app/observability/setup_elk.py"]
    assert es_job["metadata"]["name"] == "es-template-abc1234"
    assert "--skip-kibana" in es_job["spec"]["template"]["spec"]["containers"][0]["args"]
    assert kb_job["metadata"]["name"] == "kibana-dashboards-abc1234"


def test_kibana_is_served_under_the_kibana_path() -> None:
    docs = _by_kind("kibana", "kibana.yaml.j2")
    (container,) = docs["Deployment"]["spec"]["template"]["spec"]["containers"]
    env = _env(container)
    assert env["SERVER_BASEPATH"] == "/kibana"
    assert env["SERVER_REWRITEBASEPATH"] == "true"
    assert container["readinessProbe"]["httpGet"]["path"] == "/kibana/api/status"
    rule = docs["Ingress"]["spec"]["rules"][0]
    assert "host" not in rule
    (path,) = rule["http"]["paths"]
    assert path["path"] == "/kibana"
    assert path["backend"]["service"] == {"name": "kibana", "port": {"number": 5601}}


def test_filebeat_only_ships_the_app_namespace() -> None:
    docs = render("filebeat", "filebeat.yaml.j2")
    config = yaml.safe_load(
        next(d for d in docs if d["kind"] == "ConfigMap")["data"]["filebeat.yml"]
    )
    (provider,) = config["filebeat.autodiscover"]["providers"]
    assert provider["type"] == "kubernetes"
    assert provider["namespace"] == "tatkalguard"
    assert config["output.logstash"]["hosts"] == ["logstash:5044"]
    ds = next(d for d in docs if d["kind"] == "DaemonSet")
    (container,) = ds["spec"]["template"]["spec"]["containers"]
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]
    mounts = {m["mountPath"]: m for m in container["volumeMounts"]}
    assert mounts["/var/log"]["readOnly"] is True
    cluster_role = next(d for d in docs if d["kind"] == "ClusterRole")
    for rule in cluster_role["rules"]:
        assert set(rule["verbs"]) <= {"get", "list", "watch"}  # read-only cluster access


def test_logstash_mounts_the_shared_pipeline() -> None:
    docs = _by_kind("logstash", "logstash.yaml.j2")
    pod = docs["Deployment"]["spec"]["template"]["spec"]
    (volume,) = pod["volumes"]
    assert volume["configMap"]["name"] == "logstash-pipeline"
    assert _env(pod["containers"][0])["ELASTICSEARCH_URL"] == "http://elasticsearch:9200"
    assert docs["Service"]["spec"]["ports"][0]["port"] == 5044
