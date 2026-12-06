"""归档消费端的离线核对包。

包内 review.json 记录 objects 文件名到 SHA-256；包内不得有目录外文件，
否则拒收。rights 字段限定本权利范围——另一站只能读自己权利范围内的包，
报名先后不构成提前解出他队图证的依据。
"""
from __future__ import annotations

import hashlib
import json
from zipfile import ZipFile, ZIP_DEFLATED


def build_bundle(path, manifest: dict, objects: dict[str, bytes]) -> dict:
    """生成归档包；manifest 的 objects 摘要在写出时现算。"""
    manifest = dict(manifest)
    manifest["objects"] = {
        name: hashlib.sha256(data).hexdigest() for name, data in objects.items()
    }
    with ZipFile(path, "w", ZIP_DEFLATED) as z:
        z.writestr("review.json", json.dumps(manifest, ensure_ascii=False))
        for name, data in objects.items():
            z.writestr(name, data)
    return manifest


def verify_bundle(path) -> dict:
    """独立核对：文件名集合须与目录完全一致，逐片校验 SHA-256。"""
    with ZipFile(path) as z:
        directory = json.loads(z.read("review.json"))
        if set(z.namelist()) != {"review.json", *directory["objects"]}:
            raise ValueError("额外来件未经过签收")
        for name, digest in directory["objects"].items():
            if hashlib.sha256(z.read(name)).hexdigest() != digest:
                raise ValueError("现场归档片与目录不符")
    return directory
