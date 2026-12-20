"""Offline CPU inference. Model files are pinned and are never fetched at runtime."""

import hashlib
import json
import os
import subprocess
import sys
from threading import Lock
from time import monotonic

from .releases import canonical

# Pinned llama.cpp b13494 CPU builds: the Windows zip and the Ubuntu x64 tarball.
WINDOWS = sys.platform == "win32"
BINARY = "cpu/llama-completion.exe" if WINDOWS else "cpu/llama-completion"
FILES = {
    "cpu/llama-completion.exe": "c9f805df41afa51e578fe6287c9cc67d2f1bbf6029c4e48e06e6ffea478e66ed",
    "cpu/llama-completion": "3b6bb9bc57d086af53a81d1a54bd1c1adc63b72a4cdc70811b2f5cf2c3d88a8a",
    "minilm.onnx": "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1",
    "tokenizer.json": "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0",
    "qwen.gguf": "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e",
}
# Optional: a llama-server already holding qwen.gguf in memory (e.g. http://127.0.0.1:8081).
# Avoids reloading the 1.1 GB model on every call; the CLI is used when unset.
SERVER = os.environ.get("FARMSAATHI_LLAMA_URL", "").rstrip("/")


def generate(folder, prompt, schema, *, tokens, context, timeout):
    """One constrained, deterministic Qwen completion. Returns the raw text."""
    if SERVER:
        import httpx

        response = httpx.post(
            SERVER + "/completion",
            json=dict(
                prompt=prompt, n_predict=tokens, temperature=0, seed=42,
                json_schema=schema, cache_prompt=True,
            ),
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()["content"]
    command = [
        str(folder / BINARY), "-m", str(folder / "qwen.gguf"), "--offline",
        "--no-conversation", "--no-display-prompt", "--no-warmup", "--no-escape",
        "--temp", "0", "--seed", "42", "-c", str(context), "-t", "4", "-n", str(tokens),
        "--json-schema", canonical(schema), "-p", prompt,
    ]
    extra = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
    out = subprocess.run(
        command, capture_output=True, text=True, encoding="utf8", errors="replace",
        timeout=timeout, check=True, **extra,
    )
    return out.stdout


def parse(text):
    return json.loads(text.strip().removesuffix("[end of text]").strip())


class LocalEncoder:
    dimensions = 384
    embedding = "Xenova/all-MiniLM-L6-v2@" + FILES["minilm.onnx"]

    def __init__(self, folder):
        from onnxruntime import InferenceSession, SessionOptions
        from tokenizers import Tokenizer

        for name in ("minilm.onnx", "tokenizer.json"):
            expected = FILES[name]
            with (folder / name).open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                    raise ValueError("Model file integrity check failed for " + name)
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        config = SessionOptions()
        config.intra_op_num_threads = 2
        self.encoder = InferenceSession(
            str(folder / "minilm.onnx"), sess_options=config, providers=["CPUExecutionProvider"]
        )
        self.folder = folder
        self.lock = Lock()
        self.generations = 0
        self.embeddings = 0

    def embed(self, text):
        import numpy as np

        ids = self.tokenizer.encode(text).ids
        if not ids or len(ids) > 512:
            raise ValueError("Embedding would truncate input")
        x = np.array([ids], dtype=np.int64)
        self.embeddings += 1
        hidden = self.encoder.run(
            None,
            {"input_ids": x, "attention_mask": np.ones_like(x), "token_type_ids": np.zeros_like(x)},
        )[0]
        return hidden[0].mean(axis=0).tolist()


class LocalModels(LocalEncoder):
    model = "Qwen2.5-1.5B-Instruct-Q4_K_M@" + FILES["qwen.gguf"]

    def __init__(self, folder):
        super().__init__(folder)
        for name in (BINARY, "qwen.gguf"):
            with (folder / name).open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != FILES[name]:
                    raise ValueError("Model file integrity check failed for " + name)

    def select(self, system, context, evidence):
        # Constrain syntax and candidate names, but [] is always available. Never force a positive.
        schema = {
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "items": {"type": "string", "enum": sorted(evidence)},
                    "maxItems": len(evidence),
                }
            },
            "required": ["ids"],
            "additionalProperties": False,
        }
        data = canonical(dict(context=context, candidates=evidence))
        prompt = (
            "<|im_start|>system\n"
            + system
            + ' Call select_evidence by returning just its JSON arguments {"ids": [...]}.'
            "<|im_end|>\n<|im_start|>user\n" + data + "<|im_end|>\n<|im_start|>assistant\n"
        )
        deadline = monotonic() + 75
        with self.lock:
            if self.generations >= 32 or monotonic() > deadline:
                raise TimeoutError("Evaluation budget exhausted")
            self.generations += 1
            out = generate(
                self.folder, prompt, schema, tokens=180, context=4096,
                timeout=max(0.1, deadline - monotonic()),
            )
        return parse(out)
