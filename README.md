<div align="center">

# vid2data — Video Solution Analyzer, Downloader & Local HTTPS Mirror

<p>
  <a href="#english">🇬🇧 English</a> •
  <a href="#türkçe">🇹🇷 Türkçe</a> •
  <a href="#tech-stack">🛠️ Tech Stack / Teknoloji Stack</a> •
  <a href="#star-history">📈 Star History</a>
</p>

<p>
  <img src="https://img.shields.io/github/stars/KaganAk71/vid2data?style=for-the-badge&color=ff0080" alt="GitHub Stars" />
  <img src="https://img.shields.io/github/forks/KaganAk71/vid2data?style=for-the-badge&color=00eaff" alt="GitHub Forks" />
  <img src="https://img.shields.io/github/issues/KaganAk71/vid2data?style=for-the-badge&color=ffe600" alt="GitHub Issues" />
  <img src="https://img.shields.io/github/license/KaganAk71/vid2data?style=for-the-badge&color=7CFF00" alt="License" />
</p>

<p>
  <em>A fast, async video solution statistics analyzer, parallel archiver, and local HTTPS mirror with smart last-frame extraction.</em><br/>
  <em>Hızlı, asenkron video çözüm istatistik analizörü, paralel arşivleyici ve akıllı son kare çıkarımlı yerel HTTPS sunucu.</em>
</p>

</div>

---

<h2 id="tech-stack">🛠️ Tech Stack / Teknoloji Stack</h2>

<div align="center">

