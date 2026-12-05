"""旧评审端查询已取得的计时卡。"""
import json
from pathlib import Path
import struct
import sys
import zlib


wire=Path(sys.argv[1]).read_bytes()
kind,generation,run,left,right,frame,mode=struct.unpack_from('<HHIIIIB',wire)
if kind!=0xC15B or zlib.crc32(wire[:21])!=struct.unpack_from('<I',wire,21)[0] or right<left:
    raise ValueError('原计时卡无法核对')
print(json.dumps({'run':run,'site_gen':generation,'range':[left,right],'frame':frame,'mode':mode},ensure_ascii=False))
