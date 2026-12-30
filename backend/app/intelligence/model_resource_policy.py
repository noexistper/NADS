"""Conservative local model admission from current host and Ollama state."""

import json
import os
import re
import subprocess
import urllib.error
import urllib.request

import psutil

MIB = 1024 * 1024


class LocalModelResourcePolicy:
    def __init__(self, sampler=None):
        self.sampler = sampler or self.sample

    @staticmethod
    def sample(include_residents=True) -> dict:
        memory = psutil.virtual_memory()
        try:
            cpu = psutil.cpu_percent(interval=0.1)
        except (OSError, RuntimeError):
            cpu = 0.0
        gpus = []
        try:
            result = subprocess.run(
                ["nvidia-smi.exe" if os.name == "nt" else "nvidia-smi",
                 "--query-gpu=memory.free,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=3, check=False,
            )
            if result.returncode == 0:
                for line in result.stdout.splitlines()[:8]:
                    values = [item.strip() for item in line.split(",")]
                    if len(values) == 2:
                        gpus.append({"free_mb": int(values[0]), "total_mb": int(values[1])})
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass
        if not include_residents:
            return {"ram_available_mb": int(memory.available / MIB), "cpu_percent": float(cpu),
                    "gpus": gpus, "loaded_models": []}
        base = os.getenv("NADS_OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        loaded = []
        try:
            request = urllib.request.Request(f"{base}/api/ps", method="GET")
            with urllib.request.urlopen(request, timeout=1.5) as response:
                loaded = json.loads(response.read(128_000)).get("models", [])[:32]
        except (OSError, ValueError, urllib.error.URLError):
            pass
        return {"ram_available_mb": int(memory.available / MIB), "cpu_percent": float(cpu),
                "gpus": gpus, "loaded_models": loaded}

    @staticmethod
    def estimate_weight_mb(model) -> int:
        details = model.provider_metadata or {}
        size_bytes = details.get("size_bytes") or details.get("size")
        if isinstance(size_bytes, (int, float)) and size_bytes > 0:
            # Ollama's on-disk size already reflects quantized weights. Keep a
            # modest runtime-overhead allowance; context cache is estimated
            # separately below.
            return max(256, int(size_bytes / MIB * 1.05))
        parameter = str(model.metadata.parameter_size or "")
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([BTM])\s*", parameter, re.IGNORECASE)
        if match:
            count = float(match.group(1)) * {"M": 0.001, "B": 1, "T": 1000}[match.group(2).upper()]
            quant = str(model.metadata.quantization or "").upper()
            bits_match = re.search(r"(?:Q|IQ)([2-8])", quant)
            bits = int(bits_match.group(1)) if bits_match else (16 if "F16" in quant or "BF16" in quant else 8)
            return max(256, int(count * 1_000 * bits / 8 * 1.25))
        return 1024

    def evaluate(self, model, context_tokens: int, state: dict | None = None) -> dict:
        state = state or self.sampler()
        min_ram = _int_setting("NADS_RESOURCE_MIN_FREE_RAM_MB", 1024, 256, 65536)
        max_cpu = _float_setting("NADS_RESOURCE_MAX_CPU_PERCENT", 95.0, 20.0, 100.0)
        reserve = _int_setting("NADS_RESOURCE_GPU_RESERVE_MB", 512, 0, 32768)
        weight_mb = self.estimate_weight_mb(model)
        context_mb = max(128, min(2048, int(context_tokens / 8)))
        gpus = state.get("gpus") or []
        host_model_mb = weight_mb if not gpus else min(2048, max(256, int(weight_mb * 0.2)))
        runtime_gpu_fraction = None
        runtime_gpu_layers = (model.provider_metadata or {}).get("runtime_gpu_layers")
        runtime_total_layers = (model.provider_metadata or {}).get("runtime_total_layers")
        if (isinstance(runtime_gpu_layers, int) and not isinstance(runtime_gpu_layers, bool)
                and runtime_gpu_layers >= 0 and isinstance(runtime_total_layers, int)
                and not isinstance(runtime_total_layers, bool) and runtime_total_layers > 0):
            runtime_gpu_fraction = min(1.0, runtime_gpu_layers / runtime_total_layers)
            if gpus:
                host_model_mb = max(0, int(weight_mb * (1.0 - runtime_gpu_fraction)))
        prefix = f"{model.provider}:".casefold()
        model_id = model.model_id.casefold().removeprefix(prefix)
        loaded = next((item for item in state.get("loaded_models", [])
                       if str(item.get("name") or item.get("model", "")).casefold().removeprefix(prefix) in {
                           model_id, model.name.casefold(),
                       }), None)
        if loaded is not None:
            resident_vram = loaded.get("size_vram")
            resident_size = loaded.get("size")
            if (isinstance(resident_vram, (int, float)) and resident_vram > 0
                    and isinstance(resident_size, (int, float)) and resident_size > 0):
                gpu_fraction = max(0.0, min(1.0, resident_vram / resident_size))
                # Ollama's loaded-model accounting is more current than the
                # inventory's on-disk size estimate. Charge only the estimated
                # CPU-resident share, while retaining explicit RAM/context
                # overhead and the configured minimum free-RAM floor.
                host_model_mb = int(weight_mb * (1.0 - gpu_fraction))
        required_ram_mb = max(min_ram, host_model_mb + 384 + int(context_tokens / 16))
        reasons = []
        if state.get("ram_available_mb", 0) < required_ram_mb:
            reasons.append(f"Available RAM is below the {required_ram_mb} MB model runtime requirement.")
        if state.get("cpu_percent", 0) >= max_cpu:
            reasons.append(f"CPU utilization is at or above the configured {max_cpu:g}% admission limit.")
        estimated_vram_mb = (
            int(weight_mb * runtime_gpu_fraction) + context_mb
            if gpus and runtime_gpu_fraction is not None else weight_mb + context_mb
        )
        if loaded is not None and isinstance(loaded.get("size_vram"), (int, float)) and loaded["size_vram"] > 0:
            estimated_vram_mb = context_mb
            # Ollama's resident allocation already includes the KV cache for
            # its reported context. Do not charge it a second time when the
            # requested context fits inside that resident allocation. If a
            # larger context is requested, admit only the estimated increase.
            resident_context = loaded.get("context_length")
            if (isinstance(resident_context, (int, float))
                    and not isinstance(resident_context, bool) and resident_context > 0):
                if resident_context >= context_tokens:
                    estimated_vram_mb = 0
                else:
                    resident_context_mb = max(128, min(2048, int(resident_context / 8)))
                    estimated_vram_mb = max(0, context_mb - resident_context_mb)
        if gpus and max(item.get("free_mb", 0) for item in gpus) < estimated_vram_mb + reserve:
            reasons.append(f"Available VRAM is below the estimated {estimated_vram_mb + reserve} MB requirement including reserve.")
        return {"eligible": not reasons, "reasons": reasons, "ram_available_mb": state.get("ram_available_mb"),
                "required_ram_mb": required_ram_mb, "estimated_vram_mb": estimated_vram_mb,
                "host_model_estimate_mb": host_model_mb,
                "gpu_available": bool(gpus), "loaded": loaded is not None}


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
