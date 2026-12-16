#!/usr/bin/env python3
"""Simple MJPEG HTTP preview for PiRacer camera (browser-friendly)."""
from __future__ import annotations

import io
import logging
import socketserver
from http import server
from threading import Condition

from libcamera import Transform
from picamera2 import Picamera2
from picamera2.encoders import JpegEncoder
from picamera2.outputs import FileOutput

HOST = "0.0.0.0"
PORT = 8080
WIDTH = 1280
HEIGHT = 720
FPS = 20

PAGE = f"""\
<html>
<head>
<title>PiRacer camera</title>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<style>
  html, body {{ margin: 0; background: #111; color: #eee; font-family: sans-serif; }}
  .wrap {{ display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 12px; }}
  img {{ max-width: 100%; height: auto; background: #000; }}
</style>
</head>
<body>
  <div class="wrap">
    <div>PiRacer live · :{PORT}</div>
    <img src="stream.mjpg"/>
  </div>
</body>
</html>
"""


class StreamingOutput(io.BufferedIOBase):
    def __init__(self) -> None:
        self.frame = None
        self.condition = Condition()

    def write(self, buf: bytes) -> int:  # type: ignore[override]
        with self.condition:
            self.frame = buf
            self.condition.notify_all()
        return len(buf)


output = StreamingOutput()


class StreamingHandler(server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path in ("/", "/index.html"):
            content = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        if self.path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Age", "0")
            self.send_header("Cache-Control", "no-cache, private")
            self.send_header("Pragma", "no-cache")
            self.send_header(
                "Content-Type", "multipart/x-mixed-replace; boundary=FRAME"
            )
            self.end_headers()
            try:
                while True:
                    with output.condition:
                        output.condition.wait()
                        frame = output.frame
                    self.wfile.write(b"--FRAME\r\n")
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(frame)))
                    self.end_headers()
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                logging.info("client disconnected: %s", self.client_address)
            return

        self.send_error(404)
        self.end_headers()

    def log_message(self, fmt: str, *args) -> None:
        logging.info("%s - %s", self.client_address[0], fmt % args)


class StreamingServer(socketserver.ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    picam2 = Picamera2()
    # 180° = hflip + vflip (same as rpicam --rotation 180)
    cfg = picam2.create_video_configuration(
        main={"size": (WIDTH, HEIGHT), "format": "RGB888"},
        controls={"FrameRate": FPS},
        transform=Transform(hflip=True, vflip=True),
    )
    picam2.configure(cfg)
    picam2.start_recording(JpegEncoder(), FileOutput(output))
    logging.info("MJPEG http://%s:%s/", HOST, PORT)
    try:
        with StreamingServer((HOST, PORT), StreamingHandler) as httpd:
            httpd.serve_forever()
    finally:
        picam2.stop_recording()


if __name__ == "__main__":
    main()
