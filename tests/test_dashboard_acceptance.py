import re
from pathlib import Path
from html.parser import HTMLParser

from fastapi.testclient import TestClient

from app.main import app


ROOT = Path(__file__).resolve().parents[1]


class _FormNestingGuard(HTMLParser):
    def __init__(self):
        super().__init__()
        self.open_form = False

    def handle_starttag(self, tag, attrs):
        if tag == "form":
            assert not self.open_form, "Dashboard forms must not be nested; browsers discard nested form elements."
            self.open_form = True

    def handle_endtag(self, tag):
        if tag == "form":
            assert self.open_form, "Dashboard closes a form that was not opened."
            self.open_form = False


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
    form_guard = _FormNestingGuard()
    form_guard.feed(html)
    assert not form_guard.open_form
    assert javascript.index("let runtimeProviders = [];") < javascript.index("async function loadProviders()")
    proposal_selector = html.index('id="proposalWorkspace"')
    workspace_controls_end = html.index('</div>', proposal_selector)
    assert workspace_controls_end < html.index('id="workspacePlansButton"')
    assert html.index('<form id="developmentSessionForm"') < html.index('<form id="proposalForm"')
    used = set(re.findall(r"byId\([\"']([^\"']+)[\"']\)", javascript))
    declared = set(re.findall(r"\bid=[\"']([^\"']+)[\"']", html))
    assert used <= declared, sorted(used - declared)
    for control in (
        "modelSearch", "modelProviderFilter", "workflowProject", "suggestPipeline",
        "artifactPipelineForm", "agentJobs", "runtimePolicyForm", "projectJobFilter",
        "financialPolicyForm", "disconnectButton",
        "selectionPolicyProjectScope",
        "providerConnectionForm", "providerConnections", "providerConnectionSettings",
    ):
        assert control in declared
    assert {"customModelInputRate", "customModelOutputRate", "refreshRetiredModels", "retiredCustomModels"} <= declared
    assert "extensionMetadata" in declared
    assert "metadata," in javascript
    assert "Invalid manifest metadata" in javascript
    assert "recommendedTeamEditor" in declared
    assert "renderRecommendedTeamEditor" in javascript
    assert "pendingRecommendedTeam[index].model" in javascript
    assert "pendingRecommendedTeam.map(({ role, provider, model })" in javascript
    assert "distinct non-empty role and model" in javascript
    assert "data.token_usage || {}" in javascript
    assert 'tokenTotal("input_tokens", "input_token_unknown")' in javascript
    assert 'tokenTotal("output_tokens", "output_token_unknown")' in javascript
    assert 'tokenTotal("total_tokens", "total_token_unknown")' in javascript
    assert 'project_id: byId("selectionPolicyProjectScope").checked' in javascript
    assert 'query = projectId ? `?project_id=${encodeURIComponent(projectId)}`' in javascript


def test_management_controls_have_live_backend_routes():
    paths = set(app.openapi()["paths"])
    assert "/api/v1/models/{model_id}/pricing" in paths
    assert "/api/v1/workspaces/{workspace_id}/artifacts/recommend" in paths
    assert "/api/v1/workspaces/{workspace_id}/artifacts/dispatch-pipeline/jobs" in paths
    assert "/api/v1/agents/jobs/{job_id}/{action}" in paths
    assert "/api/v1/agents/jobs/{job_id}/priority" in paths
    assert "/api/v1/resources/runtime/{provider_name}" in paths
    assert "/api/v1/financial/projects/{project_id}" in paths
    assert "/api/v1/provider-connections/{provider_name}" in paths
    assert "/api/v1/provider-connections/{provider_name}/refresh" in paths
