"""Read-only checks for the existing private pilot. No provisioning, polling or inference."""

import argparse
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path


def aws(*args, region="ap-south-1", missing=False):
    binary = shutil.which("aws") or str(
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Amazon/AWSCLIV2/aws.exe"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("AWS_")}
    env.update(
        AWS_IGNORE_CONFIGURED_ENDPOINT_URLS="true",
        AWS_EC2_METADATA_DISABLED="true",
        AWS_MAX_ATTEMPTS="1",
    )
    proc = subprocess.run(
        [
            binary,
            *args,
            "--profile",
            "farm-team",
            "--region",
            region,
            "--output",
            "json",
            "--no-cli-pager",
        ],
        env=env,
        capture_output=True,
        timeout=35,
    )
    if proc.returncode:
        if missing and b"(ResourceNotFoundException)" in proc.stderr:
            return None
        raise RuntimeError("Check farm-team sign-in and permission for " + args[0] + " " + args[1])
    return json.loads(proc.stdout)


def check(existing=False, require_function=False):
    locator = Path.home() / "FarmSaathi-team.json"
    if not locator.is_file():
        raise RuntimeError("The shared FarmSaathi-team.json is missing from your home folder.")
    data = json.loads(locator.read_text("utf-8-sig"))
    account, pilot = data["account"], data["pilot"]
    if not re.fullmatch("[0-9]{12}", account) or not re.fullmatch("[a-f0-9]{32}", pilot):
        raise RuntimeError("Invalid shared account or queue locator.")
    import configparser

    config = configparser.RawConfigParser()
    config.read(Path.home() / ".aws/config", encoding="utf8")
    expected = f"arn:aws:iam::{account}:user/FarmSaathi-Shiv"
    section = "profile farm-team"
    if config.get(section, "login_session", fallback="") != expected:
        raise RuntimeError("Sign in with farm-team as FarmSaathi-Shiv first.")
    identity = aws("sts", "get-caller-identity")
    if identity["Account"] != account or identity["Arn"] != expected:
        raise RuntimeError("Unexpected AWS identity. Stop.")
    plan = aws("freetier", "get-account-plan-state", region="us-east-1")
    expiry = datetime.fromisoformat(
        plan.get("accountPlanExpirationDate") or "1970-01-01T00:00:00+00:00"
    )
    if (
        plan.get("accountId") != account
        or plan.get("accountPlanType") != "FREE"
        or plan.get("accountPlanStatus") != "ACTIVE"
        or expiry.tzinfo is None
        or expiry <= datetime.now(timezone.utc) + timedelta(hours=1)
    ):
        raise RuntimeError("No verified active Free plan with over one hour left. Stay offline.")
    print("Verified team IAM identity and active Free plan. Expiry", expiry.date())
    if not existing:
        return
    for kind in ("events", "review"):
        name = f"crop-trial-{pilot}-{kind}.fifo"
        url = aws("sqs", "get-queue-url", "--queue-name", name)["QueueUrl"]
        if url != f"https://sqs.ap-south-1.amazonaws.com/{account}/{name}":
            raise RuntimeError("Unexpected queue location.")
        a = aws(
            "sqs",
            "get-queue-attributes",
            "--queue-url",
            url,
            "--attribute-names",
            "FifoQueue",
            "SqsManagedSseEnabled",
            "KmsMasterKeyId",
            "RedrivePolicy",
            "VisibilityTimeout",
        )["Attributes"]
        if a.get("FifoQueue") != "true" or not (
            a.get("SqsManagedSseEnabled") == "true" or a.get("KmsMasterKeyId")
        ):
            raise RuntimeError("Expected encrypted FIFO.")
        if kind == "events":
            redrive = json.loads(a.get("RedrivePolicy", "{}"))
            if (
                redrive.get("deadLetterTargetArn")
                != f"arn:aws:sqs:ap-south-1:{account}:crop-trial-{pilot}-review.fifo"
                or int(redrive.get("maxReceiveCount", 0)) != 5
                or int(a["VisibilityTimeout"]) < 120
            ):
                raise RuntimeError("Unexpected event retry configuration.")
    print("Verified encrypted FIFO pair. No messages consumed.")
    stack = aws(
        "cloudformation",
        "describe-stacks",
        "--stack-name",
        "farmsaathi-serverless",
        region="us-east-1",
    )["Stacks"][0]
    outputs = {x["OutputKey"]: x["OutputValue"] for x in stack["Outputs"]}
    if (
        outputs.get("State") != f"farmsaathi-state-{account}"
        or outputs.get("ApiRole") != f"arn:aws:iam::{account}:role/farmsaathi-api"
    ):
        raise RuntimeError("Unexpected serverless stack outputs.")
    print("Stack metadata", stack["StackStatus"])

    def function(operation):
        return aws(
            "lambda",
            operation,
            "--function-name",
            "farmsaathi-api",
            region="us-east-1",
            missing=True,
        )

    fn = function("get-function-configuration")
    if fn is None:
        if require_function:
            raise RuntimeError("Private Lambda is missing. No deployment attempted.")
        print("Lambda missing. No deployment attempted.")
        return
    if function("get-function-url-config") is not None or function("get-policy") is not None:
        raise RuntimeError("Review the function URL or resource policy with the owner before use.")
    if (
        fn.get("Role") != outputs["ApiRole"]
        or fn.get("Handler") != "frontend.pilot_api.handler"
        or fn.get("State") != "Active"
        or fn.get("Environment", {}).get("Variables", {}).get("BUCKET") != outputs["State"]
    ):
        raise RuntimeError("Review deployed function settings.")
    print(
        "Private function configuration matches. Owner must also verify IAM access and code version."
    )
    return account, fn["CodeSha256"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--existing", action="store_true")
    args = parser.parse_args()
    try:
        check(args.existing)
    except RuntimeError as exc:
        parser.exit(1, str(exc) + "\n")
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.TimeoutExpired):
        parser.exit(1, "Configuration or AWS response unavailable. Stay offline.\n")
