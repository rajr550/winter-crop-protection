"""Offline checks for nested CloudFormation inputs and outputs. Requires PyYAML."""
import re
from pathlib import Path
import yaml


def check(folder):
    def read(name):
        return yaml.load((folder / name).read_text(encoding="utf8"), Loader=yaml.BaseLoader)

    root = read("release.yaml")
    children = {}
    for name, spec in root["Resources"].items():
        props = spec["Properties"]
        child = read(props["TemplateURL"])
        children[name] = child
        params = child.get("Parameters", {})
        supplied = set(props.get("Parameters", {}))
        required = {k for k, v in params.items() if "Default" not in v}
        if required - supplied or supplied - params.keys():
            raise ValueError(f"{name}: missing {required-supplied}, unknown {supplied-params.keys()}")
    for stack, output in re.findall(r"(\w+)\.Outputs\.(\w+)", str(root)):
        if output not in children[stack]["Outputs"]:
            raise ValueError(f"Missing {stack}.{output}")
    for label, value in dict(Stage="storage", BillingAcknowledgement="BLOCKED",
                             ModelProvider="commands", WorkerCount="0",
                             CentralCount="0", AdvisorCount="0", AdvisorDigest="").items():
        if root["Parameters"][label]["Default"] != value:
            raise ValueError(f"Unexpected default for {label}")
    print(f"Checked {len(children)} stack interfaces and staged defaults")


if __name__ == "__main__":
    check(Path(__file__).resolve().parent)
