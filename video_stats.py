#!/usr/bin/env python3
"""
puankocum.com Soru Çözümleri Video İstatistik Scripti
"""

import argparse
import asyncio
import hashlib
import json
import os
import random
import re
import struct
import sys
import time
from collections import Counter
from urllib.parse import parse_qs, urlparse

import aiohttp

BASE_URL = "https://puankocum.com"
API_PREFIX = f"{BASE_URL}/api-proxy/module/question-solution"
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".target_url")

PROXIFLY_URL = "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/http/data.txt"
SPEEDX_URL = "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt"


def get_default_target() -> str:
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            val = f.read().strip()
            if val:
                return val
    return f"{BASE_URL}/soru-cozumleri?category=1708"


def save_default_target(url: str):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        f.write(url.strip())


def parse_target_params(url_or_id: str) -> tuple[int | None, int | None, int | None]:
    s = url_or_id.strip()
    if s.isdigit():
        return int(s), None, None
    qs = parse_qs(urlparse(s).query)
    cat_id = int(qs["category"][0]) if qs.get("category") else None
    book_id = int(qs["book"][0]) if qs.get("book") else None
    chapter_id = int(qs["chapter"][0]) if qs.get("chapter") else None
    return cat_id, book_id, chapter_id


def parse_category_id(url_or_id: str) -> int | None:
    return parse_target_params(url_or_id)[0]


def normalize_proxy(line: str) -> str | None:
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    if "://" not in s:
        s = f"http://{s}"
    return s


async def load_proxies(session: aiohttp.ClientSession, mode: int, manual_input: str = "") -> list[str]:
    raw_lines: list[str] = []
    if mode in (2, 3):
        url = PROXIFLY_URL if mode == 2 else SPEEDX_URL
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
            resp.raise_for_status()
            text = await resp.text()
            raw_lines = text.splitlines()
    elif mode == 4:
        raw_lines = manual_input.replace(",", "\n").splitlines()

    proxies = []
    seen = set()
    for line in raw_lines:
        p = normalize_proxy(line)
        if p and p not in seen:
            seen.add(p)
            proxies.append(p)
    random.shuffle(proxies)
    return proxies


def normalize_html_hash(html: str) -> str:
    cleaned = re.sub(r'<meta name="csrf-token" content="[^"]+"/>', "", html)
    return hashlib.sha256(cleaned.encode("utf-8", errors="ignore")).hexdigest()


async def compute_reference_hash(session: aiohttp.ClientSession, url: str) -> str | None:
    """Kendi IP'mizden 3 kez doğrulayarak referans web hash'ini üretir."""
    hashes = []
    for i in range(3):
        if i > 0:
            await asyncio.sleep(1.0)
        for attempt in range(5):
            try:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                    if resp.status == 429:
                        await asyncio.sleep(2.0 * (attempt + 1))
                        continue
                    if resp.status == 200:
                        hashes.append(normalize_html_hash(await resp.text()))
                        break
            except Exception:
                await asyncio.sleep(1.0)
    if len(hashes) == 3 and len(set(hashes)) == 1:
        return hashes[0]
    return hashes[0] if hashes else None


