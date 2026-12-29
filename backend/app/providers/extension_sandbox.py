"""One-shot Docker isolation for trusted Python provider extensions.

Extension source and requests cross the boundary as bounded JSON on stdin.
The worker has no host mounts, no inherited host environment, a read-only root,
bounded scratch, an unprivileged identity and per-call resource/time limits.
Managed endpoint access is available only through an exact-host CONNECT proxy
on an internal Docker network. No package acquisition occurs here.
"""

import asyncio
import base64
import ipaddress
import json
import os
import re
import shutil
import stat
import tempfile
from urllib.parse import urlsplit
from uuid import uuid4

from app.workspaces.test_runner import WorkspaceTestRunner, TestRunnerUnavailable
from app.providers.base import BaseProvider


MAX_SOURCE_BYTES = 16_777_216
MAX_REQUEST_BYTES = 17_000_000
MAX_RESPONSE_BYTES = 10_000_000
EXTENSION_TIMEOUT_SECONDS = 45
EXTENSION_MEMORY = "256m"
EXTENSION_SCRATCH = "16m"
EXTENSION_PIDS = "32"
EXTENSION_CPU = "1"
PROVIDER_METHODS = frozenset({
    "is_available", "authentication_status", "availability_scope", "adapter_contract",
    "discover_models", "generate", "stream_generate", "cancel_execution", "embed",
    "transcribe_audio", "synthesize_speech", "generate_video", "execute_operation",
    "get_resource_report", "get_usage_report", "get_pricing_report",
    "get_rate_limit_report", "unload_model", "get_provider_info",
})


