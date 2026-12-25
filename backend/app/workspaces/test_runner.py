import asyncio
import io
import ipaddress
import json
import os
import re
import shlex
import tarfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from app.workspaces.service import WorkspaceService
from app.workspaces.runtime_registry import IMAGE_ID, RuntimeRegistry


MAX_SNAPSHOT_BYTES = 1_000_000
MAX_OUTPUT_BYTES = 32_000
MAX_DEPENDENCY_LOCK_BYTES = 128_000
TEST_DEADLINE_SECONDS = 45
DEPENDENCY_ACQUISITION_DEADLINE_SECONDS = 180
DEPENDENCY_ALLOWED_HOSTS = ("pypi.org", "files.pythonhosted.org")


def dependency_proxy_target_allowed(host: str, port: int) -> bool:
    normalized = host.rstrip(".").casefold()
    try:
        ipaddress.ip_address(normalized)
        return False
    except ValueError:
        return normalized in DEPENDENCY_ALLOWED_HOSTS and port == 443


DEPENDENCY_EGRESS_PROXY_BOOTSTRAP = r"""
import ipaddress
import select
import socket
import socketserver
import threading

ALLOWED = {allowed_hosts}

class Proxy(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        line = self.request.recv(4096).split(b'\r\n', 1)[0].decode('ascii', errors='ignore')
        parts = line.split()
        if len(parts) != 3 or parts[0] != 'CONNECT' or not parts[1].count(':') == 1:
            self.request.sendall(b'HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n')
            return
        host, raw_port = parts[1].rsplit(':', 1)
        try:
            port = int(raw_port)
            allowed = host.rstrip('.').casefold() in ALLOWED and port == 443
            if not allowed:
                raise ValueError('destination denied')
            addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            upstream = None
            for family, kind, protocol, _, address in addresses:
                if not ipaddress.ip_address(address[0]).is_global:
                    continue
                try:
                    upstream = socket.socket(family, kind, protocol)
                    upstream.settimeout(8)
                    upstream.connect(address)
                    break
                except OSError:
                    if upstream is not None:
                        upstream.close()
                    upstream = None
            if upstream is None:
                raise OSError('no public destination address')
        except (ValueError, OSError, OverflowError):
            self.request.sendall(b'HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n')
            return
        self.request.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
        self.request.settimeout(None)
        upstream.settimeout(None)
        try:
            while True:
                readable, _, _ = select.select([self.request, upstream], [], [], 20)
                if not readable:
                    break
                for source in readable:
                    data = source.recv(16384)
                    if not data:
                        return
                    (upstream if source is self.request else self.request).sendall(data)
        except OSError:
            pass
        finally:
            upstream.close()

class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 16
    _slots = threading.BoundedSemaphore(16)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

Server(('0.0.0.0', 3128), Proxy).serve_forever()
""".format(allowed_hosts=repr(DEPENDENCY_ALLOWED_HOSTS))

DEPENDENCY_ACQUISITION_BOOTSTRAP = r"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

dependencies = json.load(sys.stdin)
scratch = Path('/scratch/wheels')
wheelhouse = Path('/wheelhouse')
scratch.mkdir(parents=True)
wheelhouse.mkdir(parents=True, exist_ok=True)
os.chmod(wheelhouse, 0o755)
command = [
    sys.executable, '-I', '-m', 'pip', 'download', '--isolated', '--no-cache-dir',
    '--disable-pip-version-check', '--no-input', '--only-binary=:all:',
    '--index-url', 'https://pypi.org/simple', '--proxy', 'http://nads-dependency-proxy:3128',
    '--timeout', '10', '--retries', '1',
    '--dest', str(scratch),
]
command.extend(f"{item['name']}=={item['version']}" for item in dependencies)
try:
    result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=150)
except subprocess.TimeoutExpired:
    print('Package acquisition timed out.', file=sys.stderr)
    raise SystemExit(10)
if result.returncode:
    print('Pinned packages could not be acquired as binary wheels.', file=sys.stderr)
    raise SystemExit(11)
