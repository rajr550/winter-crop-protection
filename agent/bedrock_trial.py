"""One real Bedrock routing request. All farm records and approvals stay local."""

import argparse
import json

from .aws_runtime import CloudDisabled
from .aws_trial import trial_session
from .demo import Fixture
from .tools import Router

MODEL = "amazon.nova-micro-v1:0"
REGION = "us-east-1"
EXAMPLE = "Mere paas bas 1000 litre paani bacha hai aur pump bilkul kaam nahi kar raha hai."


class SingleCall:
    def __init__(self, runtime):
        self.runtime = runtime
        self.used = False

    def converse(self, **params):
        if self.used or params["modelId"] != MODEL or len(json.dumps(params)) > 24000:
            raise ValueError("Trial request limit exceeded")
        self.used = True
        params["inferenceConfig"] = {"maxTokens": 256, "temperature": 0}
        params["toolConfig"]["toolChoice"] = {"any": {}}
        response = self.runtime.converse(**params)
        print("Request", response["ResponseMetadata"]["RequestId"], "Usage", response["usage"])
        return response


def run(session, text=EXAMPLE):
    from botocore.config import Config

    if not text.strip() or len(text) > 300:
        raise ValueError("Enter 1–300 characters of synthetic test data")
    runtime = session.client(
        "bedrock-runtime",
        region_name=REGION,
        config=Config(
            ignore_configured_endpoint_urls=True,
            connect_timeout=5,
            read_timeout=30,
            retries={"total_max_attempts": 1},
        ),
    )
    print("Bedrock", MODEL, REGION, flush=True)
    decision = Router(MODEL, bedrock=SingleCall(runtime)).route(text, [], "hi")
    print("Validated decision", decision.model_dump_json(exclude_defaults=True))
    if decision.intent != "change":
        print("No resource update proposed.")
        return decision

    class Replay:
        def route(self, *args, **kwargs):
            return decision

    f = Fixture(lang="en", router=Replay())
    try:
        f.agent.process(f.event())
        frame = f.chat(text)
        print("Local worker", frame["content"])
        if f.data["resources"]["version"] != 5:
            raise RuntimeError("Unexpected write before approval")
        print("No changes saved to farm resources.")
        return decision
    finally:
        f.db.db.close()


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--allow-aws", action="store_true")
    p.add_argument("--source", choices=["profile", "local", "env"], default="profile")
    p.add_argument("--text", default=EXAMPLE)
    args = p.parse_args()
    try:
        session, _ = trial_session(allow_aws=args.allow_aws, source=args.source)
    except CloudDisabled as exc:
        p.error(str(exc))
    run(session, args.text)


if __name__ == "__main__":
    main()