WORKER_BOOTSTRAP = r'''import asyncio, base64, contextlib, io, json, sys, types

def decode(value):
    if isinstance(value, dict):
        if set(value) == {"$nads_bytes"}:
            return base64.b64decode(value["$nads_bytes"], validate=True)
        return {key: decode(item) for key, item in value.items()}
    if isinstance(value, list): return [decode(item) for item in value]
    return value

def encode(value):
    if isinstance(value, bytes): return {"$nads_bytes": base64.b64encode(value).decode("ascii")}
    if value is None or isinstance(value, (str, int, float, bool)): return value
    if isinstance(value, list): return [encode(item) for item in value]
    if isinstance(value, tuple): return [encode(item) for item in value]
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value): raise TypeError("response keys must be strings")
        return {key: encode(item) for key, item in value.items()}
    if hasattr(value, "__aiter__"):
        async def collect():
            rows = []
            async for item in value:
                if len(rows) >= 100000: raise ValueError("stream event limit exceeded")
                rows.append(encode(item))
            return rows
        return value
    raise TypeError("extension response is not finite JSON or bytes")

class BaseProvider:
    provider_name = "unknown"; provider_protocol = "unspecified"; execution_scope = "external"
    complete_inventory = False; inventory_kind = None; model_provider_type = None
    uses_managed_connection = False; adapter_operations = ()
    operation_capability_requirements = {"generation": None}
    supports_streaming = False; supports_image_input = False; supports_cancellation = False
    supports_resource_reporting = False; supports_usage_reporting = False
    supports_pricing_reporting = False; supports_rate_limit_reporting = False
    supports_model_unloading = False
    async def is_available(self): raise NotImplementedError()
    async def discover_models(self): raise NotImplementedError()
    async def generate(self, model, prompt, **kwargs): raise NotImplementedError()
    async def stream_generate(self, model, prompt, **kwargs): raise NotImplementedError()
    async def cancel_execution(self, execution_id): raise NotImplementedError()
    async def embed(self, model, inputs, **kwargs): raise NotImplementedError()
    async def transcribe_audio(self, model, audio, mime_type, **kwargs): raise NotImplementedError()
    async def synthesize_speech(self, model, text, voice, response_format, **kwargs): raise NotImplementedError()
    async def generate_video(self, model, prompt, **kwargs): raise NotImplementedError()
    async def execute_operation(self, model, operation, input_payload, **kwargs): raise NotImplementedError()
    async def get_resource_report(self): raise NotImplementedError()
    async def get_usage_report(self): raise NotImplementedError()
    async def get_pricing_report(self): raise NotImplementedError()
    async def get_rate_limit_report(self): raise NotImplementedError()
    async def unload_model(self, model): raise NotImplementedError()
    def authentication_status(self): return "unknown"
    def availability_scope(self): return "provider_endpoint_probe"
    def adapter_contract(self):
        declared = set(self.adapter_operations)
        generic = getattr(self.__class__, "execute_operation", None) is not BaseProvider.execute_operation
        operations = set(declared if generic else ())
        flags = {
            "image_input": ("generate", self.supports_image_input),
            "streaming": ("stream_generate", self.supports_streaming),
            "cancellation": ("cancel_execution", self.supports_cancellation),
            "resource_reporting": ("get_resource_report", self.supports_resource_reporting),
            "usage_reporting": ("get_usage_report", self.supports_usage_reporting),
            "pricing_reporting": ("get_pricing_report", self.supports_pricing_reporting),
            "rate_limit_reporting": ("get_rate_limit_report", self.supports_rate_limit_reporting),
            "model_unloading": ("unload_model", self.supports_model_unloading),
        }
        feature = {}
        for name, (method, claimed) in flags.items():
            implemented = getattr(self.__class__, method, None) is not getattr(BaseProvider, method, None)
            feature[name] = bool(claimed and implemented)
            if claimed and implemented: operations.add(name if name == "image_input" else method)
        for name, method in (("generation", "generate"), ("embeddings", "embed"),
            ("audio_transcription", "transcribe_audio"), ("speech_generation", "synthesize_speech"),
            ("video_generation", "generate_video")):
            if getattr(self.__class__, method, None) is not getattr(BaseProvider, method, None): operations.add(name)
        requirements = {}
        for name, cap in getattr(self, "operation_capability_requirements", {}).items():
            if isinstance(name, str) and name in operations and (cap is None or isinstance(cap, str)):
                requirements[name] = cap
        return {"contract_version":"1", "protocol":self.provider_protocol,
            "operations":sorted(operations), "operation_capability_requirements":requirements,
            "generic_operations":sorted(declared if generic else ()),
            "managed_connection":self.uses_managed_connection is True,
            **feature, "contract_warnings":[]}
    def connection_configuration(self):
        if self.uses_managed_connection is not True: raise ValueError("managed connection is not enabled")
        value = json.loads(__import__("os").environ.get("NADS_MANAGED_CONNECTION_JSON", "null"))
        if not isinstance(value, dict) or value.get("protocol") != self.provider_protocol:
            raise ValueError("managed provider connection is unavailable or mismatched")
        return value
    def get_provider_info(self):
        return {"provider":self.provider_name,"type":"ai_provider",
            "authentication_status":self.authentication_status(),
            "availability_scope":self.availability_scope(),"adapter_contract":self.adapter_contract()}

base = types.ModuleType("app.providers.base"); base.BaseProvider = BaseProvider
for name in ("app", "app.providers"):
    module = types.ModuleType(name); module.__path__ = []
    sys.modules[name] = module
sys.modules["app.providers.base"] = base

request = json.loads(sys.stdin.buffer.readline(MAX_REQUEST + 1))
if len(json.dumps(request, separators=(",", ":")).encode()) > MAX_REQUEST: raise SystemExit(20)
if isinstance(request.get("connection"), dict):
    __import__("os").environ["NADS_MANAGED_CONNECTION_JSON"] = json.dumps(request["connection"], separators=(",", ":"))
source = base64.b64decode(request["source"], validate=True)
if len(source) > 16777216: raise SystemExit(21)
namespace = {"__name__":"nads_trusted_extension_worker", "__file__":"/extension/source.py"}
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    exec(compile(source, namespace["__file__"], "exec", dont_inherit=True), namespace)
entry = request["entrypoint"]
provider_type = namespace.get(entry)
if not isinstance(provider_type, type) or not issubclass(provider_type, BaseProvider): raise SystemExit(22)
provider = provider_type(**decode(request.get("constructor_kwargs", {})))
if provider.provider_name != request["provider_name"] or provider.provider_protocol != request["protocol"]: raise SystemExit(23)
contract = provider.adapter_contract()
if sorted(set(contract.get("operations", []))) != sorted(request["expected_operations"]): raise SystemExit(24)
if sorted(set(contract.get("generic_operations", []))) != sorted(request["expected_generic_operations"]): raise SystemExit(25)
if json.dumps(contract, sort_keys=True, separators=(",", ":")) != json.dumps(request["expected_contract"], sort_keys=True, separators=(",", ":")): raise SystemExit(26)
expected_metadata = request["expected_metadata"]
for name in ("execution_scope", "complete_inventory", "inventory_kind", "model_provider_type", "uses_managed_connection"):
    actual = getattr(provider, name, False if name in {"complete_inventory", "uses_managed_connection"} else None)
    expected = expected_metadata.get(name, "external" if name == "execution_scope" else False if name in {"complete_inventory", "uses_managed_connection"} else None)
    if actual != expected: raise SystemExit(27)
async def invoke():
    action = request["action"]
    if action == "inspect": return {"contract":provider.adapter_contract(), "provider_name":provider.provider_name,
        "protocol":provider.provider_protocol, "execution_scope":getattr(provider,"execution_scope","external"),
        "complete_inventory":bool(getattr(provider,"complete_inventory",False)),
        "inventory_kind":getattr(provider,"inventory_kind",None), "model_provider_type":getattr(provider,"model_provider_type",None)}
    method = request["method"]
    if method not in request["allowed_methods"]: raise ValueError("method is not allowed by the worker protocol")
    target = getattr(provider, method, None)
    if not callable(target): raise ValueError("extension method is unavailable")
    value = target(*decode(request.get("args", [])), **decode(request.get("kwargs", {})))
    if hasattr(value, "__await__"): value = await value
    if hasattr(value, "__aiter__"):
        events = []
        async for event in value:
            if len(events) >= 100000: raise ValueError("stream event limit exceeded")
            events.append(encode(event))
        return events
    return encode(value)
try:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        result = asyncio.run(invoke())
    packet = {"ok":True,"result":result}
except BaseException as error:
    packet = {"ok":False,"error_type":type(error).__name__,"error":str(error)[:1000]}
encoded = json.dumps(packet, separators=(",", ":"), allow_nan=False).encode()
if len(encoded) > 10000000: raise SystemExit(24)
sys.__stdout__.buffer.write(encoded + b"\n")
'''.replace("MAX_REQUEST", str(MAX_REQUEST_BYTES))


