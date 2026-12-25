"""Change text to vectors with a small language model that runs on this PC.

The model is all-MiniLM-L6-v2 (free, Apache 2.0). Texts with a similar meaning get vectors that are near
each other.
"""

import hashlib
import tarfile
from pathlib import Path

import numpy as np
import onnxruntime
import requests
from tokenizers import Padding, Tokenizer

from subway_delays.db import PROJECT_ROOT

URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
SHA256 = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
FOLDER = PROJECT_ROOT / "models" / "all-MiniLM-L6-v2"
MODEL_FILES = ("model.onnx", "tokenizer.json")
SIZE = 384  # numbers in each vector
BATCH = 64


def download(folder: Path = FOLDER) -> None:
    """Download the model once (83 MB). The hash shows that the file is the one that we tested."""
    if all((folder / name).exists() for name in MODEL_FILES):
        return
    print("Downloading the text model (83 MB)", flush=True)
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / "onnx.tar.gz"
    digest = hashlib.sha256()
    with requests.get(URL, stream=True, timeout=60) as response, archive.open("wb") as file:
        response.raise_for_status()
        for chunk in response.iter_content(chunk_size=1 << 20):
            file.write(chunk)
            digest.update(chunk)
    if digest.hexdigest() != SHA256:
        archive.unlink()
        raise RuntimeError("The text model file is not the file that we tested.")
    with tarfile.open(archive) as tar:
        for name in MODEL_FILES:
            partial = folder / f"{name}.partial"
            partial.write_bytes(tar.extractfile(f"onnx/{name}").read())
            partial.replace(folder / name)
    archive.unlink()


class Embedder:
    def __init__(self, folder: Path = FOLDER, threads: int = 2) -> None:
        download(folder)
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json")).compile()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads  # Leave the other processors for the recorder.
        self.session = onnxruntime.InferenceSession(
            str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )

    def __call__(self, texts: list[str]) -> np.ndarray:
        """Return one row for each text, in the same order. Each row has the length 1."""
        vectors = np.empty((len(texts), SIZE), dtype=np.float32)
        # Texts of about the same length go together, so the model does less empty work.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        for start in range(0, len(order), BATCH):
            rows = order[start : start + BATCH]
            # The model reads the first 128 word pieces of a text.
            encoded = self.tokenizer.encode_batch(
                [texts[i] for i in rows],
                padding=Padding(direction="right", pad_id=0, pad_token="[PAD]"),
            )
            ids = np.array([item.ids for item in encoded], dtype=np.int64)
            mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)
            words = self.session.run(
                None,
                {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)},
            )[0]
            # The vector of a text is the average of the vectors of its words.
            total = (words * mask[:, :, None]).sum(axis=1)
            vectors[rows] = total / np.linalg.norm(total, axis=1, keepdims=True)
        return vectors
