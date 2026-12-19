"""Run from the extracted release. Offline validation unless --publish is explicit."""
import argparse
import hashlib
import http.client
import re
from pathlib import Path

from prepare_hosting import WEB


def assets(root):
    files = {name: (root / name).read_bytes()
             for name in [*WEB, "farm.bundle.js", "farm.webp"]}
    if not all(files.values()):
        raise ValueError("Empty web asset")
    digest = hashlib.sha256()
    for name, body in files.items():
        digest.update(name.encode() + hashlib.sha256(body).digest())
    worker = files["sw.js"]
    if b"farmsaathi-shell-v" not in worker:
        raise ValueError("Review service worker cache version")
    files["sw.js"] = worker.replace(b"farmsaathi-shell-v",
                                    b"farmsaathi-shell-" + digest.hexdigest()[:16].encode() + b"-v")
    return files


def gate(domain):
    if not re.fullmatch(r"[a-z0-9]+\.cloudfront\.net", domain):
        raise ValueError("Unexpected distribution hostname")
    for method, path in [("GET", "/snapshot"), ("POST", "/action")]:
        conn = http.client.HTTPSConnection(domain, timeout=12)
        try:
            conn.request(method, path, b"{}" if method == "POST" else None,
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 401 or "no-store" not in response.getheader("Cache-Control", "").lower():
                raise RuntimeError(f"{path} must reject anonymous requests with 401 and no-store")
        finally:
            conn.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--publish", action="store_true")
    for option in ("profile", "account", "region", "stack"):
        p.add_argument("--" + option)
    args = p.parse_args()
    files = assets(Path(__file__).resolve().parents[1] / "web")
    print(f"Validated {len(files)} web assets")
    if not args.publish:
        return
    if not all([args.profile, args.account, args.region, args.stack]):
        p.error("Publishing requires profile, account, region and web stack")
    import boto3
    import uuid
    s = boto3.Session(profile_name=args.profile, region_name=args.region)
    who = s.client("sts").get_caller_identity()
    if who["Account"] != args.account or ":assumed-role/" not in who["Arn"]:
        raise RuntimeError("Use a deployment role in the expected account")
    stack = s.client("cloudformation").describe_stacks(StackName=args.stack)["Stacks"][0]
    if stack["StackStatus"] not in ("CREATE_COMPLETE", "UPDATE_COMPLETE"):
        raise RuntimeError("Web stack is not ready")
    out = {x["OutputKey"]: x["OutputValue"] for x in stack["Outputs"]}
    cdn = s.client("cloudfront")
    dist = cdn.get_distribution(Id=out["DistributionId"])["Distribution"]
    if dist["Status"] != "Deployed" or out["AppURL"] != "https://" + dist["DomainName"]:
        raise RuntimeError("Distribution is not ready")
    gate(dist["DomainName"])
    types = dict(html="text/html", js="application/javascript", css="text/css",
                 webmanifest="application/manifest+json", png="image/png", webp="image/webp")
    bucket = s.client("s3")
    for name in sorted(files, key=lambda n: (n == "sw.js", n == "index.html")):
        bucket.put_object(Bucket=out["SiteBucket"], ExpectedBucketOwner=args.account,
                          Key=name, Body=files[name], CacheControl="no-cache",
                          ContentType=types[name.split(".")[-1]])
    result = cdn.create_invalidation(DistributionId=dist["Id"], InvalidationBatch={
        "Paths": {"Quantity": 1, "Items": ["/*"]}, "CallerReference": str(uuid.uuid4())})
    print("Uploaded. Invalidation pending", result["Invalidation"]["Id"])


if __name__ == "__main__":
    main()
