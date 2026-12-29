"""Offline extraction of two checksum-locked public corpora. Run only in private scratch."""

import hashlib
import os
import sys
import tarfile
import time
import zipfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
WORKER = ROOT / "9drive/worker"
STORE = Path.home() / ".local/share/9drive"
CACHE = Path(os.environ.get("PEOPLE_EVAL_DIR", Path.home() / ".cache/9drive-people-eval")).resolve()
PLUGIN = Path(os.environ.get("PEOPLE_PLUGIN", STORE / "ono-external/worker/examples/real_models"))
MODELS = Path(os.environ.get("PEOPLE_MODELS", STORE / "models/face"))
ARCHIVES = {
    "cfp.zip": "666b87635e6af028177ac72a85f03099fac263baf09c21f333fa445f930f65b1",
    "lfw.tgz": "055f7d9c632d7370e6fb4afc7468d40f970c34a80d4c6f50ffec63f5a8d536c0",
    "att.zip": "509d763bd2276aa054d260d7f1000e8be212738134f2f83d8ff13bc2adf1c8ec",
}


def images(shard):
    if shard == 5:
        with zipfile.ZipFile(CACHE / "cfp.zip") as z:
            for subject in range(1, 501):
                for view, total in [("frontal", 10), ("profile", 4)]:
                    for photo in range(1, total + 1):
                        name = f"cfp-dataset/Data/Images/{subject:03}/{view}/{photo:02}.jpg"
                        if z.getinfo(name).file_size > 4_000_000:
                            raise ValueError("Unexpected image size")
                        yield name, z.read(name)
        return
    if shard == 4:
        with zipfile.ZipFile(CACHE / "att.zip") as z:
            for name in sorted(z.namelist()):
                if name.endswith(".pgm"):
                    yield name, z.read(name)
        return
    with tarfile.open(CACHE / "lfw.tgz", "r|gz") as archive:
        index = 0
        for f in archive:
            if f.isfile() and f.name.endswith(".jpg"):
                if index % 4 == shard:
                    yield f.name, archive.extractfile(f).read()
                index += 1
        assert index == 13233


def key(text):
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")


def run(shard):
    assert 0 <= shard <= 5 and not CACHE.is_relative_to(ROOT) and CACHE.stat().st_mode & 0o077 == 0
    os.umask(0o077)
    name = "lfw.tgz" if shard < 4 else ("att.zip" if shard == 4 else "cfp.zip")
    with (CACHE / name).open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != ARCHIVES[name]:
            raise ValueError("Incorrect public dataset")
    for script in ("face_pipeline.py", "face_artifacts.py"):
        if (PLUGIN / script).read_bytes() != (WORKER / "examples/real_models" / script).read_bytes():
            raise ValueError("Use matching trusted installed worker release")
    sys.path[:0] = [str(WORKER), str(PLUGIN)]
    from face_pipeline import FacePipeline

    pipeline = FacePipeline(MODELS)
    labels, keys, vectors, quality, counts = [], [], [], [], []
    start = time.monotonic()
    for name, data in images(shard):
        bgr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if shard == 4:  # AT&T tightly cropped 92x112 grayscale portraits
            bgr = cv2.copyMakeBorder(cv2.resize(bgr, (184, 224)), 32, 32, 32, 32, cv2.BORDER_CONSTANT)
        if max(bgr.shape[:2]) > 1536:
            ratio = 1536 / max(bgr.shape[:2])
            bgr = cv2.resize(bgr, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
        faces = pipeline(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))["faces"]
        counts.append(len(faces))
        if not faces:
            continue

        def distance(face):
            x, y, u, v = face["box"]
            return (x + u - 1) ** 2 + (y + v - 1) ** 2

        face = min(faces, key=distance)
        labels.append(int(name.split("/")[-3]) if shard == 5 else key(name.rsplit("/", 1)[0]))
        keys.append(key(name))
        vectors.append(face["vector"])
        q = list(face["quality"].values())
        quality.append(np.sqrt(min(q) * np.mean(q)))
    np.savez(
        CACHE / f"part{shard}.npz",
        ids=np.asarray(keys, dtype=np.uint64),
        labels=np.asarray(labels, dtype=np.uint64),
        x=np.asarray(vectors, dtype=np.float32),
        q=np.array(quality),
        counts=np.array(counts),
    )
    print(
        "shard",
        shard,
        "images",
        len(counts),
        "detected",
        len(keys),
        "multi",
        sum(n > 1 for n in counts),
        "seconds",
        round(time.monotonic() - start, 1),
        flush=True,
    )


if __name__ == "__main__":
    run(int(sys.argv[1]))
