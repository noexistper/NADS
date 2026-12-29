"use strict";

let apiKey = "";
let pendingProposal = null;
let accessRole = "";
let accessPrincipalId = "";
let modelInventory = [];
let collaborationOffset = 0;
let alertOffset = 0;
let changeOffset = 0;
let executionOffset = 0;
let canOperate = false;
let pendingRecommendedTeam = null;
let dashboardSession = 0;
let runtimeProviders = [];
let runtimePolicies = {};
const mediaObjectUrls = new Map();
let localResourceReportTargets = [];
let lastLocalResourceReportAt = 0;
let refreshingLocalResourceReports = false;

const byId = (id) => document.getElementById(id);
const stageContainer = byId("pipelineStages");
const connectionForm = byId("connectionForm");
const apiKeyInput = byId("apiKey");
const connectionStatus = byId("connectionStatus");
const dashboard = byId("dashboard");

function setConnectionStatus(message, kind = "") {
  connectionStatus.textContent = message;
  connectionStatus.dataset.kind = kind;
}

function detailText(data) {
  if (typeof data?.detail === "string") return data.detail;
  if (data?.detail) return JSON.stringify(data.detail);
  return JSON.stringify(data);
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  headers.set("Authorization", `Bearer ${apiKey}`);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, {
    ...options,
    headers,
    cache: "no-store",
    credentials: "omit",
  });
  let data;
  try {
    data = await response.json();
  } catch {
    data = { detail: `Request failed with HTTP ${response.status}.` };
  }
  if (!response.ok) throw new Error(detailText(data));
  return data;
}

function appendText(parent, tag, value, className = "") {
  const node = document.createElement(tag);
  node.textContent = value == null ? "" : String(value);
  if (className) node.className = className;
  parent.append(node);
  return node;
}

function showResult(elementId, value) {
  const element = byId(elementId);
  element.textContent = typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function inferMediaMimeType(file, allowedTypes) {
  const extension = file.name.split(".").pop().toLowerCase();
  const extensionTypes = {
    aac: "audio/aac",
    flac: "audio/flac",
    jpeg: "image/jpeg",
    jpg: "image/jpeg",
    m4a: "audio/mp4",
    mp3: "audio/mpeg",
    mp4: "audio/mp4",
    ogg: "audio/ogg",
    png: "image/png",
    wav: "audio/wav",
    webm: "audio/webm",
    webp: "image/webp",
  };
  const mimeType = allowedTypes.includes(file.type.toLowerCase())
    ? file.type.toLowerCase()
    : extensionTypes[extension];
  if (!allowedTypes.includes(mimeType)) throw new Error("Choose a supported media file.");
  return mimeType;
}

async function encodeFileBase64(file, maxBytes, allowedTypes) {
  if (!file || file.size < 1 || file.size > maxBytes) {
    throw new Error(`Choose a file between 1 byte and ${maxBytes / 1_000_000} MB.`);
  }
  const mimeType = inferMediaMimeType(file, allowedTypes);
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 32_768) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 32_768));
  }
  return { mimeType, data: btoa(binary) };
}

function encodeTextBase64(value) {
  const bytes = new TextEncoder().encode(value);
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 32_768) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 32_768));
  }
  return btoa(binary);
}

function clearMediaResult(elementId, message = "") {
  const url = mediaObjectUrls.get(elementId);
  if (url) URL.revokeObjectURL(url);
  mediaObjectUrls.delete(elementId);
  const container = byId(elementId);
  container.replaceChildren();
  if (message) appendText(container, "p", message, "muted");
}

function base64ToBlob(encoded, mimeType) {
  const chunks = [];
  for (let offset = 0; offset < encoded.length; offset += 32_768) {
    const binary = atob(encoded.slice(offset, offset + 32_768));
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    chunks.push(bytes);
  }
  return new Blob(chunks, { type: mimeType });
}

function renderGeneratedMedia(elementId, result, kind) {
  clearMediaResult(elementId);
  const container = byId(elementId);
  if (!result.success) {
    appendText(container, "p", result.error || "Media generation failed.", "status-error");
    return;
  }
  const key = kind === "audio" ? "audio_base64" : "video_base64";
  const player = document.createElement(kind);
  player.controls = true;
  if (kind === "video") player.playsInline = true;
  const url = URL.createObjectURL(base64ToBlob(result[key], result.mime_type));
  mediaObjectUrls.set(elementId, url);
  player.src = url;
  appendText(container, "p", `${result.mime_type} · ${result[`${kind}_bytes`]} bytes`);
  container.append(player);
}

async function refreshExecutionsAfterMedia() {
  try {
    await Promise.all([loadExecutions(), loadExecutionCostSummary(), loadFinancialPolicy()]);
  } catch (error) {
    setConnectionStatus(`Media request completed; execution history could not refresh: ${error.message}`, "error");
  }
}

function setOperatorAccess(allowed) {
  canOperate = Boolean(allowed);
  byId("authorizeNextExternalCall").disabled = !canOperate;
  if (!canOperate) byId("authorizeNextExternalCall").checked = false;
  for (const button of byId("financialReservations").querySelectorAll("button[type='submit']")) {
    button.disabled = !canOperate;
  }
  for (const button of byId("providerStatus").querySelectorAll("button[data-provider-report]")) {
    button.disabled = !canOperate;
  }
  for (const formId of [
    "taskForm", "projectForm",
    "providerConnectionForm",
    "collaborationForm",
    "customProviderForm",
    "extensionForm",
    "benchmarkForm", "uploadMediaForm", "benchmarkDefinitionForm",
    "workspaceForm",
    "artifactPipelineForm",
    "workspaceTestForm",
    "proposalForm",
    "imageAnalysisForm",
    "audioTranscriptionForm",
    "speechGenerationForm",
    "videoGenerationForm",
    "financialPolicyForm", "runtimePolicyForm",
    "scopedBudgetForm",
    "modelSelectionPolicyForm",
  ]) {
    for (const button of byId(formId).querySelectorAll('button[type="submit"]')) {
      button.disabled = !allowed;
    }
  }
  byId("discoveryButton").disabled = !allowed;
  if (!allowed) byId("confirmRecommendedTeamButton").disabled = true;
  byId("requestDependencyEnvironmentButton").disabled = !allowed;
  byId("approveDependencyEnvironmentButton").disabled = !allowed;
  byId("workspaceArtifactRefreshButton").disabled = !allowed;
  byId("refreshRetiredModels").disabled = !allowed;
  byId("applyProposalButton").disabled = !allowed || !pendingProposal;
}

function consumePaidExecutionAuthorization() {
  const control = byId("authorizeNextExternalCall");
  const approved = Boolean(canOperate && control.checked);
  control.checked = false;
  return approved;
}

function populateModelSelector(elementId, models) {
  const select = byId(elementId);
  select.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = models.length ? "Select a model" : "No models registered";
  select.append(placeholder);
  for (const model of models) {
    const option = document.createElement("option");
    option.value = model.model_id;
    option.dataset.provider = model.provider;
    option.textContent = `${model.provider} · ${model.name || model.model_id} (${model.status})`;
    select.append(option);
  }
}

function clearRecommendedTeam() {
  pendingRecommendedTeam = null;
  byId("recommendedTeamEditor").replaceChildren();
  byId("recommendedTeamEditor").hidden = true;
  byId("confirmRecommendedTeamButton").disabled = true;
}

function renderRecommendedTeamEditor() {
  const container = byId("recommendedTeamEditor");
  container.replaceChildren();
  if (!Array.isArray(pendingRecommendedTeam) || !pendingRecommendedTeam.length) {
    container.hidden = true;
    byId("confirmRecommendedTeamButton").disabled = true;
    return;
  }
  container.hidden = false;
  appendText(container, "strong", "Review and edit the recommended team");
  appendText(container, "p", "Each role and model can be changed before confirmation. Confirmation starts provider calls and still applies the usual authorization and budget checks.", "muted compact-note");
  const validation = appendText(container, "p", "", "status-line");
  const validate = () => {
    const roles = pendingRecommendedTeam.map(item => item.role.trim().toLocaleLowerCase());
    const models = pendingRecommendedTeam.map(item => item.model);
    const valid = roles.every(Boolean)
      && new Set(roles).size === roles.length
      && models.every(Boolean)
      && new Set(models).size === models.length;
    validation.textContent = valid ? "Team assignments are distinct and ready for your review." : "Assign a distinct non-empty role and model to every team member.";
    validation.dataset.kind = valid ? "success" : "error";
    byId("confirmRecommendedTeamButton").disabled = !canOperate || !valid;
  };

  pendingRecommendedTeam.forEach((agent, index) => {
    const row = document.createElement("div");
    row.className = "inline-controls recommended-agent-row";
    const roleLabel = document.createElement("label");
    roleLabel.textContent = `Role ${index + 1}`;
    const roleInput = document.createElement("input");
    roleInput.type = "text";
    roleInput.maxLength = 100;
    roleInput.value = agent.role || "";
    roleInput.setAttribute("aria-label", `Recommended role ${index + 1}`);
    roleInput.addEventListener("input", () => {
      pendingRecommendedTeam[index].role = roleInput.value;
      validate();
    });
    roleLabel.append(roleInput);

    const modelLabel = document.createElement("label");
    modelLabel.textContent = `Model ${index + 1}`;
    const modelSelect = document.createElement("select");
    modelSelect.setAttribute("aria-label", `Recommended model ${index + 1}`);
    const models = [...modelInventory];
    if (agent.model && !models.some(model => model.model_id === agent.model)) {
      models.push({ model_id: agent.model, provider: agent.provider, name: agent.model, status: "recommended" });
    }
    for (const model of models) {
      const option = document.createElement("option");
      option.value = model.model_id;
      option.dataset.provider = model.provider;
      option.textContent = `${model.provider} · ${model.name || model.model_id} (${model.status || "unknown"})`;
      option.selected = model.model_id === agent.model;
      modelSelect.append(option);
    }
    modelSelect.addEventListener("change", () => {
      const selected = modelSelect.selectedOptions[0];
      pendingRecommendedTeam[index].model = selected?.value || "";
      pendingRecommendedTeam[index].provider = selected?.dataset.provider || "";
      validate();
    });
    modelLabel.append(modelSelect);
    row.append(roleLabel, modelLabel);
    container.append(row);

    const reasons = agent.allocation_evidence?.reasons;
    if (Array.isArray(reasons) && reasons.length) {
      appendText(container, "small", `${agent.role}: ${reasons.join("; ")}`, "muted");
    }
  });
  validate();
}

function populateRegisteredModels() {
  const suggestions = byId("registeredModels");
  suggestions.replaceChildren();
  for (const model of modelInventory) {
    const option = document.createElement("option");
    option.value = model.model_id;
    option.label = `${model.provider} · ${model.name || model.model_id}`;
    suggestions.append(option);
  }
}

function renderModels() {
  const query = byId("modelSearch").value.toLowerCase().trim();
  const provider = byId("modelProviderFilter").value;
  const models = modelInventory.filter((model) => {
    const matchesProvider = !provider || model.provider === provider;
    const text = `${model.name || ""} ${model.model_id || ""}`.toLowerCase();
    return matchesProvider && text.includes(query);
  });
  byId("modelCount").textContent = `${models.length} of ${modelInventory.length} models`;
  const rows = byId("modelRows");
  rows.replaceChildren();
  for (const model of models) {
    const row = document.createElement("tr");
    appendText(row, "td", model.name || model.model_id);
    appendText(row, "td", model.provider);
    appendText(row, "td", model.status);
    const capabilities = Object.entries(model.capabilities || {})
      .filter(([, confirmed]) => confirmed === true)
      .map(([name]) => name)
      .join(", ") || "None confirmed";
    appendText(row, "td", capabilities);
    const pricing = document.createElement("td");
    const inputPrice = model.cost_per_million_input_tokens;
    const outputPrice = model.cost_per_million_output_tokens;
    appendText(pricing, "small", inputPrice == null && outputPrice == null
      ? "Unknown price"
      : `USD/million input ${inputPrice ?? "unknown"}; output ${outputPrice ?? "unknown"}`);
    const priceButton = appendText(pricing, "button", "Set rates", "button secondary");
    priceButton.type = "button";
    priceButton.disabled = !canOperate;
    priceButton.title = "Configure a local USD rate estimate. This does not authorize provider use.";
    priceButton.addEventListener("click", async () => {
      const rawInput = window.prompt("USD per million input tokens. Leave blank when unknown.", inputPrice ?? "");
      if (rawInput === null) return;
      const rawOutput = window.prompt("USD per million output tokens. Leave blank when unknown.", outputPrice ?? "");
      if (rawOutput === null) return;
      const rate = raw => raw.trim() === "" ? null : Number(raw);
      const inputRate = rate(rawInput), outputRate = rate(rawOutput);
      if ([inputRate, outputRate].some(value => value !== null && (!Number.isFinite(value) || value < 0 || value > 1000000))) {
        showResult("modelLifecycle", "Rates must be non-negative USD values at most 1,000,000 per million tokens.");
        return;
      }
      priceButton.disabled = true;
      try {
        const updated = await api(`/api/v1/models/${encodeURIComponent(model.model_id)}/pricing`, {
          method: "PUT", body: JSON.stringify({currency: "USD", input_cost_per_million_tokens: inputRate,
            output_cost_per_million_tokens: outputRate}),
        });
        showResult("modelLifecycle", updated);
        await loadModels();
      } catch (error) {
        showResult("modelLifecycle", error.message);
        priceButton.disabled = !canOperate;
      }
    });
    row.append(pricing);
    const lifecycleCell = document.createElement("td");
    const lifecycleButton = appendText(lifecycleCell, "button", "Lifecycle", "button secondary");
    lifecycleButton.type = "button";
    lifecycleButton.addEventListener("click", async () => {
      const session = dashboardSession;
      lifecycleButton.disabled = true;
      try {
        const modelId = encodeURIComponent(model.model_id);
        const [state, evaluation] = await Promise.all([
          api(`/api/v1/models/${modelId}/lifecycle`),
          api(`/api/v1/evaluation/models/${modelId}`),
        ]);
        const history = await api(`/api/v1/evaluation/history?model_id=${modelId}&limit=20`);
        if (session === dashboardSession) {
          showResult("modelLifecycle", { lifecycle: state, capability_evaluation: evaluation, evaluation_history: history });
        }
      } catch (error) {
        if (session === dashboardSession) showResult("modelLifecycle", error.message);
      } finally {
        lifecycleButton.disabled = false;
      }
    });
    row.append(lifecycleCell);
    if (model.provider === "custom") {
      const retireButton = appendText(lifecycleCell, "button", "Retire", "button secondary");
      retireButton.type = "button";
      retireButton.disabled = !canOperate;
      retireButton.title = "Retires this model from active NADS inventory without deleting its record.";
      retireButton.addEventListener("click", async () => {
        if (!window.confirm(`Retire ${model.name || model.model_id} from active NADS inventory? Its persisted record and history will be preserved.`)) return;
        retireButton.disabled = true;
        try {
          const result = await api(`/api/v1/models/custom/${encodeURIComponent(model.model_id)}`, { method: "DELETE" });
          showResult("modelLifecycle", result);
          await loadModels();
        } catch (error) {
          showResult("modelLifecycle", error.message);
          retireButton.disabled = !canOperate;
        }
      });
    }
    rows.append(row);
  }
}

async function loadProviders() {
  const data = await api("/api/v1/providers/status");
  const container = byId("providerStatus");
  container.replaceChildren();
  const providerNames = byId("providerNames");
  providerNames.replaceChildren();
  localResourceReportTargets = [];
  runtimeProviders = data.providers || [];
  byId("runtimeProvider").replaceChildren(...runtimeProviders.map(item => new Option(item.provider, item.provider)));
  for (const provider of data.providers || []) {
    const providerOption = document.createElement("option");
    providerOption.value = provider.provider || "";
    providerNames.append(providerOption);
    const card = document.createElement("div");
    card.className = "provider-card";
    appendText(card, "strong", provider.provider || "Unknown provider");
    appendText(
      card,
      "span",
      provider.available ? "Available" : (provider.error || "Unavailable"),
      provider.available ? "online" : "offline",
    );
    appendText(card, "small", `Authentication: ${provider.authentication_status || "unknown"}`);
    appendText(card, "small", `Readiness: ${provider.execution_readiness || "not assessed"}`);
    appendText(card, "small", `Discovery: ${provider.discovery?.state || "not run"}`);
    const reports = document.createElement("div");
    reports.className = "button-row";
    const reportOutput = document.createElement("pre");
    reportOutput.className = "result-box compact-note";
    reportOutput.setAttribute("aria-live", "polite");
    const residencyActions = document.createElement("div");
    residencyActions.className = "button-row";
    if (provider.execution_scope === "local" && provider.adapter_contract?.resource_reporting === true) {
      localResourceReportTargets.push({ provider: provider.provider, output: reportOutput });
    }
    const reportOperations = {
      resources: "resource_reporting",
      usage: "usage_reporting",
      pricing: "pricing_reporting",
      rate_limits: "rate_limit_reporting",
    };
    for (const [reportType, capability] of Object.entries(reportOperations)) {
      if (provider.adapter_contract?.[capability] !== true) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "button secondary";
      button.textContent = `${reportType} report`;
      button.dataset.providerReport = reportType;
      button.dataset.providerName = provider.provider;
      button.disabled = !canOperate;
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const report = await api(
            `/api/v1/providers/${encodeURIComponent(provider.provider)}/reports/${reportType}`,
          );
          reportOutput.textContent = JSON.stringify(report, null, 2);
          if (reportType === "resources") {
            residencyActions.replaceChildren();
            const canUnload = canOperate && provider.adapter_contract?.model_unloading === true;
            for (const resident of report.report?.models || []) {
              const modelId = resident.name || resident.model;
              if (!canUnload || typeof modelId !== "string" || !modelId) continue;
              const unload = appendText(residencyActions, "button", `Unload ${modelId}`, "button secondary");
              unload.type = "button";
              unload.addEventListener("click", async () => {
                const confirmed = window.confirm(
                  `Unload ${modelId} from ${provider.provider}? This can affect other applications using the same runtime and does not delete the model.`,
                );
                if (!confirmed) return;
                unload.disabled = true;
                try {
                  const result = await api(
                    `/api/v1/providers/${encodeURIComponent(provider.provider)}/models/unload`,
                    { method: "POST", body: JSON.stringify({ model_id: modelId }) },
                  );
                  const refreshed = await api(
                    `/api/v1/providers/${encodeURIComponent(provider.provider)}/reports/resources`,
                  );
                  reportOutput.textContent = JSON.stringify({ unload: result, resources: refreshed }, null, 2);
                  residencyActions.replaceChildren();
                } catch (error) {
                  reportOutput.textContent = error.message;
                  unload.disabled = false;
                }
              });
            }
          }
        } catch (error) {
          reportOutput.textContent = error.message;
        } finally {
          button.disabled = !canOperate;
        }
      });
      reports.append(button);
    }
    card.append(reports, reportOutput, residencyActions);
    container.append(card);
  }
  if (canOperate) await refreshLocalResourceReports();
}

