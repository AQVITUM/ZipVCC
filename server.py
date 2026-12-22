"""Small stdio client used to validate Codex's own hook list and test threads."""
from contextlib import contextmanager
import json
import os
import shutil
import signal
import subprocess
import tempfile


class Server:
    def __init__(self, process):
        self.process = process
        self.number = 0

    def send(self, **data):
        print(json.dumps(data), file=self.process.stdin, flush=True)

    def wait(self, *, number=None, notice=None):
        for line in self.process.stdout:
            message = json.loads(line)
            if "error" in message:
                raise RuntimeError(str(message["error"])[:350])
            if number is not None and message.get("id") == number:
                return message["result"]
            method = message.get("method")
            if method == "error" and not message["params"].get("willRetry"):
                raise RuntimeError(str(message["params"]["error"]["message"])[:350])
            if notice and method == notice:
                return message["params"]
        raise RuntimeError("Codex app server stopped")

    def rpc(self, method, **params):
        self.number += 1
        self.send(id=self.number, method=method, params=params)
        return self.wait(number=self.number)

    def hooks(self, folder):
        return self.rpc("hooks/list", cwds=[str(folder)])["data"][0]["hooks"]

    def complete(self, method, tid, **params):
        self.rpc(method, threadId=tid, **params)
        event = self.wait(notice="turn/completed")
        if event["threadId"] != tid or event["turn"]["status"] != "completed":
            raise RuntimeError("Codex turn did not complete successfully")
        return event["turn"]


def codex_cli():
    binary = shutil.which("codex")
    if not binary:
        raise RuntimeError("Install the Codex CLI and ensure codex is on PATH")
    return os.path.abspath(binary)


@contextmanager
def app_server(cwd, home):
    binary = codex_cli()
    env = {"HOME": str(home.parent), "CODEX_HOME": str(home),
           "PATH": os.environ.get("PATH", os.defpath), "SHELL": "/bin/sh",
           "NO_PROXY": "127.0.0.1", "HTTP_PROXY": "http://127.0.0.1:1",
           "HTTPS_PROXY": "http://127.0.0.1:1", "TMPDIR": tempfile.gettempdir()}

    def expired(*_):
        raise TimeoutError("app server timed out")

    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen([binary, "--strict-config", "app-server", "--stdio"],
                                cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=err, text=True)
        client = Server(proc)
        old = signal.signal(signal.SIGALRM, expired)
        signal.alarm(30)
        try:
            client.rpc("initialize", clientInfo=dict(name="vcc_check", title="VCC check", version="1"),
                       capabilities=dict(experimentalApi=True))
            client.send(method="initialized")
            yield client
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)
            proc.stdin.close()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=5)
            proc.stdout.close()