class ClientPool:
    def __init__(self, proxies: list[str] | None = None, min_interval: float = 1.05, reference_hash: str | None = None):
        self.untested = list(proxies) if proxies else []
        self.good: list[str] = []
        self.proxy_cooldown: dict[str, float] = {}
        self.proxy_fails: dict[str, int] = {}
        self.min_interval = min_interval
        self.reference_hash = reference_hash
        self._lock = asyncio.Lock()
        self._next_allowed = 0.0
        self._good_idx = 0
        self.has_proxies = bool(self.untested)
        self.sem = asyncio.Semaphore(100 if self.has_proxies else 2)
        self.direct_sem = asyncio.Semaphore(2)
        self.failed_requests: list[str] = []

    async def _wait_direct(self):
        async with self._lock:
            now = time.monotonic()
            if now < self._next_allowed:
                await asyncio.sleep(self._next_allowed - now)
            self._next_allowed = time.monotonic() + self.min_interval

    def _backoff_direct(self, seconds: float):
        target = time.monotonic() + seconds
        if target > self._next_allowed:
            self._next_allowed = target

    def _next_proxy(self) -> str | None:
        now = time.monotonic()
        if self.good:
            for _ in range(len(self.good)):
                p = self.good[self._good_idx % len(self.good)]
                self._good_idx += 1
                if self.proxy_cooldown.get(p, 0.0) <= now:
                    return p
        if self.untested:
            return self.untested.pop()
        return None

    def _mark_proxy_429(self, proxy: str):
        self.proxy_cooldown[proxy] = time.monotonic() + 30.0

    def _mark_proxy_fail(self, proxy: str):
        if proxy in self.good:
            fails = self.proxy_fails.get(proxy, 0) + 1
            self.proxy_fails[proxy] = fails
            if fails >= 3:
                self.good.remove(proxy)

    def _mark_proxy_ok(self, proxy: str):
        self.proxy_fails[proxy] = 0
        if proxy not in self.good:
            self.good.append(proxy)

    def _drop_proxy_immediately(self, proxy: str):
        if proxy in self.good:
            self.good.remove(proxy)

    async def get_html_verified(self, session: aiohttp.ClientSession, url: str) -> tuple[int, str | None]:
        """UI sayfasını çeker; proxy 404/hata verirse veya web hash uyuşmazsa proxy'yi değiştirir."""
        last_status = 0
        max_attempts = 16 if self.has_proxies else 6
        for attempt in range(max_attempts):
            use_proxy = attempt < (max_attempts - 3) and (bool(self.good) or bool(self.untested))
            proxy = self._next_proxy() if use_proxy else None
            sem = self.sem if proxy else self.direct_sem
            try:
                async with sem:
                    if not proxy:
                        await self._wait_direct()
                    timeout = aiohttp.ClientTimeout(total=4.5, sock_connect=2.0) if proxy else aiohttp.ClientTimeout(total=15)
                    async with session.get(url, proxy=proxy, timeout=timeout) as resp:
                        last_status = resp.status
                        if resp.status == 429:
                            if proxy:
                                self._mark_proxy_429(proxy)
                                continue
                            await asyncio.sleep(2.0 * (attempt + 1))
                            continue
                        if resp.status != 200:
                            if proxy:
                                self._drop_proxy_immediately(proxy)
                                continue
                            return resp.status, None
                        html = await resp.text()
                        if self.reference_hash and normalize_html_hash(html) != self.reference_hash:
                            if proxy:
                                self._drop_proxy_immediately(proxy)
                                continue
                        if proxy:
                            self._mark_proxy_ok(proxy)
                        return 200, html
            except Exception:
                if proxy:
                    self._mark_proxy_fail(proxy)
                else:
                    await asyncio.sleep(1.0)
        return last_status, None

    async def get_json(self, session: aiohttp.ClientSession, url: str, params=None):
        last_err = "Bilinmeyen hata"
        max_attempts = 20 if self.has_proxies else 14
        for attempt in range(max_attempts):
            use_proxy = attempt < (max_attempts - 4) and (bool(self.good) or bool(self.untested))
            proxy = self._next_proxy() if use_proxy else None
            sem = self.sem if proxy else self.direct_sem
            try:
                async with sem:
                    if not proxy:
                        await self._wait_direct()
                    timeout = aiohttp.ClientTimeout(total=4.5, sock_connect=2.0) if proxy else aiohttp.ClientTimeout(total=20)
                    async with session.get(
                        url, params=params, proxy=proxy, timeout=timeout
                    ) as resp:
                        if resp.status == 429:
                            last_err = "HTTP 429"
                            if proxy:
                                self._mark_proxy_429(proxy)
                                continue
                            ra = resp.headers.get("Retry-After")
                            wait = float(ra) if ra and ra.isdigit() else min(45.0, 2.0 * max(1, attempt - (max_attempts - 5)))
                            self._backoff_direct(max(1.0, wait))
                            continue
                        if resp.status in (403, 404) or resp.status >= 500:
                            last_err = f"HTTP {resp.status}"
                            if proxy:
                                self._drop_proxy_immediately(proxy)
                                continue
                        resp.raise_for_status()
                        payload = await resp.json()
                        if proxy:
                            self._mark_proxy_ok(proxy)
                        return payload.get("data")
            except Exception as exc:
                last_err = str(exc) or type(exc).__name__
                if proxy:
                    self._mark_proxy_fail(proxy)
                else:
                    await asyncio.sleep(min(15.0, 1.5 * (attempt + 1)))
        self.failed_requests.append(f"{url} params={params} ({last_err})")
        return None