async function loadProviderConnections() {
  const data = await api("/api/v1/provider-connections/");
  const container = byId("providerConnections");
  container.replaceChildren();
  for (const connection of data.connections || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${connection.display_name} · ${connection.provider_name}`);
    appendText(item, "small", `${connection.protocol} · ${connection.state} · auth ${connection.authentication_configured ? "configured" : connection.authentication_required ? "missing" : "not required"}`);
    appendText(item, "small", connection.endpoint);
    appendText(item, "small", connection.executable ? "Matching adapter is configured" : "Saved settings do not enable execution");
    const actions = document.createElement("div");
    actions.className = "button-row";
    const edit = appendText(actions, "button", "Edit", "button secondary");
    edit.type = "button";
    edit.disabled = !canOperate;
    edit.addEventListener("click", () => {
      byId("providerConnectionName").value = connection.provider_name;
      byId("providerConnectionDisplay").value = connection.display_name;
      byId("providerConnectionProtocol").value = connection.protocol;
      byId("providerConnectionEndpoint").value = connection.endpoint;
      byId("providerConnectionAuthEnv").value = connection.authentication_env || "";
      byId("providerConnectionSettings").value = JSON.stringify(connection.settings || {}, null, 2);
      byId("providerConnectionStatus").textContent = "The environment variable name is shown for editing; its credential value remains in the backend process.";
      byId("providerConnectionForm").scrollIntoView({behavior: "smooth", block: "center"});
    });
    const refresh = appendText(actions, "button", "Refresh status", "button secondary");
    refresh.type = "button";
    refresh.disabled = !canOperate;
    refresh.addEventListener("click", async () => {
      refresh.disabled = true;
      try {
        const result = await api(`/api/v1/provider-connections/${encodeURIComponent(connection.provider_name)}/refresh`, {method: "POST"});
        byId("providerConnectionStatus").textContent = JSON.stringify(result, null, 2);
        await loadProviderConnections();
      } catch (error) {
        byId("providerConnectionStatus").textContent = error.message;
      } finally {
        refresh.disabled = !canOperate;
      }
    });
    const retire = appendText(actions, "button", "Retire", "button secondary");
    retire.type = "button";
    retire.disabled = !canOperate || !connection.active;
    retire.addEventListener("click", async () => {
      if (!window.confirm(`Retire saved connection ${connection.provider_name}?`)) return;
      try {
        const result = await api(`/api/v1/provider-connections/${encodeURIComponent(connection.provider_name)}`, {method: "DELETE"});
        byId("providerConnectionStatus").textContent = JSON.stringify(result, null, 2);
        await loadProviderConnections();
      } catch (error) {
        byId("providerConnectionStatus").textContent = error.message;
      }
    });
    item.append(actions);
    container.append(item);
  }
}

async function loadExtensions() {
  const data = await api("/api/v1/extensions/");
  const container = byId("extensionInventory");
  container.replaceChildren();
  for (const extension of data.extensions || []) {
    const card = document.createElement("article");
    card.className = "list-item";
    appendText(card, "strong", `${extension.extension_id} · ${extension.version} · ${extension.state}`);
    appendText(card, "small", `${extension.kind} / ${extension.provider_name || "no provider identity"} / ${extension.protocol}`);
    appendText(card, "small", `SHA-256 ${extension.package_sha256}`);
    appendText(card, "small", `Operations: ${(extension.operations || []).join(", ") || "none declared"}`);
    if (canOperate && ["pending", "trusted"].includes(extension.state)) {
      const action = extension.state === "pending" ? "trust" : "revoke";
      const button = appendText(card, "button", action === "trust" ? "Trust reviewed digest" : "Revoke trust", "button secondary");
      button.type = "button";
      button.addEventListener("click", async () => {
        if (!window.confirm(`${action === "trust" ? "Trust" : "Revoke"} ${extension.extension_id} digest ${extension.package_sha256}? No package will be downloaded.`)) return;
        button.disabled = true;
        try {
          await api(`/api/v1/extensions/${encodeURIComponent(extension.extension_id)}/${action}`, {
            method: "POST", body: JSON.stringify({package_sha256: extension.package_sha256}),
          });
          await loadExtensions();
        } catch (error) {
          byId("extensionStatus").textContent = error.message;
          button.disabled = !canOperate;
        }
      });
    }
    const history = appendText(card, "button", "Review audit history", "button secondary");
    history.type = "button";
    history.disabled = !apiKey;
    history.addEventListener("click", async () => {
      try {
        showResult("extensionStatus", await api(`/api/v1/extensions/${encodeURIComponent(extension.extension_id)}/history`));
      } catch (error) { byId("extensionStatus").textContent = error.message; }
    });
    container.append(card);
  }
}

async function refreshLocalResourceReports() {
  if (!canOperate || refreshingLocalResourceReports || !localResourceReportTargets.length) return;
  refreshingLocalResourceReports = true;
  lastLocalResourceReportAt = Date.now();
  const session = dashboardSession;
  try {
    await Promise.all(localResourceReportTargets.map(async ({ provider, output }) => {
      try {
        const report = await api(
          `/api/v1/providers/${encodeURIComponent(provider)}/reports/resources`,
        );
        if (session === dashboardSession && output.isConnected) {
          output.textContent = JSON.stringify(report, null, 2);
        }
      } catch (error) {
        if (session === dashboardSession && output.isConnected) output.textContent = error.message;
      }
    }));
  } finally {
    refreshingLocalResourceReports = false;
  }
}

async function loadModels() {
  const data = await api("/api/v1/models/?limit=1000");
  modelInventory = data.models || [];
  populateRegisteredModels();
  const taskModel = byId("taskModel");
  const selectedTaskModel = taskModel.value;
  taskModel.replaceChildren();
  const automatic = document.createElement("option");
  automatic.value = "";
  automatic.textContent = "Automatic recommendation";
  taskModel.append(automatic);
  for (const model of modelInventory) {
    const option = document.createElement("option");
    option.value = model.model_id;
    option.textContent = `${model.provider} · ${model.name || model.model_id} (${model.status})`;
    taskModel.append(option);
  }
  if (selectedTaskModel && modelInventory.some((model) => model.model_id === selectedTaskModel)) {
    taskModel.value = selectedTaskModel;
  }
  for (const selectorId of [
    "benchmarkModel",
    "proposalModel",
    "projectModel",
    "artifactPipelineModelOne",
    "artifactPipelineModelTwo",
    "workspaceRepairModel",
    "compareModelA",
    "compareModelB",
    "trendModel",
  ]) {
    populateModelSelector(selectorId, modelInventory);
  }
  for (const select of document.querySelectorAll('#pipelineStages select[id^="pipelineModel"]')) {
    populateModelSelector(select.id, modelInventory);
  }
  renderStageGraph();
  const providerFilter = byId("modelProviderFilter");
  const selectedProvider = providerFilter.value;
  providerFilter.replaceChildren();
  const allProviders = document.createElement("option");
  allProviders.value = "";
  allProviders.textContent = "All providers";
  providerFilter.append(allProviders);
  for (const provider of [...new Set(modelInventory.map((model) => model.provider))].sort()) {
    const option = document.createElement("option");
    option.value = provider;
    option.textContent = provider;
    providerFilter.append(option);
  }
  providerFilter.value = selectedProvider;
  renderModels();
  await loadModelSelectionPolicy();
  if (canOperate) await loadRetiredCustomModels();
}

async function loadRetiredCustomModels() {
  const container = byId("retiredCustomModels");
  if (!canOperate) {
    container.replaceChildren();
    return;
  }
  const response = await api("/api/v1/models/custom/retired");
  container.replaceChildren();
  for (const model of response.models || []) {
    const item = document.createElement("article");
    item.className = "list-card";
    appendText(item, "strong", model.name || model.model_id);
    appendText(item, "small", `${model.model_id} · Retired ${model.retired_at}`);
    const restore = appendText(item, "button", "Edit / reactivate", "button secondary");
    restore.type = "button";
    restore.disabled = !canOperate;
    restore.addEventListener("click", () => {
      byId("customModelId").value = model.model_id.replace(/^custom:/, "");
      byId("customModelName").value = model.name || "";
      byId("customModelEndpoint").value = model.api_endpoint || "";
      byId("customModelCapabilities").value = Object.entries(model.capabilities || {})
        .filter(([, enabled]) => enabled === true).map(([name]) => name).join(", ");
      byId("customModelInputs").value = (model.metadata?.input_formats || []).join(", ");
      byId("customModelOutputs").value = (model.metadata?.output_formats || []).join(", ");
      byId("customModelInputRate").value = model.cost_per_million_input_tokens ?? "";
      byId("customModelOutputRate").value = model.cost_per_million_output_tokens ?? "";
      byId("customProviderForm").scrollIntoView({behavior: "smooth", block: "center"});
      byId("customModelName").focus({preventScroll: true});
      byId("customProviderResult").textContent = "Review the saved connection, then register it to reactivate or update it.";
    });
    container.append(item);
  }
  if (!(response.models || []).length) appendText(container, "p", "No retired custom connections.", "muted");
}

async function loadModelSelectionPolicy() {
  const projectId = byId("selectionPolicyProjectScope").checked ? byId("workflowProject").value : "";
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  const response = await api("/api/v1/models/selection-policy" + query);
  const policy = response.policy || {};
  byId("modelSelectionMode").value = policy.selection_mode || "authorized_auto";
  byId("allowedProviderNames").value = (policy.allowed_provider_names || []).join("\n");
  byId("preferredModelIds").value = (policy.preferred_model_ids || []).join("\n");
  byId("pinnedModelIds").value = (policy.pinned_model_ids || []).join("\n");
  byId("excludedModelIds").value = (policy.excluded_model_ids || []).join("\n");
  byId("selectionLocalOnly").checked = Boolean(policy.local_only);
  const automaticOption = byId("taskModel").querySelector('option[value=""]');
  if (automaticOption) automaticOption.disabled = policy.selection_mode !== "authorized_auto";
  byId("modelSelectionPolicyStatus").textContent = [
    projectId ? `Scope: project ${projectId}` : "Scope: personal / global defaults",
    `Selection mode: ${policy.selection_mode || "authorized_auto"}`,
    `Allowed providers: ${(policy.allowed_provider_names || []).join(", ") || "any"}`,
    `Pinned model count: ${(policy.pinned_model_ids || []).length}`,
    `Excluded model count: ${(policy.excluded_model_ids || []).length}`,
    `Local only: ${policy.local_only ? "yes" : "no"}`,
  ].join("\n");
  const history = byId("modelSelectionPolicyHistory");
  history.replaceChildren();
  for (const event of response.history || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${event.action} by ${event.actor_role}`);
    appendText(item, "small", event.created_at || "time unavailable");
    appendText(item, "p", `${event.snapshot?.selection_mode || "unknown"}; local only: ${event.snapshot?.local_only ? "yes" : "no"}.`);
    history.append(item);
  }
}

async function loadWorkspaces() {
  const data = await api("/api/v1/workspaces/");
  const container = byId("workspaceList");
  container.replaceChildren();
  const workspaceSelect = byId("proposalWorkspace");
  const selectedWorkspace = workspaceSelect.value;
  const jobWorkspaceFilter = byId("agentJobWorkspaceFilter");
  const selectedJobFilter = jobWorkspaceFilter.value || "all";
  jobWorkspaceFilter.replaceChildren();
  for (const [value, label] of [["all", "All workflows"], ["unscoped", "General workflows"]]) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    jobWorkspaceFilter.append(option);
  }
  for (const workspace of data.workspaces || []) {
    const option = document.createElement("option");
    option.value = `workspace:${workspace.workspace_id}`;
    option.textContent = workspace.name;
    jobWorkspaceFilter.append(option);
  }
  jobWorkspaceFilter.value = [...jobWorkspaceFilter.options].some((item) => item.value === selectedJobFilter)
    ? selectedJobFilter : "all";
  workspaceSelect.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = data.workspaces?.length ? "Select a workspace" : "Create a workspace first";
  workspaceSelect.append(placeholder);
  for (const workspace of data.workspaces || []) {
    const option = document.createElement("option");
    option.value = workspace.workspace_id;
    option.textContent = workspace.name;
    workspaceSelect.append(option);
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", workspace.name);
    appendText(item, "small", `${workspace.status} · ${workspace.plan_count} plans · ${workspace.workspace_id}`);
    if (workspace.description) appendText(item, "p", workspace.description);
    container.append(item);
  }
  if (selectedWorkspace) workspaceSelect.value = selectedWorkspace;
  if (workspaceSelect.value) {
    await Promise.all([
      loadWorkspaceCheckpoints(), loadWorkspaceSessions(), loadWorkspaceDependencyEnvironments(),
      loadWorkspaceGit(), loadWorkspaceArtifacts(),
    ]);
  }
}

async function loadWorkspaceArtifacts() {
  const session = dashboardSession;
  const container = byId("workspaceArtifacts");
  updateFixtures([]);
  const workspaceId = byId("proposalWorkspace").value;
  container.replaceChildren();
  if (!canOperate) {
    appendText(container, "p", "Connect as an operator to inspect or download workspace artifacts.", "muted");
    return;
  }
  if (!workspaceId) {
    appendText(container, "p", "Select a workspace to inspect its artifacts.", "muted");
    return;
  }
  const data = await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/artifacts`);
  if (session !== dashboardSession || byId("proposalWorkspace").value !== workspaceId) return;
  updateFixtures(data.artifacts || []);
  for (const artifact of data.artifacts || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", artifact.format || artifact.artifact_id);
    appendText(item, "small", `${artifact.media_type} · ${artifact.byte_length} bytes · ${artifact.created_at}`);
    appendText(item, "small", `SHA-256 ${artifact.sha256}`);
    const download = appendText(item, "button", "Download artifact", "button secondary");
    download.type = "button";
    download.addEventListener("click", async () => {
      download.disabled = true;
      let objectUrl = null;
      try {
        const response = await fetch(
          `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/artifacts/${encodeURIComponent(artifact.artifact_id)}`,
          {
            headers: { Authorization: `Bearer ${apiKey}` },
            cache: "no-store",
            credentials: "omit",
          },
        );
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.detail || `Artifact download failed (${response.status}).`);
        }
        objectUrl = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = objectUrl;
        link.download = `${artifact.artifact_id.replace(/[^a-z0-9_-]/gi, "_")}.artifact`;
        document.body.append(link);
        link.click();
        link.remove();
      } catch (error) {
        byId("artifactPipelineStatus").textContent = error.message;
      } finally {
        if (objectUrl) URL.revokeObjectURL(objectUrl);
        download.disabled = !canOperate;
      }
    });
    container.append(item);
  }
  if (!(data.artifacts || []).length) appendText(container, "p", "No stored artifacts yet.", "muted");
}

async function reviewWorkspaceProposal(workspaceId, proposalId) {
  const session = dashboardSession;
  const proposal = await api(
    `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/proposals/${encodeURIComponent(proposalId)}`,
  );
  if (session !== dashboardSession) return;
  pendingProposal = proposal.status === "proposed" ? { workspaceId, proposalId } : null;
  byId("applyProposalButton").disabled = !canOperate || !pendingProposal;
  showResult("proposalDiff", `${proposal.path} / ${proposal.status}\n\n${proposal.diff || proposal.content}`);
}

async function loadWorkspaceProposals() {
  const workspaceId = byId("proposalWorkspace").value;
  const session = dashboardSession;
  if (!workspaceId) return;
  const data = await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/proposals`);
  if (session !== dashboardSession || workspaceId !== byId("proposalWorkspace").value) return;
  const container = byId("workspaceProposals");
  container.replaceChildren();
  for (const proposal of data.proposals) {
    const button = appendText(
      container, "button", `${proposal.path} / ${proposal.status}`, "button secondary",
    );
    button.type = "button";
    button.addEventListener("click", () => (
      reviewWorkspaceProposal(workspaceId, proposal.proposal_id)
        .catch((error) => {
          if (session === dashboardSession) showResult("proposalDiff", error.message);
        })
    ));
  }
}

