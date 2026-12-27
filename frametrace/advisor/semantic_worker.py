"""Private stdin/stdout worker for one pinned BGE snapshot. No package imports on startup."""

import hashlib
import json
import os
import sys
from pathlib import Path

FILES = {
    "model.safetensors": "48c662dd25fbfe6784dc4a5b553bc9de4731644eb6fa2e54e57f6857bbce35a3",
    "config.json": "0b7c7a0eaec16a8ee9c94ae25dbc6b5bd3aff370cab9b6019a79e78b3cba4ea4",
    "tokenizer.json": "7dfbf1966ebf99d471c3796e9b457329d2b2182b817e144f1e904b957745c839",
}
PREFIX = "为这个句子生成表示以用于检索相关文章："


def _no_network(event, args):
    if event in {
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
        "socket.connect",
        "socket.sendto",
        "socket.bind",
        "socket.sendmsg",
    }:
        raise PermissionError("offline worker")


def _check_model(folder):
    for name, expected in FILES.items():
        with (folder / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError("snapshot mismatch")


def _encoder(folder):
    import torch
    from safetensors.torch import load_file
    from transformers import BertConfig, BertModel, BertTokenizerFast
    from transformers.modeling_utils import no_init_weights

    _check_model(folder)
    torch.set_num_threads(4)
    config = BertConfig.from_json_file(str(folder / "config.json"))
    tokenizer = BertTokenizerFast(
        tokenizer_file=str(folder / "tokenizer.json"), model_max_length=512
    )
    # Avoid touching a second 1.3 GB of random initial weights before mmap assignment.
    with no_init_weights():
        model = BertModel(config)
    state = load_file(str(folder / "model.safetensors"), device="cpu")
    # Older BERT exports retained this fixed range as a persistent buffer.
    state.pop("embeddings.position_ids", None)
    model.load_state_dict(state, strict=True, assign=True)
    model.eval()

    @torch.inference_mode()
    def encode(strings):
        embeddings = []
        for i in range(0, len(strings), 8):
            tokens = tokenizer(
                strings[i : i + 8],
                padding=True,
                max_length=512,
                truncation=True,
                return_tensors="pt",
            )
            output = model(**tokens).last_hidden_state[:, 0]
            embeddings.append(torch.nn.functional.normalize(output, p=2, dim=1))
        return torch.cat(embeddings)

    return encode


def main():
    sys.addaudithook(_no_network)
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        DO_NOT_TRACK="1",
        TOKENIZERS_PARALLELISM="false",
    )
    encode = None
    index = None
    while line := sys.stdin.buffer.readline(524288):
        if not line.endswith(b"\n"):
            raise ValueError("input too long")
        message = json.loads(line)
        if index is None:
            encode = _encoder(Path(sys.argv[1]))
            index = encode(message["documents"]).T.contiguous()
        scores = encode([PREFIX + message["task"]]) @ index
        cosines = scores.flatten().clamp(-1, 1).tolist()
        evidence = message.get("evidence", [0.0] * len(cosines))
        indices = sorted(
            range(len(cosines)),
            key=lambda i: (-(round(cosines[i], 6) + evidence[i]), i),
        )
        rows = [[i, round(cosines[i], 6)] for i in indices[:4]]
        print(json.dumps(rows, allow_nan=False), flush=True)
        del line, message


if __name__ == "__main__":
    main()