PROXY_BOOTSTRAP = r'''import ipaddress, select, socket, socketserver, sys, threading
from urllib.parse import urlsplit
HOST=sys.argv[1].rstrip(".").casefold(); PORT=int(sys.argv[2]); LOCAL=sys.argv[3]=="1"
class Proxy(socketserver.BaseRequestHandler):
 def handle(self):
  self.request.settimeout(5)
  header=b""
  while b"\r\n\r\n" not in header and len(header)<=32768:
   chunk=self.request.recv(min(4096,32769-len(header)))
   if not chunk: return
   header+=chunk
  if b"\r\n\r\n" not in header:
   self.request.sendall(b"HTTP/1.1 431 Request Header Fields Too Large\r\nConnection: close\r\n\r\n"); return
  line=header.split(b"\r\n",1)[0].decode("ascii",errors="ignore").split()
  if len(line)!=3:
   self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n"); return
  tunnel=line[0]=="CONNECT"
  if tunnel:
   if line[1].count(":")!=1:
    self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n"); return
   host,raw=line[1].rsplit(":",1)
   path=None
  else:
   parsed=urlsplit(line[1])
   host=(parsed.hostname or "").casefold(); raw=str(parsed.port or 80)
   path=(parsed.path or "/")+("?"+parsed.query if parsed.query else "")
   fields=header.split(b"\r\n\r\n",1)[0].split(b"\r\n")[1:]
   hosts=[item.split(b":",1)[1].strip().decode("ascii",errors="ignore") for item in fields if item.lower().startswith(b"host:")]
   if len(hosts)!=1 or hosts[0].casefold().rstrip(".") not in {HOST,HOST+":"+str(PORT)}:
    self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n"); return
  try:
   port=int(raw)
   if host.rstrip(".").casefold()!=HOST or port!=PORT or (not tunnel and (not LOCAL or parsed.scheme!="http")): raise ValueError()
   upstream=None
   for family,kind,proto,_,addr in socket.getaddrinfo(HOST,PORT,type=socket.SOCK_STREAM):
    ip=ipaddress.ip_address(addr[0])
    if not ip.is_global and not (LOCAL and ip.is_private and not ip.is_loopback and not ip.is_link_local and not ip.is_reserved): continue
    try:
     upstream=socket.socket(family,kind,proto); upstream.settimeout(8); upstream.connect(addr); break
    except OSError:
     if upstream: upstream.close()
     upstream=None
   if upstream is None: raise OSError()
  except (ValueError,OSError,OverflowError):
   self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n"); return
  if tunnel:
   self.request.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
  else:
   rewritten=(line[0]+" "+path+" "+line[2]+"\r\n").encode("ascii")
   tail=header.split(b"\r\n",1)[1]
   upstream.sendall(rewritten+tail)
  self.request.settimeout(None); upstream.settimeout(None)
  try:
   while True:
    ready,_,_=select.select([self.request,upstream],[],[],20)
    if not ready: return
    for source in ready:
     data=source.recv(16384)
     if not data: return
     (upstream if source is self.request else self.request).sendall(data)
  except OSError: pass
  finally: upstream.close()
class Server(socketserver.ThreadingTCPServer):
 allow_reuse_address=True; daemon_threads=True; request_queue_size=8
 def __init__(self,*args,**kwargs):
  self.slots=threading.BoundedSemaphore(8); super().__init__(*args,**kwargs)
 def process_request(self,request,client_address):
  self.slots.acquire()
  try: super().process_request(request,client_address)
  except BaseException: self.slots.release(); raise
 def process_request_thread(self,request,client_address):
  try: super().process_request_thread(request,client_address)
  finally: self.slots.release()
Server(("0.0.0.0",3128),Proxy).serve_forever()
'''