async function loadWorkspaceCheckpoints() {
  const workspaceId = byId("proposalWorkspace").value;
  const session = dashboardSession;
  const container = byId("workspaceCheckpoints");
  container.replaceChildren();
  if (!workspaceId) return;
  const data = await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/checkpoints`);
  if (session !== dashboardSession || workspaceId !== byId("proposalWorkspace").value) return;
  if (!data.checkpoints.length) {
    appendText(container, "p", "No checkpoints saved for this workspace.", "muted");
    return;
  }
  for (const checkpoint of data.checkpoints) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", checkpoint.label);
    appendText(item, "small", `${checkpoint.file_count} files · ${checkpoint.created_at}`);
    if (canOperate) {
      const restore = appendText(item, "button", "Propose checkpoint restore", "button secondary");
      restore.type = "button";
      restore.addEventListener("click", async () => {
        restore.disabled = true;
        try {
          const result = await api(
            `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/checkpoints/${encodeURIComponent(checkpoint.checkpoint_id)}/restore-proposals`,
            { method: "POST" },
          );
          if (session === dashboardSession) {
            showResult("workspaceTestResult", result);
            await loadWorkspaceProposals();
          }
        } catch (error) {
          if (session === dashboardSession) showResult("workspaceTestResult", error.message);
        } finally {
          restore.disabled = false;
        }
      });
    }
    container.append(item);
  }
}

async function loadWorkspaceGit() {
  const workspaceId = byId("proposalWorkspace").value;
  const session = dashboardSession;
  const container = byId("workspaceGitHistory");
  container.replaceChildren();
  if (!workspaceId || !canOperate) return;
  const [status, history] = await Promise.all([
    api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/git`),
    api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/git/history?limit=20`),
  ]);
  if (session !== dashboardSession || workspaceId !== byId("proposalWorkspace").value) return;
  showResult("workspaceGitStatus", status);
  byId("workspaceGitInitButton").disabled = status.initialized;
  for (const commit of history.items || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", commit.message);
    appendText(item, "small", `${commit.short_commit} · ${commit.created_at}`);
    const rollback = appendText(item, "button", "Create revert commit", "button secondary");
    rollback.type = "button";
    rollback.addEventListener("click", async () => {
      if (!window.confirm(`Create a local revert commit for ${commit.short_commit}? The workspace must be clean.`)) return;
      rollback.disabled = true;
      try {
        const result = await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/git/rollback`,
          { method: "POST", body: JSON.stringify({ commit: commit.commit }) });
        showResult("workspaceGitStatus", { rollback: result });
        await loadWorkspaceGit();
      } catch (error) {
        if (session === dashboardSession) showResult("workspaceGitStatus", error.message);
      } finally {
        rollback.disabled = false;
      }
    });
    container.append(item);
  }
}

async function loadWorkspaceSessions() {
  const workspaceId = byId("proposalWorkspace").value;
  const session = dashboardSession;
  const container = byId("developmentSessions");
  container.replaceChildren();
  if (!workspaceId) return;
  const data = await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sessions?limit=20`);
  if (session !== dashboardSession || workspaceId !== byId("proposalWorkspace").value) return;
  if (!data.sessions.length) {
    appendText(container, "p", "No development sessions saved for this workspace.", "muted");
    return;
  }
  for (const developmentSession of data.sessions) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${developmentSession.status}: ${developmentSession.objective}`);
    const budgetTask = developmentSession.tasks.find((task) => task.execution?.budgets);
    const budgets = budgetTask?.execution?.budgets;
    if (budgets) {
      const usage = developmentSession.tasks.reduce((total, task) => {
        const counts = task.result?.usage || {};
        return total + (counts.total_tokens ?? counts.estimated_tokens_reserved ?? 0);
      }, 0);
      const cap = budgets.project_token_limit ?? "unlimited";
      appendText(item, "small", `Local-only budget: ${usage}/${cap} project tokens · ${budgets.execution_timeout_seconds}s task deadline · max ${Math.max(...developmentSession.tasks.map((task) => task.max_attempts || 0))} attempts`);
    }
    appendText(item, "small", `${developmentSession.session_id} · ${developmentSession.updated_at}`);
    for (const requirement of developmentSession.requirement_validation || []) {
      appendText(item, "p", `${requirement.requirement_id} / ${requirement.status}: ${requirement.text}`);
      const linkedIds = new Set(requirement.task_ids || []);
      for (const candidate of developmentSession.tasks) {
        const result = candidate.result || {};
        const lastAttempt = result.attempts?.at(-1);
        const hasPassingTest = (result.status === "already_passing" && result.initial_test?.status === "passed")
          || lastAttempt?.status === "passed";
        if (canOperate && candidate.status === "completed" && hasPassingTest && !linkedIds.has(candidate.task_id)) {
          const linkTask = appendText(
            item,
            "button",
            `Link ${candidate.task_id} as evidence for ${requirement.requirement_id}`,
            "button secondary",
          );
          linkTask.type = "button";
          linkTask.addEventListener("click", async () => {
            linkTask.disabled = true;
            try {
              const validated = await api(
                `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sessions/${encodeURIComponent(developmentSession.session_id)}/requirements/${encodeURIComponent(requirement.requirement_id)}/link-task/${encodeURIComponent(candidate.task_id)}`,
                { method: "POST" },
              );
              showResult("workspaceTestResult", { requirement_validation: validated.requirement_validation });
              await loadWorkspaceSessions();
            } catch (error) {
              if (session === dashboardSession) showResult("workspaceTestResult", error.message);
            } finally {
              linkTask.disabled = false;
            }
          });
        }
      }
    }
    for (const task of developmentSession.tasks) {
      const dependencyText = task.depends_on.length ? ` · depends on ${task.depends_on.join(", ")}` : "";
      const tokenUsage = task.result?.usage;
      const tokenText = tokenUsage?.total_tokens != null ? ` · ${tokenUsage.total_tokens} tokens` : "";
      const resourceText = task.execution?.budgets?.task_token_limit ? ` · task cap ${task.execution.budgets.task_token_limit}` : "";
      appendText(item, "p", `${task.status}: ${task.title} [${task.task_type || "debug_repair"} / ${task.agent_role || "developer"}]${dependencyText}${tokenText}${resourceText}`);
      if (task.error) appendText(item, "small", task.error, "muted");
      if (canOperate && task.status === "review_required") {
        const review = appendText(item, "button", "Complete task after applying proposals", "button secondary");
        review.type = "button";
        review.addEventListener("click", async () => {
          review.disabled = true;
          try {
            const completed = await api(
              `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sessions/${encodeURIComponent(developmentSession.session_id)}/tasks/${encodeURIComponent(task.task_id)}/complete-review`,
              { method: "POST" },
            );
            showResult("workspaceTestResult", { reviewed_development_session: completed });
            await Promise.all([loadWorkspaceSessions(), loadWorkspaceProposals()]);
          } catch (error) {
            if (session === dashboardSession) showResult("workspaceTestResult", error.message);
          } finally {
            review.disabled = false;
          }
        });
      }
      const dependenciesComplete = task.depends_on.every((dependency) => (
        developmentSession.tasks.find((candidate) => candidate.task_id === dependency)?.status === "completed"
      ));
      if (
        canOperate && developmentSession.status === "active" && dependenciesComplete
        && (task.task_type || "debug_repair") === "debug_repair"
        && ["pending", "failed", "interrupted"].includes(task.status)
      ) {
        const queue = appendText(item, "button", "Queue isolated repair for task", "button secondary");
        queue.type = "button";
        queue.addEventListener("click", async () => {
          const paths = byId("workspaceTestPaths").value.split(/\r?\n/).map((path) => path.trim()).filter(Boolean);
          const sourcePath = byId("workspaceRepairPath").value.trim();
          const model = byId("workspaceRepairModel").selectedOptions[0];
          if (!sourcePath || !paths.includes(sourcePath) || !model?.value) {
            showResult("workspaceTestResult", "Select a source path, test files and repair model first.");
            return;
          }
          const additionalPaths = byId("workspaceRepairPaths").value
            .split(/\r?\n/).map((path) => path.trim()).filter(Boolean);
          const body = {
            paths,
            path: sourcePath,
            provider: model.dataset.provider,
            model: model.value,
          };
          const environment = byId("workspaceDependencyEnvironment").selectedOptions[0];
          if (environment?.dataset.status === "ready") body.dependency_environment_id = environment.value;
          if (additionalPaths.length) body.paths_to_repair = [...new Set([sourcePath, ...additionalPaths])];
          queue.disabled = true;
          try {
            const queued = await api(
              `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sessions/${encodeURIComponent(developmentSession.session_id)}/tasks/${encodeURIComponent(task.task_id)}/repair-jobs`,
              { method: "POST", body: JSON.stringify(body) },
            );
            showResult("workspaceTestResult", { queued_session_job: queued });
            await Promise.all([loadWorkspaceSessions(), loadAgentJobs()]);
          } catch (error) {
            if (session === dashboardSession) showResult("workspaceTestResult", error.message);
          } finally {
            queue.disabled = false;
          }
        });
      }
    }
    if (
      canOperate && developmentSession.status === "active"
      && developmentSession.tasks.some((task) => ["pending", "failed", "interrupted", "blocked"].includes(task.status))
      && (
        developmentSession.tasks.some((task) => !task.execution)
        || developmentSession.tasks.some((task) => task.status === "blocked" && task.attempts < 3)
      )
    ) {
      const autoRun = appendText(item, "button", "Start or resume local lifecycle scheduling", "button secondary");
      autoRun.type = "button";
      autoRun.addEventListener("click", async () => {
        const testPaths = byId("workspaceTestPaths").value.split(/\r?\n/).map((path) => path.trim()).filter(Boolean);
        const sourcePaths = [
          byId("workspaceRepairPath").value.trim(),
          ...byId("workspaceRepairPaths").value.split(/\r?\n/).map((path) => path.trim()).filter(Boolean),
        ].filter(Boolean);
        const projectLimit = byId("developmentProjectTokenLimit").value;
        const taskLimit = byId("developmentTaskTokenLimit").value;
        const body = {
          test_paths: testPaths,
          source_paths: [...new Set(sourcePaths)],
          max_attempts: 3,
          budgets: {
            project_token_limit: projectLimit ? Number(projectLimit) : null,
            task_token_limit: taskLimit ? Number(taskLimit) : null,
            execution_timeout_seconds: Number(byId("developmentExecutionTimeout").value || 900),
            max_spend_usd: 0,
            provider_policy: "local_only",
          },
        };
        const environment = byId("workspaceDependencyEnvironment").selectedOptions[0];
        if (environment?.dataset.status === "ready") body.dependency_environment_id = environment.value;
        autoRun.disabled = true;
        try {
          const configured = await api(
            `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sessions/${encodeURIComponent(developmentSession.session_id)}/auto-run`,
            { method: "POST", body: JSON.stringify(body) },
          );
          showResult("workspaceTestResult", { automatic_scheduling: configured.status });
          await loadWorkspaceSessions();
        } catch (error) {
          if (session === dashboardSession) showResult("workspaceTestResult", error.message);
        } finally {
          autoRun.disabled = false;
        }
      });
    }
    if (canOperate && developmentSession.status === "completed") {
      const reportButton = appendText(item, "button", "Generate delivery report proposal", "button secondary");
      reportButton.type = "button";
      reportButton.addEventListener("click", async () => {
        reportButton.disabled = true;
        try {
          const report = await api(
            `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sessions/${encodeURIComponent(developmentSession.session_id)}/delivery-report`,
            { method: "POST" },
          );
          showResult("workspaceTestResult", { delivery_report_proposal: report.proposal });
          await loadWorkspaceProposals();
        } catch (error) {
          if (session === dashboardSession) showResult("workspaceTestResult", error.message);
        } finally {
          reportButton.disabled = false;
        }
      });
    }
    if (developmentSession.logs.length) {
      const log = document.createElement("details");
      appendText(log, "summary", "Recent development log");
      for (const entry of developmentSession.logs.slice(-20)) {
        appendText(log, "p", `${entry.at} · ${entry.message}`, "muted");
      }
      item.append(log);
    }
    if (canOperate) {
      const context = document.createElement("textarea");
      context.rows = 2;
      context.maxLength = 4000;
      context.placeholder = "Save a concise project handover or architecture summary (up to 4,000 characters).";
      const lastSummary = [...developmentSession.logs].reverse().find((entry) => entry.event === "context_summary_saved");
      if (lastSummary) context.value = lastSummary.message;
      item.append(context);
      const saveContext = appendText(item, "button", "Save handover summary", "button secondary");
      saveContext.type = "button";
      saveContext.addEventListener("click", async () => {
        saveContext.disabled = true;
        try {
          await api(
            `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sessions/${encodeURIComponent(developmentSession.session_id)}/context`,
            { method: "POST", body: JSON.stringify({ summary: context.value }) },
          );
          await loadWorkspaceSessions();
        } catch (error) {
          if (session === dashboardSession) showResult("workspaceTestResult", error.message);
        } finally {
          saveContext.disabled = false;
        }
      });
    }
    const runningTask = developmentSession.tasks.some((task) => task.status === "running");
    if (runningTask) appendText(item, "p", "A task is running; pause or cancel after it finishes.", "muted");
    if (canOperate && !runningTask && ["active", "paused", "interrupted", "validation_required"].includes(developmentSession.status)) {
      const controls = document.createElement("div");
      controls.className = "inline-controls";
      if (developmentSession.status === "active") {
        const pause = appendText(controls, "button", "Pause", "button secondary");
        pause.type = "button";
        pause.addEventListener("click", () => updateDevelopmentSession(workspaceId, developmentSession.session_id, "pause"));
      } else if (developmentSession.status !== "validation_required") {
        const resume = appendText(controls, "button", "Resume", "button secondary");
        resume.type = "button";
        resume.addEventListener("click", () => updateDevelopmentSession(workspaceId, developmentSession.session_id, "resume"));
      }
      const cancel = appendText(controls, "button", "Cancel session", "button secondary");
      cancel.type = "button";
      cancel.addEventListener("click", () => updateDevelopmentSession(workspaceId, developmentSession.session_id, "cancel"));
      item.append(controls);
    }
    container.append(item);
  }
}

async function loadWorkspaceDependencyEnvironments() {
  const workspaceId = byId("proposalWorkspace").value;
  const select = byId("workspaceDependencyEnvironment");
  const list = byId("workspaceDependencyEnvironments");
  select.replaceChildren();
  list.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "Use preinstalled packages only";
  select.append(placeholder);
  if (!workspaceId) return;
  const data = await api(
    `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/dependencies/environments?limit=20`,
  );
  for (const environment of data.environments || []) {
    const option = document.createElement("option");
    option.value = environment.environment_id;
    option.dataset.status = environment.status;
    option.textContent = `${environment.status} · ${environment.environment_id.slice(0, 8)}`;
    select.append(option);
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${environment.status}: ${environment.environment_id}`);
    appendText(item, "small", `${environment.source} · ${environment.dependencies.length} direct packages`);
    if (environment.lock?.length) {
      appendText(item, "p", `Locked packages: ${environment.lock.length} · SHA-256 ${environment.lock_sha256}`);
    }
    if (environment.error) appendText(item, "p", environment.error);
    list.append(item);
  }
}

async function updateDevelopmentSession(workspaceId, sessionId, action) {
  try {
    await api(
      `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sessions/${encodeURIComponent(sessionId)}/${action}`,
      { method: "POST" },
    );
    await loadWorkspaceSessions();
  } catch (error) {
    showResult("workspaceTestResult", error.message);
  }
}

async function loadWorkspacePlans() {
  const workspaceId = byId("proposalWorkspace").value;
  const container = byId("workspacePlans");
  container.replaceChildren();
  if (!workspaceId) {
    appendText(container, "p", "Select a workspace first.", "muted");
    return;
  }
  const workspace = await api(
    `/api/v1/workspaces/${encodeURIComponent(workspaceId)}`,
  );
  const plans = (workspace.plans || []).slice(0, 5);
  if (!plans.length) {
    appendText(container, "p", "This workspace has no saved plans.", "muted");
    return;
  }
  for (const summary of plans) {
    const plan = await api(
      `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/plans/${encodeURIComponent(summary.plan_id)}`,
    );
    const details = document.createElement("details");
    details.className = "list-item";
    const heading = document.createElement("summary");
    heading.textContent = `${summary.created_at} · ${summary.path}`;
    details.append(heading);
    const contents = document.createElement("pre");
    contents.className = "result-box";
    contents.textContent = plan.contents;
    details.append(contents);
    container.append(details);
  }
}

async function loadCollaborations(append = false) {
  const pageSize = 10;
  const offset = append ? collaborationOffset : 0;
  const data = await api(
    `/api/v1/agents/collaborations?limit=${pageSize}&offset=${offset}`,
  );
  const container = byId("collaborationHistory");
  if (!append) container.replaceChildren();
  for (const run of data.collaborations || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${run.status} · ${run.agent_count} specialists`);
    appendText(item, "small", `${run.run_id} · ${run.started_at}`);
    appendText(item, "p", run.task);
    const details = document.createElement("details");
    details.className = "run-details";
    appendText(details, "summary", "View agent results and synthesis");
    for (const result of run.results || []) {
      const resultPanel = document.createElement("section");
      resultPanel.className = "run-result";
      const state = result.success ? "completed" : "failed";
      appendText(
        resultPanel,
        "strong",
        `${result.role || "Agent"} / ${state} / ${result.provider || "unknown"}/${result.model || "unknown"}`,
      );
      if (result.delegated_task) {
        appendText(resultPanel, "p", `Assigned task: ${result.delegated_task}`);
      }
      if (result.delegation_status) {
        appendText(resultPanel, "p", `Delegation: ${result.delegation_status}`);
      }
      if (result.error) appendText(resultPanel, "p", `Error: ${result.error}`);
      if (result.response) {
        const response = document.createElement("pre");
        response.className = "result-box";
        response.textContent = result.response.slice(0, 10_000);
        if (result.response.length > 10_000) {
          response.textContent += "\nresponse truncated in dashboard";
        }
        resultPanel.append(response);
      }
      details.append(resultPanel);
    }
    if (run.synthesis) {
      const synthesisPanel = document.createElement("section");
      synthesisPanel.className = "run-result";
      appendText(
        synthesisPanel,
        "strong",
        `Synthesis / ${run.synthesis.success ? "completed" : "failed"}`,
      );
      if (run.synthesis.error) {
        appendText(synthesisPanel, "p", `Error: ${run.synthesis.error}`);
      }
      if (run.synthesis.response) {
        const response = document.createElement("pre");
        response.className = "result-box";
        response.textContent = run.synthesis.response.slice(0, 10_000);
        if (run.synthesis.response.length > 10_000) {
          response.textContent += "\nresponse truncated in dashboard";
        }
        synthesisPanel.append(response);
      }
      details.append(synthesisPanel);
    }
    item.append(details);
    container.append(item);
  }
  collaborationOffset = offset + (data.collaborations || []).length;
  byId("collaborationOlderButton").disabled =
    (data.collaborations || []).length < pageSize;
}

