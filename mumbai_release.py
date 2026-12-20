"""Prepare Mumbai CloudFormation change sets. Offline by default, never executes a change set."""

import argparse
import base64
import hashlib
import json
import re
import secrets
import zipfile
from pathlib import Path

from team_check import PROFILE, REGION, STACK, aws, check, stack_outputs

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "infra/mumbai.yaml"
PACKAGE = ROOT / ".localdeps/farm-api.zip"


def prepare(mode, previous=None):
    if mode == "foundation":
        return []
    if mode == "release":
        with zipfile.ZipFile(PACKAGE) as bundle:
            required = {
                "frontend/pilot_api.py",
                "frontend/web/index.html",
                "frontend/web/app.js",
                "frontend/web/sources.json",
                "frontend/web/farm.bundle.js",
                "pydantic_core/_pydantic_core.cpython-312-x86_64-linux-gnu.so",
            }
            if bundle.testzip() or not required.issubset(bundle.namelist()):
                raise ValueError("Rebuild the Linux deployment ZIP.")
        digest = hashlib.sha256(PACKAGE.read_bytes()).hexdigest()
    elif mode == "rollback" and re.fullmatch("[0-9a-f]{64}", previous or ""):
        digest = previous
    else:
        raise ValueError("Rollback needs a previously deployed SHA-256 release ID.")
    checksum = base64.b64encode(bytes.fromhex(digest)).decode()
    return [
        dict(ParameterKey="Release", ParameterValue=digest),
        dict(ParameterKey="CodeHash", ParameterValue=checksum),
    ]


def stage(mode, previous=None, submit=False):
    params = prepare(mode, previous)
    action = "CREATE" if mode == "foundation" else "UPDATE"
    spec = dict(
        StackName=STACK,
        ChangeSetType=action,
        Capabilities=["CAPABILITY_IAM"],
        Parameters=params,
        TemplateBody=TEMPLATE.read_text(encoding="utf8"),
    )
    print(mode, action, PROFILE, REGION, STACK)
    if params:
        digest = params[0]["ParameterValue"]
        checksum = params[1]["ParameterValue"]
        print("Release ID", digest)
    if not submit:
        print("Offline only. No requests sent.")
        return spec
    account = check()
    if params:
        outputs = stack_outputs(account)
        bucket = outputs["State"]
        if outputs.get("ActiveRelease") == digest:
            raise ValueError("Requested version already active.")
        key = f"releases/{digest}.zip"
        target = ("--bucket", bucket, "--key", key, "--expected-bucket-owner", account)
        if mode == "release":
            aws(
                "s3api",
                "put-object",
                *target,
                "--body",
                str(PACKAGE),
                "--if-none-match",
                "*",
                "--checksum-sha256",
                checksum,
            )
        info = aws("s3api", "head-object", *target, "--checksum-mode", "ENABLED")
        if info.get("ChecksumSHA256") != checksum:
            raise ValueError("Release checksum mismatch.")
    spec["ChangeSetName"] = f"farm-{mode}-{secrets.token_hex(6)}"
    # Use a file to avoid Windows argument length and quoting issues.
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as tmp:
        request = Path(tmp) / "change.json"
        request.write_text(json.dumps(spec), encoding="ascii")
        aws("cloudformation", "create-change-set", "--cli-input-json", "file://" + str(request))
    print("Submitted for separate review only", spec["ChangeSetName"])
    return spec


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("foundation", "release", "rollback"))
    parser.add_argument("--previous")
    parser.add_argument("--submit-change-set", action="store_true")
    opts = parser.parse_args()
    if (opts.mode == "rollback") != bool(opts.previous):
        parser.error("Use --previous only with rollback.")
    try:
        stage(opts.mode, opts.previous, opts.submit_change_set)
    except (ValueError, RuntimeError, OSError, zipfile.BadZipFile) as exc:
        parser.exit(1, str(exc) + "\n")