def managed_endpoint(connection: dict | None) -> tuple[str, int, bool] | None:
    if connection is None:
        return None
    endpoint = connection.get("endpoint")
    if not isinstance(endpoint, str) or len(endpoint) > 2048:
        raise ValueError("Managed connection endpoint is invalid.")
    parsed = urlsplit(endpoint)
    if not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Isolated extensions require a managed endpoint without URL credentials.")
    try:
        port = parsed.port or 443
    except ValueError as error:
        raise ValueError("Managed endpoint port is invalid.") from error
    original_host = parsed.hostname.rstrip(".").casefold()
    local = parsed.scheme == "http" and original_host in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not local:
        raise ValueError("Remote isolated extension endpoints must use HTTPS; HTTP is limited to configured loopback.")
    host = "host.docker.internal" if local else original_host
    if not re.fullmatch(r"[a-z0-9.-]{1,253}", host) or port not in range(1, 65536):
        raise ValueError("Managed endpoint host or port is invalid.")
    return host, port, local


def _json_value(value, depth=0):
    if depth > 64:
        raise ValueError("Extension request nesting exceeds the 64-level limit.")
    if isinstance(value, bytes):
        if len(value) > 8_000_000:
            raise ValueError("Extension request binary value exceeds the 8 MB limit.")
        return {"$nads_bytes": base64.b64encode(value).decode("ascii")}
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and not __import__("math").isfinite(value):
            raise ValueError("Extension requests must contain finite JSON values.")
        return value
    if isinstance(value, (list, tuple)):
        return [_json_value(item, depth + 1) for item in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: _json_value(item, depth + 1) for key, item in value.items()}
    raise ValueError("Extension requests must contain finite JSON values or bounded bytes.")


def _decode_value(value, depth=0):
    if depth > 64:
        raise ValueError("Isolated extension response nesting exceeds the 64-level limit.")
    if isinstance(value, dict):
        if set(value) == {"$nads_bytes"}:
            try:
                data = base64.b64decode(value["$nads_bytes"], validate=True)
            except (ValueError, TypeError) as error:
                raise ValueError("Isolated extension returned invalid binary data.") from error
            if len(data) > 8_000_000:
                raise ValueError("Isolated extension response binary value exceeds the 8 MB limit.")
            return data
        if any(not isinstance(key, str) for key in value):
            raise ValueError("Isolated extension response object keys must be strings.")
        return {key: _decode_value(item, depth + 1) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode_value(item, depth + 1) for item in value]
    if isinstance(value, float) and not __import__("math").isfinite(value):
        raise ValueError("Isolated extension response must contain finite JSON values.")
    if value is not None and not isinstance(value, (str, int, float, bool)):
        raise ValueError("Isolated extension response contains an unsupported value.")
    return value