async def collect_books(session, pool: ClientPool, category_id: int | None = None, book_id: int | None = None) -> list[dict]:
    if book_id is not None:
        b = await pool.get_json(session, f"{API_PREFIX}/book/{book_id}")
        return [b] if b else []

    if category_id is None:
        roots = await pool.get_json(session, f"{API_PREFIX}/category")
        if not roots:
            return []
        books = []
        for res in await asyncio.gather(*(collect_books(session, pool, c["id"]) for c in roots)):
            books.extend(res)
        return books

    cat = await pool.get_json(session, f"{API_PREFIX}/category/{category_id}")
    if not cat:
        return []
    books = []
    if cat.get("books_count", 0) > 0:
        b_list = await pool.get_json(session, f"{API_PREFIX}/book", params={"category_id": category_id})
        if b_list:
            books.extend(b_list)
    if cat.get("children_count", 0) > 0:
        subcats = await pool.get_json(session, f"{API_PREFIX}/category", params={"parent_id": category_id})
        if subcats:
            for res in await asyncio.gather(*(collect_books(session, pool, sc["id"]) for sc in subcats)):
                books.extend(res)
    return books


async def map_site_tree(
    session,
    pool: ClientPool,
    category_id: int | None = None,
    book_id: int | None = None,
    chapter_id: int | None = None,
    indent: int = 0,
) -> tuple[int, int]:
    """Hedef URL'yi (kategori, kitap, bölüm/test) dallandırarak haritasını çıkarır."""
    if chapter_id is not None and book_id is not None:
        b = await pool.get_json(session, f"{API_PREFIX}/book/{book_id}")
        ch = await pool.get_json(session, f"{API_PREFIX}/book/chapter/{chapter_id}")
        if b:
            print(f"[Kitap {b['id']}] {b['title']}")
        if ch:
            print(f"  [Bölüm/Test {ch['id']}] {ch['title']} (soru={ch.get('questions_count', 0)})")
            if ch.get("questions_count", 0) == 0:
                subs = await pool.get_json(session, f"{API_PREFIX}/book/chapter", params={"book_id": book_id, "parent_id": chapter_id}) or []
                for s in subs:
                    print(f"    [Alt Bölüm/Test {s['id']}] {s['title']} (soru={s.get('questions_count', 0)})")
        return (1 if category_id else 0), (1 if b else 0)

    if book_id is not None:
        b = await pool.get_json(session, f"{API_PREFIX}/book/{book_id}")
        if not b:
            return 0, 0
        print(f"[Kitap {b['id']}] {b['title']} ({b.get('chapters_count', 0)} bölüm/test)")
        chs = await pool.get_json(session, f"{API_PREFIX}/book/chapter", params={"book_id": book_id}) or []
        for c in chs:
            print(f"  [Bölüm/Test {c['id']}] {c['title']} (soru={c.get('questions_count', 0)})")
        return (1 if category_id else 0), 1

    total_cats, total_books = 0, 0
    if category_id is None:
        cats = await pool.get_json(session, f"{API_PREFIX}/category") or []
        for c in cats:
            print(f"{'  ' * indent}[Kategori {c['id']}] {c['title']} (kitap={c.get('books_count', 0)}, alt={c.get('children_count', 0)})")
            total_cats += 1
            sc, sb = await map_site_tree(session, pool, c["id"], indent + 1)
            total_cats += sc
            total_books += sb
        return total_cats, total_books

    cat = await pool.get_json(session, f"{API_PREFIX}/category/{category_id}")
    if not cat:
        return 0, 0
    if indent == 0:
        print(f"[Kategori {cat['id']}] {cat['title']}")
        total_cats += 1
    if cat.get("books_count", 0) > 0:
        books = await pool.get_json(session, f"{API_PREFIX}/book", params={"category_id": category_id}) or []
        for b in books:
            print(f"{'  ' * (indent + 1)}[Kitap {b['id']}] {b['title']} ({b.get('chapters_count', 0)} bölüm/test)")
            total_books += 1
    if cat.get("children_count", 0) > 0:
        subcats = await pool.get_json(session, f"{API_PREFIX}/category", params={"parent_id": category_id}) or []
        for sc in subcats:
            print(f"{'  ' * (indent + 1)}[Kategori {sc['id']}] {sc['title']}")
            total_cats += 1
            c2, b2 = await map_site_tree(session, pool, sc["id"], indent + 2)
            total_cats += c2
            total_books += b2
    return total_cats, total_books


