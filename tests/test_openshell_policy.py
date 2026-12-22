"""The OpenShell policy grants what the running server needs and nothing else.

The expected values are read from the code, the Dockerfile, compose.yaml, and the
start script. A new host, method, or writable path there fails here until
openshell/grund.yaml follows it.
"""

from __future__ import annotations

import ast
import gzip
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

import pytest
import yaml

from grund import api
from grund_index import client as client_module
from grund_index.client import BASE, PxWebClient, RateLimiter

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
FREEZE_RUN = (ROOT / "script" / "freeze_run.sh").read_text(encoding="utf-8")
LAUNCHER = ROOT / "script" / "openshell_grund.sh"
# The last stage is the running container. The earlier ones only build parts of it.
RUNTIME = DOCKERFILE.rsplit("\nFROM ", 1)[1]
WORKDIR = PurePosixPath(re.findall(r"^WORKDIR (\S+)$", RUNTIME, re.M)[-1])


@pytest.fixture(scope="module")
def policy() -> dict:
    return yaml.safe_load((ROOT / "openshell" / "grund.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def network(policy) -> dict:
    (rule,) = policy["network_policies"].values()
    return rule


@pytest.fixture(scope="module")
def endpoint(network) -> dict:
    (only,) = network["endpoints"]
    return only


def allows(endpoint: dict, method: str, url: str) -> bool:
    """OpenShell's decision for one request. A final ``/**`` needs at least one more segment."""
    parts = urlsplit(url)
    if (parts.hostname, parts.port or 443) != (endpoint["host"], endpoint["port"]):
        return False
    return any(
        allow["method"] == method and re.fullmatch(re.escape(allow["path"][:-2]) + ".+", parts.path)
        for allow in (rule["allow"] for rule in endpoint["rules"])
    )


def shipped_python() -> list[Path]:
    """Python files in the directories the Dockerfile copies into the running image."""
    copied = re.findall(r"^COPY (\w+) \./\1$", RUNTIME, re.M)
    return [path for name in copied for path in sorted((ROOT / name).rglob("*.py"))]


def hosts_in(path: Path) -> set[str]:
    """Hosts of the URLs in string literals. A docstring is not one."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    prose = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    literals = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose
    ]
    return {host for text in literals for host in re.findall(r"https?://([\w.-]+)", text)}


def test_only_the_hosts_in_the_code_are_reachable(endpoint):
    files = shipped_python()
    assert ROOT / "app" / "grund" / "api.py" in files
    hosts = {host for path in files for host in hosts_in(path)}
    assert hosts - {"127.0.0.1"} == {endpoint["host"]}
    assert endpoint["port"] == 443


def test_methods_and_paths_are_the_two_api_roots(endpoint):
    rules = [(rule["allow"]["method"], rule["allow"]["path"]) for rule in endpoint["rules"]]
    roots = [urlsplit(base).path for base in BASE.values()]
    # PxWebClient sends a GET without a body and a POST with one.
    assert sorted(rules) == sorted(
        (method, f"{root}/**") for method in ("GET", "POST") for root in roots
    )


def test_rules_are_enforced_and_not_only_logged(endpoint):
    assert endpoint["protocol"] == "rest"
    assert endpoint["enforcement"] == "enforce"


def test_every_indexed_table_can_be_asked(endpoint):
    with gzip.open(ROOT / "data" / "index" / "tables.jsonl.gz", "rt", encoding="utf-8") as handle:
        urls = [json.loads(line)["url"] for line in handle]
    assert len(urls) > 1000
    refused = [url for url in urls if not allows(endpoint, "POST", url)]
    assert refused == []


def test_client_requests_pass_and_others_do_not(endpoint, monkeypatch, tmp_path):
    sent = []

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self):
            return b"{}"

    def urlopen(request, timeout):
        sent.append((request.get_method(), request.full_url))
        return Reply()

    monkeypatch.setattr(client_module.urllib.request, "urlopen", urlopen)
    limiter = RateLimiter(per_window=1000, window=10, concurrency=4, private=True)
    client = PxWebClient(cache_dir=tmp_path, limiter=limiter)
    for base in BASE.values():
        client.get_json(f"{base}/Ibuar?query=population")
        client.post_json(f"{base}/Ibuar/mannfjoldi/MAN00101.px", {"query": []})
    assert [method for method, _url in sent] == ["GET", "POST", "GET", "POST"]
    assert all(allows(endpoint, method, url) for method, url in sent)

    table = f"{BASE['en']}/Ibuar/MAN00101.px"
    assert allows(endpoint, "POST", table)
    for method, url in [
        ("DELETE", table),
        ("POST", BASE["en"]),
        ("POST", "https://px.hagstofa.is/pxen/admin"),
        ("POST", table.replace("https://", "http://").replace(".is/", ".is:80/")),
        ("POST", table.replace("px.hagstofa.is", "example.com")),
    ]:
        assert not allows(endpoint, method, url), (method, url)


def test_only_the_image_python_may_connect(network):
    version = re.match(r"python:(\d+\.\d+)\.", RUNTIME)[1]
    # OpenShell compares the real file. bin/python3 is a link to this one.
    assert [item["path"] for item in network["binaries"]] == [f"/usr/local/bin/python{version}"]


@pytest.fixture
def cache_dir(monkeypatch) -> PurePosixPath:
    """The directory the server gives to its PxWeb client, as a path in the image."""
    given = []
    monkeypatch.setattr(api, "_engine", None)
    monkeypatch.setattr(api.Catalogue, "load", lambda *_args: None)
    monkeypatch.setattr(api, "Engine", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(api, "PxWebClient", lambda *, cache_dir: given.append(cache_dir))
    api.get_engine()
    (path,) = given
    return WORKDIR / path.relative_to(ROOT).as_posix()


def test_writable_paths_are_the_ones_the_server_writes(policy, cache_dir):
    writable = [PurePosixPath(path) for path in policy["filesystem_policy"]["read_write"]]
    written = {cache_dir, *map(PurePosixPath, re.findall(r">\s*(/[\w./-]+)", FREEZE_RUN))}
    assert len(written) > 1

    def covers(entry: PurePosixPath, path: PurePosixPath) -> bool:
        return entry == path or entry in path.parents

    assert [path for path in written if not any(covers(entry, path) for entry in writable)] == []
    assert [entry for entry in writable if not any(covers(entry, path) for path in written)] == []


def test_code_is_readable_and_not_writable(policy):
    files = policy["filesystem_policy"]
    assert str(WORKDIR) in files["read_only"]
    # OpenShell would otherwise add the working directory to the writable paths.
    assert files["include_workdir"] is False
    assert policy["landlock"] == {"compatibility": "hard_requirement"}


def test_image_creates_the_cache_directory(cache_dir):
    """A path that is missing at start gets no rule, and the server cannot create it in /app."""
    made = RUNTIME.index(f"mkdir -p {cache_dir.relative_to(WORKDIR)}")
    assert made < RUNTIME.index(f"chown -R grund:grund {WORKDIR}")


def test_start_script_needs_no_download_in_the_image():
    """The policy has no rule for the hosts freeze_run.sh fetches missing files from."""
    for name in ("VANGRAIL_REV", "E5_REV"):
        pinned = re.search(rf"^{name}=(\w+)$", FREEZE_RUN, re.M)[1]
        assert f"ARG {name}={pinned}\n" in RUNTIME
    weights = re.findall(r"fetch_e5_file (\S+) ([0-9a-f]{64})", FREEZE_RUN)
    assert len(weights) == 3
    for name, digest in weights:
        assert f'"{digest}  data/models/small/{name}"' in RUNTIME


def test_policy_grants_nothing_else(policy, network, endpoint):
    """A credential, a second route, or a process setting is a new section or key."""
    assert set(policy) == {"version", "filesystem_policy", "landlock", "network_policies"}
    assert set(policy["filesystem_policy"]) == {"include_workdir", "read_only", "read_write"}
    assert set(network) == {"endpoints", "binaries"}
    assert set(endpoint) == {"host", "port", "protocol", "enforcement", "rules"}


@pytest.fixture
def tools(tmp_path) -> Path:
    """A PATH with only what the launcher itself calls."""
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "dirname").symlink_to(shutil.which("dirname"))
    return folder


def launch(tools: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["/bin/sh", str(LAUNCHER), *args],
        env={"PATH": str(tools)},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("image", [None, "localhost/grund:freeze"])
def test_launcher_starts_the_image_with_the_policy(tools, tmp_path, image):
    log = tmp_path / "calls"
    stub = tools / "openshell"
    stub.write_text(
        f'#!/bin/sh\nfor word; do printf "%s\\t" "$word"; done >>"{log}"\necho "$PWD" >>"{log}"\n'
    )
    stub.chmod(0o755)
    done = launch(tools, *([image] if image else []))
    assert done.returncode == 0, done.stderr

    calls = [line.split("\t") for line in log.read_text().splitlines()]
    assert {Path(call.pop()) for call in calls} == {ROOT}
    lint, create = calls
    assert lint == ["policy", "lint", "openshell/grund.yaml"]
    (service,) = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"].values()
    (port,) = {entry.rsplit(":", 1)[1] for entry in service["ports"]}
    shell, script = json.loads(re.search(r"^CMD (.+)$", RUNTIME, re.M)[1])
    expected = f"""sandbox create --name grund --from {image or service["image"]}
        --policy openshell/grund.yaml --forward {port} -- {shell} {WORKDIR / script}"""
    assert create == shlex.split(expected)


def test_launcher_says_when_openshell_is_missing(tools):
    done = launch(tools)
    assert done.returncode == 127
    assert "openshell is not on PATH" in done.stderr
    assert done.stdout == ""
