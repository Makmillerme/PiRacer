# Camera / MJPEG

Picamera2 format BGR888 alone did NOT fix red↔blue on OV5647.
Fix: after `capture_array`, always `bgr = raw[:, :, ::-1].copy()` before vision + `cv2.imencode`.
Stream cache-bust: App `streamNonce = Date.now()` on load.