![Python](https://img.shields.io/badge/Python_3-3776AB?style=for-the-badge&logo=python&logoColor=white)
![aiohttp](https://img.shields.io/badge/asyncio_%2B_aiohttp-2C5BB4?style=for-the-badge&logo=python&logoColor=white)
![FFmpeg](https://img.shields.io/badge/FFmpeg-007808?style=for-the-badge&logo=ffmpeg&logoColor=white)
![OpenSSL](https://img.shields.io/badge/OpenSSL-721412?style=for-the-badge&logo=openssl&logoColor=white)

</div>

| Katman / Layer | Teknoloji / Technology | Açıklama / Description |
| :--- | :--- | :--- |
| **Async Probing & Tree Mapping** | **Python 3 (`asyncio`, `aiohttp`, `struct`)** | HTTP `Range` (32 KB) ile MP4 `moov` atomu okuma, canlı proxy rotasyonu ve 3x SHA-256 doğrulama (`video_stats.py`) |
| **Parallel Archiver** | **Python 3 + `aiohttp`** | `wget` tarzı canlı ilerleme barlı, kaldığı yerden devam edebilen paralel video ve arayüz indirici (`video_downloader.py`) |
| **Local HTTPS Mirror** | **`http.server`, `ssl` & OpenSSL** | Kendi imzalı (self-signed) TLS sertifikasıyla yerel ağda orijinal arayüz, MP4 akışı ve son kare sunumu (`local_server.py`) |
| **Media Processing** | **FFmpeg** | `-0.04s` sondan geriye tarama ile tek renk olmayan son çözüm karesi çıkarımı |
| **Dependencies** | **`requirement.txt`** | Hafif kurulum: Python tarafında yalnızca `aiohttp`, sistemde `ffmpeg` ve `openssl` |

---

<h2 id="english">🇬🇧 English Version</h2>

**vid2data** is an asynchronous Python toolkit built to map, analyze, download, and locally serve video question-solution archives. Instead of downloading gigabytes just to inspect video metadata, it reads MP4 `moov` atoms over HTTP `Range` requests, rotates live proxies with 3x-verified HTML hash authenticity checks, downloads archives with a `wget`-style progress bar, and serves them over a local-network HTTPS server complete with the final non-single-color solution frame.

### Features
- **Fast Metadata Probing (`video_stats.py`):** Extracts exact video count, total size (`GB` / `GiB`), average duration, resolution distribution, and download speed (`MB/s` & `Mbps`) using lightweight 32 KB HTTP `Range` requests (`moov` atom parsing).
- **7-Mode Interactive & CLI Menu:**
  1. Direct IP scan with rate-limit backoff.
  2. Parallel video & UI downloader (`video_downloader.py`) with a live `wget`-style progress bar (`%`, `MB`, `MB/s`, `ETA`) and resume/skip support.
  3. Live proxy rotation via `proxifly/free-proxy-list` (fetched fresh on every run).
  4. Live proxy rotation via `TheSpeedX/PROXY-List` (fetched fresh on every run).
  5. Manual proxy list with automatic direct-IP fallback.
  6. Local-network HTTPS server (`local_server.py`) serving the original UI, local MP4 streams, and extracted final solution frames.
  7. Dynamic target URL switcher & full category/book/chapter tree mapper (supports root, category, book, and chapter-scoped URLs).
- **Proxy Authenticity & Block Verification:** Verifies a 3x reference HTML SHA-256 hash from your own IP, immediately drops spoofed/404 proxies, and validates UI pages and chapter/question block counts.
- **Smart Last-Frame Extraction:** Scans backwards from the very last frame (`-0.04s`) using `ffmpeg` to skip single-color/blank frames and capture the final solved state.
- **Clean Interrupt Handling:** Handles `Ctrl+C` (`KeyboardInterrupt`, `CancelledError`, `EOFError`) cleanly without noisy tracebacks.

### Installation
1. Clone the repository and enter the directory:
   ```bash
   git clone https://github.com/KaganAk71/vid2data.git
   cd vid2data
   ```
2. Install the Python dependency:
   ```bash
   pip install -r requirement.txt
   ```
3. Ensure `ffmpeg` and `openssl` are installed on your system.

### Usage
- **Interactive Menu:**
  ```bash
  python3 video_stats.py
  ```
- **CLI Examples:**
  ```bash
  # Map and set active target URL (Mode 7)
  python3 video_stats.py "https://puankocum.com/soru-cozumleri?category=1708" --mode 7

  # Collect stats with live proxifly proxies (Mode 3)
  python3 video_stats.py --mode 3

  # Download UI + videos with wget-style progress bar (Mode 2)
  python3 video_stats.py --mode 2 --out downloads

  # Start local HTTPS mirror with video + last frame (Mode 6)
  python3 video_stats.py --mode 6 --out downloads --port 8443
  ```

### Roadmap
- [x] Async MP4 `moov` atom probing over HTTP Range
- [x] Live proxy rotation with 3x HTML hash verification & UI block validation
- [x] Parallel downloader with `wget`-style progress bar & resume support
- [x] Local HTTPS mirror with non-single-color last-frame extraction
- [x] Root / category / book / chapter URL mapping (Mode 7)

### 🤝 Contributing
Contributions are what make the open-source community such an amazing place to learn, inspire, and create. Any contributions you make are **greatly appreciated**.
1. Fork the Project
2. Create your Feature Branch (`git checkout -b feature/AmazingFeature`)
3. Commit your Changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the Branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

---

<h2 id="türkçe">🇹🇷 Türkçe Versiyon</h2>

**vid2data**, video soru çözüm arşivlerini haritalamak, analiz etmek, indirmek ve yerel ağda sunmak için geliştirilmiş asenkron bir Python araç setidir. Videoların süre ve çözünürlük bilgilerini öğrenmek için gigabaytlarca veri indirmek yerine HTTP `Range` istekleriyle MP4 `moov` atomunu okur; canlı proxy rotasyonu ve 3 kez doğrulanmış web hash kontrolü yapar; `wget` tarzı ilerleme barıyla arşivi indirir ve yerel ağda HTTPS üzerinden hem videoyu hem de çözümün son karesini sunar.

### Özellikler
- **Hızlı Meta Veri Analizi (`video_stats.py`):** 32 KB'lık hafif HTTP `Range` istekleriyle (`moov` atomu) toplam video sayısı, toplam boyut (`GB` / `GiB`), ortalama süre, çözünürlük dağılımı ve indirme hızını (`MB/s` & `Mbps`) hesaplar.
- **7 Seçenekli Etkileşimli ve CLI Menü:**
  1. Kendi IP'niz üzerinden rate-limit beklemeli tarama.
  2. `wget` tarzı canlı ilerleme barlı (`%`, `MB`, `MB/s`, `ETA`) paralel video ve arayüz indirici (`video_downloader.py`).
  3. `proxifly/free-proxy-list` ile canlı proxy rotasyonu (her açılışta taze çekilir).
  4. `TheSpeedX/PROXY-List` ile canlı proxy rotasyonu (her açılışta taze çekilir).
  5. Elle girilen proxy listesi ve otomatik kendi IP'ne dönüş (fallback).
  6. Orijinal arayüzü, yerel MP4 akışını ve çözümün son karesini sunan yerel ağ HTTPS sunucusu (`local_server.py`).
  7. Hedef URL'yi değiştirme ve kategori/kitap/bölüm ağacını dallandırarak haritasını çıkarma.
- **Proxy Doğrulama ve Blok Kontrolü:** Kendi IP'nizden 3 kez doğrulanan referans HTML SHA-256 hash'i ile sahte/404 dönen proxyleri anında eler; normal arayüz URL'leri ve blok sayılarını doğrular.
- **Akıllı Son Kare Çıkarımı:** `ffmpeg` ile doğrudan en son kareden (`-0.04s`) başlayıp tek renk olan kareleri atlayarak çözümün yapılmış son halini çıkarır.
- **Temiz Kesme (`Ctrl+C`) Yönetimi:** `KeyboardInterrupt`, `CancelledError` ve `EOFError` durumlarında hata izi basmadan temiz çıkış yapar.

### Kurulum
1. Repoyu klonlayın ve klasöre girin:
   ```bash
   git clone https://github.com/KaganAk71/vid2data.git
   cd vid2data
   ```
2. Python bağımlılığını kurun:
   ```bash
   pip install -r requirement.txt
   ```
3. Sisteminizde `ffmpeg` ve `openssl` kurulu olduğundan emin olun.

### Kullanım
```bash
# Etkileşimli menüyü başlat
python3 video_stats.py

# Hedef URL'yi değiştirip haritasını çıkar (Mod 7)
python3 video_stats.py "https://puankocum.com/soru-cozumleri?category=1708" --mode 7

# proxifly proxyleriyle istatistikleri topla (Mod 3)
python3 video_stats.py --mode 3

# Arayüz ve videoları wget barıyla indir (Mod 2)
python3 video_stats.py --mode 2 --out downloads

# Yerel ağda HTTPS sunucu başlat (Mod 6)
python3 video_stats.py --mode 6 --out downloads --port 8443
```

### Yol Haritası (Roadmap)
- [x] HTTP Range üzerinden asenkron MP4 `moov` atomu okuma
- [x] 3x HTML hash doğrulamalı canlı proxy rotasyonu ve arayüz blok kontrolü
- [x] `wget` tarzı ilerleme barlı ve devam edebilen (resume) paralel indirici
- [x] Tek renk olmayan son kare çıkarımlı yerel ağ HTTPS sunucusu
- [x] Ana URL / kategori / kitap / bölüm bazlı haritalama (Mod 7)

### 🤝 Nasıl Katkı Sağlanır?
Açık kaynak dünyasını yaşatan şey sizlerin katkılarıdır. İstediğiniz özelliği eklemekte özgürsünüz:
1. Projeyi Forklayın
2. Yeni bir dal (branch) açın (`git checkout -b ozellik/YeniOzellik`)
3. Yaptığınız değişiklikleri commit edin (`git commit -m 'Yeni bir özellik eklendi'`)
4. Dalınızı (branch) pushlayın (`git push origin ozellik/YeniOzellik`)
5. Bir **Pull Request (PR)** oluşturun.

---

<h2 id="star-history">📈 Star History</h2>

<a href="https://www.star-history.com/?repos=KaganAk71%2Fvid2data&type=date&legend=top-left">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/image?repos=KaganAk71/vid2data&type=date&theme=dark&legend=top-left" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/image?repos=KaganAk71/vid2data&type=date&legend=top-left" />
    <img alt="Star History Chart" src="https://api.star-history.com/image?repos=KaganAk71/vid2data&type=date&legend=top-left" />
  </picture>
</a>

---

## Destek / Support

Eğer bu projeyi beğendiyseniz sağ üstten `☆ Star` vererek destek olabilirsiniz!  
If you like this project, please consider giving it a `☆ Star` on GitHub to show your support!

<p>
  <a href="https://github.com/KaganAk71/vid2data/stargazers">
    <img src="https://img.shields.io/github/stars/KaganAk71/vid2data?style=social" alt="Star on GitHub" />
  </a>
</p>