async function loadBenchmarks() {
  const data = await api("/api/v1/benchmarks/?limit=10");
  const container = byId("benchmarkHistory");
  container.replaceChildren();
  for (const run of data.benchmarks || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${run.score_percent ?? "Unscored"}% · ${run.model_id}`);
    appendText(item, "small", `${run.provider} · ${run.completed_at} · ${run.passed_tests}/${run.total_tests} passed`);
    container.append(item);
  }
}

let benchmarkCatalog = new Map();
let workspaceFixtures = new Map();
const speechFormats = ["audio/wav", "audio/flac", "audio/mpeg", "audio/ogg"];
const videoFormats = ["video/mp4", "video/webm"];
const fixtureFormats = ["image/png", "image/jpeg", "image/webp", ...speechFormats, "audio/mp4", "audio/webm"];

function contentKind(format) {
  if (format === "text/markdown") return "document";
  if (format === "text/x-source") return "code";
  if (format === "application/vnd.nads.vector+json") return "embedding";
  return format === "application/json" ? "structured_data" : format.split("/")[0];
}

function currentFixture(id) {
  const entry = workspaceFixtures.get(byId(id).value);
  if (!entry || entry.workspace_id !== byId("proposalWorkspace").value) return null;
  const {artifact_id, sha256, byte_length, media_type, format} = entry;
  return {artifact_id, sha256, byte_length, media_type, format};
}

function updateFixtures(rows) {
  workspaceFixtures = new Map(rows.map(row => [row.artifact_id, row]));
  const select = byId("pipelineFixture");
  select.replaceChildren(new Option("Use the text below", ""));
  for (const row of rows) {
    if (["text/plain", "application/json", ...fixtureFormats].includes(row.format)) {
      select.add(new Option(row.format + " / " + row.artifact_id, row.artifact_id));
    }
  }
  byId("artifactPipelineInput").disabled = false;
  byId("artifactPipelineDataConsent").checked = false;
  updateBenchmarkScope();
}

function updateBenchmarkScope() {
  const definition = benchmarkCatalog.get(byId("benchmarkCategory").value);
  const operation = definition?.operation;
  byId("benchmarkMedia").hidden = !operation;
  byId("benchmarkBudgetScope").disabled = !!operation;
  byId("benchmarkConsent").checked = false;
  const select = byId("benchmarkFixture");
  select.replaceChildren(new Option("Choose a stored file", ""));
  const kind = operation === "image_input" ? "image" : operation === "audio_transcription" ? "audio" : null;
  byId("benchmarkFixtureLabel").hidden = !kind;
  if (!operation) return;
  for (const row of workspaceFixtures.values()) {
    if (contentKind(row.format) === kind) select.add(new Option(row.format + " / " + row.artifact_id, row.artifact_id));
  }
  byId("benchmarkMediaScope").textContent = [operation, definition.prompts.length + " calls",
    byId("proposalWorkspace").selectedOptions[0]?.textContent || "Select a workspace below",
    definition.prompts.map(test => test.prompt).join(" / ")].join(" / ");
}

function updateDefinition() {
  const operation = byId("definitionOperation").value;
  const speech = operation === "speech_generation";
  const binary = speech || operation === "video_generation";
  byId("definitionVoiceLabel").hidden = !speech;
  byId("definitionVoice").required = speech;
  const formats = speech ? speechFormats : binary ? videoFormats : ["text/plain"];
  byId("definitionOutput").replaceChildren(...formats.map(value => new Option(value, value)));
  const choices = [binary ? ["media_contract", "Maximum output bytes"] : ["rubric", "Expected phrase"],
    ["latency_slo", "Maximum milliseconds"], ["token_budget", "Maximum input tokens"], ["cost_ceiling", "Maximum USD"]];
  byId("definitionMetric").replaceChildren(...choices.map(([id, label]) => new Option(label, id)));
}

byId("definitionOperation").addEventListener("change", updateDefinition);
byId("benchmarkCategory").addEventListener("change", updateBenchmarkScope);
byId("benchmarkModel").addEventListener("change", updateBenchmarkScope);
byId("benchmarkFixture").addEventListener("change", () => { byId("benchmarkConsent").checked = false; });
updateDefinition();

byId("benchmarkDefinitionForm").addEventListener("submit", async event => {
  event.preventDefault();
  if (!canOperate) return;
  const id = byId("definitionId").value;
  if (benchmarkCatalog.has(id) && !window.confirm("Replace the shared definition for " + id + "?")) return;
  const method = byId("definitionMetric").value;
  const operation = byId("definitionOperation").value;
  const raw = byId("definitionLimit").value.trim();
  const test = {prompt: byId("definitionPrompt").value, evaluation_method: method};
  if (method === "rubric") test.rubric = [{any_of: [raw]}];
  else test[({media_contract: "max_bytes", latency_slo: "maximum_execution_time_ms",
    token_budget: "maximum_input_tokens", cost_ceiling: "maximum_cost"})[method]] = Number(raw);
  const body = {name: byId("definitionName").value, capability: byId("definitionCapability").value, prompts: [test]};
  if (operation) Object.assign(body, {operation, output_format: byId("definitionOutput").value});
  if (operation === "speech_generation") body.voice = byId("definitionVoice").value;
  try {
    await api("/api/v1/benchmarks/definitions/" + encodeURIComponent(id), {method: "PUT", body: JSON.stringify(body)});
    await loadBenchmarkDefinitions();
    byId("benchmarkCategory").value = id;
    updateBenchmarkScope();
    showResult("benchmarkResult", "Saved " + id);
  } catch (error) { showResult("benchmarkResult", error.message); }
});

byId("uploadMediaForm").addEventListener("submit", async event => {
  event.preventDefault();
  const session = dashboardSession;
  const workspaceId = byId("proposalWorkspace").value;
  if (!canOperate || !workspaceId) return;
  try {
    const encoded = await encodeFileBase64(byId("uploadMedia").files[0], 5000000, fixtureFormats);
    if (session !== dashboardSession || workspaceId !== byId("proposalWorkspace").value) return;
    await api("/api/v1/workspaces/" + encodeURIComponent(workspaceId) + "/artifacts", {
      method: "POST", body: JSON.stringify({format: encoded.mimeType, media_type: encoded.mimeType, content_base64: encoded.data}),
    });
    await loadWorkspaceArtifacts();
  } catch (error) { showResult("artifactPipelineStatus", error.message); }
});

async function loadBenchmarkDefinitions() {
  const data = await api("/api/v1/benchmarks/definitions");
  const definitions = data.custom || {};
  benchmarkCatalog = new Map(Object.entries(definitions));
  const categories = [
    ...(data.built_in_categories || []).map((category) => [category, category]),
    ...Object.entries(definitions).map(([category, definition]) => [
      category,
      `${definition.name || category} (${category})`,
    ]),
  ];
  for (const id of ["benchmarkCategory", "benchmarkCompareCategory", "trendCategory"]) {
    const select = byId(id);
    const previous = select.value;
    const includeAll = id !== "trendCategory";
    select.replaceChildren();
    if (includeAll) {
      const all = document.createElement("option");
      all.value = "all";
      all.textContent = id === "benchmarkCategory" ? "All text categories" : "All categories";
      select.append(all);
    }
    for (const [category, label] of categories) {
      const option = document.createElement("option");
      option.value = category;
      option.textContent = label;
      select.append(option);
    }
    if ([...select.options].some((option) => option.value === previous)) {
      select.value = previous;
    }
  }
  updateBenchmarkScope();
}

async function loadAlerts(append = false) {
  const pageSize = 10;
  const offset = append ? alertOffset : 0;
  const data = await api(`/api/v1/alerts/?limit=${pageSize}&offset=${offset}`);
  const container = byId("alertHistory");
  if (!append) container.replaceChildren();
  for (const alert of data.alerts || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${alert.importance} Â· ${alert.title}`);
    appendText(item, "small", `${alert.status} Â· ${alert.provider}/${alert.model_id} Â· ${alert.created_at}`);
    appendText(item, "p", alert.message);
    if (canOperate && alert.status !== "acknowledged") {
      const button = appendText(item, "button", "Acknowledge alert", "button secondary");
      button.type = "button";
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          await api(`/api/v1/alerts/${alert.id}/status?status=acknowledged`, {
            method: "PATCH",
          });
          await loadAlerts();
        } catch (error) {
          button.disabled = false;
          appendText(item, "p", error.message, "status-line");
        }
      });
    }
    container.append(item);
  }
  alertOffset = offset + (data.alerts || []).length;
  byId("alertOlderButton").disabled = (data.alerts || []).length < pageSize;
}

