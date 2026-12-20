"""Small GitHub CLI adapter. Fail closed on network, permission or API errors."""
import base64
import json
import subprocess
from urllib.parse import quote

from .catalog import FamilyError, SHA, require


class GitHub:
    def api(self, endpoint, body=None, method=None):
        cmd = ["gh", "api", "--hostname", "github.com", endpoint]
        if method:
            cmd += ["--method", method]
        if body is not None:
            cmd += ["--input", "-"]
        result = subprocess.run(cmd, input=None if body is None else json.dumps(body),
                                text=True, capture_output=True, timeout=70)
        if result.returncode:
            raise FamilyError(f"{endpoint}: {result.stderr.strip()[:450]}")
        data = json.loads(result.stdout)
        if endpoint == "graphql":
            require(not data.get("errors"), "GitHub rejected the GraphQL operation")
            return data["data"]
        return data

    def call(self, p, path, body=None, method=None):
        return self.api(f"repos/{p.full}/{path}", body, method)

    def head(self, p):
        ref = self.call(p, "git/ref/heads/main")["object"]
        require(ref["type"] == "commit" and SHA.fullmatch(ref["sha"]), "Unexpected main ref")
        return ref["sha"]

    def file(self, p, sha, path):
        require(SHA.fullmatch(sha), "Expected a full commit ID")
        item = self.call(p, f"contents/{quote(path)}?ref={sha}")
        require(item["path"] == path and item["type"] == "file" and item["encoding"] == "base64",
                f"Expected a regular file at {path}")
        return base64.b64decode(item["content"]).decode()

    def reader(self, p, sha):
        tree = self.call(p, f"git/trees/{sha}?recursive=1")
        require(not tree["truncated"], f"Incomplete tree for {p.repo}")
        modes = {item["path"]: item["mode"] for item in tree["tree"]}
        cache = {}

        def read(path):
            if path not in modes:
                return None
            require(modes[path] == "100644", f"Refusing non-regular file {path}")
            if path not in cache:
                cache[path] = self.file(p, sha, path)
            return cache[path]
        return read