async def collect_book_tree(session, pool: ClientPool, book_id: int, parent_id=None, target_chapter_id: int | None = None):
    if target_chapter_id is not None and parent_id is None:
        ch = await pool.get_json(session, f"{API_PREFIX}/book/chapter/{target_chapter_id}")
        if not ch:
            return 0, []
        if ch.get("questions_count", 0) > 0:
            q_list = await pool.get_json(session, f"{API_PREFIX}/book/chapter/question", params={"chapter_id": ch["id"]})
            return 1, [(ch, q_list)]
        sub_count, sub_res = await collect_book_tree(session, pool, book_id, parent_id=ch["id"])
        return 1 + (sub_count or 0), sub_res

    chapters = await pool.get_json(
        session,
        f"{API_PREFIX}/book/chapter",
        params={"book_id": book_id, **({"parent_id": parent_id} if parent_id is not None else {})},
    )
    if chapters is None:
        return None, []

    leaf_chapters = []
    total_chapters = len(chapters)

    async def _handle(ch):
        if ch.get("questions_count", 0) > 0:
            q_list = await pool.get_json(session, f"{API_PREFIX}/book/chapter/question", params={"chapter_id": ch["id"]})
            return 0, [(ch, q_list)]
        sub_count, sub_res = await collect_book_tree(session, pool, book_id, parent_id=ch["id"])
        return (sub_count or 0), sub_res

    results = await asyncio.gather(*(_handle(ch) for ch in chapters))
    for sub_count, res in results:
        total_chapters += sub_count
        for ch, q_list in res:
            leaf_chapters.append((ch, q_list))
    return total_chapters, leaf_chapters


def _iter_boxes(buf: bytes, start: int = 0, end: int | None = None):
    if end is None:
        end = len(buf)
    pos = start
    while pos + 8 <= end:
        size = struct.unpack_from(">I", buf, pos)[0]
        btype = buf[pos + 4 : pos + 8]
        hsize = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = struct.unpack_from(">Q", buf, pos + 8)[0]
            hsize = 16
        elif size == 0:
            size = end - pos
        if size < hsize:
            break
        yield btype, pos, pos + hsize, pos + size
        pos += size


def parse_moov(moov_bytes: bytes) -> tuple[float | None, int | None, int | None]:
    dur_sec, best_w, best_h = None, None, None
    for btype, _, dstart, dend in _iter_boxes(moov_bytes):
        if btype == b"mvhd" and dstart + 20 <= len(moov_bytes):
            ver = moov_bytes[dstart]
            if ver == 0:
                ts, dur = struct.unpack_from(">II", moov_bytes, dstart + 12)
                if ts > 0:
                    dur_sec = dur / ts
            elif ver == 1 and dstart + 32 <= len(moov_bytes):
                ts, dur = struct.unpack_from(">IQ", moov_bytes, dstart + 20)
                if ts > 0:
                    dur_sec = dur / ts
        elif btype == b"trak":
            is_video, w, h = False, None, None
            for tb, _, ts, te in _iter_boxes(moov_bytes, dstart, min(dend, len(moov_bytes))):
                if tb == b"tkhd" and ts + 84 <= len(moov_bytes):
                    ver = moov_bytes[ts]
                    off = ts + (88 if ver == 1 else 76)
                    if off + 8 <= len(moov_bytes):
                        wf, hf = struct.unpack_from(">II", moov_bytes, off)
                        if (wf >> 16) > 0 and (hf >> 16) > 0:
                            w, h = wf >> 16, hf >> 16
                elif tb == b"mdia":
                    for mb, _, ms, _ in _iter_boxes(moov_bytes, ts, min(te, len(moov_bytes))):
                        if mb == b"hdlr" and ms + 12 <= len(moov_bytes):
                            if moov_bytes[ms + 8 : ms + 12] == b"vide":
                                is_video = True
            if is_video and w and h:
                best_w, best_h = w, h
    return dur_sec, best_w, best_h


