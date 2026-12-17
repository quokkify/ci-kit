"""Standard-library-only worker for the isolated node:22 shadow container."""

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote


# npm only stages the image's pinned Corepack. Corepack itself creates its
# shims, interprets package.json, downloads local archives and verifies hashes.
NPM = """#!/bin/sh
set -eu
if [ "$1" = install ] && [ "${2:-}" = --prefix ]; then
  [ "$7" = corepack@0.37.0 ]
  mkdir -p "$3/node_modules/.bin"
  ln -s "$(command -v corepack)" "$3/node_modules/.bin/corepack"
elif [ "$1" = --version ]; then echo 10.9.2
elif [ "$1" = config ]; then echo /cache
else echo "npm $*" >> "$INSTALL_LOG"
fi
"""

# The packages contain no project logic. Report the archive's own version
# and record the complete install command chosen by the Bash fragment.
BINARY = """
const args = process.argv.slice(2);
if (args[0] === '--version') console.log(version);
else if (['store', 'cache', 'config'].includes(args[0])) console.log('/cache');
else require('fs').appendFileSync(process.env.INSTALL_LOG, [name, ...args].join(' ') + '\\n');
"""


def archive(package, version):
    name = "pnpm" if package == "pnpm" else "yarn"
    code = f'const name = "{name}", version = "{version}";\n{BINARY}'.encode()
    binary = "bin/pnpm.cjs" if name == "pnpm" else "bin/yarn.js"
    manifest = dict(name=package, version=version, bin={name: binary})
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as tar:
        for path, data in (("package.json", json.dumps(manifest).encode()), (binary, code)):
            info = tarfile.TarInfo("package/" + path)
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
    return output.getvalue()


class Registry(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Keep HTTP request logs out of the workflow's command stream.

    def do_GET(self):
        body = self.server.routes.get(unquote(self.path))
        if body is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(server):
    base = f"http://127.0.0.1:{server.server_port}"
    server.routes = {}
    releases = {}
    for package, versions in (("pnpm", ("9.1.2", "10.0.0")), ("yarn", ("1.22.19", "1.22.22")),
                              ("@yarnpkg/cli-dist", ("4.5.0",))):
        metadata = {}
        for version in versions:
            data = archive(package, version)
            digest = hashlib.sha512(data).digest()
            key = f"{package}/{version}"
            releases[key] = {"sha512": digest.hex()}
            path = f"/{package}/-/{package.split('/')[-1]}-{version}.tgz"
            server.routes[path] = data
            dist = dict(tarball=base + path, integrity="sha512-" + base64.b64encode(digest).decode())
            metadata[version] = dict(name=package, version=version, dist=dist)
            server.routes["/" + key] = json.dumps(metadata[version]).encode()
        server.routes["/" + package] = json.dumps(dict(name=package, versions=metadata)).encode()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return dict(registry=base, releases=releases)


def run(job, catalog, root):
    repo = root / "repo"
    repo.mkdir()
    for name, encoded in job["files"].items():
        data = base64.b64decode(encoded)
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_bytes(data.replace(b"HASH", catalog["releases"]["pnpm/9.1.2"]["sha512"].encode()))
    npm = root / "npm"
    npm.write_text(NPM)
    npm.chmod(0o755)
    output, paths, log = root / "output", root / "paths", root / "install"
    env = dict(PATH=f"{root}:{os.environ['PATH']}", HOME=str(root), RUNNER_TEMP=str(root),
               GITHUB_OUTPUT=str(output), GITHUB_PATH=str(paths), INSTALL_LOG=str(log),
               COREPACK_HOME=str(root / "corepack"), COREPACK_NPM_REGISTRY=catalog["registry"],
               COREPACK_INTEGRITY_KEYS="0", CI="true", LANG="C.UTF-8")
    outputs = {}
    for step in job["steps"]:
        def expand(match):
            key = match.group(1)
            if key.startswith("inputs."):
                return job["inputs"][key.removeprefix("inputs.")]
            return outputs[key.removeprefix("steps.manager.outputs.")]

        variables = {key: re.sub(r"\$\{\{ ([\w.-]+) \}\}", expand, value) for key, value in step["env"].items()}
        result = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=repo,
                                env={**env, **variables}, text=True, capture_output=True, timeout=20)
        if result.returncode:
            return dict(code=result.returncode, error=result.stderr.replace(str(repo), "<repo>"))
        if output.exists():
            outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
        if paths.exists():
            env["PATH"] = ":".join([*reversed(paths.read_text().splitlines()), env["PATH"]])
    return dict(code=0, outputs=outputs, commands=log.read_text().splitlines() if log.exists() else [])


def main():
    if subprocess.check_output(["corepack", "--version"], text=True).strip() != "0.37.0":
        raise RuntimeError("Expected Corepack 0.37.0")
    with ThreadingHTTPServer(("127.0.0.1", 0), Registry) as server:
        catalog = serve(server)

        def replay(job):
            with tempfile.TemporaryDirectory() as directory:
                return run(job, catalog, Path(directory))

        with ThreadPoolExecutor(4) as pool:
            rows = list(pool.map(replay, json.load(sys.stdin)))
        server.shutdown()
        json.dump(dict(catalog=catalog, rows=rows), sys.stdout)


if __name__ == "__main__":
    main()
