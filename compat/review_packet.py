"""旧图证站独立核对离线归档包。"""
import hashlib
import json
import sys
from zipfile import ZipFile


with ZipFile(sys.argv[1]) as bundle:
    directory=json.loads(bundle.read('review.json'))
    if set(bundle.namelist())!={'review.json',*directory['objects']}:
        raise ValueError('额外来件未经过签收')
    for name, digest in directory['objects'].items():
        if hashlib.sha256(bundle.read(name)).hexdigest()!=digest:
            raise ValueError('现场归档片与目录不符')
print(json.dumps(directory,ensure_ascii=False))
