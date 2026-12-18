"""Provider-specific transport for a single bounded conversation. No cross-farmer state."""

import json

import httpx


class Unavailable(Exception):
    pass


class Session:
    def __init__(self, router, system, prompt):
        self.router = router
        self.system = system
        self.messages = [
            {"role": "user", "content": [{"text": prompt}] if router.bedrock else prompt}
        ]
        self.ids = set()

    def invoke(self, tools):
        """One native Converse or Responses turn. Never use free text as a tool request."""
        try:
            return self._invoke(tools)
        except Exception as exc:
            raise Unavailable() from exc

    def _invoke(self, tools):
        r = self.router
        if r.bedrock:
            specs = [
                {"toolSpec": {"name": name, "description": desc, "inputSchema": {"json": schema}}}
                for name, (desc, schema) in tools.items()
            ]
            response = r.bedrock.converse(
                modelId=r.model,
                system=[{"text": self.system}],
                messages=list(self.messages),
                toolConfig={"tools": specs},
                inferenceConfig={"maxTokens": 1024},
            )
            message = response["output"]["message"]
            self.messages.append(message)
            calls = [
                (v["toolUse"].get("toolUseId"), v["toolUse"]["name"], v["toolUse"]["input"])
                for v in message["content"]
                if "toolUse" in v
            ]
        else:
            specs = [
                dict(type="function", name=name, description=desc, parameters=schema, strict=False)
                for name, (desc, schema) in tools.items()
            ]
            response = httpx.post(
                "https://api.openai.com/v1/responses",
                timeout=25,
                headers={"Authorization": "Bearer " + r.openai_key},
                json=dict(
                    model=r.model,
                    instructions=self.system,
                    input=list(self.messages),
                    store=False,
                    include=["reasoning.encrypted_content"],
                    max_output_tokens=2048,
                    tools=specs,
                    tool_choice="required",
                    parallel_tool_calls=False,
                ),
            )
            response.raise_for_status()
            output = response.json()["output"]
            self.messages.extend(output)
            calls = [
                (v.get("call_id"), v["name"], json.loads(v["arguments"]))
                for v in output
                if v["type"] == "function_call"
            ]
        if not calls or any(name not in tools or type(args) is not dict for _, name, args in calls):
            raise ValueError("invalid tool selection")
        return calls

    def results(self, pairs):
        blocks = []
        for call_id, result in pairs:
            if not call_id or call_id in self.ids:
                raise Unavailable()
            self.ids.add(call_id)
            if self.router.bedrock:
                blocks.append({"toolResult": {"toolUseId": call_id, "content": [{"text": result}]}})
            else:
                self.messages.append(
                    dict(type="function_call_output", call_id=call_id, output=result)
                )
        if blocks:
            self.messages.append({"role": "user", "content": blocks})

    def single(self, name, description, schema):
        calls = self.invoke({name: (description, schema)})
        if len(calls) != 1:
            raise Unavailable()
        return calls[0][2]
