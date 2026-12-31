#!/usr/bin/env python3
"""Runs the server's first-start script from launch.yml on this machine, with AWS simulated by moto.

Only for a throwaway Ubuntu machine such as a CI runner: it installs packages and services as root.
"""

import json
import os
import re
import subprocess
import textwrap
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import boto3

HERE = Path(__file__).resolve().parent
SSM = "http://127.0.0.1:5000"
reports: list[dict] = []


class Ready(BaseHTTPRequestHandler):
    """Stands in for the address that CloudFormation waits on."""

    def do_PUT(self):
        reports.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()


def script() -> str:
    text = (HERE / "launch.yml").read_text()
    body = re.search(r"Fn::Base64: !Sub \|\n(.*?)\n\n  AddressAttachment:", text, re.S).group(1)
    values = {"AWS::Region": "ap-south-1", "AWS::StackName": "rehearsal", "Address": "203.0.113.9", "Branch": "rehearsal",
              "Repository": "/tmp/source.git", "Files": "files", "Backups": "backups", "OwnerName": "Test Owner",
              "OwnerEmail": "owner@example.com", "Ready": "http://127.0.0.1:5001/ready"}
    out = re.sub(r"\$\{([A-Za-z:]+)\}", lambda m: values[m.group(1)], textwrap.dedent(body))
    # There is no server metadata here to wait for.
    return out.replace("$(seq 60)", "1")


def main() -> None:
    subprocess.run(["git", "clone", "-q", "--bare", str(HERE.parents[1]), "/tmp/source.git"], check=True)
    subprocess.run(["git", "-C", "/tmp/source.git", "branch", "-f", "rehearsal", "HEAD"], check=True)
    # Git refuses to copy a repository that belongs to someone else, and the script runs as root.
    subprocess.run(["sudo", "chown", "-R", "root:root", "/tmp/source.git"], check=True)
    moto = subprocess.Popen(["moto_server", "-p", "5000"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server = HTTPServer(("127.0.0.1", 5001), Ready)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    keys = {"AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test"}
    os.environ.update(keys)
    time.sleep(5)
    boto3.client("ssm", region_name="ap-south-1", endpoint_url=SSM).put_parameter(
        Name="/rehearsal/domain", Value="localhost", Type="String")

    Path("/tmp/first-start.sh").write_text(script())
    # A first start has almost no environment, not even HOME.
    env = [f"{k}={v}" for k, v in {**keys, "HYD_SSM_ENDPOINT": SSM, "HYD_BIND": "127.0.0.1:",
                                   "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"}.items()]
    subprocess.run(["sudo", "env", "-i", *env, "bash", "/tmp/first-start.sh"], check=False)
    moto.terminate()

    assert len(reports) == 1, f"expected one report, got {len(reports)}"
    assert reports[0]["Status"] == "SUCCESS", reports[0]["Reason"]
    assert reports[0]["Data"].startswith("https://localhost/accept-invite?token="), "no owner link"
    Path("/tmp/owner-link").write_text(reports[0]["Data"])
    print("Launched, and the owner's link was reported")


if __name__ == "__main__":
    main()