async function loadChangeHistory(append = false) {
  const pageSize = 10;
  const offset = append ? changeOffset : 0;
  const data = await api(`/api/v1/change-history/?limit=${pageSize}&offset=${offset}`);
  const container = byId("changeHistory");
  if (!append) container.replaceChildren();
  for (const event of data.events || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${event.importance} Â· ${event.change_type} Â· ${event.model_id}`);
    appendText(item, "small", `${event.provider} Â· ${event.created_at}`);
    appendText(item, "p", event.description || event.reason || "No change description provided.");
    container.append(item);
  }
  changeOffset = offset + (data.events || []).length;
  byId("changeOlderButton").disabled = (data.events || []).length < pageSize;
}

async function loadExecutions(append = false) {
  const pageSize = 10;
  const offset = append ? executionOffset : 0;
  const data = await api(`/api/v1/executions/?limit=${pageSize}&offset=${offset}`);
  const container = byId("executionHistory");
  if (!append) container.replaceChildren();
  for (const execution of data.executions || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(
      item,
      "strong",
      `${execution.success ? "Succeeded" : "Failed"} / ${execution.provider}/${execution.model_id}`,
    );
    appendText(item, "small", `${execution.created_at} / ${execution.execution_time_ms ?? "unknown"} ms`);
    if (execution.error) appendText(item, "p", `Error: ${execution.error}`);
    const details = document.createElement("details");
    details.className = "run-details";
    appendText(details, "summary", "View prompt and response");
    const prompt = document.createElement("pre");
    prompt.className = "result-box";
    prompt.textContent = (execution.prompt || "").slice(0, 5000);
    if ((execution.prompt || "").length > 5000) prompt.textContent += "\nprompt truncated in dashboard";
    appendText(details, "strong", "Prompt");
    details.append(prompt);
    const response = document.createElement("pre");
    response.className = "result-box";
    response.textContent = (execution.response || "").slice(0, 10_000);
    if ((execution.response || "").length > 10_000) response.textContent += "\nresponse truncated in dashboard";
    appendText(details, "strong", "Response");
    details.append(response);
    item.append(details);
    container.append(item);
  }
  executionOffset = offset + (data.executions || []).length;
  byId("executionOlderButton").disabled = (data.executions || []).length < pageSize;
}

async function loadExecutionCostSummary() {
  const data = await api("/api/v1/executions/cost-summary?limit=10000");
  const money = (value) => new Intl.NumberFormat(undefined, {
    style: "currency", currency: data.currency || "USD", maximumFractionDigits: 6,
  }).format(value || 0);
  const totals = data.totals || {};
  const counts = data.counts || {};
  const usage = data.token_usage || {};
  const tokenTotal = (key, unknownKey) => `${usage[key] || 0} (${usage[unknownKey] || 0} execution(s) unreported)`;
  byId("executionCostSummary").textContent = [
    `Provider reported: ${money(totals.provider_reported)} (${counts.provider_reported || 0})`,
    `Rate estimate: ${money(totals.pricing_estimate)} (${counts.pricing_estimate || 0})`,
    `Local provider API fees: ${money(totals.known_local_api_fee)} (${counts.known_local_api_fee || 0})`,
    `Unknown cost: ${counts.unknown || 0} execution(s)`,
    `Input tokens: ${tokenTotal("input_tokens", "input_token_unknown")}`,
    `Output tokens: ${tokenTotal("output_tokens", "output_token_unknown")}`,
    `Total tokens: ${tokenTotal("total_tokens", "total_token_unknown")}`,
    data.truncated ? `Showing ${data.recorded_rows} of ${data.total_matching_rows} matching accounting records.` : "All matching accounting records included.",
  ].join("\n");
}

let workflowProjects = new Map();

async function loadProjects(selected = byId("workflowProject").value) {
  const session = dashboardSession;
  const data = await api("/api/v1/financial/projects");
  if (session !== dashboardSession) return;
  workflowProjects = new Map(data.projects.map(item => [item.project_id, item]));
  const select = byId("workflowProject");
  select.replaceChildren(new Option("No project selected", ""),
    ...data.projects.map(item => new Option(item.name, item.project_id)));
  if (workflowProjects.has(selected)) select.value = selected;
  renderProject();
}

function renderProject() {
  const id = byId("workflowProject").value;
  const row = workflowProjects.get(id);
  byId("projectSave").textContent = row ? "Save project" : "Create project";
  byId("projectName").value = row?.name || "";
  byId("projectObjective").value = row?.objective || "";
  byId("projectLocal").checked = row?.policy.local_only ?? true;
  byId("projectPause").checked = row?.policy.paused ?? false;
  byId("projectProviders").value = (row?.policy.allowed_providers || []).join("\n");
  byId("projectExcluded").value = (row?.policy.excluded_models || []).join("\n");
  byId("projectSummary").textContent = row
    ? [id, row.policy.paused ? "Paused" : "Active", row.policy.local_only ? "Local only" : "External calls require approval", row.objective].join(" / ")
    : "Select a project to scope objectives, model teams and text benchmarks. Workspace workflows use their own scope.";
  for (const field of ["taskBudgetScope", "collaborationBudgetScope", "benchmarkBudgetScope"]) {
    byId(field).value = id;
    byId(field).readOnly = !!id;
  }
  byId("projectJobFilter").disabled = !id;
  if (!id) byId("projectJobFilter").checked = false;
  if (row) {
    byId("taskInput").value = row.objective.slice(0, 10000);
    byId("collaborationTask").value = row.objective;
    byId("budgetScopeType").value = "project";
    byId("budgetScopeId").value = id;
  }
}

byId("workflowProject").addEventListener("change", () => {
  renderProject();
  if (!byId("workflowProject").value) byId("selectionPolicyProjectScope").checked = false;
  loadModelSelectionPolicy().catch(error => showResult("projectStatus", error.message));
  loadAgentJobs().catch(error => showResult("projectStatus", error.message));
});
byId("selectionPolicyProjectScope").addEventListener("change", () => {
  if (byId("selectionPolicyProjectScope").checked && !byId("workflowProject").value) {
    byId("selectionPolicyProjectScope").checked = false;
    showResult("modelSelectionPolicyStatus", "Select an owned project before editing a project policy.");
    return;
  }
  loadModelSelectionPolicy().catch(error => showResult("modelSelectionPolicyStatus", error.message));
});
byId("projectJobFilter").addEventListener("change", () => loadAgentJobs().catch(error => showResult("projectStatus", error.message)));
byId("projectForm").addEventListener("submit", async event => {
  event.preventDefault();
  if (!canOperate) return;
  const id = byId("workflowProject").value;
  const lines = field => byId(field).value.split("\n").map(value => value.trim()).filter(Boolean);
  const body = {name: byId("projectName").value, objective: byId("projectObjective").value,
    policy: {local_only: byId("projectLocal").checked, paused: byId("projectPause").checked,
      allowed_providers: lines("projectProviders"), excluded_models: lines("projectExcluded")}};
  try {
    const saved = await api("/api/v1/financial/projects" + (id ? "/" + encodeURIComponent(id) : ""), {
      method: id ? "PUT" : "POST", body: JSON.stringify(body),
    });
    await loadProjects(saved.project_id);
    showResult("projectStatus", "Project saved. Set its spending limit in Budgets.");
  } catch (error) { showResult("projectStatus", error.message); }
});

async function loadFinancialPolicy() {
  const [policy, history, reservations, scopedBudgets] = await Promise.all([
    api("/api/v1/financial/policy"),
    api("/api/v1/financial/policy/history?limit=20"),
    api("/api/v1/financial/reservations?limit=100"),
    api("/api/v1/financial/budgets"),
  ]);
  byId("externalExecutionEnabled").checked = Boolean(policy.external_execution_enabled);
  byId("maxExternalSpend").value = String(policy.max_spend_usd ?? 0);
  byId("financialPolicyStatus").textContent = [
    `External execution: ${policy.external_execution_enabled ? "enabled" : "disabled"}`,
    `USD ceiling: ${policy.max_spend_usd ?? 0}`,
    `Spent: ${policy.spent_usd ?? 0}`,
    `Reserved: ${policy.reserved_usd ?? 0}`,
    `Remaining: ${policy.remaining_usd ?? 0}`,
    `Budget exceeded: ${policy.budget_exceeded ? "yes" : "no"}`,
    `Overrun recorded: ${policy.overrun_usd ?? 0}`,
  ].join("\n");
  const budgetContainer = byId("scopedBudgets");
  budgetContainer.replaceChildren();
  for (const budget of scopedBudgets.budgets || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${budget.scope_type}: ${budget.scope_id} (${budget.period || "lifetime"}${budget.window_key !== "all" ? ` · ${budget.window_key}` : ""})`);
    appendText(item, "p", `Ceiling $${budget.max_spend_usd}; spent $${budget.spent_usd}; reserved $${budget.reserved_usd}; remaining $${budget.remaining_usd}.`);
    budgetContainer.append(item);
  }
  const container = byId("financialPolicyHistory");
  container.replaceChildren();
  for (const event of history.events || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${event.action} by ${event.actor_role}`);
    appendText(item, "small", event.created_at || "time unavailable");
    appendText(item, "p", `External execution ${event.snapshot?.external_execution_enabled ? "enabled" : "disabled"}; ceiling $${event.snapshot?.max_spend_usd ?? 0}.`);
    container.append(item);
  }
  const reservationContainer = byId("financialReservations");
  reservationContainer.replaceChildren();
  for (const reservation of reservations.reservations || []) {
    const item = document.createElement("article");
    item.className = "list-item";
    appendText(item, "strong", `${reservation.provider} / ${reservation.model_id}`);
    appendText(item, "p", `Status: ${reservation.status}; reserved: $${reservation.reserved_usd}; actual: ${reservation.actual_cost_usd == null ? "unknown" : `$${reservation.actual_cost_usd}`}; basis: ${reservation.cost_basis || "pending"}.`);
    appendText(item, "small", [reservation.project_id || "Unscoped", reservation.user_id || "Legacy owner"].join(" / "));
    appendText(item, "small", reservation.created_at || "time unavailable");
    if (["reserved", "unknown_held"].includes(reservation.status)) {
      const form = document.createElement("form");
      form.className = "stack-form";
      const amountLabel = document.createElement("label");
      amountLabel.textContent = "Actual USD";
      const amount = document.createElement("input");
      amount.type = "number";
      amount.min = "0";
      amount.max = "1000000";
      amount.step = "0.000001";
      amount.required = true;
      amountLabel.append(amount);
      const basisLabel = document.createElement("label");
      basisLabel.textContent = "Evidence basis";
      const basis = document.createElement("select");
      for (const [value, label] of [
        ["provider_reported", "Provider reported"],
        ["pricing_estimate", "Pricing estimate"],
        ["known_local_api_fee", "Known local API fee"],
      ]) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = label;
        basis.append(option);
      }
      basisLabel.append(basis);
      const submit = document.createElement("button");
      submit.type = "submit";
      submit.className = "button secondary";
      submit.textContent = "Reconcile reservation";
      submit.disabled = !canOperate;
      form.append(amountLabel, basisLabel, submit);
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (!canOperate) return;
        submit.disabled = true;
        try {
          await api(`/api/v1/financial/reservations/${encodeURIComponent(reservation.reservation_id)}/reconcile`, {
            method: "POST",
            body: JSON.stringify({ amount_usd: Number(amount.value), basis: basis.value }),
          });
          await Promise.all([loadFinancialPolicy(), loadExecutionCostSummary()]);
        } catch (error) {
          appendText(item, "p", error.message, "status-error");
          submit.disabled = !canOperate;
        }
      });
      item.append(form);
    }
    reservationContainer.append(item);
  }
}

async function refreshAll() {
  const checks = await Promise.allSettled([
    loadProviders(),
    loadProviderConnections(),
    loadExtensions(),
    loadProjects(),
    loadModels(),
    loadWorkspaces(),
    loadCollaborations(),
    loadAgentJobs(),
    loadResourceSnapshot(),
    loadBenchmarkDefinitions(),
    loadBenchmarks(),
    loadAlerts(),
    loadChangeHistory(),
    loadExecutions(),
    loadExecutionCostSummary(),
    loadFinancialPolicy(),
  ]);
  renderRuntimePolicy();
  const failed = checks.filter((item) => item.status === "rejected");
  if (failed.length) {
    setConnectionStatus(`Connected as ${accessRole}; ${failed.length} dashboard section(s) could not refresh.`, "error");
  } else {
    setConnectionStatus(`Connected to the local NADS API as ${accessRole}.`, "success");
  }
}

connectionForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  dashboardSession += 1;
  apiKey = apiKeyInput.value;
  setConnectionStatus("Checking API access…");
  try {
    const access = await api("/api/v1/access/session");
    accessRole = access.role;
    accessPrincipalId = access.principal_id || "";
    dashboard.hidden = false;
    byId("refreshButton").disabled = false;
    byId("disconnectButton").disabled = false;
    setOperatorAccess(access.can_operate);
    await refreshAll();
  } catch (error) {
    apiKey = "";
    accessRole = "";
    accessPrincipalId = "";
    dashboard.hidden = true;
    byId("refreshButton").disabled = true;
    byId("disconnectButton").disabled = true;
    setOperatorAccess(false);
    apiKeyInput.value = "";
    setConnectionStatus(error.message, "error");
  }
});

byId("providerConnectionForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const providerName = byId("providerConnectionName").value.trim();
  try {
    const settings = JSON.parse(byId("providerConnectionSettings").value || "{}");
    if (!settings || typeof settings !== "object" || Array.isArray(settings)) throw new Error("Settings must be a JSON object.");
    const result = await api(`/api/v1/provider-connections/${encodeURIComponent(providerName)}`, {
      method: "PUT",
      body: JSON.stringify({
        provider_name: providerName,
        display_name: byId("providerConnectionDisplay").value.trim(),
        protocol: byId("providerConnectionProtocol").value.trim(),
        endpoint: byId("providerConnectionEndpoint").value.trim(),
        authentication_env: byId("providerConnectionAuthEnv").value.trim() || null,
        settings,
      }),
    });
    byId("providerConnectionStatus").textContent = JSON.stringify(result, null, 2);
    await loadProviderConnections();
  } catch (error) {
    byId("providerConnectionStatus").textContent = error.message;
  }
});

byId("disconnectButton").addEventListener("click", () => {
  dashboardSession += 1;
  apiKey = "";
  accessRole = "";
  accessPrincipalId = "";
  apiKeyInput.value = "";
  dashboard.hidden = true;
  byId("refreshButton").disabled = true;
  byId("discoveryButton").disabled = true;
  byId("disconnectButton").disabled = true;
  setOperatorAccess(false);
  modelInventory = [];
  workflowProjects.clear();
  byId("workflowProject").replaceChildren();
  renderProject();
  byId("liveOverview").replaceChildren();
  byId("runtimeActivity").replaceChildren();
  benchmarkCatalog.clear();
  updateFixtures([]);
  byId("workspaceArtifacts").replaceChildren();
  for (const id of ["benchmarkDefinitionForm", "benchmarkForm", "artifactPipelineForm", "uploadMediaForm"]) byId(id).reset();
  for (const elementId of [
    "providerStatus",
    "providerConnections",
    "extensionInventory",
    "retiredCustomModels",
    "modelRows",
    "workspaceList",
    "workspaceProposals",
    "workspaceDependencyEnvironments",
    "workspacePlans",
    "collaborationHistory",
    "agentJobs",
    "benchmarkHistory",
    "benchmarkTrend",
    "alertHistory",
    "changeHistory",
    "executionHistory",
  ]) {
    byId(elementId).replaceChildren();
  }
  byId("extensionStatus").textContent = "";
  clearMediaResult("speechGenerationResult", "No speech generated.");
  clearMediaResult("videoGenerationResult", "No video generated.");
  byId("imageAnalysisResult").textContent = "No image analysis yet.";
  byId("audioTranscriptionResult").textContent = "No transcription yet.";
  for (const formId of [
    "customProviderForm",
    "providerConnectionForm",
    "extensionForm",
    "workspaceTestForm",
    "imageAnalysisForm",
    "audioTranscriptionForm",
    "speechGenerationForm",
    "videoGenerationForm",
  ]) {
    byId(formId).reset();
  }
  byId("providerConnectionStatus").textContent = "No provider connection selected.";
  byId("registeredModels").replaceChildren();
  byId("workspaceDependencyEnvironment").replaceChildren();
  for (const [elementId, message] of [
    ["taskResult", "No task run yet."],
    ["collaborationResult", "No collaboration run yet."],
    ["benchmarkResult", "No benchmark run yet."],
    ["benchmarkComparison", "Select two models to compare their stored benchmark history."],
    ["proposalDiff", "No proposal generated."],
    ["customProviderResult", "No custom model registered."],
    ["workspaceTestResult", "No workspace test run yet."],
  ]) {
    byId(elementId).textContent = message;
  }
  pendingProposal = null;
  byId("agentJobStatus").textContent = "";
  setConnectionStatus("Disconnected; the API key was cleared from page memory.");
});

byId("budgetScopeType").addEventListener("change", () => {
  if (byId("budgetScopeType").value === "user") {
    byId("budgetScopeId").value = accessPrincipalId;
  }
});

byId("refreshButton").addEventListener("click", refreshAll);
byId("workspaceRefreshButton").addEventListener("click", loadWorkspaces);
byId("exportWorkspaceButton").addEventListener("click", async (event) => {
  const workspaceId = byId("proposalWorkspace").value;
  if (!workspaceId || !apiKey) {
    showResult("workspaceTestResult", "Connect and select a workspace before exporting.");
    return;
  }
  const button = event.currentTarget;
  button.disabled = true;
  let objectUrl = null;
  try {
    const response = await fetch(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/export`, {
      headers: { Authorization: `Bearer ${apiKey}` },
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Workspace export failed (${response.status}).`);
    }
    objectUrl = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = `nads-${workspaceId}.zip`;
    document.body.append(link);
    link.click();
    link.remove();
    showResult("workspaceTestResult", "Workspace export downloaded.");
  } catch (error) {
    showResult("workspaceTestResult", error.message);
  } finally {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    button.disabled = !canOperate;
  }
});
byId("proposalWorkspace").addEventListener("change", () => {
  Promise.all([
    loadWorkspaceProposals(), loadWorkspaceCheckpoints(), loadWorkspaceSessions(), loadWorkspaceGit(),
    loadWorkspaceDependencyEnvironments(), loadWorkspaceArtifacts(),
  ]).catch((error) => {
    showResult("workspaceTestResult", error.message);
  });
});
byId("workspaceArtifactRefreshButton").addEventListener("click", () => {
  loadWorkspaceArtifacts().catch((error) => {
    byId("artifactPipelineStatus").textContent = error.message;
  });
});
byId("requestDependencyEnvironmentButton").addEventListener("click", async () => {
  const workspaceId = byId("proposalWorkspace").value;
  if (!canOperate || !workspaceId) {
    showResult("workspaceTestResult", "Select a workspace before requesting an environment.");
    return;
  }
  try {
    const request = await api(
      `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/dependencies/install-requests`,
      { method: "POST" },
    );
    showResult("workspaceTestResult", { pending_approval: request });
    await loadWorkspaceDependencyEnvironments();
    byId("workspaceDependencyEnvironment").value = request.environment_id;
  } catch (error) {
    showResult("workspaceTestResult", error.message);
  }
});
byId("approveDependencyEnvironmentButton").addEventListener("click", async () => {
  const workspaceId = byId("proposalWorkspace").value;
  const selected = byId("workspaceDependencyEnvironment").selectedOptions[0];
  if (!canOperate || !workspaceId || !selected?.value || selected.dataset.status !== "pending_approval") {
    showResult("workspaceTestResult", "Select a pending dependency request before approving downloads.");
    return;
  }
  const button = byId("approveDependencyEnvironmentButton");
  button.disabled = true;
  showResult("workspaceTestResult", "Approved package acquisition is running in an isolated Docker container...");
  try {
    const environment = await api(
      `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/dependencies/environments/${encodeURIComponent(selected.value)}/approve`,
      { method: "POST" },
    );
    showResult("workspaceTestResult", { dependency_environment: environment });
    await loadWorkspaceDependencyEnvironments();
    byId("workspaceDependencyEnvironment").value = environment.environment_id;
  } catch (error) {
    showResult("workspaceTestResult", error.message);
    await loadWorkspaceDependencyEnvironments().catch(() => {});
  } finally {
    button.disabled = !canOperate;
  }
});
byId("developmentSessionForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const workspaceId = byId("proposalWorkspace").value;
  const tasks = byId("developmentSessionTasks").value.split(/\r?\n/)
    .map((line) => line.trim()).filter(Boolean).map((line) => {
      const [taskId = "", title = "", dependencies = "", taskType = "debug_repair", agentRole = "developer", targets = ""] = line.split("|").map((part) => part.trim());
      return {
        task_id: taskId,
        title,
        depends_on: dependencies ? dependencies.split(",").map((dependency) => dependency.trim()).filter(Boolean) : [],
        task_type: taskType || "debug_repair",
        agent_role: agentRole || "developer",
        target_paths: targets ? targets.split(",").map((path) => path.trim()).filter(Boolean) : [],
      };
    });
  if (!workspaceId || tasks.some((task) => !task.task_id || !task.title)) {
    showResult("workspaceTestResult", "Select a workspace and define tasks as task-id | title | dependencies | task-type | agent-role | target-paths.");
    return;
  }
  const button = event.submitter;
  button.disabled = true;
  try {
    const result = await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sessions`, {
      method: "POST",
      body: JSON.stringify({
        objective: byId("developmentSessionObjective").value.trim(),
        requirements: byId("developmentSessionRequirements").value
          .split(/\r?\n/).map((requirement) => requirement.trim()).filter(Boolean),
        tasks,
      }),
    });
    byId("developmentSessionForm").reset();
    showResult("workspaceTestResult", { development_session: result });
    await loadWorkspaceSessions();
  } catch (error) {
    showResult("workspaceTestResult", error.message);
  } finally {
    button.disabled = !canOperate;
  }
});
byId("planDevelopmentSessionButton").addEventListener("click", async (event) => {
  if (!canOperate) return;
  const workspaceId = byId("proposalWorkspace").value;
  const selectedModel = byId("workspaceRepairModel").selectedOptions[0];
  const objective = byId("developmentSessionObjective").value.trim();
  if (!workspaceId || !selectedModel?.value || !objective) {
    showResult("workspaceTestResult", "Select a workspace and model, then enter a project objective.");
    return;
  }
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const result = await api(
      `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sessions/plan`,
      {
        method: "POST",
        body: JSON.stringify({
          provider: selectedModel.dataset.provider,
          model: selectedModel.value,
          objective,
          paid_execution_authorized: consumePaidExecutionAuthorization(),
          requirements: byId("developmentSessionRequirements").value
            .split(/\r?\n/).map((requirement) => requirement.trim()).filter(Boolean),
        }),
      },
    );
    showResult("workspaceTestResult", { planned_development_session: result });
    await loadWorkspaceSessions();
  } catch (error) {
    showResult("workspaceTestResult", error.message);
  } finally {
    button.disabled = !canOperate;
  }
});
byId("refreshWorkspaceCheckpointsButton").addEventListener("click", () => {
  loadWorkspaceCheckpoints().catch((error) => showResult("workspaceTestResult", error.message));
});
byId("workspaceGitRefreshButton").addEventListener("click", () => {
  loadWorkspaceGit().catch((error) => showResult("workspaceGitStatus", error.message));
});
byId("workspaceGitInitButton").addEventListener("click", async (event) => {
  const workspaceId = byId("proposalWorkspace").value;
  if (!canOperate || !workspaceId) return;
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const status = await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/git/init`, { method: "POST" });
    showResult("workspaceGitStatus", status);
    await loadWorkspaceGit();
  } catch (error) {
    showResult("workspaceGitStatus", error.message);
  } finally {
    button.disabled = !canOperate;
  }
});
byId("workspaceGitCheckpointButton").addEventListener("click", async (event) => {
  const workspaceId = byId("proposalWorkspace").value;
  const message = byId("workspaceGitMessage").value.trim();
  if (!canOperate || !workspaceId || !message) {
    showResult("workspaceGitStatus", "Select a workspace and enter a one-line checkpoint message.");
    return;
  }
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const checkpoint = await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/git/checkpoints`,
      { method: "POST", body: JSON.stringify({ message }) });
    byId("workspaceGitMessage").value = "";
    showResult("workspaceGitStatus", { checkpoint });
    await loadWorkspaceGit();
  } catch (error) {
    showResult("workspaceGitStatus", error.message);
  } finally {
    button.disabled = !canOperate;
  }
});
byId("workspaceGitDiffButton").addEventListener("click", async () => {
  const workspaceId = byId("proposalWorkspace").value;
  if (!canOperate || !workspaceId) return;
  try {
    showResult("workspaceGitStatus", await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/git/diff`));
  } catch (error) {
    showResult("workspaceGitStatus", error.message);
  }
});
byId("createWorkspaceCheckpointButton").addEventListener("click", async (event) => {
  const workspaceId = byId("proposalWorkspace").value;
  const label = byId("workspaceCheckpointLabel").value.trim();
  const paths = byId("workspaceTestPaths").value
    .split(/\r?\n/).map((path) => path.trim()).filter(Boolean);
  if (!canOperate || !workspaceId || !label || !paths.length) {
    showResult("workspaceTestResult", "Choose a workspace, checkpoint label, and files to capture.");
    return;
  }
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const checkpoint = await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/checkpoints`, {
      method: "POST",
      body: JSON.stringify({ label, paths }),
    });
    byId("workspaceCheckpointLabel").value = "";
    showResult("workspaceTestResult", checkpoint);
    await loadWorkspaceCheckpoints();
  } catch (error) {
    showResult("workspaceTestResult", error.message);
  } finally {
    button.disabled = !canOperate;
  }
});
byId("workspaceProposalsButton").addEventListener("click", () => {
  loadWorkspaceProposals().catch((error) => setConnectionStatus(error.message, "error"));
});
byId("workspacePlansButton").addEventListener("click", async () => {
  try {
    await loadWorkspacePlans();
  } catch (error) {
    byId("workspacePlans").replaceChildren();
    appendText(byId("workspacePlans"), "p", error.message, "muted");
  }
});
byId("collaborationRefreshButton").addEventListener("click", loadCollaborations);
byId("collaborationOlderButton").addEventListener("click", () => loadCollaborations(true));
byId("alertRefreshButton").addEventListener("click", () => loadAlerts());
byId("alertOlderButton").addEventListener("click", () => loadAlerts(true));
byId("changeRefreshButton").addEventListener("click", () => loadChangeHistory());
byId("changeOlderButton").addEventListener("click", () => loadChangeHistory(true));
byId("executionRefreshButton").addEventListener("click", () => Promise.all([
  loadExecutions(), loadExecutionCostSummary(), loadFinancialPolicy(),
]));
byId("financialPolicyForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await api("/api/v1/financial/policy", {
      method: "PUT",
      body: JSON.stringify({
        external_execution_enabled: byId("externalExecutionEnabled").checked,
        max_spend_usd: Number(byId("maxExternalSpend").value),
      }),
    });
    await loadFinancialPolicy();
    setConnectionStatus("External-provider policy and spending ceiling saved.", "success");
  } catch (error) {
    setConnectionStatus(error.message, "error");
  }
});
byId("scopedBudgetForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  try {
    await api("/api/v1/financial/budgets", {
      method: "PUT",
      body: JSON.stringify({
        scope_type: byId("budgetScopeType").value,
        scope_id: byId("budgetScopeId").value.trim(),
        max_spend_usd: Number(byId("budgetScopeMaximum").value),
        period: byId("budgetScopePeriod").value,
      }),
    });
    await loadFinancialPolicy();
    setConnectionStatus("Scoped spending budget saved and enforced for subsequent matching executions.", "success");
  } catch (error) {
    setConnectionStatus(error.message, "error");
  }
});
byId("modelSelectionPolicyForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const entries = (id) => byId(id).value.split(/\r?\n|,/).map((value) => value.trim()).filter(Boolean);
  try {
    await api("/api/v1/models/selection-policy", {
      method: "PUT",
      body: JSON.stringify({
        project_id: byId("selectionPolicyProjectScope").checked ? byId("workflowProject").value : null,
        selection_mode: byId("modelSelectionMode").value,
        allowed_provider_names: entries("allowedProviderNames"),
        preferred_model_ids: entries("preferredModelIds"),
        pinned_model_ids: entries("pinnedModelIds"),
        excluded_model_ids: entries("excludedModelIds"),
        local_only: byId("selectionLocalOnly").checked,
      }),
    });
    await loadModelSelectionPolicy();
    setConnectionStatus("Model selection policy saved and applied to allocation and execution.", "success");
  } catch (error) {
    setConnectionStatus(error.message, "error");
  }
});
byId("executionOlderButton").addEventListener("click", () => loadExecutions(true));
byId("modelSearch").addEventListener("input", renderModels);
byId("modelProviderFilter").addEventListener("change", renderModels);

