import subprocess
import sys
import time
from pathlib import Path

from app.providers.local_inference_lease import LocalInferenceLease


def test_host_local_inference_lease_excludes_other_process_and_recovers_after_crash():
    backend = Path(__file__).resolve().parents[1] / "backend"
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from app.providers.local_inference_lease import LocalInferenceLease; "
            "lease=LocalInferenceLease.try_acquire(); "
            "print('acquired' if lease else 'busy', flush=True); input()",
        ],
        cwd=backend,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "acquired"
        assert LocalInferenceLease.try_acquire() is None
        child.kill()
        child.wait(timeout=5)
        lease = None
        deadline = time.monotonic() + 2
        while lease is None and time.monotonic() < deadline:
            lease = LocalInferenceLease.try_acquire()
            if lease is None:
                time.sleep(0.05)
        assert lease is not None
        lease.release()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
