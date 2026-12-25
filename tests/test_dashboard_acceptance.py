import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app


ROOT = Path(__file__).resolve().parents[1]


def test_served_dashboard_has_secure_local_assets_and_all_bound_controls():
    client = TestClient(app)
    page = client.get("/dashboard")
    script = client.get("/dashboard/assets/app.js")
    assert page.status_code == script.status_code == 200
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert "connect-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["x-content-type-options"] == "nosniff"
    html = page.text
    javascript = script.text
    used = set(re.findall(r"byId\([\"']([^\"']+)[\"']\)", javascript))
    declared = set(re.findall(r"\bid=[\"']([^\"']+)[\"']", html))
    assert used <= declared, sorted(used - declared)
    for control in (
        "modelSearch", "modelProviderFilter", "workflowProject", "suggestPipeline",
        "artifactPipelineForm", "agentJobs", "runtimePolicyForm", "projectJobFilter",
        "financialPolicyForm", "disconnectButton",
    ):
        assert control in declared


def test_management_controls_have_live_backend_routes():
    paths = set(app.openapi()["paths"])
    assert "/api/v1/models/{model_id}/pricing" in paths
    assert "/api/v1/workspaces/{workspace_id}/artifacts/recommend" in paths
    assert "/api/v1/workspaces/{workspace_id}/artifacts/dispatch-pipeline/jobs" in paths
    assert "/api/v1/agents/jobs/{job_id}/{action}" in paths
    assert "/api/v1/resources/runtime/{provider_name}" in paths
    assert "/api/v1/financial/projects/{project_id}" in paths
