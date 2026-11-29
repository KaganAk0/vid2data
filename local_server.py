#!/usr/bin/env python3
"""
puankocum.com Yerel Ağ HTTPS Sunucusu (Video + Son Kare Çözüm Özeti)
İndirilmiş arşivdeki videoları ve beyaz olmayan son karelerini (çözümün son hali)
birebir aynı arayüz üzerinden yerel ağda HTTPS ile sunar.
"""

import argparse
import http.server
import json
import mimetypes
import os
import re
import socket
import ssl
import subprocess
from urllib.parse import parse_qs, urlparse


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def ensure_self_signed_cert(cert_dir: str) -> tuple[str, str]:
    os.makedirs(cert_dir, exist_ok=True)
    cert_path = os.path.join(cert_dir, "cert.pem")
    key_path = os.path.join(cert_dir, "key.pem")
    if not (os.path.exists(cert_path) and os.path.exists(key_path)):
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-keyout",
                key_path,
                "-out",
                cert_path,
                "-days",
                "365",
                "-nodes",
                "-subj",
                "/CN=puankocum.local",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return cert_path, key_path


def has_multiple_colors(video_path: str, sseof: float) -> bool:
    """Verilen sondan ofset karesinin tek renk olmadığını (birden fazla renk içerdiğini) kontrol eder."""
    cmd = [
        "ffmpeg",
        "-v",
        "quiet",
        "-sseof",
        str(sseof),
        "-i",
        video_path,
        "-frames:v",
        "1",
        "-vf",
        "scale=64:36,format=rgb24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    raw = res.stdout
    if len(raw) < 3:
        return False
    # İlk piksele göre farklı renkte piksel oranı > %1.5 ise birden fazla renk vardır
    r0, g0, b0 = raw[0], raw[1], raw[2]
    total_px = len(raw) // 3
    diff_px = 0
    for i in range(0, total_px * 3, 3):
        if abs(raw[i] - r0) > 15 or abs(raw[i + 1] - g0) > 15 or abs(raw[i + 2] - b0) > 15:
            diff_px += 1
    return (diff_px / total_px) > 0.015


def extract_last_non_white_frame(video_path: str, out_jpg: str) -> bool:
    """Direkt en son kareden başlayarak tek renk olmayan ilk kareyi bulup çıkarır."""
    if os.path.exists(out_jpg) and os.path.getsize(out_jpg) > 0:
        return True
    os.makedirs(os.path.dirname(out_jpg), exist_ok=True)

    # En son kareden (-0.04s) başlayıp geriye doğru tara
    offsets = [-0.04, -0.1, -0.2, -0.35, -0.5, -0.8, -1.2, -2.0, -3.5, -5.0]
    chosen = offsets[0]
    for off in offsets:
        if has_multiple_colors(video_path, off):
            chosen = off
            break

    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "quiet",
        "-sseof",
        str(chosen),
        "-i",
        video_path,
        "-frames:v",
        "1",
        "-q:v",
        "2",
        out_jpg,
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return res.returncode == 0 and os.path.exists(out_jpg)


def inject_last_frame_ui(html: str) -> str:
    """Orijinal Vue şablonundaki video alanının altına son kare çözüm görüntüsünü ekler."""
    target = "</video>"
    addition = (
        "</video>\n"
        '                                <div class="mt-3 p-3" style="background:#f8f9fa;border-radius:8px;border:1px solid #e2e8f0;">\n'
        '                                    <div class="mb-2" style="font-weight:600;color:#334155;">Çözümün Son Karesi (Özet)</div>\n'
        '                                    <img :src="\'/last-frame/\' + showQuestion.id" style="width:100%;max-height:520px;object-fit:contain;border-radius:6px;" alt="Son Kare" />\n'
        "                                </div>"
    )
    if target in html and "/last-frame/" not in html:
        return html.replace(target, addition, 1)
    return html


def make_handler(out_dir: str):
    catalog_path = os.path.join(out_dir, "catalog.json")
    if os.path.exists(catalog_path):
        with open(catalog_path, "r", encoding="utf-8") as f:
            catalog = json.load(f)
    else:
        catalog = {"categories": {}, "books": [], "chapters": {}, "questions": {}}

    question_by_id = {}
    url_to_local = {}
    for ch_id, qs in catalog.get("questions", {}).items():
        for q in qs:
            question_by_id[str(q["id"])] = q
            m = q.get("media")
            if m and m.get("public_url") and q.get("_local_rel_path"):
                url_path = urlparse(m["public_url"]).path
                url_to_local[url_path] = os.path.join(out_dir, q["_local_rel_path"])

    books_by_id = {str(b["id"]): b for b in catalog.get("books", [])}
    chapter_by_id = {}
    for book_id, ch_list in catalog.get("chapters", {}).items():
        for ch in ch_list:
            chapter_by_id[str(ch["id"])] = ch

    ui_html_path = os.path.join(out_dir, "ui", "index.html")

    class LocalHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, data, status=200):
            body = json.dumps({"status": True, "status_code": status, "message": None, "data": data}, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: str, content_type: str | None = None):
            if not os.path.isfile(path):
                self.send_error(404)
                return
            ctype = content_type or mimetypes.guess_type(path)[0] or "application/octet-stream"
            size = os.path.getsize(path)
            range_hdr = self.headers.get("Range")
            if range_hdr and range_hdr.startswith("bytes="):
                parts = range_hdr[6:].split("-")
                start = int(parts[0]) if parts[0] else 0
                end = int(parts[1]) if len(parts) > 1 and parts[1] else size - 1
                end = min(end, size - 1)
                length = end - start + 1
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                with open(path, "rb") as f:
                    f.seek(start)
                    self.wfile.write(f.read(length))
                return

            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with open(path, "rb") as f:
                while chunk := f.read(65536):
                    self.wfile.write(chunk)

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path in ("/", "/soru-cozumleri"):
                if os.path.exists(ui_html_path):
                    with open(ui_html_path, "r", encoding="utf-8") as f:
                        html = inject_last_frame_ui(f.read())
                    # Mutlak puankocum.com asset linklerini yerele çevir
                    html = html.replace("https://puankocum.com/themes/", "/themes/")
                    html = html.replace("https://puankocum.com/storage/", "/storage/")
                    body = html.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_error(404, "Arayüz dosyası bulunamadı. Önce 2. seçenekle indirin.")
                return

            if path.startswith("/themes/"):
                rel = path.lstrip("/")
                self._send_file(os.path.join(out_dir, "ui", rel))
                return

            if path.startswith("/storage/"):
                local_vid = url_to_local.get(path)
                if local_vid and os.path.exists(local_vid):
                    self._send_file(local_vid, "video/mp4")
                else:
                    self.send_error(404)
                return

            if path.startswith("/last-frame/"):
                qid = path.split("/")[-1]
                q = question_by_id.get(qid)
                if not q or not q.get("_local_rel_path"):
                    self.send_error(404)
                    return
                vid_path = os.path.join(out_dir, q["_local_rel_path"])
                if not os.path.exists(vid_path):
                    self.send_error(404)
                    return
                frame_path = os.path.join(out_dir, ".frames", f"{qid}.jpg")
                if extract_last_non_white_frame(vid_path, frame_path):
                    self._send_file(frame_path, "image/jpeg")
                else:
                    self.send_error(500)
                return

            if path.startswith("/api-proxy/module/question-solution/"):
                sub = path[len("/api-proxy/module/question-solution/"):]
                if sub == "category":
                    pid = qs.get("parent_id", [None])[0]
                    cats = [c for c in catalog.get("categories", {}).values() if str(c.get("parent_id")) == str(pid) or (pid is None and c.get("parent_id") is None)]
                    self._send_json(cats)
                elif re.fullmatch(r"category/\d+", sub):
                    cid = sub.split("/")[1]
                    self._send_json(catalog.get("categories", {}).get(cid))
                elif sub == "book":
                    cid = qs.get("category_id", [None])[0]
                    books = [b for b in catalog.get("books", []) if not cid or str(b.get("category_id")) == str(cid)]
                    self._send_json(books)
                elif re.fullmatch(r"book/\d+", sub):
                    bid = sub.split("/")[1]
                    self._send_json(books_by_id.get(bid))
                elif sub == "book/chapter":
                    bid = qs.get("book_id", [None])[0]
                    pid = qs.get("parent_id", [None])[0]
                    chs = catalog.get("chapters", {}).get(str(bid), [])
                    filtered = [c for c in chs if (pid is None and c.get("parent_id") is None) or (pid is not None and str(c.get("parent_id")) == str(pid))]
                    self._send_json(filtered)
                elif re.fullmatch(r"book/chapter/\d+", sub):
                    cid = sub.split("/")[2]
                    self._send_json(chapter_by_id.get(cid))
                elif sub == "book/chapter/question":
                    cid = qs.get("chapter_id", [None])[0]
                    q_list = []
                    for q in catalog.get("questions", {}).get(str(cid), []):
                        qc = dict(q)
                        if qc.get("media") and qc["media"].get("public_url"):
                            mc = dict(qc["media"])
                            mc["public_url"] = urlparse(mc["public_url"]).path
                            qc["media"] = mc
                        q_list.append(qc)
                    self._send_json(q_list)
                elif re.fullmatch(r"book/chapter/question/\d+", sub):
                    qid = sub.split("/")[3]
                    self._send_json(question_by_id.get(qid))
                else:
                    self._send_json([])
                return

            self.send_error(404)

    return LocalHandler


def run_server(out_dir: str = "downloads", port: int = 8443):
    cert_path, key_path = ensure_self_signed_cert(os.path.join(out_dir, ".certs"))
    handler = make_handler(out_dir)
    httpd = http.server.ThreadingHTTPServer(("0.0.0.0", port), handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)

    local_ip = get_local_ip()
    print(f"Yerel HTTPS sunucusu başlatıldı:")
    print(f"  - Yerel : https://127.0.0.1:{port}/soru-cozumleri?category=1708")
    print(f"  - Ağ    : https://{local_ip}:{port}/soru-cozumleri?category=1708")
    print("Durdurmak için Ctrl+C basın.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nSunucu kullanıcı tarafından durduruldu.")
        httpd.server_close()


def main():
    parser = argparse.ArgumentParser(description="Yerel ağ HTTPS video + son kare sunucusu")
    parser.add_argument("--dir", default="downloads", help="İndirilen arşiv klasörü (varsayılan: downloads)")
    parser.add_argument("--port", type=int, default=8443, help="HTTPS port (varsayılan: 8443)")
    args = parser.parse_args()
    run_server(args.dir, args.port)


if __name__ == "__main__":
    main()
