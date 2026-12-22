#!/usr/bin/env python3
"""Minimal stand-in for llama-server used in smoke tests."""

from __future__ import annotations

import argparse
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/health"):
            body = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("fake-llama: " + (fmt % args) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("-m", "--model", default="")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args, _unknown = parser.parse_known_args()
    line = f"fake-llama ready model={args.model} on {args.host}:{args.port}\n"
    os.write(1, line.encode("utf-8"))
    HTTPServer((args.host if args.host != "0.0.0.0" else "0.0.0.0", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
