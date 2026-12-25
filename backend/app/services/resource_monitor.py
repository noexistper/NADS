"""Read-only local host and runtime resource sampling for the operator dashboard."""

import json
import os
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import psutil


class ResourceMonitor:
    def __init__(self, jobs, sessions, history=None, provider_manager=None, usage_summary=None):
        self.jobs = jobs
        self.sessions = sessions
        self.history = history
        self.provider_manager = provider_manager
        self.usage_summary = usage_summary

    @staticmethod
    def _gpu() -> dict:
        executable = "nvidia-smi.exe" if os.name == "nt" else "nvidia-smi"
        try:
            result = subprocess.run(
                [executable, "--query-gpu=name,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=3, check=False,
            )
            if result.returncode != 0:
                return {"available": False, "reason": "nvidia-smi_unavailable"}
            devices = []
            for line in result.stdout.splitlines()[:8]:
                fields = [field.strip() for field in line.split(",")]
                if len(fields) == 4:
                    used, total = int(fields[2]), int(fields[3])
                    devices.append({"name": fields[0], "utilization_percent": int(fields[1]),
                                    "memory_used_mb": used, "memory_total_mb": total,
                                    "memory_free_mb": max(0, total - used)})
            return {"available": bool(devices), "devices": devices}
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return {"available": False, "reason": "nvidia-smi_unavailable"}

    @staticmethod
    def _ollama() -> dict:
        base = os.getenv("NADS_OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        request = urllib.request.Request(f"{base}/api/ps", method="GET")
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                payload = json.loads(response.read(256_000))
            models = []
            for model in payload.get("models", [])[:32]:
                models.append({key: model.get(key) for key in ("name", "size", "size_vram", "expires_at")})
            return {"available": True, "models": models}
        except (OSError, ValueError, urllib.error.URLError):
            return {"available": False, "models": []}

    def snapshot(self) -> dict:
        active_jobs = self.jobs.active_payloads()
        active_sessions = self.sessions.list_active()
        recent_sessions = self.sessions.list_recent() if hasattr(self.sessions, "list_recent") else active_sessions
        docker = {"available": False, "running_containers": None}
        try:
            docker_path = Path(os.getenv("NADS_WORKSPACE_DOCKER", ""))
            if docker_path.is_absolute() and docker_path.is_file():
                result = subprocess.run([str(docker_path), "ps", "-q"], capture_output=True,
                                        text=True, timeout=3, check=False)
                if result.returncode == 0:
                    docker = {"available": True, "running_containers": len(result.stdout.splitlines())}
        except (OSError, subprocess.TimeoutExpired):
            pass
        memory = psutil.virtual_memory()
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "model_calls": 0,
                 "ollama_api_cost_usd": 0.0, "cost_scope": "Ollama API usage; local compute electricity is excluded."}
        for session in recent_sessions:
            for task in session.get("tasks", []):
                task_usage = (task.get("result") or {}).get("usage") or {}
                usage["model_calls"] += task_usage.get("calls") or 0
                for token_key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    usage[token_key] += task_usage.get(token_key) or 0
        provider_usage = {"state": "unavailable", "reason": "Execution accounting is not configured."}
        if self.usage_summary is not None:
            try:
                summary = self.usage_summary()
                provider_usage = {
                    "state": "recorded",
                    "recorded_rows": summary["recorded_rows"],
                    "total_matching_rows": summary["total_matching_rows"],
                    "truncated": summary["truncated"],
                    "limit": summary["limit"],
                    "token_usage": summary["token_usage"],
                    "costs_usd": summary["totals"],
                    "cost_records": summary["counts"],
                    "scope": "All owner-attributed provider execution and content-free metering records in the bounded window.",
                }
            except Exception as error:
                provider_usage = {
                    "state": "unknown",
                    "reason": f"Execution accounting could not be read ({type(error).__name__}).",
                }
        snapshot = {
            "sampled_at": datetime.now(timezone.utc).isoformat(),
            "host": {"cpu_percent": psutil.cpu_percent(interval=0.1), "memory_total_bytes": memory.total,
                     "memory_available_bytes": memory.available, "memory_percent": memory.percent},
            "gpu": self._gpu(),
            "ollama": self._ollama(),
            "model_calls": (
                self.provider_manager.model_runtime_states()
                if self.provider_manager is not None else []
            ),
            "provider_usage": provider_usage,
            "docker": docker,
            "agents": {"active_jobs": len(active_jobs), "queued_jobs": sum(
                item.get("status") == "queued" for item in active_jobs),
                "running_jobs": sum(item.get("status") == "running" for item in active_jobs),
                "local_inference": [
                    {"job_id": item.get("job_id"), "status": item.get("status"),
                     "model_id": (item.get("allocation") or {}).get("model_id")
                     or (item.get("request") or {}).get("model")}
                    for item in active_jobs if item.get("status") in {"queued", "running"}
                    and ((item.get("allocation") or {}).get("provider") == "ollama"
                         or (item.get("request") or {}).get("provider") == "ollama"
                         or item.get("synthesizer_provider") == "ollama")
                ]},
            "development": {"active_sessions": len(active_sessions), "queued_tasks": sum(
                task.get("status") == "queued" for session in active_sessions for task in session["tasks"]),
                "usage_recent_sessions": {**usage, "session_count": len(recent_sessions)}},
            "limits": {"agent_worker_concurrency": 1,
                       "ollama_concurrency": 1,
                       "workspace_concurrency": _int_setting("NADS_WORKSPACE_MAX_CONCURRENT", 1, 1, 4),
                       "model_admission": {
                           "minimum_free_ram_mb": _int_setting("NADS_RESOURCE_MIN_FREE_RAM_MB", 1024, 256, 65536),
                           "maximum_cpu_percent": _float_setting("NADS_RESOURCE_MAX_CPU_PERCENT", 95.0, 20.0, 100.0),
                           "gpu_reserve_mb": _int_setting("NADS_RESOURCE_GPU_RESERVE_MB", 512, 0, 32768),
                       }},
        }
        if self.history is not None:
            self.history.add(snapshot)
        return snapshot


def _int_setting(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        return max(minimum, min(int(os.getenv(name, str(default))), maximum))
    except ValueError:
        return default


def _float_setting(name: str, default: float, minimum: float, maximum: float) -> float:
    try:
        return max(minimum, min(float(os.getenv(name, str(default))), maximum))
    except ValueError:
        return default
