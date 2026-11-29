#!/usr/bin/env python3
"""
puankocum.com Soru Çözümleri Video ve Arayüz İndirici
"""

import argparse
import asyncio
import json
import os
import re
import shutil
import sys
import time
from urllib.parse import urlparse

import aiohttp

from video_stats import (
    API_PREFIX,
    BASE_URL,
    ClientPool,
    collect_books,
    load_proxies,
    parse_target_params,
)


def safe_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    return cleaned[:100] or "isimsiz"


async def download_ui_and_assets(session: aiohttp.ClientSession, target_url: str, out_dir: str):
    ui_dir = os.path.join(out_dir, "ui")
    os.makedirs(ui_dir, exist_ok=True)
    async with session.get(target_url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
        resp.raise_for_status()
        html = await resp.text()

    with open(os.path.join(ui_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)

    # Sayfadaki /themes/puankocum/... statik dosyalarını da indir
    asset_urls = set(re.findall(r'https://puankocum\.com/themes/[^\s"\'\<\>\?]+(?:\?[^\s"\'\<\>]+)?', html))
    sem = asyncio.Semaphore(10)

    async def _dl_asset(u: str):
        async with sem:
            try:
                rel = urlparse(u).path.lstrip("/")
                dest = os.path.join(ui_dir, rel)
                if os.path.exists(dest):
                    return
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                async with session.get(u, timeout=aiohttp.ClientTimeout(total=20)) as r:
                    if r.status == 200:
                        data = await r.read()
                        with open(dest, "wb") as af:
                            af.write(data)
            except Exception:
                pass

    await asyncio.gather(*(_dl_asset(u) for u in asset_urls))


async def collect_book_catalog_and_videos(
    session: aiohttp.ClientSession,
    pool: ClientPool,
    book: dict,
    all_chapters_out: list,
    questions_by_chapter_out: dict,
    parent_id=None,
    path_parts=None,
):
    if path_parts is None:
        path_parts = [safe_name(book["title"])]

    chapters = await pool.get_json(
        session,
        f"{API_PREFIX}/book/chapter",
        params={"book_id": book["id"], **({"parent_id": parent_id} if parent_id is not None else {})},
    )
    if not chapters:
        return []

    all_chapters_out.extend(chapters)

    async def _handle(ch):
        cur_path = path_parts + [safe_name(ch["title"])]
        if ch.get("questions_count", 0) > 0:
            qs = await pool.get_json(session, f"{API_PREFIX}/book/chapter/question", params={"chapter_id": ch["id"]})
            items = []
            if qs:
                enriched_qs = []
                for idx, q in enumerate(qs, 1):
                    q_copy = dict(q)
                    m = q.get("media")
                    if m and m.get("public_url"):
                        q_name = safe_name(q.get("title") or f"Soru_{idx}")
                        ext = m.get("extension") or "mp4"
                        rel_path = os.path.join(*cur_path, f"{idx:02d}_{q_name}.{ext}")
                        q_copy["_local_rel_path"] = rel_path
                        items.append({"url": m["public_url"], "size": m.get("size") or 0, "rel_path": rel_path})
                    enriched_qs.append(q_copy)
                questions_by_chapter_out[str(ch["id"])] = enriched_qs
            return items
        return await collect_book_catalog_and_videos(
            session, pool, book, all_chapters_out, questions_by_chapter_out, parent_id=ch["id"], path_parts=cur_path
        )

    nested = await asyncio.gather(*(_handle(ch) for ch in chapters))
    videos = []
    for part in nested:
        videos.extend(part)
    return videos


def render_wget_bar(done_files: int, total_files: int, done_bytes: int, total_bytes: int, dl_bytes: int, start_t: float):
    pct = (done_bytes / total_bytes * 100.0) if total_bytes > 0 else (done_files / total_files * 100.0 if total_files else 100.0)
    pct = min(100.0, pct)
    width = 28
    filled = int(width * pct / 100.0)
    if filled >= width:
        bar = "=" * width
    elif filled > 0:
        bar = "=" * (filled - 1) + ">" + " " * (width - filled)
    else:
        bar = " " * width

    elapsed = max(0.001, time.perf_counter() - start_t)
    speed = dl_bytes / elapsed
    remaining = max(0, total_bytes - done_bytes)
    eta_sec = int(remaining / speed) if speed > 0 and remaining > 0 else 0
    eta_m, eta_s = divmod(eta_sec, 60)
    line = (
        f"[{bar}] {pct:5.1f}% ({done_files}/{total_files}) "
        f"{done_bytes / 1e6:6.2f}/{total_bytes / 1e6:.2f} MB  "
        f"{speed / 1e6:5.2f} MB/s  ETA {eta_m:02d}:{eta_s:02d}"
    )
    cols = shutil.get_terminal_size((100, 20)).columns
    if len(line) >= cols:
        line = line[: max(10, cols - 1)]
    sys.stdout.write("\r" + line.ljust(max(0, cols - 1)))
    sys.stdout.flush()


async def download_one(session: aiohttp.ClientSession, sem: asyncio.Semaphore, item: dict, out_dir: str, progress: dict) -> tuple[str, int]:
    dest = os.path.join(out_dir, item["rel_path"])
    expected_size = item["size"]
    if os.path.exists(dest) and expected_size and os.path.getsize(dest) == expected_size:
        progress["done_files"] += 1
        progress["done_bytes"] += expected_size
        render_wget_bar(progress["done_files"], progress["total_files"], progress["done_bytes"], progress["total_bytes"], progress["dl_bytes"], progress["start"])
        return "skipped", 0

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    async with sem:
        for attempt in range(4):
            try:
                async with session.get(item["url"], timeout=aiohttp.ClientTimeout(total=120)) as resp:
                    if resp.status == 429:
                        await asyncio.sleep(2.0 * (attempt + 1))
                        continue
                    resp.raise_for_status()
                    got = 0
                    with open(dest, "wb") as f:
                        async for chunk in resp.content.iter_chunked(65536):
                            f.write(chunk)
                            got += len(chunk)
                            progress["done_bytes"] += len(chunk)
                            progress["dl_bytes"] += len(chunk)
                            render_wget_bar(progress["done_files"], progress["total_files"], progress["done_bytes"], progress["total_bytes"], progress["dl_bytes"], progress["start"])
                    progress["done_files"] += 1
                    render_wget_bar(progress["done_files"], progress["total_files"], progress["done_bytes"], progress["total_bytes"], progress["dl_bytes"], progress["start"])
                    return "downloaded", got
            except Exception:
                await asyncio.sleep(0.5 * (attempt + 1))
    progress["done_files"] += 1
    render_wget_bar(progress["done_files"], progress["total_files"], progress["done_bytes"], progress["total_bytes"], progress["dl_bytes"], progress["start"])
    return "failed", 0


async def run_downloader(
    target: str = f"{BASE_URL}/soru-cozumleri?category=1708",
    out_dir: str = "downloads",
    api_mode: int = 3,
    manual_proxies: str = "",
    workers: int = 8,
    limit: int = 0,
):
    t_start = time.perf_counter()
    category_id, book_id, _ = parse_target_params(target)
    connector = aiohttp.TCPConnector(limit=150)
    headers = {"User-Agent": "Mozilla/5.0"}

    async with aiohttp.ClientSession(connector=connector, headers=headers) as session:
        print("Varsayılan site arayüzü ve statik dosyalar indiriliyor...")
        await download_ui_and_assets(session, target, out_dir)

        proxies = []
        if api_mode in (3, 4, 5):
            mapped = {3: 2, 4: 3, 5: 4}[api_mode]
            print("Proxy listesi çekiliyor...")
            proxies = await load_proxies(session, mapped, manual_proxies)

        pool = ClientPool(proxies=proxies if proxies else None, min_interval=1.05)
        print("İndirilecek video listesi ve katalog toplanıyor...")
        cat_info = await pool.get_json(session, f"{API_PREFIX}/category/{category_id}") if category_id else None
        books = await collect_books(session, pool, category_id, book_id)
        if not books:
            print("Kitap bulunamadı.")
            return

        chapters_by_book = {}
        questions_by_chapter = {}

        async def _collect_b(b):
            chs = []
            vids = await collect_book_catalog_and_videos(session, pool, b, chs, questions_by_chapter)
            chapters_by_book[str(b["id"])] = chs
            return vids

        book_lists = await asyncio.gather(*(_collect_b(b) for b in books))
        all_items = [item for sub in book_lists for item in sub]

        catalog = {
            "categories": {str(category_id): cat_info} if cat_info else {},
            "books": books,
            "chapters": chapters_by_book,
            "questions": questions_by_chapter,
        }
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "catalog.json"), "w", encoding="utf-8") as cf:
            json.dump(catalog, cf, ensure_ascii=False)

        if limit > 0:
            all_items = all_items[:limit]

        print(f"Toplam {len(all_items)} video '{out_dir}' klasörüne indiriliyor ({workers} paralel bağlantı)...")
        sem = asyncio.Semaphore(workers)
        dl_start = time.perf_counter()
        progress = {
            "done_files": 0,
            "total_files": len(all_items),
            "done_bytes": 0,
            "total_bytes": sum(item["size"] for item in all_items),
            "dl_bytes": 0,
            "start": dl_start,
        }
        render_wget_bar(0, progress["total_files"], 0, progress["total_bytes"], 0, dl_start)
        results = await asyncio.gather(*(download_one(session, sem, item, out_dir, progress) for item in all_items))
        print()
        dl_elapsed = time.perf_counter() - dl_start

    downloaded = sum(1 for st, _ in results if st == "downloaded")
    skipped = sum(1 for st, _ in results if st == "skipped")
    failed = sum(1 for st, _ in results if st == "failed")
    total_bytes = sum(sz for _, sz in results)
    total_elapsed = time.perf_counter() - t_start
    speed_mbs = (total_bytes / 1e6 / dl_elapsed) if dl_elapsed > 0 else 0.0

    print("\n--- İNDİRME SONUCU ---")
    print(f"Arayüz      : {os.path.join(out_dir, 'ui', 'index.html')}")
    print(f"İndirilen   : {downloaded} video ({total_bytes / 1e9:.2f} GB)")
    print(f"Atlanan     : {skipped} video (zaten mevcut)")
    print(f"Başarısız   : {failed} video")
    print(f"İndirme Hızı: {speed_mbs:.2f} MB/s ({speed_mbs * 8:.1f} Mbps)")
    print(f"Toplam Süre : {total_elapsed / 60:.2f} dk ({total_elapsed:.1f} sn)")


def main():
    parser = argparse.ArgumentParser(description="puankocum.com video ve arayüz indirici")
    parser.add_argument("target", nargs="?", default=f"{BASE_URL}/soru-cozumleri?category=1708")
    parser.add_argument("--out", default="downloads", help="Kayıt klasörü (varsayılan: downloads)")
    parser.add_argument("--workers", type=int, default=8, help="Paralel indirme sayısı (varsayılan: 8)")
    parser.add_argument("--limit", type=int, default=0, help="Test için indirilecek maksimum video sayısı (0 = tümü)")
    parser.add_argument("--api-mode", type=int, choices=[1, 3, 4, 5], default=3, help="API tarama modu")
    args = parser.parse_args()
    try:
        asyncio.run(run_downloader(args.target, args.out, args.api_mode, "", args.workers, args.limit))
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\nİndirme kullanıcı tarafından durduruldu.")
        sys.exit(0)


if __name__ == "__main__":
    main()