def _read_verified_source(path, expected_digest):
    from pathlib import Path
    import hashlib

    source_path = Path(path)
    if source_path.is_symlink():
        raise PermissionError("Trusted extension source must not be a symbolic link.")
    try:
        with source_path.open("rb") as source_file:
            details = os.fstat(source_file.fileno())
            if not stat.S_ISREG(details.st_mode) or details.st_size > MAX_SOURCE_BYTES:
                raise PermissionError("Trusted extension source file is invalid or oversized.")
            source = source_file.read(MAX_SOURCE_BYTES + 1)
    except OSError as error:
        raise PermissionError("Trusted extension source is unavailable.") from error
    if len(source) > MAX_SOURCE_BYTES or hashlib.sha256(source).hexdigest() != expected_digest:
        raise PermissionError("Trusted extension source digest changed after operator approval.")
    return source


class IsolatedExtensionProvider(BaseProvider):
    """Provider protocol proxy; every extension callback runs in Docker."""

    _nads_isolated_extension = True

    def __init__(self, *, extension_id: str, manifest: dict, source_path: str,
                 package_digest: str, sandbox=None, trust_repository=None):
        import hashlib
        from pathlib import Path

        self.extension_id = extension_id
        self.source_path = Path(source_path).resolve(strict=True)
        self.package_digest = package_digest
        self.provider_name = str(manifest["provider_name"])
        self.provider_protocol = str(manifest["protocol"])
        self.manifest_operations = tuple(manifest["operations"])
        self.metadata = dict(manifest.get("metadata") or {})
        self.execution_scope = self.metadata.get("execution_scope", "external")
        self.complete_inventory = self.metadata.get("complete_inventory", False) is True
        self.inventory_kind = self.metadata.get("inventory_kind")
        self.model_provider_type = self.metadata.get("model_provider_type")
        self.uses_managed_connection = self.metadata.get("managed_connection", False) is True
        self.adapter_operations = tuple(self.metadata.get("generic_operations", []))
        self.operation_capability_requirements = (
            {"generation": None} if "generation" in self.manifest_operations else {}
        )
        self.operation_capability_requirements.update(
            dict(self.metadata.get("operation_capability_requirements") or {})
        )
        self.supports_streaming = "stream_generate" in manifest["operations"]
        self.supports_image_input = "image_input" in manifest["operations"]
        self.supports_cancellation = "cancel_execution" in manifest["operations"]
        self.supports_resource_reporting = "get_resource_report" in manifest["operations"]
        self.supports_usage_reporting = "get_usage_report" in manifest["operations"]
        self.supports_pricing_reporting = "get_pricing_report" in manifest["operations"]
        self.supports_rate_limit_reporting = "get_rate_limit_report" in manifest["operations"]
        self.supports_model_unloading = "unload_model" in manifest["operations"]
        self._hashlib = hashlib
        self._sandbox = sandbox or TrustedExtensionSandbox()
        self._trust_repository = trust_repository
        self._contract = self._manifest_contract(manifest)

    def _manifest_contract(self, manifest):
        operations = manifest["operations"]
        generic = self.metadata.get("generic_operations", [])
        if not isinstance(generic, list) or any(item not in operations for item in generic):
            raise ValueError("Trusted extension generic operation metadata is invalid.")
        requirements = self.operation_capability_requirements
        if any(item not in operations for item in requirements):
            raise ValueError("Trusted extension capability requirements must reference declared operations.")
        return {
            "contract_version": "1", "protocol": self.provider_protocol,
            "operations": sorted(set(operations)),
            "operation_capability_requirements": requirements,
            "generic_operations": sorted(set(generic)),
            "managed_connection": self.uses_managed_connection,
            "image_input": self.supports_image_input, "streaming": self.supports_streaming,
            "cancellation": self.supports_cancellation,
            "resource_reporting": self.supports_resource_reporting,
            "usage_reporting": self.supports_usage_reporting,
            "pricing_reporting": self.supports_pricing_reporting,
            "rate_limit_reporting": self.supports_rate_limit_reporting,
            "model_unloading": self.supports_model_unloading,
            "contract_warnings": [],
        }

    def adapter_contract(self):
        return dict(self._contract)

    def authentication_status(self):
        if not self.uses_managed_connection:
            return "unknown"
        from app.database.provider_connection_repository import provider_connection_repository
        connection = provider_connection_repository.get(self.provider_name)
        if not connection or not connection.get("active") or connection.get("protocol") != self.provider_protocol:
            return "required"
        if connection.get("authentication_required"):
            return "configured" if connection.get("authentication_configured") else "required"
        return "not_required"

    def availability_scope(self):
        return "isolated_extension_endpoint_probe"

    def get_provider_info(self):
        return {"provider": self.provider_name, "type": "ai_provider",
                "authentication_status": self.authentication_status(),
                "availability_scope": self.availability_scope(),
                "adapter_contract": self.adapter_contract()}

    async def _invoke(self, method, *args, **kwargs):
        try:
            repository = self._trust_repository
            if repository is None:
                from app.database.trusted_extension_repository import trusted_extension_repository
                repository = trusted_extension_repository
            manifest = repository.get(self.extension_id)
            source = _read_verified_source(self.source_path, self.package_digest)
        except (OSError, PermissionError):
            source = None
            manifest = None
        if (source is None or manifest is None or manifest.get("state") != "trusted"
                or manifest.get("package_sha256") != self.package_digest
                or manifest.get("provider_name", "").casefold() != self.provider_name.casefold()
                or manifest.get("protocol") != self.provider_protocol
                or tuple(manifest.get("operations") or ()) != self.manifest_operations
                or dict(manifest.get("metadata") or {}) != self.metadata
                or manifest.get("kind") not in {"provider", "external_agent"}):
            raise PermissionError("Trusted extension approval or source verification failed.")
        connection = None
        if self.uses_managed_connection:
            from app.database.provider_connection_repository import provider_connection_repository
            connection = provider_connection_repository.resolve(self.provider_name)
            if connection is None or connection.get("protocol") != self.provider_protocol:
                raise PermissionError("The operator-managed provider connection is unavailable or mismatched.")
            if connection.get("authentication_required") and not connection.get("credential"):
                raise PermissionError("The operator-managed provider credential is not configured.")
        return await self._sandbox.invoke(
            source=source, entrypoint=self.metadata["entrypoint"],
            provider_name=self.provider_name, protocol=self.provider_protocol, action="invoke",
            method=method, args=args, kwargs=kwargs, constructor_kwargs=self.metadata.get("constructor_kwargs", {}),
            connection=connection,
            expected_operations=self.manifest_operations,
            expected_generic_operations=self.metadata.get("generic_operations", []),
            expected_contract=self._contract,
            expected_metadata={
                "execution_scope": self.execution_scope,
                "complete_inventory": self.complete_inventory,
                "inventory_kind": self.inventory_kind,
                "model_provider_type": self.model_provider_type,
                "uses_managed_connection": self.uses_managed_connection,
            },
        )

    @staticmethod
    def _object_result(method, value):
        if not isinstance(value, dict):
            raise ValueError(f"Isolated provider {method} response must be a JSON object.")
        return value

    async def is_available(self):
        value = await self._invoke("is_available")
        if not isinstance(value, bool):
            raise ValueError("Isolated provider availability response must be boolean.")
        return value

    async def discover_models(self):
        value = await self._invoke("discover_models")
        if not isinstance(value, list) or len(value) > 10000 or any(not isinstance(item, dict) for item in value):
            raise ValueError("Isolated provider inventory response is invalid.")
        return value

    async def generate(self, model, prompt, **kwargs):
        return self._object_result("generate", await self._invoke("generate", model=model, prompt=prompt, **kwargs))

    async def embed(self, model, inputs, **kwargs):
        return self._object_result("embed", await self._invoke("embed", model=model, inputs=inputs, **kwargs))

    async def transcribe_audio(self, model, audio, mime_type, **kwargs):
        return self._object_result("transcribe_audio", await self._invoke(
            "transcribe_audio", model=model, audio=audio, mime_type=mime_type, **kwargs,
        ))

    async def synthesize_speech(self, model, text, voice, response_format, **kwargs):
        return self._object_result("synthesize_speech", await self._invoke(
            "synthesize_speech", model=model, text=text, voice=voice,
            response_format=response_format, **kwargs,
        ))

    async def generate_video(self, model, prompt, **kwargs):
        return self._object_result("generate_video", await self._invoke(
            "generate_video", model=model, prompt=prompt, **kwargs,
        ))

    async def execute_operation(self, model, operation, input_payload, **kwargs):
        if operation not in self._contract["generic_operations"]:
            raise PermissionError("Generic provider operation is not in the trusted manifest.")
        return self._object_result("execute_operation", await self._invoke(
            "execute_operation", model=model, operation=operation,
            input_payload=input_payload, **kwargs,
        ))

    async def get_resource_report(self):
        return self._object_result("get_resource_report", await self._invoke("get_resource_report"))
    async def get_usage_report(self):
        return self._object_result("get_usage_report", await self._invoke("get_usage_report"))
    async def get_pricing_report(self):
        return self._object_result("get_pricing_report", await self._invoke("get_pricing_report"))
    async def get_rate_limit_report(self):
        return self._object_result("get_rate_limit_report", await self._invoke("get_rate_limit_report"))
    async def unload_model(self, model):
        return self._object_result("unload_model", await self._invoke("unload_model", model=model))
    async def cancel_execution(self, execution_id):
        value = await self._invoke("cancel_execution", execution_id=execution_id)
        if not isinstance(value, bool):
            raise ValueError("Isolated provider cancellation response must be boolean.")
        return value

    async def stream_generate(self, model, prompt, **kwargs):
        events = await self._invoke("stream_generate", model=model, prompt=prompt, **kwargs)
        if not isinstance(events, list) or len(events) > 100000:
            raise ValueError("Isolated provider stream response is invalid.")
        for event in events:
            if not isinstance(event, dict):
                raise ValueError("Isolated provider stream event must be an object.")
            yield event