byId("discoveryButton").addEventListener("click", async () => {
  byId("discoveryButton").disabled = true;
  setConnectionStatus("Syncing discovered model inventory…");
  try {
    const result = await api("/api/v1/discovery/sync?query=AI&limit=10", {
      method: "POST",
    });
    await Promise.all([loadModels(), loadProviders()]);
    setConnectionStatus(
      `Inventory sync completed: ${result.models_processed ?? 0} models processed.`,
      "success",
    );
  } catch (error) {
    setConnectionStatus(error.message, "error");
  } finally {
    byId("discoveryButton").disabled = false;
  }
});

byId("customProviderForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const button = byId("customProviderForm").querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const registered = await api("/api/v1/models/custom", {
      method: "POST",
      body: JSON.stringify({
        model_id: byId("customModelId").value.trim(),
        name: byId("customModelName").value.trim(),
        api_endpoint: byId("customModelEndpoint").value.trim(),
        capabilities: Object.fromEntries(
          byId("customModelCapabilities").value.split(",")
            .map((value) => value.trim().toLowerCase())
            .filter(Boolean)
            .map((capability) => [capability, true]),
        ),
        input_formats: byId("customModelInputs").value.split(",").map((value) => value.trim()).filter(Boolean),
        output_formats: byId("customModelOutputs").value.split(",").map((value) => value.trim()).filter(Boolean),
        cost_per_million_input_tokens: byId("customModelInputRate").value === ""
          ? null : Number(byId("customModelInputRate").value),
        cost_per_million_output_tokens: byId("customModelOutputRate").value === ""
          ? null : Number(byId("customModelOutputRate").value),
      }),
    });
    if (!canOperate) return;
    showResult(
      "customProviderResult",
      `Registered ${registered.name} (${registered.model_id}).`,
    );
    byId("customProviderForm").reset();
    try {
      await loadModels();
    } catch (error) {
      setConnectionStatus(`Custom model registered; inventory could not refresh: ${error.message}`, "error");
    }
  } catch (error) {
    if (canOperate) showResult("customProviderResult", error.message);
  } finally {
    button.disabled = !canOperate;
  }
});
byId("refreshRetiredModels").addEventListener("click", () => {
  loadRetiredCustomModels().catch((error) => {
    byId("customProviderResult").textContent = error.message;
  });
});

byId("extensionForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const form = byId("extensionForm");
  const button = form.querySelector('button[type="submit"]');
  const status = byId("extensionStatus");
  const operations = byId("extensionOperations").value.split(",").map(value => value.trim()).filter(Boolean);
  let metadata;
  try {
    metadata = byId("extensionMetadata").value.trim()
      ? JSON.parse(byId("extensionMetadata").value)
      : {};
    if (!metadata || Array.isArray(metadata) || typeof metadata !== "object") {
      throw new Error("Manifest metadata must be a JSON object.");
    }
  } catch (error) {
    status.textContent = `Invalid manifest metadata: ${error.message}`;
    return;
  }
  button.disabled = true;
  try {
    const result = await api("/api/v1/extensions/", {method: "POST", body: JSON.stringify({
      extension_id: byId("extensionId").value.trim(), kind: byId("extensionKind").value,
      version: byId("extensionVersion").value.trim(), package_sha256: byId("extensionDigest").value.trim(),
      provider_name: byId("extensionProvider").value.trim() || null,
      protocol: byId("extensionProtocol").value.trim(), operations, metadata,
    })});
    if (!canOperate) return;
    status.textContent = result.message || "Manifest submitted for review.";
    form.reset();
    await loadExtensions();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = !canOperate;
  }
});

byId("taskForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const providerType = byId("taskProviderType").value;
  const payload = {
    task: byId("taskInput").value,
    record_history: true,
    paid_execution_authorized: consumePaidExecutionAuthorization(),
  };
  const taskBudgetScope = byId("taskBudgetScope").value.trim();
  if (taskBudgetScope) payload.budget_scope_id = taskBudgetScope;
  if (byId("workflowProject").value) payload.project_id = byId("workflowProject").value;
  if (providerType) payload.provider_type = providerType;
  const modelId = byId("taskModel").value;
  if (modelId) payload.model_id = modelId;
  const requiredCapabilities = byId("taskCapabilities").value
    .split(",").map((value) => value.trim().toLowerCase()).filter(Boolean);
  if (requiredCapabilities.length) payload.required_capabilities = requiredCapabilities;
  try {
    showResult("taskResult", await api("/api/v1/intelligence/execute", {
      method: "POST",
      body: JSON.stringify(payload),
    }));
    await loadCollaborations();
    await loadFinancialPolicy();
  } catch (error) {
    showResult("taskResult", error.message);
  }
});

byId("imageAnalysisForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const button = byId("imageAnalysisForm").querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const file = byId("imageFile").files[0];
    const encoded = await encodeFileBase64(file, 5_000_000, [
      "image/jpeg", "image/png", "image/webp",
    ]);
    const payload = {
      prompt: byId("imagePrompt").value,
      mime_type: encoded.mimeType,
      image_base64: encoded.data,
      paid_execution_authorized: consumePaidExecutionAuthorization(),
    };
    if (byId("imageModel").value.trim()) payload.model = byId("imageModel").value.trim();
    if (byId("imageProvider").value.trim()) payload.provider = byId("imageProvider").value.trim();
    const result = await api("/api/v1/executions/image-analysis", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (!canOperate) return;
    showResult("imageAnalysisResult", result.success ? result.response : result.error);
    await refreshExecutionsAfterMedia();
  } catch (error) {
    if (canOperate) showResult("imageAnalysisResult", error.message);
  } finally {
    button.disabled = !canOperate;
  }
});

byId("audioTranscriptionForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const button = byId("audioTranscriptionForm").querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const file = byId("audioFile").files[0];
    const encoded = await encodeFileBase64(file, 5_000_000, [
      "audio/flac", "audio/mp4", "audio/mpeg", "audio/ogg", "audio/wav", "audio/webm",
    ]);
    const payload = {
      mime_type: encoded.mimeType,
      audio_base64: encoded.data,
      paid_execution_authorized: consumePaidExecutionAuthorization(),
    };
    if (byId("transcriptionModel").value.trim()) {
      payload.model = byId("transcriptionModel").value.trim();
    }
    if (byId("transcriptionProvider").value.trim()) {
      payload.provider = byId("transcriptionProvider").value.trim();
    }
    if (byId("audioLanguage").value) payload.language = byId("audioLanguage").value;
    const result = await api("/api/v1/executions/audio-transcription", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (!canOperate) return;
    showResult("audioTranscriptionResult", result.success ? result.response : result.error);
    await refreshExecutionsAfterMedia();
  } catch (error) {
    if (canOperate) showResult("audioTranscriptionResult", error.message);
  } finally {
    button.disabled = !canOperate;
  }
});

byId("speechGenerationForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const button = byId("speechGenerationForm").querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const payload = {
      text: byId("speechText").value,
      voice: byId("speechVoice").value,
      response_format: byId("speechFormat").value,
      paid_execution_authorized: consumePaidExecutionAuthorization(),
    };
    if (byId("speechModel").value.trim()) payload.model = byId("speechModel").value.trim();
    if (byId("speechProvider").value.trim()) payload.provider = byId("speechProvider").value.trim();
    const result = await api("/api/v1/executions/speech-generation", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (!canOperate) return;
    renderGeneratedMedia("speechGenerationResult", result, "audio");
    await refreshExecutionsAfterMedia();
  } catch (error) {
    if (canOperate) clearMediaResult("speechGenerationResult", error.message);
  } finally {
    button.disabled = !canOperate;
  }
});

byId("videoGenerationForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const button = byId("videoGenerationForm").querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const payload = {
      prompt: byId("videoPrompt").value,
      num_frames: Number(byId("videoFrames").value),
      num_inference_steps: Number(byId("videoSteps").value),
      guidance_scale: Number(byId("videoGuidance").value),
      paid_execution_authorized: consumePaidExecutionAuthorization(),
    };
    if (byId("videoModel").value.trim()) payload.model = byId("videoModel").value.trim();
    if (byId("videoProvider").value.trim()) payload.provider = byId("videoProvider").value.trim();
    const negativePrompt = byId("videoNegativePrompt").value.trim();
    if (negativePrompt) payload.negative_prompt = [negativePrompt];
    const seed = byId("videoSeed").value;
    if (seed !== "") payload.seed = Number(seed);
    const result = await api("/api/v1/executions/video-generation", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (!canOperate) return;
    renderGeneratedMedia("videoGenerationResult", result, "video");
    await refreshExecutionsAfterMedia();
  } catch (error) {
    if (canOperate) clearMediaResult("videoGenerationResult", error.message);
  } finally {
    button.disabled = !canOperate;
  }
});

byId("benchmarkForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const modelSelect = byId("benchmarkModel");
  const selected = modelSelect.selectedOptions[0];
  if (!selected?.value) return;
  const payload = {
    provider: selected.dataset.provider,
    model_id: selected.value,
    paid_execution_authorized: consumePaidExecutionAuthorization(),
  };
  const category = byId("benchmarkCategory").value;
  if (category !== "all") payload.categories = [category];
  const benchmarkBudgetScope = byId("benchmarkBudgetScope").value.trim();
  if (benchmarkBudgetScope) payload.budget_scope_id = benchmarkBudgetScope;
  try {
    let path = "/api/v1/benchmarks/run";
    const definition = benchmarkCatalog.get(category);
    if (definition?.operation) {
      const workspaceId = byId("proposalWorkspace").value;
      const fixture = currentFixture("benchmarkFixture");
      if (!workspaceId || !byId("benchmarkConsent").checked) throw new Error("Select a workspace and approve sharing.");
      if (["image_input", "audio_transcription"].includes(definition.operation) && !fixture) {
        throw new Error("Select a stored fixture from this workspace.");
      }
      path = '/api/v1/workspaces/' + encodeURIComponent(workspaceId) + '/benchmarks';
      delete payload.categories;
      delete payload.budget_scope_id;
      delete payload.provider;
      Object.assign(payload, { category, fixture, data_sharing_authorized: true });
      byId("benchmarkConsent").checked = false;
    }
    showResult("benchmarkResult", await api(path, {
      method: "POST",
      body: JSON.stringify(payload),
    }));
    await Promise.all([loadBenchmarks(), loadWorkspaceArtifacts()]);
    await loadFinancialPolicy();
  } catch (error) {
    showResult("benchmarkResult", error.message);
  }
});

byId("benchmarkCompareForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const firstModel = byId("compareModelA").value;
  const secondModel = byId("compareModelB").value;
  if (!firstModel || !secondModel) return;
  const query = new URLSearchParams();
  query.append("model_ids", firstModel);
  query.append("model_ids", secondModel);
  const category = byId("benchmarkCompareCategory").value;
  if (category !== "all") query.set("category", category);
  try {
    showResult(
      "benchmarkComparison",
      await api(`/api/v1/benchmarks/compare?${query.toString()}`),
    );
  } catch (error) {
    showResult("benchmarkComparison", error.message);
  }
});

byId("benchmarkTrendForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const modelId = byId("trendModel").value;
  const category = byId("trendCategory").value;
  if (!modelId) return;
  const query = new URLSearchParams({ model_id: modelId, category, limit: "20" });
  const container = byId("benchmarkTrend");
  container.replaceChildren();
  try {
    const data = await api(`/api/v1/benchmarks/trends?${query.toString()}`);
    if (!data.trend?.length) {
      appendText(container, "p", "No benchmark runs are available for this model and category.", "muted");
      return;
    }
    const levels = "._-=+*#@";
    const points = data.trend.map((run) => {
      const score = Number(run.score_percent);
      const index = Math.max(0, Math.min(levels.length - 1, Math.floor(score / 12.5)));
      return levels[index];
    });
    const chart = appendText(
      container,
      "pre",
      `Oldest to newest: ${points.join("")}`,
      "result-box",
    );
    chart.setAttribute("aria-label", `${category} scores in chronological order: ${data.trend.map((run) => `${run.score_percent} percent`).join(", ")}`);
    for (const run of data.trend) {
      const item = document.createElement("article");
      item.className = "list-item";
      appendText(item, "strong", `${run.score_percent}% Â· ${run.completed_at}`);
      appendText(item, "small", `${run.passed_tests}/${run.total_tests} ${category} tests passed`);
      container.append(item);
    }
  } catch (error) {
    appendText(container, "p", error.message, "muted");
  }
});

