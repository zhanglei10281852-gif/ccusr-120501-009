"""自带 HTTP 端口的部署入口。

    python -m icetimer.server --fixtures fixtures --host 127.0.0.1 --port 8073

端点（全部 JSON）：
    GET  /health              存活检查
    GET  /query/warmups       热身经过
    GET  /query/starts        正式出发
    GET  /query/crossings     实际过线
    GET  /query/frames        看台收到图（含齐缺与迟来标记）
    GET  /query/rankings      排名/参与记录/待独立取证
    GET  /segments/<run>      某条次的分段结果（默认安排）
    POST /ingest/late-fragment  Body 为十六进制数据报：补录迟来分片
    POST /appeals             办理固定前序里的申诉并返回评估
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .service import (
    DEFAULT_CHOICE,
    DuplicateEvidence,
    NotReady,
    RightsError,
    TimingService,
)


def _item(e):
    return e.as_dict()


def make_handler(service: TimingService):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, obj, status=200):
            body = json.dumps(obj, ensure_ascii=False, default=str).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def do_GET(self):  # noqa: N802
            path = self.path.rstrip("/")
            if path == "/health":
                return self._send({"ok": True})
            if path == "/query/warmups":
                return self._send([_item(e) for e in service.warmups()])
            if path == "/query/starts":
                return self._send([_item(e) for e in service.official_starts()])
            if path == "/query/crossings":
                return self._send([_item(e) for e in service.crossings()])
            if path == "/query/frames":
                return self._send(service.spectator_frames())
            if path == "/query/rankings":
                return self._send(service.rankings(DEFAULT_CHOICE))
            if path.startswith("/segments/"):
                try:
                    run = int(path.rsplit("/", 1)[1])
                except ValueError:
                    return self._send({"error": "条次号无效"}, 400)
                try:
                    return self._send(service.segment(run, DEFAULT_CHOICE).as_dict())
                except KeyError:
                    return self._send({"error": f"run {run} 无分段"}, 404)
            return self._send({"error": "未知路径"}, 404)

        def do_POST(self):  # noqa: N802
            path = self.path.rstrip("/")
            if path == "/ingest/late-fragment":
                try:
                    doc = json.loads(self._body() or b"{}")
                    item = service.ingest_camera_datagram(
                        bytes.fromhex(doc["datagram_hex"]),
                        dealer=doc.get("dealer"), take_at=doc.get("take_at"))
                except (ValueError, KeyError) as exc:
                    return self._send({"error": str(exc)}, 400)
                except DuplicateEvidence as exc:
                    return self._send({"error": str(exc)}, 409)
                return self._send({"registered": item.as_dict()})
            if path == "/appeals":
                try:
                    return self._send(service.file_appeal().as_dict())
                except (RightsError, NotReady) as exc:
                    return self._send({"error": str(exc)}, 409)
            return self._send({"error": "未知路径"}, 404)

        def log_message(self, *args):  # 静默
            pass

    return Handler


def main(argv=None):
    parser = argparse.ArgumentParser(prog="icetimer.server")
    parser.add_argument("--fixtures", default="fixtures")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8073)
    args = parser.parse_args(argv)
    service = TimingService(args.fixtures)
    counts = service.ingest_all_native()
    print(f"icetimer 已启动: http://{args.host}:{args.port} "
          f"(fixtures={args.fixtures}, 入库={counts})")
    ThreadingHTTPServer((args.host, args.port),
                        make_handler(service)).serve_forever()


if __name__ == "__main__":
    main()