lock = []
for wheel in sorted(scratch.glob('*.whl')):
    with zipfile.ZipFile(wheel) as archive:
        metadata_names = [name for name in archive.namelist() if name.endswith('.dist-info/METADATA')]
        if len(metadata_names) != 1:
            raise SystemExit(12)
        metadata = archive.read(metadata_names[0]).decode('utf-8', errors='strict')
    headers = {}
    for line in metadata.splitlines():
        if not line:
            break
        if ': ' in line:
            key, value = line.split(': ', 1)
            if key in {'Name', 'Version'}:
                headers[key] = value
    if not headers.get('Name') or not headers.get('Version'):
        raise SystemExit(13)
    if not wheel.name.endswith('-py3-none-any.whl') and not wheel.name.endswith('-py2.py3-none-any.whl'):
        print('Only universal pure-Python wheels are currently supported.', file=sys.stderr)
        raise SystemExit(14)
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    shutil.copyfile(wheel, wheelhouse / wheel.name)
    lock.append({'name': headers['Name'], 'version': headers['Version'], 'wheel': wheel.name, 'sha256': digest})
if not lock or len(lock) > 200:
    raise SystemExit(15)
normalized = {}
for item in lock:
    key = re.sub(r'[-_.]+', '-', item['name']).casefold()
    if key in normalized and normalized[key] != item['version']:
        raise SystemExit(16)
    normalized[key] = item['version']
lock.sort(key=lambda item: item['name'].casefold())
lines = [f"{item['name']}=={item['version']} --hash=sha256:{item['sha256']}" for item in lock]
requirements_lock = ('\n'.join(lines) + '\n').encode('utf-8')
lock_bytes = json.dumps(lock, sort_keys=True, separators=(',', ':')).encode('utf-8')
(wheelhouse / 'requirements.lock').write_bytes(requirements_lock)
(wheelhouse / 'lock.json').write_bytes(lock_bytes)
lock_digest = hashlib.sha256(lock_bytes + b'\n' + requirements_lock).hexdigest()
print(json.dumps({'lock': lock, 'lock_sha256': lock_digest}, separators=(',', ':')))
"""

# The command is fixed. Workspace code arrives exclusively as stdin data.
UNITTEST_BOOTSTRAP = """
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