async function loadAgentJobs() {
  const session = dashboardSession;
  const selectedScope = byId("agentJobWorkspaceFilter").value || "all";
  const query = new URLSearchParams({ limit: "20" });
  if (byId("projectJobFilter").checked && byId("workflowProject").value) query.set("project_id", byId("workflowProject").value);
  else if (selectedScope === "unscoped") query.set("unscoped", "true");
  else if (selectedScope.startsWith("workspace:")) query.set("workspace_id", selectedScope.slice("workspace:".length));
  const data = await api(`/api/v1/agents/jobs?${query.toString()}`);
  if (session !== dashboardSession) return;
  const container = byId("agentJobs");
  byId("agentJobStatus").textContent = "";
  // Preserve focus while the dashboard polls.
  if (container.contains(document.activeElement)) return;
  container.replaceChildren();
  for (const job of data.jobs) {
    const item = document.createElement("article");
    item.className = "list-item";
    const jobType = {
      artifact_pipeline: "model pipeline",
      collaboration: "collaboration",
      workspace_development_task: "development task",
      workspace_repair: "workspace repair",
    }[job.job_type] || "agent job";
    appendText(item, "strong", `${jobType}: ${job.status} / ${job.task_excerpt}`);
    if (job.project_id && !job.workspace_id) appendText(item, "small", "Project " + job.project_id);
    if (canOperate && job.status === "queued") {
      const priority = document.createElement("select");
      priority.setAttribute("aria-label", "Job priority, highest runs first");
      for (let value = 0; value <= 9; value++) priority.add(new Option("Priority " + value, value));
      priority.value = job.priority || 0;
      priority.addEventListener("change", async () => {
        try {
          await api("/api/v1/agents/jobs/" + encodeURIComponent(job.job_id) + "/priority?priority=" + priority.value, {method:"PUT"});
          priority.blur();
          await loadAgentJobs();
        } catch (error) { showResult("agentJobStatus", error.message); priority.value = job.priority || 0; }
      });
      item.append(priority);
    }
    if (job.workspace_id) appendText(item, "small", `Workspace: ${job.workspace_id}`);
    for (const agent of job.agents || []) {
      if (agent.role && agent.provider && agent.model) {
        appendText(item, "small", `${agent.role}: ${agent.provider} / ${agent.model}`);
      }
    }
    for (const [role, prerequisites] of Object.entries(job.task_dependencies || {})) {
      if (Array.isArray(prerequisites) && prerequisites.length) {
        appendText(item, "small", `${role} waits for ${prerequisites.join(", ")}`);
      }
    }
    appendText(item, "small", job.created_at);
    if (job.error) appendText(item, "p", job.error);
    if (job.job_type === "artifact_pipeline") {
      appendText(item, "small", `Pipeline progress: ${job.completed_stages || 0}/${job.stage_count || 0} stages`);
      for (const stage of job.pipeline_stages || []) {
        appendText(item, "strong", stage.role);
        if (stage.verification) {
          appendText(item, "small", "SHA-256 " + stage.verification.sha256 +
            (stage.verification.reference_matched ? " / matched reference" : "") +
            (stage.verification.independent_agreement ? " / independent outputs agreed" : ""));
        }
        if (stage.output) {
          appendText(item, "small", [stage.output.parts[0].artifact.artifact_id,
            (stage.execution_time_ms ?? "Unknown") + " ms", (stage.usage?.total_tokens ?? "Unknown") + " tokens",
            "USD " + (stage.cost?.amount ?? "unknown"), stage.cost?.basis].join(" / "));
        }
        appendText(
          item,
          "small",
          `Stage ${stage.index + 1}: ${stage.provider || "provider"} / ${stage.model_id || "model"} — ${stage.state}${stage.depends_on?.length ? `; waits for stage(s) ${stage.depends_on.map((index) => index + 1).join(", ")}` : "; root input"}`,
        );
      }
      if (job.result) {
        const resultButton = appendText(item, "button", "View pipeline outputs", "button secondary");
        resultButton.type = "button";
        resultButton.addEventListener("click", () => showResult("workspaceTestResult", job.result));
      }
      if (
        canOperate && ["paused", "interrupted", "failed"].includes(job.status) &&
        (job.resume_count || 0) < 2 &&
        (job.pipeline_stages || []).some((stage) => stage.state !== "completed")
      ) {
        const editor = document.createElement("div");
        editor.className = "stack-form";
        appendText(editor, "strong", "Replace models on unfinished stages");
        const assignments = [];
        for (const stage of job.pipeline_stages) {
          if (stage.state === "completed") continue;
          appendText(editor, "span", `Stage ${stage.index + 1}`);
          const select = document.createElement("select");
          select.setAttribute("aria-label", `Model for stage ${stage.index + 1}`);
          const placeholder = document.createElement("option");
          placeholder.value = "";
          placeholder.textContent = "Select a registered model";
          select.append(placeholder);
          for (const model of modelInventory) {
            const option = document.createElement("option");
            option.value = model.model_id;
            option.textContent = `${model.provider} · ${model.name || model.model_id}`;
            select.append(option);
          }
          select.value = stage.model_id || "";
          assignments.push({ stageIndex: stage.index, select });
          editor.append(select);
        }
        const save = appendText(editor, "button", "Save pipeline assignments", "button secondary");
        save.type = "button";
        save.addEventListener("click", async () => {
          save.disabled = true;
          try {
            await api(`/api/v1/agents/jobs/${encodeURIComponent(job.job_id)}/pipeline-stages`, {
              method: "PUT",
              body: JSON.stringify({
                stages: assignments.map(({ stageIndex, select }) => ({
                  stage_index: stageIndex,
                  model_id: select.value,
                })),
              }),
            });
            if (session === dashboardSession) await loadAgentJobs();
          } catch (error) {
            if (session === dashboardSession) byId("agentJobStatus").textContent = error.message;
          } finally {
            save.disabled = !canOperate;
          }
        });
        editor.append(save);
        item.append(editor);
        const history = job.pipeline_reassignment_history || [];
        if (history.length) appendText(item, "small", `${history.length} audited pipeline reassignment change(s).`);
      }
    }
    if (job.job_type === "workspace_repair" && job.result) {
      const result = appendText(item, "button", "View repair result", "button secondary");
      result.type = "button";
      result.addEventListener("click", () => showResult("workspaceTestResult", job.result));
    }
    const jobActions = job.status === "queued" || job.status === "running"
      ? ["pause", "cancel"]
      : job.status === "paused" || (
        job.status === "interrupted" && ["collaboration", "artifact_pipeline"].includes(job.job_type)
      ) || (
        job.status === "failed" && job.job_type === "artifact_pipeline" && (job.resume_count || 0) < 2
      )
        ? (job.status === "failed" ? ["resume"] : ["resume", "cancel"]) : [];
    if (canOperate) {
      for (const action of jobActions) {
        const control = appendText(item, "button", `${action[0].toUpperCase()}${action.slice(1)} job`, "button secondary");
        control.type = "button";
        control.addEventListener("click", async () => {
          control.disabled = true;
          try {
            let request = { method: "POST" };
            if (action === "resume") {
              const authorizeExternal = window.confirm(
                "A resumed workflow may call external providers and incur charges. Authorize external calls for this resume?",
              );
              request = { ...request, body: JSON.stringify({ paid_execution_authorized: authorizeExternal }) };
            }
            await api(`/api/v1/agents/jobs/${encodeURIComponent(job.job_id)}/${action}`, request);
            if (session === dashboardSession) {
              control.blur();
              await loadAgentJobs();
            }
          } catch (error) {
            if (session === dashboardSession) byId("agentJobStatus").textContent = error.message;
          } finally {
            control.disabled = false;
          }
        });
      }
    }
    if (
      canOperate && job.job_type === "collaboration" &&
      ["paused", "interrupted"].includes(job.status) &&
      Array.isArray(job.agents) && job.agents.length >= 2
    ) {
      const editor = document.createElement("div");
      editor.className = "stack-form";
      appendText(editor, "strong", "Reassign models for resume");
      const assignments = [];
      for (const agent of job.agents) {
        appendText(editor, "span", `${agent.role} provider`);
        const providerInput = document.createElement("input");
        providerInput.value = agent.provider || "";
        providerInput.maxLength = 100;
        providerInput.autocomplete = "off";
        providerInput.setAttribute("aria-label", `${agent.role} provider`);
        appendText(editor, "span", `${agent.role} model ID`);
        const modelInput = document.createElement("input");
        modelInput.value = agent.model || "";
        modelInput.maxLength = 512;
        modelInput.autocomplete = "off";
        modelInput.setAttribute("aria-label", `${agent.role} model ID`);
        editor.append(providerInput, modelInput);
        assignments.push({ role: agent.role, providerInput, modelInput });
      }
      let synthesisInputs = null;
      if (job.synthesizer_provider && job.synthesizer_model) {
        appendText(editor, "span", "Synthesizer provider");
        const providerInput = document.createElement("input");
        providerInput.value = job.synthesizer_provider;
        providerInput.maxLength = 100;
        providerInput.setAttribute("aria-label", "Synthesizer provider");
        appendText(editor, "span", "Synthesizer model ID");
        const modelInput = document.createElement("input");
        modelInput.value = job.synthesizer_model;
        modelInput.maxLength = 512;
        modelInput.setAttribute("aria-label", "Synthesizer model ID");
        editor.append(providerInput, modelInput);
        synthesisInputs = { providerInput, modelInput };
      }
      const save = appendText(editor, "button", "Save model assignments", "button secondary");
      save.type = "button";
      save.addEventListener("click", async () => {
        save.disabled = true;
        try {
          const payload = {
            agents: assignments.map(({ role, providerInput, modelInput }) => ({
              role, provider: providerInput.value.trim(), model: modelInput.value.trim(),
            })),
          };
          if (synthesisInputs) {
            payload.synthesizer_provider = synthesisInputs.providerInput.value.trim();
            payload.synthesizer_model = synthesisInputs.modelInput.value.trim();
          }
          await api(`/api/v1/agents/jobs/${encodeURIComponent(job.job_id)}/assignments`, {
            method: "PUT", body: JSON.stringify(payload),
          });
          if (session === dashboardSession) {
            save.blur();
            await loadAgentJobs();
          }
        } catch (error) {
          if (session === dashboardSession) byId("agentJobStatus").textContent = error.message;
        } finally {
          save.disabled = false;
        }
      });
      item.append(editor);
      const history = job.reassignment_history || [];
      if (history.length) appendText(item, "small", `${history.length} audited reassignment change(s).`);
    }
    if (job.run_id && job.job_type === "collaboration") {
      const view = appendText(item, "button", "View collaboration", "button secondary");
      view.type = "button";
      view.addEventListener("click", async () => {
        try {
          const run = await api(`/api/v1/agents/collaborations/${encodeURIComponent(job.run_id)}`);
          if (session === dashboardSession) showResult("collaborationResult", run);
        } catch (error) {
          if (session === dashboardSession) byId("agentJobStatus").textContent = error.message;
        }
      });
    }
    container.append(item);
  }
}

byId("agentJobWorkspaceFilter").addEventListener("change", () => {
  loadAgentJobs().catch((error) => { byId("agentJobStatus").textContent = error.message; });
});

function renderRuntimePolicy() {
  const name = byId("runtimeProvider").value;
  const provider = runtimeProviders.find(item => item.provider === name);
  const settings = runtimePolicies[name] || {};
  const local = provider?.execution_scope === "local";
  const idle = local && provider.adapter_contract?.model_unloading && provider.adapter_contract?.resource_reporting;
  byId("runtimeConcurrency").disabled = local;
  byId("runtimeConcurrency").value = local ? 1 : settings.concurrency || 1;
  byId("runtimeRpm").value = settings.requests_per_minute || 0;
  byId("runtimeWait").value = settings.wait_seconds || 30;
  byId("runtimeIdle").value = settings.idle_seconds || 0;
  byId("runtimeIdle").disabled = !idle;
  byId("runtimeDedicated").disabled = !idle;
  byId("runtimeDedicated").replaceChildren(...modelInventory.filter(model => model.provider === name)
    .map(model => new Option(model.model_id, model.model_id, false, settings.dedicated_models?.includes(model.model_id))));
}

byId("runtimeProvider").addEventListener("change", renderRuntimePolicy);
byId("runtimePolicyForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const name = byId("runtimeProvider").value;
  const body = {
    concurrency: Number(byId("runtimeConcurrency").value),
    requests_per_minute: Number(byId("runtimeRpm").value),
    wait_seconds: Number(byId("runtimeWait").value),
    idle_seconds: Number(byId("runtimeIdle").value),
    dedicated_models: Array.from(byId("runtimeDedicated").selectedOptions, item => item.value),
  };
  if (!body.idle_seconds) body.dedicated_models = [];
  if (body.idle_seconds && !window.confirm("Allow automatic unloading of these dedicated models? " + body.dedicated_models.join(", "))) return;
  try {
    runtimePolicies[name] = await api("/api/v1/resources/runtime/" + encodeURIComponent(name), {
      method: "PUT", body: JSON.stringify(body),
    });
    renderRuntimePolicy();
    showResult("runtimeStatus", "Saved limits for " + name);
  } catch (error) { showResult("runtimeStatus", error.message); }
});

async function loadResourceSnapshot() {
  const container = byId("resourceSnapshot");
  if (!canOperate) {
    container.textContent = "Operator access is required to inspect local resource data.";
    return;
  }
  const session = dashboardSession;
  const [data, history, runtime] = await Promise.all([
    api("/api/v1/resources"), api("/api/v1/resources/runtime"),
    api("/api/v1/resources/history?limit=12"),
  ]);
  if (session !== dashboardSession) return;
  runtimePolicies = runtime.policies || {};
  const activity = byId("runtimeActivity");
  activity.replaceChildren();
  const live = data.model_calls || [];
  const overview = byId("liveOverview");
  overview.replaceChildren();
  for (const [label, value] of Object.entries({
    "Registered models": modelInventory.length, "Available": modelInventory.filter(m => ["available","deployed"].includes(m.status)).length,
    "Connected providers": runtimeProviders.filter(p => p.available).length,
    "Working models": live.filter(row => row.state === "working").length, "Queued jobs": data.agents?.queued_jobs,
    "Running jobs": data.agents?.running_jobs, "CPU": data.host?.cpu_percent + "%", "RAM": data.host?.memory_percent + "%",
  })) {
    const card = document.createElement("article");
    card.className = "provider-card";
    appendText(card, "small", label);
    appendText(card, "strong", value ?? "Unknown");
    overview.append(card);
  }
  for (const row of live) appendText(activity, "strong", [row.provider, row.model_id, row.state, row.queued_calls + " waiting"].join(" / "));
  for (const row of runtime.activity || []) {
    if (!live.some(item => item.provider === row.provider && item.model_id === row.model)) {
      appendText(activity, "small", [row.provider, row.model, row.state, row.observed_at].join(" / "));
    }
  }
  showResult("resourceSnapshot", { ...data, assessments: runtime.assessments, history: history.items });
}

let pollingAgentJobs = false;
setInterval(async () => {
  if (dashboard.hidden || document.hidden || pollingAgentJobs) return;
  pollingAgentJobs = true;
  const session = dashboardSession;
  try {
    await Promise.all([loadAgentJobs(), loadWorkspaceSessions(), loadResourceSnapshot()]);
    if (Date.now() - lastLocalResourceReportAt >= 15000) await refreshLocalResourceReports();
  } catch (error) {
    if (session === dashboardSession) byId("agentJobStatus").textContent = error.message;
  } finally {
    pollingAgentJobs = false;
  }
}, 5000);