class TrustedExtensionSandbox:
    def __init__(self, *, runner: WorkspaceTestRunner | None = None):
        self.runner = runner or WorkspaceTestRunner()

    async def invoke(self, *, source: bytes, entrypoint: str, provider_name: str, protocol: str,
                     action: str, method: str | None = None, args=(), kwargs=None,
                     constructor_kwargs=None, connection=None, expected_operations=(),
                     expected_generic_operations=(), expected_contract=None, expected_metadata=None):
        if not isinstance(source, bytes) or len(source) > MAX_SOURCE_BYTES:
            raise ValueError("Trusted extension source exceeds the 16 MB limit.")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", entrypoint):
            raise ValueError("Trusted extension entrypoint must be a Python class identifier.")
        if action not in {"inspect", "invoke"} or (action == "invoke" and method not in PROVIDER_METHODS):
            raise ValueError("Trusted extension worker request is invalid.")
        try:
            docker, image, host = self.runner.settings("python")
        except TestRunnerUnavailable as error:
            raise RuntimeError(str(error)) from error
        connection = connection if connection is not None else None
        endpoint = managed_endpoint(connection)
        if endpoint and endpoint[2]:
            parsed = urlsplit(connection["endpoint"])
            path = parsed.path or ""
            connection = dict(connection)
            connection["endpoint"] = f"http://host.docker.internal:{endpoint[1]}{path}"
        request = {
            "action": action, "method": method, "allowed_methods": sorted(PROVIDER_METHODS),
            "source": base64.b64encode(source).decode("ascii"), "entrypoint": entrypoint,
            "provider_name": provider_name, "protocol": protocol,
            "expected_operations": sorted(set(expected_operations)),
            "expected_generic_operations": sorted(set(expected_generic_operations)),
            "expected_contract": expected_contract or {},
            "expected_metadata": expected_metadata or {},
            "args": _json_value(list(args)), "kwargs": _json_value(kwargs or {}),
            "constructor_kwargs": _json_value(constructor_kwargs or {}),
        }
        if connection is not None:
            request["connection"] = _json_value(connection)
        payload = json.dumps(request, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
        if len(payload) > MAX_REQUEST_BYTES:
            raise ValueError("Trusted extension worker request exceeds the 17 MB limit.")
        docker_config = tempfile.mkdtemp(prefix="nads-extension-docker-")
        cli = [docker, "--config", docker_config, "--host", host]
        internal = f"nads-ext-net-{uuid4().hex}"
        proxy = f"nads-ext-proxy-{uuid4().hex}"
        container = f"nads-ext-worker-{uuid4().hex}"
        created_network = False
        started_proxy = False
        proxy_url = None
        try:
            if endpoint:
                created = await self.runner._command(
                    cli + ["network", "create", "--internal", "--label", "com.nads.managed=true", internal], timeout=10,
                )
                if created.exit_code:
                    raise RuntimeError("Could not create the isolated extension network.")
                created_network = True
                proxy_command = [
                    "run", "--detach", "--name", proxy, "--pull=never", "--network=bridge",
                    "--read-only", "--user=65534:65534", "--cap-drop=ALL",
                    "--security-opt=no-new-privileges", "--pids-limit=16", "--memory=64m",
                    "--memory-swap=64m", "--cpus=0.25", "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=2m,mode=1777",
                    "--log-driver=none", "--entrypoint=python", image, "-I", "-B", "-c",
                    PROXY_BOOTSTRAP, endpoint[0], str(endpoint[1]), "1" if endpoint[2] else "0",
                ]
                if endpoint[2]:
                    proxy_command.insert(proxy_command.index("--entrypoint=python"),
                                         "--add-host=host.docker.internal:host-gateway")
                started = await self.runner._command(cli + proxy_command, timeout=10)
                if started.exit_code:
                    raise RuntimeError("Could not start the restricted extension egress proxy.")
                started_proxy = True
                proxy_url = "http://nads-extension-egress:3128"
                attached = await self.runner._command(cli + [
                    "network", "connect", "--alias", "nads-extension-egress", internal, proxy,
                ], timeout=10)
                if attached.exit_code:
                    raise RuntimeError("Could not attach the restricted extension egress alias.")
                ready = False
                for _ in range(20):
                    probe = await self.runner._command(cli + [
                        "exec", proxy, "python", "-I", "-c",
                        "import socket; s=socket.create_connection(('127.0.0.1',3128),timeout=1); s.sendall(b'BAD\\r\\n'); s.close()",
                    ], timeout=2)
                    if probe.exit_code == 0:
                        ready = True
                        break
                    await asyncio.sleep(0.1)
                if not ready:
                    raise RuntimeError("Restricted provider egress proxy did not become ready.")
        except BaseException:
            if endpoint:
                await self.runner._command(cli + ["rm", "-f", proxy], timeout=10)
            if created_network:
                await self.runner._command(cli + ["network", "rm", internal], timeout=10)
            shutil.rmtree(docker_config, ignore_errors=True)
            raise
        try:
            command = cli + ["run", "--rm", "--interactive", "--name", container,
                "--pull=never", f"--network={internal if endpoint else 'none'}", "--read-only",
                "--user=65534:65534", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                "--pids-limit=" + EXTENSION_PIDS, "--memory=" + EXTENSION_MEMORY,
                "--memory-swap=" + EXTENSION_MEMORY, "--cpus=" + EXTENSION_CPU,
                "--tmpfs=/scratch:rw,noexec,nosuid,nodev,size=" + EXTENSION_SCRATCH + ",mode=1777",
                "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=4m,mode=1777", "--workdir=/scratch",
                "--log-driver=none"]
            if proxy_url:
                command += ["--env=HTTPS_PROXY=" + proxy_url, "--env=HTTP_PROXY=" + proxy_url,
                            "--env=https_proxy=" + proxy_url, "--env=http_proxy=" + proxy_url]
            command += ["--entrypoint=python", image, "-I", "-B", "-c", WORKER_BOOTSTRAP]
            result = await self.runner._command(command, timeout=EXTENSION_TIMEOUT_SECONDS, payload=payload,
                                                output_limit=MAX_RESPONSE_BYTES)
            if result.truncated:
                raise ValueError("Trusted extension response exceeded the 10 MB limit.")
            if result.exit_code != 0:
                raise RuntimeError(f"Trusted extension worker failed with exit code {result.exit_code}.")
            try:
                packet = json.loads(
                    result.output,
                    parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)),
                )
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                raise ValueError("Trusted extension worker returned invalid JSON.") from error
            if not isinstance(packet, dict) or set(packet) not in ({"ok", "result"}, {"ok", "error_type", "error"}):
                raise ValueError("Trusted extension worker response contract is invalid.")
            if packet.get("ok") is not True:
                raise RuntimeError("Trusted extension callback failed: " + str(packet.get("error_type", "Error"))[:80])
            return _decode_value(packet["result"])
        except asyncio.TimeoutError as error:
            await self.runner._command(cli + ["rm", "-f", container], timeout=5)
            raise TimeoutError("Trusted extension callback exceeded its configured execution limit.") from error
        except asyncio.CancelledError:
            await self.runner._command(cli + ["rm", "-f", container], timeout=5)
            raise
        finally:
            try:
                if started_proxy:
                    await self.runner._command(cli + ["rm", "-f", proxy], timeout=10)
            finally:
                try:
                    if created_network:
                        await self.runner._command(cli + ["network", "rm", internal], timeout=10)
                finally:
                    shutil.rmtree(docker_config, ignore_errors=True)