root = Path('/scratch/project')
root.mkdir()
files = json.load(sys.stdin)
wheelhouse = Path('/wheelhouse')
dependency_path = Path('/scratch/dependencies')
if (wheelhouse / 'requirements.lock').is_file():
    import hashlib
    lock_bytes = (wheelhouse / 'lock.json').read_bytes()
    requirements_lock = (wheelhouse / 'requirements.lock').read_bytes()
    expected_lock = os.environ.get('NADS_DEPENDENCY_LOCK_SHA256', '')
    actual_lock = hashlib.sha256(lock_bytes + b'\\n' + requirements_lock).hexdigest()
    if actual_lock != expected_lock:
        print('Approved dependency lock integrity check failed.', file=sys.stderr)
        sys.exit(3)
    lock_data = json.loads(lock_bytes)
    expected_requirements = ''.join(
        f"{item['name']}=={item['version']} --hash=sha256:{item['sha256']}\\n"
        for item in lock_data
    ).encode('utf-8')
    if expected_requirements != requirements_lock:
        print('Approved dependency pins do not match their hashes.', file=sys.stderr)
        sys.exit(3)
    installed = subprocess.run(
        [
            sys.executable, '-I', '-m', 'pip', 'install', '--isolated', '--no-cache-dir',
            '--disable-pip-version-check', '--no-input', '--no-index',
            '--find-links', str(wheelhouse), '--require-hashes', '--no-deps',
            '--target', str(dependency_path), '-r', str(wheelhouse / 'requirements.lock'),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=30,
    )
    if installed.returncode:
        print('Approved offline dependency installation failed.', file=sys.stderr)
        sys.exit(3)
    sys.path.insert(0, str(dependency_path))
for name, content in files.items():
    path = root.joinpath(name)
    if not path.resolve().is_relative_to(root) or path.suffix != '.py':
        sys.exit(2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')
sys.path.insert(0, str(root))
source_root = root / 'src'
if source_root.is_dir() and source_root.resolve().is_relative_to(root):
    sys.path.insert(0, str(source_root))
os.chdir(root)
suite = unittest.defaultTestLoader.discover(str(root / 'tests'), pattern='test*.py')
if suite.countTestCases() == 0:
    print('No unittest cases were discovered.', file=sys.stderr)
    sys.exit(2)
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


class TestRunnerUnavailable(RuntimeError):
    pass


@dataclass
class CommandResult:
    exit_code: int
    output: bytes
    truncated: bool


class WorkspaceTestRunner:
    """Run selected project tests in digest-pinned, network-isolated containers."""

    def __init__(self, *, include_trusted_extensions: bool = False):
        self.include_trusted_extensions = include_trusted_extensions

    def _runtime_registry(self) -> RuntimeRegistry:
        if not self.include_trusted_extensions:
            return RuntimeRegistry()
        from app.database.trusted_extension_repository import trusted_extension_repository
        return RuntimeRegistry(trusted_extensions=trusted_extension_repository.list_all())

    def settings(self, language: str = "python") -> tuple[str, str, str]:
        docker_path = Path(os.getenv("NADS_WORKSPACE_DOCKER", ""))
        try:
            runtime = self._runtime_registry().resolve(language)
        except (ValueError, RuntimeError) as error:
            raise TestRunnerUnavailable(str(error)) from error
        image = runtime.image or ""
        if (
            not docker_path.is_absolute()
            or docker_path.name.lower() not in {"docker", "docker.exe"}
            or not docker_path.is_file()
            or not IMAGE_ID.fullmatch(image)
        ):
            raise TestRunnerUnavailable(
                "Configure a trusted Docker executable and a local test image ID to enable workspace tests."
            )
        configured_host = os.getenv("NADS_WORKSPACE_DOCKER_HOST", "").strip()
        if os.name == "nt":
            if configured_host and not re.fullmatch(
                r"npipe:////\./pipe/[A-Za-z0-9_.-]{1,128}", configured_host,
            ):
                raise TestRunnerUnavailable(
                    "NADS_WORKSPACE_DOCKER_HOST must name a local Windows Docker named pipe."
                )
            host = configured_host or "npipe:////./pipe/docker_engine"
        else:
            if configured_host and (
                not configured_host.startswith("unix:///")
                or ".." in Path(configured_host.removeprefix("unix://")).parts
            ):
                raise TestRunnerUnavailable(
                    "NADS_WORKSPACE_DOCKER_HOST must name a local Unix Docker socket."
                )
            host = configured_host or "unix:///var/run/docker.sock"
        return str(docker_path), image, host

    def snapshot(
        self, service: WorkspaceService, workspace_id: str, paths: list[str], language: str = "python",
    ) -> bytes:
        if language != "python":
            runtime = self._runtime_registry().resolve(language)
            return self._project_archive(service, workspace_id, paths, runtime.name)
        files = {}
        seen = set()
        has_test = False
        size = 0
        for path in paths:
            parts = path.split("/")
            if (
                not path.endswith(".py")
                or any(part.startswith(".") for part in parts)
                or path.casefold() in seen
            ):
                raise ValueError("Select distinct, visible Python source and test files.")
            seen.add(path.casefold())
            has_test |= len(parts) >= 2 and parts[0] == "tests" and parts[-1].startswith("test")
            files[path] = service.read_file(workspace_id, path)["content"]
            size += len(files[path].encode("utf-8"))
            if size > MAX_SNAPSHOT_BYTES:
                raise ValueError("Selected workspace files exceed 1 MB.")
        if not has_test:
            raise ValueError("Select at least one tests/test*.py file.")
        return json.dumps(files, ensure_ascii=False).encode("utf-8")

    def _project_archive(
        self, service: WorkspaceService, workspace_id: str, paths: list[str], language: str,
    ) -> bytes:
        runtime = self._runtime_registry().resolve(language)
        files = {}
        seen = set()
        has_test = False
        size = 0
        allowed_manifests = set(runtime.manifest_files)
        if language in {"javascript", "typescript"}:
            allowed_manifests.update({"package.json", "package-lock.json", "npm-shrinkwrap.json"})
        elif language == "rust":
            allowed_manifests.update({"Cargo.toml", "Cargo.lock"})
        for path in paths:
            parts = path.split("/")
            suffix = Path(path).suffix.casefold()
            if (
                not path or path.startswith("/") or "\\" in path
                or any(part in {"", ".", ".."} or part.startswith(".") for part in parts)
                or path.casefold() in seen
                or (path not in allowed_manifests and suffix not in runtime.source_suffixes)
            ):
                raise ValueError(f"Select distinct visible {language} source, test, and manifest files.")
            seen.add(path.casefold())
            basename = parts[-1]
            has_test |= (
                language == "rust" and basename == "Cargo.toml"
                or any(basename.endswith(test_suffix) for test_suffix in runtime.test_suffixes)
            )
            content = service.read_file(workspace_id, path)["content"]
            data = content.encode("utf-8")
            size += len(data)
            if size > MAX_SNAPSHOT_BYTES:
                raise ValueError("Selected workspace files exceed 1 MB.")
            files[path] = data
        if not has_test:
            raise ValueError(f"Select at least one {language} test file or Cargo.toml.")
        if language == "rust" and "Cargo.toml" not in files:
            raise ValueError("Rust test snapshots must include Cargo.toml.")
        archive_buffer = io.BytesIO()
        with tarfile.open(fileobj=archive_buffer, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for path, data in files.items():
                info = tarfile.TarInfo(path)
                info.size = len(data)
                info.mode = 0o600
                archive.addfile(info, io.BytesIO(data))
        return archive_buffer.getvalue()

    async def run(
        self, payload: bytes, config_directory: str, dependency_volume: str | None = None,
        dependency_lock_sha256: str | None = None, language: str = "python",
    ) -> dict:
        docker, image, host = self.settings() if language == "python" else self.settings(language)
        cli = [docker, "--config", config_directory, "--host", host]
        try:
            info = await self._command(cli + ["info", "--format", "{{.OSType}}"], timeout=5)
        except (OSError, asyncio.TimeoutError, NotImplementedError) as error:
            raise TestRunnerUnavailable("Local Docker Linux engine is unavailable.") from error
        if info.exit_code != 0 or info.output.strip() != b"linux":
            raise TestRunnerUnavailable("Local Docker Linux engine is unavailable.")

        if language != "python":
            return await self._run_registered_runtime(
                docker, image, host, payload, language, config_directory,
            )
        name = f"nads-test-{uuid4().hex}"
        command = cli + [
            "run", "--rm", "--interactive", "--name", name,
            "--pull=never", "--network=none", "--read-only", "--user=65534:65534",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--no-healthcheck",
            "--pids-limit=64", "--memory=256m", "--memory-swap=256m", "--cpus=1",
            "--tmpfs=/scratch:rw,noexec,nosuid,nodev,size=16m,mode=1777",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777",
            "--log-driver=none", "--entrypoint=python", image,
            "-I", "-B", "-c", UNITTEST_BOOTSTRAP,
        ]
        if dependency_volume is not None:
            if (
                not re.fullmatch(r"nads-deps-[a-f0-9]{32}", dependency_volume)
                or not re.fullmatch(r"[0-9a-f]{64}", dependency_lock_sha256 or "")
            ):
                raise ValueError("Dependency environment volume name is invalid.")
            mount_index = command.index("--pull=never")
            command[mount_index:mount_index] = [
                f"--mount=type=volume,source={dependency_volume},target=/wheelhouse,readonly",
                f"--env=NADS_DEPENDENCY_LOCK_SHA256={dependency_lock_sha256}",
            ]
        try:
            result = await self._command(command, timeout=TEST_DEADLINE_SECONDS, payload=payload)
        except (asyncio.TimeoutError, asyncio.CancelledError) as error:
            try:
                cleanup = await self._command(cli + ["rm", "-f", name], timeout=5)
                if cleanup.exit_code != 0 and b"No such container:" not in cleanup.output:
                    raise TestRunnerUnavailable(f"Could not clean up test container {name}.")
            except (OSError, asyncio.TimeoutError):
                raise TestRunnerUnavailable(f"Could not clean up test container {name}.") from error
            if isinstance(error, asyncio.CancelledError):
                raise
            return {"status": "timed_out", "exit_code": None, "output": "", "output_truncated": False}
        except (OSError, NotImplementedError) as error:
            raise TestRunnerUnavailable("Could not launch the isolated test container.") from error
        if result.exit_code in {125, 126, 127}:
            raise TestRunnerUnavailable("Docker could not launch the configured test image.")
        return {
            "status": "passed" if result.exit_code == 0 else "failed",
            "exit_code": result.exit_code,
            "output": result.output.decode("utf-8", errors="replace"),
            "output_truncated": result.truncated,
        }

    async def _run_registered_runtime(
        self, docker: str, image: str, host: str, payload: bytes, language: str,
        config_directory: str,
    ) -> dict:
        runtime = self._runtime_registry().resolve(language)
        cli = [docker, "--config", config_directory, "--host", host]
        # All file names are revalidated before being used as shell arguments.
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as archive:
            members = archive.getmembers()
            if not members or len(members) > 100 or any(
                not member.isfile() or member.name.startswith("/")
                or "\\" in member.name or any(part in {"", ".", ".."} for part in member.name.split("/"))
                for member in members
            ):
                raise ValueError("Runtime file snapshot is invalid.")
            if sum(member.size for member in members) > MAX_SNAPSHOT_BYTES:
                raise ValueError("Runtime file snapshot exceeds 1 MB.")
        if language == "rust":
            script = (
                "set -eu; mkdir -p /scratch/project; tar -xf - -C /scratch/project; "
                "cd /scratch/project; "
                "if [ ! -f Cargo.lock ]; then cargo generate-lockfile --offline; fi; "
                "exec cargo test --offline --locked --target-dir /scratch/target"
            )
            memory, deadline, scratch, executable_scratch = "768m", 180, "128m", True
        elif language in {"javascript", "typescript"}:
            tests = [member.name for member in members if any(
                member.name.rsplit("/", 1)[-1].endswith(suffix) for suffix in runtime.test_suffixes
            )]
            if not tests:
                raise ValueError(f"No {language} test files were supplied.")
            type_flag = "--experimental-strip-types " if language == "typescript" else ""
            test_args = " ".join(shlex.quote(path) for path in sorted(tests))
            script = (
                "set -eu; mkdir -p /scratch/project; tar -xf - -C /scratch/project; "
                f"cd /scratch/project; exec node {type_flag}--test {test_args}"
            )
            memory, deadline, scratch, executable_scratch = "256m", TEST_DEADLINE_SECONDS, "32m", False
        else:
            tests = [member.name for member in members if any(
                member.name.rsplit("/", 1)[-1].endswith(suffix) for suffix in runtime.test_suffixes
            )]
            if not tests:
                raise ValueError(f"No {language} test files were supplied.")
            test_command = " ".join(shlex.quote(argument) for argument in runtime.test_command)
            script = (
                "set -eu; mkdir -p /scratch/project; tar -xf - -C /scratch/project; "
                f"cd /scratch/project; exec {test_command}"
            )
            memory = f"{runtime.memory_mb}m"
            deadline = runtime.timeout_seconds
            scratch = f"{runtime.scratch_mb}m"
            executable_scratch = False
        scratch_exec = "exec" if executable_scratch else "noexec"
        name = f"nads-{language}-{uuid4().hex}"
        command = cli + [
            "run", "--rm", "--interactive", "--name", name, "--pull=never", "--network=none",
            "--read-only", "--user=65534:65534", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--no-healthcheck", "--pids-limit=64",
            f"--memory={memory}", f"--memory-swap={memory}", "--cpus=1",
            f"--tmpfs=/scratch:rw,{scratch_exec},nosuid,nodev,size={scratch},mode=1777",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777",
            "--log-driver=none", "--entrypoint=/bin/sh", image,
            "-c", script,
        ]
        try:
            result = await self._command(command, timeout=deadline, payload=payload)
        except (asyncio.TimeoutError, asyncio.CancelledError) as error:
            try:
                await self._command(cli + ["rm", "-f", name], timeout=5)
            except (OSError, asyncio.TimeoutError):
                raise TestRunnerUnavailable(f"Could not clean up runtime container {name}.") from error
            if isinstance(error, asyncio.CancelledError):
                raise
            return {"status": "timed_out", "exit_code": None, "output": "", "output_truncated": False}
        except (OSError, NotImplementedError) as error:
            raise TestRunnerUnavailable("Could not launch the isolated runtime container.") from error
        if result.exit_code in {125, 126, 127}:
            raise TestRunnerUnavailable("Docker could not launch the configured runtime image.")
        return {
            "status": "passed" if result.exit_code == 0 else "failed",
            "exit_code": result.exit_code,
            "output": result.output.decode("utf-8", errors="replace"),
            "output_truncated": result.truncated,
        }

    async def acquire_dependencies(
        self, dependencies: list[dict[str, str]], volume_name: str, config_directory: str,
    ) -> dict:
        """Acquire pure-Python wheels into a named volume after an explicit API approval."""
        docker, image, host = self.settings()
        if not re.fullmatch(r"nads-deps-[a-f0-9]{32}", volume_name):
            raise ValueError("Dependency environment volume name is invalid.")
        cli = [docker, "--config", config_directory, "--host", host]
        created = await self._command(
            cli + ["volume", "create", "--label", "com.nads.managed=true", volume_name], timeout=10,
        )
        if created.exit_code != 0:
            raise TestRunnerUnavailable("Could not create an isolated dependency volume.")
        network_name = f"nads-egress-{uuid4().hex}"
        proxy_name = f"nads-egress-proxy-{uuid4().hex}"
        network_created = False
        proxy_started = False
        try:
            network = await self._command(
                cli + ["network", "create", "--internal", "--label", "com.nads.managed=true", network_name],
                timeout=10,
            )
            if network.exit_code != 0:
                raise TestRunnerUnavailable("Could not create the isolated internal dependency network.")
            network_created = True
            proxy = await self._command(cli + [
                "run", "--detach", "--name", proxy_name, "--pull=never", "--network=bridge",
                "--read-only", "--user=65534:65534", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--no-healthcheck", "--pids-limit=32",
                "--memory=64m", "--memory-swap=64m", "--cpus=0.25",
                "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=1m,mode=1777", "--log-driver=none",
                "--entrypoint=python", image, "-I", "-B", "-c", DEPENDENCY_EGRESS_PROXY_BOOTSTRAP,
            ], timeout=10)
            if proxy.exit_code != 0:
                raise TestRunnerUnavailable("Could not start the restricted dependency egress proxy.")
            proxy_started = True
            attached = await self._command(
                cli + ["network", "connect", "--alias", "nads-dependency-proxy", network_name, proxy_name],
                timeout=10,
            )
            if attached.exit_code != 0:
                raise TestRunnerUnavailable("Could not attach the egress proxy to the isolated network.")
            ready = False
            for _ in range(20):
                probe = await self._command(cli + [
                    "exec", proxy_name, "python", "-I", "-c",
                    "import socket; s=socket.create_connection(('127.0.0.1',3128),timeout=1); s.sendall(b'GET /\\r\\n'); s.recv(64); s.close()",
                ], timeout=2)
                if probe.exit_code == 0:
                    ready = True
                    break
                await asyncio.sleep(0.1)
            if not ready:
                raise TestRunnerUnavailable("Restricted dependency egress proxy did not become ready.")
            command = cli + [
                "run", "--rm", "--interactive", f"--network={network_name}", "--pull=never",
                "--read-only", "--user=0:0", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                "--no-healthcheck", "--pids-limit=64", "--memory=256m", "--memory-swap=256m",
                "--cpus=1", "--tmpfs=/scratch:rw,noexec,nosuid,nodev,size=64m,mode=1777",
                f"--mount=type=volume,source={volume_name},target=/wheelhouse",
                "--log-driver=none", "--entrypoint=python", image,
                "-I", "-B", "-c", DEPENDENCY_ACQUISITION_BOOTSTRAP,
            ]
            result = await self._command(
                command,
                timeout=DEPENDENCY_ACQUISITION_DEADLINE_SECONDS,
                payload=json.dumps(dependencies, ensure_ascii=True).encode("utf-8"),
                output_limit=MAX_DEPENDENCY_LOCK_BYTES,
            )
            if result.exit_code != 0 or result.truncated:
                detail = result.output.decode("utf-8", errors="replace")[-1000:]
                raise ValueError(detail or "Pinned dependency wheel acquisition failed.")
            acquisition = json.loads(result.output)
            lock = acquisition.get("lock") if isinstance(acquisition, dict) else None
            lock_sha256 = acquisition.get("lock_sha256") if isinstance(acquisition, dict) else None
            if not isinstance(lock, list) or not lock or len(lock) > 200:
                raise ValueError("Acquired dependency lock is invalid.")
            if not isinstance(lock_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", lock_sha256):
                raise ValueError("Acquired dependency lock digest is invalid.")
            for item in lock:
                if (
                    not isinstance(item, dict)
                    or set(item) != {"name", "version", "wheel", "sha256"}
                    or not isinstance(item.get("name"), str)
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", item["name"])
                    or not isinstance(item.get("version"), str)
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.!+_-]{0,127}", item["version"])
                    or not isinstance(item.get("wheel"), str)
                    or not re.fullmatch(r"[A-Za-z0-9_.+-]{1,200}\.whl", item["wheel"])
                    or not isinstance(item.get("sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                ):
                    raise ValueError("Acquired dependency lock contains invalid data.")
            return {"lock": lock, "lock_sha256": lock_sha256}
        except (Exception, asyncio.CancelledError):
            try:
                await self._command(cli + ["volume", "rm", volume_name], timeout=10)
            except (OSError, asyncio.TimeoutError):
                pass
            raise
        finally:
            cleanup_failed = False
            if proxy_started:
                try:
                    cleaned = await self._command(cli + ["rm", "-f", proxy_name], timeout=10)
                    cleanup_failed |= cleaned.exit_code != 0 and b"No such container:" not in cleaned.output
                except (OSError, asyncio.TimeoutError):
                    cleanup_failed = True
            if network_created:
                try:
                    cleaned = await self._command(cli + ["network", "rm", network_name], timeout=10)
                    cleanup_failed |= cleaned.exit_code != 0 and b"not found" not in cleaned.output.lower()
                except (OSError, asyncio.TimeoutError):
                    cleanup_failed = True
            if cleanup_failed:
                try:
                    await self._command(cli + ["volume", "rm", volume_name], timeout=10)
                except (OSError, asyncio.TimeoutError):
                    pass
                raise TestRunnerUnavailable("Could not clean up the temporary dependency egress boundary.")

    async def verify_dependencies(
        self, dependencies: list[dict[str, str]], config_directory: str,
    ) -> dict:
        """Check exact pins in the trusted image without installing or downloading."""
        encoded_dependencies = json.dumps(dependencies, ensure_ascii=True)
        source = f"""import importlib.metadata
import unittest

DEPENDENCIES = {encoded_dependencies}

class PinnedDependencies(unittest.TestCase):
    def test_requested_packages_are_preinstalled_at_exact_versions(self):
        errors = []
        for dependency in DEPENDENCIES:
            try:
                installed = importlib.metadata.version(dependency['name'])
            except importlib.metadata.PackageNotFoundError:
                errors.append(f"{{dependency['name']}} is not preinstalled")
                continue
            if installed != dependency['version']:
                errors.append(
                    f"{{dependency['name']}}: expected {{dependency['version']}}, found {{installed}}"
                )
        self.assertFalse(errors, "; ".join(errors))

if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(PinnedDependencies)
    )
    raise SystemExit(0 if result.wasSuccessful() else 1)
"""
        payload = json.dumps(
            {"tests/test_nads_dependency_check.py": source}, ensure_ascii=False,
        ).encode("utf-8")
        return await self.run(payload, config_directory)

    @staticmethod
    async def _command(
        command: list[str], timeout: int, payload: bytes | None = None,
        output_limit: int = MAX_OUTPUT_BYTES,
    ) -> CommandResult:
        environment = {
            key: os.environ[key]
            for key in ("SystemRoot", "WINDIR", "PATH", "TEMP", "TMP")
            if key in os.environ
        }
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE if payload is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=environment,
        )

        async def send_input():
            if payload is None:
                return
            try:
                process.stdin.write(payload)
                await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                process.stdin.close()

        async def collect_output():
            output = bytearray()
            truncated = False
            while chunk := await process.stdout.read(4096):
                available = output_limit - len(output)
                truncated |= len(chunk) > available
                output.extend(chunk[:available])
            return bytes(output), truncated

        async def exchange():
            _, (output, truncated) = await asyncio.gather(send_input(), collect_output())
            return CommandResult(await process.wait(), output, truncated)

        try:
            return await asyncio.wait_for(exchange(), timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(process.communicate(), timeout=2)
                except asyncio.TimeoutError:
                    pass
            raise


workspace_test_runner = WorkspaceTestRunner(include_trusted_extensions=True)
