from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dashboard import register_dashboard
from app.main import app as nads_app


def create_client():
    app = FastAPI()
    register_dashboard(app)
    return TestClient(app)


def test_dashboard_page_is_local_static_content_with_security_headers():
    response = create_client().get("/dashboard")

    assert response.status_code == 200
    assert "NADS operator dashboard" in response.text
    assert "/dashboard/assets/app.js" in response.text
    assert 'id="proposalForm"' in response.text
    assert 'id="applyProposalButton"' in response.text
    assert 'id="workspacePlansButton"' in response.text
    assert 'id="benchmarkForm"' in response.text
    assert 'id="benchmarkBudgetScope"' in response.text
    assert 'id="taskBudgetScope"' in response.text
    assert 'id="decomposeTask"' in response.text
    assert 'id="agentRoles"' in response.text
    assert 'id="collaborationOlderButton"' in response.text
    assert 'id="benchmarkTrendForm"' in response.text
    assert 'id="alertHistory"' in response.text
    assert 'id="changeHistory"' in response.text
    assert 'id="executionHistory"' in response.text
    assert 'id="discoveryButton"' in response.text
    assert 'id="modelSearch"' in response.text
    assert 'id="benchmarkCompareForm"' in response.text
    assert 'id="customProviderForm"' in response.text
    assert 'id="agentJobWorkspaceFilter"' in response.text
    assert 'id="modelLifecycle"' in response.text
    assert 'id="queueCollaborationButton"' in response.text
    assert 'id="generateProjectButton"' in response.text
    assert 'id="workspaceTestForm"' in response.text
    assert 'id="artifactPipelineForm"' in response.text
    assert 'id="artifactPipelineDataConsent"' in response.text
    assert 'id="workspaceArtifacts"' in response.text
    assert 'id="imageAnalysisForm"' in response.text
    assert 'id="audioTranscriptionForm"' in response.text
    assert 'id="speechGenerationForm"' in response.text
    assert 'id="videoGenerationForm"' in response.text
    assert 'id="imageProvider"' in response.text
    assert 'id="transcriptionProvider"' in response.text
    assert 'id="speechProvider"' in response.text
    assert 'id="videoProvider"' in response.text
    assert 'id="registeredModels"' in response.text
    assert 'id="benchmarkCategory"' in response.text
    assert 'value="reasoning"' not in response.text
    assert "content-security-policy" in response.headers
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert "media-src 'self' blob:" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"


def test_dashboard_assets_are_served_without_external_dependencies():
    client = create_client()

    script = client.get("/dashboard/assets/app.js")
    stylesheet = client.get("/dashboard/assets/styles.css")

    assert script.status_code == 200
    assert "localStorage" not in script.text
    assert "credentials: \"omit\"" in script.text
    assert "/api/v1/workspaces/" in script.text
    assert "/plans/" in script.text
    assert "/api/v1/benchmarks/run" in script.text
    assert "/api/v1/benchmarks/definitions" in script.text
    assert "Object.entries(definitions)" in script.text
    assert 'payload.budget_scope_id = taskBudgetScope' in script.text
    assert 'payload.budget_scope_id = benchmarkBudgetScope' in script.text
    assert "/api/v1/benchmarks/?limit=10" in script.text
    assert "/api/v1/discovery/sync" in script.text
    assert "/api/v1/benchmarks/compare?" in script.text
    assert "/api/v1/access/session" in script.text
    assert "setOperatorAccess" in script.text
    assert 'byId("decomposeTask").checked' in script.text
    assert "agent_roles: roles" in script.text
    assert "offset=${offset}" in script.text
    assert 'result.error' in script.text
    assert "/api/v1/benchmarks/trends?" in script.text
    assert "/api/v1/alerts/?limit=" in script.text
    assert "/api/v1/change-history/?limit=" in script.text
    assert "/api/v1/executions/?limit=" in script.text
    assert "/api/v1/executions/image-analysis" in script.text
    assert "/api/v1/executions/audio-transcription" in script.text
    assert "/api/v1/executions/speech-generation" in script.text
    assert "/api/v1/executions/video-generation" in script.text
    assert "/api/v1/agents/jobs" in script.text
    assert "/artifacts/dispatch-pipeline/jobs" in script.text
    assert "/pipeline-stages" in script.text
    assert "Save pipeline assignments" in script.text
    assert "Pipeline progress:" in script.text
    assert "View pipeline outputs" in script.text
    assert "waits for stage(s)" in script.text
    assert 'job.status === "failed" && job.job_type === "artifact_pipeline"' in script.text
    assert "Workspace:" in script.text
    assert "agent.role" in script.text and "agent.provider" in script.text
    assert "loadWorkspaceArtifacts" in script.text
    assert "/assignments" in script.text
    assert "Save model assignments" in script.text
    assert "/test-runs" in script.text
    assert '/api/v1/models/custom' in script.text
    assert "Retire" in script.text
    assert 'method: "DELETE"' in script.text
    assert "/lifecycle" in script.text
    assert 'customProviderForm' in script.text
    assert "URL.revokeObjectURL" in script.text
    assert "imageAnalysisForm" in script.text
    assert "videoGenerationForm" in script.text
    assert 'payload.provider = byId("imageProvider").value.trim()' in script.text
    assert 'payload.provider = byId("transcriptionProvider").value.trim()' in script.text
    assert 'payload.provider = byId("speechProvider").value.trim()' in script.text
    assert 'payload.provider = byId("videoProvider").value.trim()' in script.text
    assert 'method: "PATCH"' in script.text
    assert stylesheet.status_code == 200
    assert "@media" in stylesheet.text


def test_dashboard_is_mounted_on_the_nads_application():
    paths = {
        route.path
        for route in nads_app.routes
        if hasattr(route, "path")
    }

    assert "/dashboard" in paths
    assert "/dashboard/assets" in paths