async def fetch_range(session: aiohttp.ClientSession, url: str, start: int, end: int) -> bytes | None:
    for attempt in range(4):
        try:
            async with session.get(
                url, headers={"Range": f"bytes={start}-{end}"}, timeout=aiohttp.ClientTimeout(total=20)
            ) as resp:
                if resp.status in (200, 206):
                    return await resp.read()
                if resp.status == 429:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                return None
        except Exception:
            await asyncio.sleep(0.4 * (attempt + 1))
    return None


async def probe_video(session: aiohttp.ClientSession, sem: asyncio.Semaphore, url: str, size: int):
    async with sem:
        head = await fetch_range(session, url, 0, 32767)
        if not head:
            return None, None, None
        for btype, pos, hstart, bend in _iter_boxes(head):
            if btype == b"moov":
                if bend <= len(head):
                    return parse_moov(head[hstart:bend])
                buf = await fetch_range(session, url, hstart, bend - 1)
                return parse_moov(buf) if buf else (None, None, None)
            if btype == b"mdat" and size and bend < size:
                tail = await fetch_range(session, url, bend, size - 1)
                if tail:
                    for tb, _, ts, te in _iter_boxes(tail):
                        if tb == b"moov":
                            return parse_moov(tail[ts:min(te, len(tail))])
                return None, None, None
        return None, None, None


async def verify_via_ui(session: aiohttp.ClientSession, pool: ClientPool, category_id: int | None, book_records: list[dict]) -> list[str]:
    """Normal arayüz URL'lerine (kategori, kitap, bölüm/test) erişip hash ve blok sayılarını doğrular."""
    issues = []
    ui_url = f"{BASE_URL}/soru-cozumleri" + (f"?category={category_id}" if category_id else "")

    async def _check_url(label: str, url: str):
        status, html = await pool.get_html_verified(session, url)
        if status != 200 or not html or "QuestionSolutionApp" not in html:
            issues.append(f"{label}: Arayüz doğrulama hatası (HTTP {status})")

    ui_tasks = [_check_url("Ana arayüz", ui_url)]
    for rec in book_records:
        book = rec["book"]
        cid = category_id or book.get("category_id")
        ui_tasks.append(_check_url(book["title"], f"{BASE_URL}/soru-cozumleri?category={cid}&book={book['id']}"))
        # Her kitaptan ilk bölüm/test URL'sini de doğrudan arayüz üzerinden doğrula
        leaf_chapters = rec["leaf_chapters"]
        if leaf_chapters:
            sample_ch = leaf_chapters[0][0]
            ui_tasks.append(
                _check_url(
                    f"{book['title']} ({sample_ch['title']})",
                    f"{BASE_URL}/soru-cozumleri?category={cid}&book={book['id']}&chapter={sample_ch['id']}",
                )
            )

        expected_ch = book.get("chapters_count")
        actual_ch = rec.get("total_chapters")
        if not rec.get("scoped_chapter") and expected_ch is not None and actual_ch != expected_ch:
            issues.append(f"{book['title']}: Eksik bölüm/test bloğu (beklenen={expected_ch}, alınan={actual_ch})")

        expected_q = sum(ch.get("questions_count", 0) for ch, _ in leaf_chapters)
        actual_q = sum(len(qs) for _, qs in leaf_chapters if qs is not None)
        missing_blocks = sum(1 for _, qs in leaf_chapters if qs is None)
        if missing_blocks > 0 or expected_q != actual_q:
            issues.append(
                f"{book['title']}: Eksik soru bloğu={missing_blocks}, beklenen={expected_q}, alınan={actual_q}"
            )

    await asyncio.gather(*ui_tasks)
    return issues


async def measure_download_speed(session: aiohttp.ClientSession, urls: list[str], sample_count: int = 12, workers: int = 8) -> tuple[float, float]:
    """Kendi IP'miz üzerinden tekli ve paralel indirme hızını (MB/s) ölçer."""
    sample = urls[:sample_count]
    if not sample:
        return 0.0, 0.0

    async def _dl(u: str) -> int:
        async with session.get(u, timeout=aiohttp.ClientTimeout(total=20)) as resp:
            resp.raise_for_status()
            return len(await resp.read())

    # Tekli hız (ilk 3 video)
    t0 = time.perf_counter()
    b_single = 0
    for u in sample[:3]:
        b_single += await _dl(u)
    dt_single = time.perf_counter() - t0
    single_mbs = (b_single / 1e6 / dt_single) if dt_single > 0 else 0.0

    # Paralel hız
    sem = asyncio.Semaphore(workers)
    async def _dl_sem(u: str) -> int:
        async with sem:
            return await _dl(u)

    t1 = time.perf_counter()
    b_par = sum(await asyncio.gather(*(_dl_sem(u) for u in sample)))
    dt_par = time.perf_counter() - t1
    par_mbs = (b_par / 1e6 / dt_par) if dt_par > 0 else 0.0
    return single_mbs, par_mbs