byId("collaborationForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const session = dashboardSession;
  const queued = event.submitter?.id === "queueCollaborationButton";
  const recommendOnly = event.submitter?.id === "recommendCollaborationButton";
  const confirmRecommended = event.submitter?.id === "confirmRecommendedTeamButton";
  const buttons = byId("collaborationForm").querySelectorAll('button[type="submit"]');
  for (const button of buttons) button.disabled = true;
  try {
    const roles = byId("agentRoles").value
      .split(",")
      .map((role) => role.trim())
      .filter(Boolean);
    const requiredCapabilities = byId("collaborationCapabilities").value
      .split(",").map((value) => value.trim().toLowerCase()).filter(Boolean);
    const taskDependencies = JSON.parse(byId("collaborationDependencies").value.trim() || "{}");
    if (!taskDependencies || Array.isArray(taskDependencies) || typeof taskDependencies !== "object") {
      throw new Error("Role dependencies must be a JSON object mapping roles to prerequisite roles.");
    }
    const result = await api(
      recommendOnly ? "/api/v1/agents/recommend" : (queued ? "/api/v1/agents/jobs" : "/api/v1/agents/collaborate"),
      {
      method: "POST",
      body: JSON.stringify({
        task: byId("collaborationTask").value,
        ...(byId("workflowProject").value ? { project_id: byId("workflowProject").value } : {}),
        ...(byId("collaborationBudgetScope").value.trim()
          ? { budget_scope_id: byId("collaborationBudgetScope").value.trim() }
          : {}),
        agent_count: confirmRecommended && pendingRecommendedTeam
          ? pendingRecommendedTeam.length
          : Number(byId("agentCount").value),
        ...(byId("agentProviderType").value ? { agent_provider_type: byId("agentProviderType").value } : {}),
        ...(!confirmRecommended && roles.length ? { agent_roles: roles } : {}),
        ...(requiredCapabilities.length ? { required_capabilities: requiredCapabilities } : {}),
        task_dependencies: taskDependencies,
        ...(confirmRecommended && pendingRecommendedTeam
          ? { agents: pendingRecommendedTeam.map(({ role, provider, model }) => ({ role, provider, model })) }
          : {}),
        record_history: true,
        decompose_task: byId("decomposeTask").checked,
        ...(!recommendOnly ? { paid_execution_authorized: consumePaidExecutionAuthorization() } : {}),
      }),
      },
    );
    if (session !== dashboardSession) return;
    if (recommendOnly && result.status === "selected") {
      pendingRecommendedTeam = result.agents;
      renderRecommendedTeamEditor();
    } else if (confirmRecommended || !recommendOnly) {
      clearRecommendedTeam();
    }
    showResult("collaborationResult", result);
    if (!recommendOnly) await loadFinancialPolicy();
  } catch (error) {
    if (session === dashboardSession) showResult("collaborationResult", error.message);
    return;
  } finally {
    if (session === dashboardSession) {
      for (const button of buttons) {
        if (button.id !== "confirmRecommendedTeamButton") button.disabled = !canOperate;
      }
      if (pendingRecommendedTeam) renderRecommendedTeamEditor();
      else byId("confirmRecommendedTeamButton").disabled = true;
    }
  }
  try {
    if (queued) await loadAgentJobs();
    else await loadCollaborations();
  } catch (error) {
    if (session === dashboardSession) byId("agentJobStatus").textContent = error.message;
  }
});

byId("collaborationForm").addEventListener("input", (event) => {
  if (event.target.matches("button") || event.target.closest("#recommendedTeamEditor")) return;
  clearRecommendedTeam();
});

byId("workspaceForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const session = dashboardSession;
  const generate = event.submitter?.id === "generateProjectButton";
  const model = byId("projectModel").selectedOptions[0];
  const payload = {
    name: byId("workspaceName").value,
    description: byId("workspaceDescription").value,
  };
  if (generate && (!model?.value || !payload.description.trim())) {
    setConnectionStatus("Choose a model and enter a brief to generate a project draft.", "error");
    return;
  }
  const buttons = byId("workspaceForm").querySelectorAll('button[type="submit"]');
  for (const button of buttons) button.disabled = true;
  try {
    if (generate) {
      payload.provider = model.dataset.provider;
      payload.model = model.value;
      payload.paid_execution_authorized = consumePaidExecutionAuthorization();
    }
    const result = await api(generate ? "/api/v1/workspaces/generate" : "/api/v1/workspaces/", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (session !== dashboardSession) return;
    byId("workspaceForm").reset();
    await loadWorkspaces();
    if (session !== dashboardSession) return;
    byId("proposalWorkspace").value = (result.workspace || result).workspace_id;
    await loadWorkspaceDependencyEnvironments();
    if (generate) {
      await loadWorkspaceProposals();
      await loadFinancialPolicy();
      setConnectionStatus("Project draft saved. Review its proposals before applying.", "success");
    } else {
      setConnectionStatus("Workspace created.", "success");
    }
  } catch (error) {
    if (session === dashboardSession) setConnectionStatus(error.message, "error");
  } finally {
    if (session === dashboardSession) {
      for (const button of buttons) button.disabled = !canOperate;
    }
  }
});

function configureStage(group, index) {
  const role = document.createElement("input");
  role.className = "stage-role";
  role.placeholder = "Stage " + (index + 1);
  role.maxLength = 100;
  appendText(group, "label", "Role").append(role);
  for (const [key, title] of [["capabilities", "Required capabilities for selection (comma separated)"],
                              ["benchmark", "Optional benchmark category for ranking"]]) {
    const field = document.createElement("input");
    field.maxLength = 100;
    field.className = "stage-" + key;
    appendText(group, "label", title).append(field);
  }
  const label = appendText(group, "label", "Output");
  const format = document.createElement("select");
  format.className = "output-format";
  for (const value of ["text/plain", "application/json", "text/markdown", "text/x-source", "application/vnd.nads.vector+json", ...speechFormats, ...videoFormats]) {
    format.add(new Option(value, value));
  }
  label.append(format);
  const expected = document.createElement("input");
  expected.className = "stage-digest";
  expected.pattern = "[0-9a-f]{64}";
  expected.maxLength = 64;
  appendText(group, "label", "Optional expected output SHA-256").append(expected);
  if (index > 1) {
    const agreement = document.createElement("input");
    agreement.type = "checkbox";
    agreement.className = "stage-agreement";
    appendText(group, "label", "Require identical results from two or more distinct upstream models", "inline-check").prepend(agreement);
  }
  const voice = appendText(group, "label", "Voice");
  const input = document.createElement("input");
  input.className = "stage-voice";
  input.maxLength = 128;
  voice.append(input);
  voice.hidden = true;
  format.addEventListener("change", () => {
    voice.hidden = !speechFormats.includes(format.value);
    input.required = !voice.hidden;
  });
  if (index) {
    const parents = appendText(group, "div", "Read from up to three stages. Leave blank to read the original input.");
    for (let i = 0; i < index; i++) {
      const check = document.createElement("input");
      check.type = "checkbox";
      check.value = i;
      check.defaultChecked = i === index - 1;
      appendText(parents, "label", " Stage " + (i + 1), "inline-check").prepend(check);
    }
  }
}

function pipelineStages() {
  return Array.from(stageContainer.children, group => {
    const format = group.querySelector(".output-format").value;
    return {
      model_id: group.querySelector("select").value,
      role: group.querySelector(".stage-role").value.trim() || null,
      instructions: group.querySelector("input:not(.stage-voice)").value.trim() || null,
      output_format: format, output_content_kind: contentKind(format),
      voice: speechFormats.includes(format) ? group.querySelector(".stage-voice").value.trim() : null,
      expected_sha256: group.querySelector(".stage-digest").value.trim() || null,
      require_agreement: !!group.querySelector(".stage-agreement")?.checked,
      depends_on: Array.from(group.querySelectorAll("input[type=checkbox]:checked:not(.stage-agreement)"), node => Number(node.value)),
    };
  });
}

byId("suggestPipeline").addEventListener("click", async () => {
  const workspace = byId("proposalWorkspace").value;
  const session = dashboardSession;
  const log = byId("teamReasons");
  if (!canOperate || !workspace) {
    log.textContent = "Select a workspace to request a team.";
    return;
  }
  const snapshot = () => {
    const format = currentFixture("pipelineFixture")?.format || "text/plain";
    return JSON.stringify({
      input_format: format, input_content_kind: contentKind(format), local_only: byId("teamLocal").checked,
      project_id: byId("workflowProject").value || null,
      stages: pipelineStages().map(({model_id, instructions, expected_sha256, ...stage}, i) => ({
        ...stage, pinned: model_id || null,
        benchmark: stageContainer.children[i].querySelector(".stage-benchmark").value.trim() || null,
        capabilities: stageContainer.children[i].querySelector(".stage-capabilities").value.split(",").map(v => v.trim()).filter(Boolean),
      })),
    });
  };
  const body = snapshot();
  log.textContent = "Matching compatible models...";
  try {
    const team = await api("/api/v1/workspaces/" + encodeURIComponent(workspace) + "/artifacts/recommend", {method: "POST", body});
    if (session !== dashboardSession || workspace !== byId("proposalWorkspace").value || body !== snapshot()) return;
    for (const row of team.stages) {
      const group = stageContainer.children[row.index];
      group.querySelector("select").value = row.selected.model_id;
      group.querySelector(".stage-role").value = row.role;
    }
    renderStageGraph();
    log.textContent = team.stages.map(row => {
      const pick = row.selected;
      return (row.index + 1) + ". " + row.role + " / " + pick.model_id + " (" + row.eligible_count + " eligible)\n" +
        pick.reasons.join(" ") + " Connectivity " + (pick.availability ?? "unverified") +
        ". Benchmark " + (pick.benchmark.average_score_percent ?? "unmeasured") + ". Rates per million USD " +
        (pick.local ? "local" : pick.input_output_rates_usd.map(x => x ?? "unknown").join(" / "));
    }).join("\n\n") + "\nReview the team and confirm sharing before queueing.";
  } catch (error) {
    if (session === dashboardSession) log.textContent = error.message;
  }
});

function renderStageGraph() {
  byId("teamReasons").textContent = "";
  const stages = pipelineStages();
  const graph = byId("pipelineGraph");
  graph.replaceChildren();
  byId("addPipelineStage").disabled = stages.length >= 8;
  byId("removePipelineStage").disabled = stages.length <= 2;
  for (const [index, stage] of stages.entries()) {
    const parents = stage.depends_on.map(i => i + 1).join(" + ") || "Input";
    appendText(graph, "small", parents + " \u2192 " + (index + 1) + " \u2192 " + (stage.model_id || "Select model") + " \u2192 " + stage.output_format);
  }
  byId("artifactPipelineDataConsent").checked = false;
}

Array.from(stageContainer.children).forEach(configureStage);
byId("addPipelineStage").addEventListener("click", () => {
  const index = stageContainer.children.length;
  if (index >= 8) return;
  const group = document.createElement("fieldset");
  group.className = "stack-form";
  const select = document.createElement("select");
  select.id = "pipelineModel" + index;
  select.required = true;
  appendText(group, "label", "Stage " + (index + 1) + " model").append(select);
  const instruction = document.createElement("input");
  instruction.maxLength = 2000;
  appendText(group, "label", "Instructions").append(instruction);
  stageContainer.append(group);
  populateModelSelector(select.id, modelInventory);
  configureStage(group, index);
  renderStageGraph();
});
byId("removePipelineStage").addEventListener("click", () => {
  if (stageContainer.children.length > 2) stageContainer.lastElementChild.remove();
  renderStageGraph();
});
byId("pipelineFixture").addEventListener("change", () => {
  byId("artifactPipelineInput").disabled = !!currentFixture("pipelineFixture");
  renderStageGraph();
});
stageContainer.addEventListener("change", renderStageGraph);
byId("artifactPipelineForm").addEventListener("reset", () => queueMicrotask(() => {
  for (const group of stageContainer.children) group.querySelector(".output-format").dispatchEvent(new Event("change"));
  byId("artifactPipelineInput").disabled = false;
  renderStageGraph();
}));
renderStageGraph();

byId("artifactPipelineForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const session = dashboardSession;
  const workspaceId = byId("proposalWorkspace").value;
  const input = byId("artifactPipelineInput").value.trim();
  const fixture = currentFixture("pipelineFixture");
  const stages = pipelineStages();
  const status = byId("artifactPipelineStatus");
  const button = event.submitter;
  if (!workspaceId || (!input && !fixture) || stages.some((stage) => !stage.model_id || stage.depends_on.length > 3) || !byId("artifactPipelineDataConsent").checked) {
    status.textContent = "Choose the workspace, input and models, limit each stage to three parents and approve sharing.";
    return;
  }
  const paidExecutionAuthorized = window.confirm(
    "Authorize external provider execution and possible charges for every stage in this pipeline? Cancel leaves external execution unauthorized.",
  );
  button.disabled = true;
  status.textContent = "Saving the input artifact and queueing the pipeline...";
  try {
    const uploaded = fixture ? { artifact: fixture } : await api(`/api/v1/workspaces/${encodeURIComponent(workspaceId)}/artifacts`, {
      method: "POST",
      body: JSON.stringify({
        content_base64: encodeTextBase64(input),
        media_type: "text/plain",
        format: "text/plain",
        provenance: { source: "dashboard-model-pipeline" },
      }),
    });
    if (session !== dashboardSession || workspaceId !== byId("proposalWorkspace").value) return;
    const queued = await api(
      '/api/v1/workspaces/' + encodeURIComponent(workspaceId) + '/artifacts/dispatch-pipeline/jobs',
      {
        method: "POST",
        body: JSON.stringify({
          input: { parts: [{
            content_kind: contentKind(uploaded.artifact.format),
            format: uploaded.artifact.format,
            media_type: uploaded.artifact.media_type,
            artifact: uploaded.artifact,
          }] },
          project_id: byId("workflowProject").value || null,
          stages,
          data_sharing_authorized: true,
          paid_execution_authorized: paidExecutionAuthorized,
        }),
      },
    );
    if (session !== dashboardSession) return;
    byId("artifactPipelineForm").reset();
    status.textContent = `Pipeline ${queued.job_id} queued with ${stages.length} model stages.`;
    await loadAgentJobs();
  } catch (error) {
    if (session === dashboardSession) status.textContent = error.message;
  } finally {
    if (session === dashboardSession) button.disabled = !canOperate;
  }
});

byId("proposalForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const modelSelect = byId("proposalModel");
  const selected = modelSelect.selectedOptions[0];
  const workspaceId = byId("proposalWorkspace").value;
  if (!workspaceId || !selected?.value) return;
  try {
    const generated = await api(
      `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/proposals/generate`,
      {
        method: "POST",
        body: JSON.stringify({
          path: byId("proposalPath").value,
          provider: selected.dataset.provider,
          model: selected.value,
          instructions: byId("proposalInstructions").value,
          paid_execution_authorized: consumePaidExecutionAuthorization(),
        }),
      },
    );
    await loadFinancialPolicy();
    const proposalId = generated.proposal.proposal_id;
    const proposal = await api(
      `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/proposals/${encodeURIComponent(proposalId)}`,
    );
    pendingProposal = { workspaceId, proposalId };
    byId("applyProposalButton").disabled = false;
    showResult(
      "proposalDiff",
      `${proposal.path} · ${proposal.generator?.provider || "provider"}/${proposal.generator?.model || "model"}\n\n${proposal.diff || proposal.content}`,
    );
  } catch (error) {
    showResult("proposalDiff", error.message);
  }
});

byId("workspaceTestForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!canOperate) return;
  const session = dashboardSession;
  const workspaceId = byId("proposalWorkspace").value;
  const paths = byId("workspaceTestPaths").value.split(/\r?\n/).map((path) => path.trim()).filter(Boolean);
  if (!workspaceId || !paths.length) {
    showResult("workspaceTestResult", "Select a workspace and enter the Python file paths.");
    return;
  }
  const repair = ["repairWorkspaceButton", "queueRepairButton"].includes(event.submitter?.id);
  const queuedRepair = event.submitter?.id === "queueRepairButton";
  const payload = { paths };
  const environment = byId("workspaceDependencyEnvironment").selectedOptions[0];
  if (environment?.dataset.status === "ready") payload.dependency_environment_id = environment.value;
  if (repair) {
    const model = byId("workspaceRepairModel").selectedOptions[0];
    payload.path = byId("workspaceRepairPath").value.trim();
    const additionalPaths = byId("workspaceRepairPaths").value
      .split(/\r?\n/).map((path) => path.trim()).filter(Boolean);
    if (additionalPaths.length) {
      payload.paths_to_repair = [...new Set([payload.path, ...additionalPaths])];
    }
    if (!model?.value || !paths.includes(payload.path)) {
      showResult("workspaceTestResult", "Choose a repair model and a source file listed above.");
      return;
    }
    payload.provider = model.dataset.provider;
    payload.model = model.value;
    payload.paid_execution_authorized = consumePaidExecutionAuthorization();
  }
  const buttons = byId("workspaceTestForm").querySelectorAll('button[type="submit"]');
  for (const button of buttons) button.disabled = true;
  showResult("workspaceTestResult", "Running workspace tests...");
  try {
    const url = `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/test-runs`;
    const repairUrl = queuedRepair ? `${url}/repair/jobs` : `${url}/repair`;
    const result = await api(repair ? repairUrl : url, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (session !== dashboardSession) return;
    showResult("workspaceTestResult", queuedRepair ? { queued_job: result } : result);
    if (queuedRepair) await loadAgentJobs();
    if (result.proposal || result.proposals?.length) await loadWorkspaceProposals();
  } catch (error) {
    if (session === dashboardSession) showResult("workspaceTestResult", error.message);
  } finally {
    if (session === dashboardSession) {
      for (const button of buttons) button.disabled = !canOperate;
    }
  }
});

byId("applyProposalButton").addEventListener("click", async () => {
  if (!pendingProposal) return;
  try {
    const applied = await api(
      `/api/v1/workspaces/${encodeURIComponent(pendingProposal.workspaceId)}/proposals/${encodeURIComponent(pendingProposal.proposalId)}/apply`,
      { method: "POST" },
    );
    showResult("proposalDiff", JSON.stringify(applied, null, 2));
    pendingProposal = null;
    byId("applyProposalButton").disabled = true;
  } catch (error) {
    showResult("proposalDiff", error.message);
  }
});
