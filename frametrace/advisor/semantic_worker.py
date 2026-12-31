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


def _header(documents):
    # Identity covers all model assets, ordered catalog text and encoder semantics.
    definition = json.dumps(
        ["bert-cls-f32-l2-512/v1", FILES, documents],
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    return b"FTBGE01" + hashlib.sha256(definition).digest()


def _index_bytes(source, expected, documents):
    path = Path(source)
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError("index path rejected")
    header = _header(documents)
    size = len(header) + len(documents) * 1024 * 4
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    if (
        len(raw) != size
        or hashlib.sha256(raw).hexdigest() != expected
        or not raw.startswith(header)
    ):
        raise ValueError("index content or model mismatch")
    return raw[len(header) :]


def _read_index(source, expected, documents):
    import numpy as np
    import torch

    raw = _index_bytes(source, expected, documents)
    matrix = np.frombuffer(raw, dtype="<f4").reshape(len(documents), 1024)
    if not np.isfinite(matrix).all() or not np.allclose(
        np.linalg.norm(matrix, axis=1), 1, atol=1e-4
    ):
        raise ValueError("invalid index vectors")
    return torch.from_numpy(matrix.astype(np.float32, copy=True))


def _prepare(folder):
    # Dedicated build mode never receives a user task or workspace location.
    documents = json.loads(sys.stdin.buffer.read(524288))
    if (
        not isinstance(documents, list)
        or not 1 <= len(documents) <= 128
        or not all(isinstance(x, str) and 0 < len(x) <= 2048 for x in documents)
    ):
        raise ValueError("invalid document list")
    vectors = _encoder(folder)(documents).numpy()
    if vectors.shape != (len(documents), 1024):
        raise ValueError("unexpected embedding width")
    sys.stdout.buffer.write(_header(documents) + vectors.astype("<f4").tobytes())


def main():
    sys.addaudithook(_no_network)
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        DO_NOT_TRACK="1",
        TOKENIZERS_PARALLELISM="false",
    )
    if sys.argv[2:] == ["--prepare-index"]:
        return _prepare(Path(sys.argv[1]))
    encode = None
    index = None
    while line := sys.stdin.buffer.readline(524288):
        if not line.endswith(b"\n"):
            raise ValueError("input too long")
        message = json.loads(line)
        if index is None:
            encode = _encoder(Path(sys.argv[1]))
            docs = message["documents"]
            vectors = (
                _read_index(*message["index"], docs)
                if "index" in message
                else encode(docs)
            )
            index = vectors.T.contiguous()
            del vectors, docs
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