def choose_mode_interactive(current_target: str) -> tuple[int, str, str]:
    print(f"Aktif URL: {current_target}")
    print("İşlem / Bağlantı yöntemini seçin:")
    print("  1) Kendi IP adresimiz üzerinden istatistik al (bekleme ile)")
    print("  2) Videoları ve site arayüzünü indir (video_downloader.py)")
    print("  3) proxifly/free-proxy-list ile istatistik al (GitHub'dan taze çekilir)")
    print("  4) TheSpeedX/PROXY-List ile istatistik al (GitHub'dan taze çekilir)")
    print("  5) Elle girilen proxy listesi ile istatistik al")
    print("  6) Yerel ağda HTTPS sunucu başlat (video + son kare - local_server.py)")
    print("  7) Hedef URL'yi değiştir ve haritasını çıkar")
    while True:
        choice = input("Seçiminiz (1-7): ").strip()
        if choice in ("1", "2", "3", "4", "5", "6", "7"):
            mode = int(choice)
            break
        print("Lütfen 1-7 arası bir değer girin.")

    manual = ""
    new_target = current_target
    if mode == 5:
        print("Proxy listesini girin (her satıra bir tane veya virgülle ayırın, bitirmek için boş satır):")
        lines = []
        while True:
            line = input()
            if not line.strip():
                break
            lines.append(line)
        manual = "\n".join(lines)
    elif mode == 7:
        entered = input(f"Yeni hedef URL [{BASE_URL}/soru-cozumleri]: ").strip()
        new_target = entered or f"{BASE_URL}/soru-cozumleri"
        save_default_target(new_target)
    return mode, manual, new_target


async def main():
    default_target = get_default_target()
    parser = argparse.ArgumentParser(description="puankocum.com video çözüm istatistikleri")
    parser.add_argument("target", nargs="?", default=default_target)
    parser.add_argument("--mode", type=int, choices=[1, 2, 3, 4, 5, 6, 7], help="1-7 arası işlem modu")
    parser.add_argument("--proxies", type=str, default="", help="Mod 5 için virgülle ayrılmış proxy listesi")
    parser.add_argument("--out", type=str, default="downloads", help="Mod 2 ve 6 için klasör (varsayılan: downloads)")
    parser.add_argument("--port", type=int, default=8443, help="Mod 6 için HTTPS port (varsayılan: 8443)")
    parser.add_argument("--limit", type=int, default=0, help="Mod 2 veya testler için maksimum öğe sayısı (0 = tümü)")
    args = parser.parse_args()

    target_url = args.target
    if args.mode:
        mode = args.mode
        manual = args.proxies
        if mode == 7:
            save_default_target(target_url)
    else:
        mode, manual, target_url = choose_mode_interactive(target_url)

    if mode == 2:
        from video_downloader import run_downloader
        out_dir = input(f"Kayıt klasörü [{args.out}]: ").strip() if not args.mode else args.out
        await run_downloader(target_url, out_dir or args.out, api_mode=3, limit=args.limit)
        return

    if mode == 6:
        from local_server import run_server
        out_dir = input(f"Arşiv klasörü [{args.out}]: ").strip() if not args.mode else args.out
        run_server(out_dir or args.out, args.port)
        return

    t_total_start = time.perf_counter()
    category_id, book_id, chapter_id = parse_target_params(target_url)
    connector = aiohttp.TCPConnector(limit=300)
    headers = {"User-Agent": "Mozilla/5.0"}

    async with aiohttp.ClientSession(connector=connector, headers=headers) as session:
        proxies = []
        if mode in (3, 4, 5):
            proxy_source_mode = {3: 2, 4: 3, 5: 4}[mode]
            print("Proxy listesi çekiliyor...")
            proxies = await load_proxies(session, proxy_source_mode, manual)
            print(f"{len(proxies)} proxy alındı (veri çekilirken canlı test edilecek).")

        ref_hash = await compute_reference_hash(session, target_url)
        pool = ClientPool(proxies=proxies if proxies else None, min_interval=1.05, reference_hash=ref_hash)

        if mode == 7:
            print(f"Harita çıkarılıyor: {target_url}")
            cats, bks = await map_site_tree(session, pool, category_id, book_id, chapter_id)
            print(f"\nHarita tamamlandı: {cats} kategori, {bks} kitap (Aktif URL kaydedildi: {target_url})")
            return

        print("Kitaplar ve bölümler taranıyor...")
        books = await collect_books(session, pool, category_id, book_id)
        if not books:
            print("Kitap bulunamadı.")
            return

        if args.limit > 0:
            books = books[:args.limit]

        book_trees = await asyncio.gather(*(collect_book_tree(session, pool, b["id"], target_chapter_id=chapter_id) for b in books))
        book_records = []
        all_videos = []
        for b, (total_ch, leaf_chapters) in zip(books, book_trees):
            vids = []
            for _, qs in leaf_chapters:
                if qs:
                    for q in qs:
                        m = q.get("media")
                        if m and m.get("public_url"):
                            vids.append({"size": m.get("size") or 0, "url": m["public_url"], "book_id": b["id"]})
            book_records.append({"book": b, "total_chapters": total_ch, "scoped_chapter": chapter_id is not None, "leaf_chapters": leaf_chapters, "videos": vids})
            all_videos.extend(vids)

        print(f"Video meta verileri okunuyor ({len(all_videos)} video)...")
        probe_sem = asyncio.Semaphore(120)
        results = await asyncio.gather(*(probe_video(session, probe_sem, v["url"], v["size"]) for v in all_videos))

        durations = [d for d, _, _ in results if d is not None]
        widths = [w for _, w, h in results if w is not None and h is not None]
        heights = [h for _, w, h in results if w is not None and h is not None]
        res_counts = Counter(f"{w}x{h}" for _, w, h in results if w is not None and h is not None)

        issues = await verify_via_ui(session, pool, category_id, book_records)
        single_mbs, par_mbs = await measure_download_speed(session, [v["url"] for v in all_videos])
        elapsed_sec = time.perf_counter() - t_total_start

        total_bytes = sum(v["size"] for v in all_videos)
        avg_dur = (sum(durations) / len(durations)) if durations else 0.0
        avg_w = (sum(widths) / len(widths)) if widths else 0
        avg_h = (sum(heights) / len(heights)) if heights else 0

        print("\n--- SONUÇ ---")
        print(f"Kitap Sayısı       : {len(books)}")
        print(f"Video Sayısı       : {len(all_videos)}")
        print(f"Toplam Boyut       : {total_bytes / 1e9:.2f} GB ({total_bytes / (1024**3):.2f} GiB)")
        print(f"Ortalama Süre      : {avg_dur:.1f} sn ({int(avg_dur // 60)} dk {int(round(avg_dur % 60)):02d} sn)")
        print(f"Ortalama Çözünürlük: {avg_w:.0f}x{avg_h:.0f} ({dict(res_counts)})")
        print(f"İndirme Hızı       : Tekli {single_mbs:.2f} MB/s | Paralel (8x) {par_mbs:.2f} MB/s")
        print(f"İşlem Süresi       : {elapsed_sec / 60:.2f} dk ({elapsed_sec:.1f} sn)")
        print("Kitaplar:")
        for rec in book_records:
            b = rec["book"]
            b_bytes = sum(v["size"] for v in rec["videos"])
            print(f"  - {b['title']}: {len(rec['videos'])} video, {b_bytes / 1e9:.2f} GB")
        if issues or pool.failed_requests:
            print("Doğrulama / Erişim Uyarıları:")
            for iss in issues:
                print(f"  ! {iss}")
            for freq in pool.failed_requests[:10]:
                print(f"  ! Ulaşılamayan istek: {freq}")
            if len(pool.failed_requests) > 10:
                print(f"  ! ... ve {len(pool.failed_requests) - 10} istek daha.")
        else:
            print(f"Doğrulama          : Başarılı ({len(books)}/{len(books)} kitap, tüm bloklar eksiksiz)")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, asyncio.CancelledError, EOFError):
        print("\nİşlem kullanıcı tarafından durduruldu.")
        sys.exit(0)
