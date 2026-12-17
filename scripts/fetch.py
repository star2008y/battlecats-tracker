#!/usr/bin/env python3
"""抓《貓咪大戰爭》官方網站抓得到的資料，寫入 data.json。

只抓官方來源：
- PONOS 官網關卡頁探測與解析（含出現敵人 icon 編號）
- PONOS 官網新敵人 icon 探測
- PONOS 官方圖鑑（zukan）新能力
- PONOS 官網新角禮包頁／禮包圖
- PONOS 官網轉蛋獎池頁（稀有 R／招福 E，只探已知最高編號之後的新頁；
  稀有 R 頁內的官方轉蛋橫幅圖 img/series/*_gacha*.png）
- App Store 官方商店版本號

新增貓咪、三階、四階、本能、超本能、數值調整、活動排程、敵人名稱
官方網站抓不到，一律不抓、不推導。

PONOS 官網沒有 CORS，瀏覽器不能直接抓，所以由 GitHub Actions
每 5 分鐘跑這支，網頁只讀 data.json。
"""
import concurrent.futures
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data.json")
UA = {"User-Agent": "Mozilla/5.0 (compatible; battlecats-tracker/1.0)"}
PONOS = "https://ponosgames.com/information/appli/battlecats/"

# 關卡頁前綴：(前綴, 名稱)。台版路徑在 stage/ 後加 tw/
STAGE_PREFIXES = [
    ("S", "活動關卡"),
    ("C", "合作關卡"),
    ("CA", "合作強襲"),
    ("A", "強襲關卡"),
    ("V", "貓咪塔"),
    ("NA", "真・傳奇關卡"),
    ("ND", "零傳奇關卡"),
    ("N", "傳奇關卡"),
    ("B", "地底迷宮"),
    ("H", "發掘地圖"),
    ("SR", "異次元競技場"),
    ("PR", "積分規則"),
    ("Q", "超獸"),
]

# 編號有跳號的項目，從基準往前探測的範圍
SCAN_AHEAD = 40

# 版本紀錄每版只剩官方抓得到的五區
LOG_CATS = ("stages", "enemies", "abilities", "gachaImages", "gachaBanners")

# 已確認歸屬版本的轉蛋圖（稀有 R 頁內官方橫幅）。
# JA 16.0 於 2026-11-09、16.1 於 2026-12-14 上線；R1083-R1088 頁面與
# 橫幅 Last-Modified 同為 2026-11-06（16.0 批次），R1089-R1093 為
# 2026-11-17 至 2026-12-09（16.0 上線後、16.1 上線前批次），
# 故 R1089-R1093 歸 16.1，R1083-R1088 歸 JA/TW 16.0（TW 頁面
# 2026-11-26 同批、TW 16.0 於 2026-12-08 上線）。R1083/R1084 同組
# 4 張圖，星河決定兩池各顯示一次，不合併。招福 E 最新 E055 為 2026-09-14，無 16.1 新增。
VERSION_GACHA_BANNERS = {
    ("jp", "16.0"): [
        {"num": 1083, "title": "超古代勇者ウルトラソウルズ",
         "url": PONOS + "gacha/img/series/ultrasouls_2026_gacha01.png"},
        {"num": 1083, "title": "超古代勇者ウルトラソウルズ",
         "url": PONOS + "gacha/img/series/ultrasouls_2026_gacha02.png"},
        {"num": 1083, "title": "超古代勇者ウルトラソウルズ",
         "url": PONOS + "gacha/img/series/ultrasouls_2026_gacha03.png"},
        {"num": 1083, "title": "超古代勇者ウルトラソウルズ",
         "url": PONOS + "gacha/img/series/ultrasouls_2026_gacha04.png"},
        {"num": 1084, "title": "超古代勇者ウルトラソウルズ",
         "url": PONOS + "gacha/img/series/ultrasouls_2026_gacha01.png"},
        {"num": 1084, "title": "超古代勇者ウルトラソウルズ",
         "url": PONOS + "gacha/img/series/ultrasouls_2026_gacha02.png"},
        {"num": 1084, "title": "超古代勇者ウルトラソウルズ",
         "url": PONOS + "gacha/img/series/ultrasouls_2026_gacha03.png"},
        {"num": 1084, "title": "超古代勇者ウルトラソウルズ",
         "url": PONOS + "gacha/img/series/ultrasouls_2026_gacha04.png"},
        {"num": 1085, "title": "超ネコ祭",
         "url": PONOS + "gacha/img/series/chouneko_2026_gacha01.png"},
        {"num": 1086, "title": "極ネコ祭",
         "url": PONOS + "gacha/img/series/gokuneko_2026_gacha01.png"},
        {"num": 1087, "title": "プラチナガチャ",
         "url": PONOS + "gacha/img/series/platinum_2020_gacha01.png"},
        {"num": 1088, "title": "レジェンドガチャ",
         "url": PONOS + "gacha/img/series/legend_2020_gacha01.png"},
    ],
    ("tw", "16.0"): [
        {"num": 1083, "title": "超古代勇者 超級靈魂勇者",
         "url": PONOS + "gacha/img/series/tw/ultrasouls_2026_gacha01_tw.png"},
        {"num": 1083, "title": "超古代勇者 超級靈魂勇者",
         "url": PONOS + "gacha/img/series/tw/ultrasouls_2026_gacha02_tw.png"},
        {"num": 1083, "title": "超古代勇者 超級靈魂勇者",
         "url": PONOS + "gacha/img/series/tw/ultrasouls_2026_gacha03_tw.png"},
        {"num": 1083, "title": "超古代勇者 超級靈魂勇者",
         "url": PONOS + "gacha/img/series/tw/ultrasouls_2026_gacha04_tw.png"},
        {"num": 1084, "title": "超古代勇者 超級靈魂勇者",
         "url": PONOS + "gacha/img/series/tw/ultrasouls_2026_gacha01_tw.png"},
        {"num": 1084, "title": "超古代勇者 超級靈魂勇者",
         "url": PONOS + "gacha/img/series/tw/ultrasouls_2026_gacha02_tw.png"},
        {"num": 1084, "title": "超古代勇者 超級靈魂勇者",
         "url": PONOS + "gacha/img/series/tw/ultrasouls_2026_gacha03_tw.png"},
        {"num": 1084, "title": "超古代勇者 超級靈魂勇者",
         "url": PONOS + "gacha/img/series/tw/ultrasouls_2026_gacha04_tw.png"},
        {"num": 1085, "title": "超級貓咪祭",
         "url": PONOS + "gacha/img/series/tw/chouneko_2026_gacha01_tw.png"},
        {"num": 1086, "title": "特級貓咪祭",
         "url": PONOS + "gacha/img/series/tw/gokuneko_2026_gacha01_tw.png"},
        {"num": 1087, "title": "白金轉蛋",
         "url": PONOS + "gacha/img/series/tw/platinum_2020_gacha01_tw.png"},
        {"num": 1088, "title": "傳說轉蛋",
         "url": PONOS + "gacha/img/series/tw/legend_2020_gacha01_tw.png"},
    ],
    ("jp", "16.1"): [
        {"num": 1089, "title": "超選抜祭",
         "url": PONOS + "gacha/img/series/chosenbatsu_2026_gacha02.png"},
        {"num": 1090, "title": "極選抜祭",
         "url": PONOS + "gacha/img/series/gokusenbatsu_2026_gacha02.png"},
        {"num": 1091, "title": "ウルトラ4セレクション",
         "url": PONOS + "gacha/img/series/ultra4_2026_gacha01.png"},
        {"num": 1092, "title": "ミラクル4セレクション",
         "url": PONOS + "gacha/img/series/miracle4_2026_gacha02.png"},
        {"num": 1093, "title": "エクセレント4セレクション",
         "url": PONOS + "gacha/img/series/excellent4_2026_gacha01.png"},
    ],
}


def enemy_icon_url(num, region="jp"):
    """敵人 icon 官方路徑。檔名編號補零三位（enemy_icon_004.png），
    沒補零的小編號官網回 403。日版目錄最齊（台版新敵人圖常還沒上，
    如 793 之後台版目錄沒有、日版有），顯示一律日版路徑優先，
    台版路徑放 altUrl 備援。"""
    seg = "tw/" if region == "tw" else ""
    return f"{PONOS}stage/{seg}img/enemy/enemy_icon_{num:03d}.png"


def enemy_entry_icon(num):
    return {"num": num, "url": enemy_icon_url(num, "jp"),
            "altUrl": enemy_icon_url(num, "tw")}


def normalize_detail(detail):
    """關卡 detail 裡的敵人統一成 {num, url, altUrl}（官方沒有敵人名稱，
    只留編號與驗證過的 icon 路徑）。舊資料的 {num, name} 也在這裡清掉。"""
    if not detail:
        return detail
    for st in detail.get("stages", []):
        fixed, seen = [], set()
        for e in st.get("enemies", []):
            num = e["num"] if isinstance(e, dict) else e
            if num not in seen:
                seen.add(num)
                fixed.append(enemy_entry_icon(num))
        st["enemies"] = fixed
    return detail


def head_status(url):
    req = urllib.request.Request(url, method="HEAD", headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def get_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def get_html(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read(262144).decode("utf-8", "ignore")


def strip_tags(s):
    # 先拿掉隱藏元素（如掉落欄的「未獲得／已獲得」狀態字）
    s = re.sub(r"<(span|div)[^>]*display:\s*none[^>]*>.*?</\1>", "", s, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_stage_page(url):
    """解析 PONOS 關卡頁。關卡區塊預設 display:none（要遊戲呼叫
    setCurrentStageIndex 才顯示），但資料都在 HTML 裡，直接抽出來。
    回 {mapName, total, stages:[{name, energy, difficulty, drop, enemies}]} 或 None。"""
    try:
        html = get_html(url)
    except Exception:
        return None
    m = re.search(r"<h2>(.*?)</h2>", html, re.S)
    map_name = strip_tags(m.group(1)) if m else None
    m = re.search(r'<p class="all">(.*?)</p>', html, re.S)
    total = strip_tags(m.group(1)) if m else None

    stages = []
    blocks = re.split(r'id="stage\d+_block"', html)[1:]
    for block in blocks:
        name_m = re.search(r'class="stage">(.*?)</span>', block, re.S)
        if not name_m:
            continue
        energy_m = re.search(r"<th>(?:必要)?統率力</th><td>(.*?)</td>", block, re.S)
        diff_m = re.search(r"<th>難易度</th><td>(.*?)</td>", block, re.S)
        drop_m = re.search(r"<th>(?:ドロップ報酬|掉落獎勵)</th><td>(.*?)</td>", block, re.S)
        # 敵人清單有 _1 / _0 兩份（星級變體），取第一份
        enemy_part = block
        em = re.search(r"enemy_list_1'[^>]*>(.*?)</div>", block, re.S)
        if em:
            enemy_part = em.group(1)
        enemies = []
        for n in re.findall(r"enemy_icon_(\d+)\.png", enemy_part):
            if int(n) not in enemies:
                enemies.append(int(n))
        stages.append({
            "name": strip_tags(name_m.group(1)),
            "energy": strip_tags(energy_m.group(1)) if energy_m else None,
            "difficulty": strip_tags(diff_m.group(1)) if diff_m else None,
            "drop": strip_tags(drop_m.group(1)) if drop_m else None,
            "enemies": [enemy_entry_icon(n) for n in enemies],
        })
    if not map_name and not stages:
        return None
    return {"mapName": map_name, "total": total, "stages": stages}


def find_max_sequential(url_of, lo=1):
    """編號連續的項目：從 lo 指數探測＋二分，找最大存在的編號。回 (max, ok)。"""
    status = head_status(url_of(lo))
    if status != 200:
        if lo == 1:
            # 403/404 = 這類頁面還沒上傳（如台版積分規則），不是抓取失敗
            return (0, True) if status in (403, 404) else (None, False)
        return find_max_sequential(url_of, 1)  # 基準失效，從頭找
    step = 1
    while head_status(url_of(lo + step)) == 200:
        lo += step
        step *= 2
        if step > 8192:
            break
    hi = lo + step
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if head_status(url_of(mid)) == 200:
            lo = mid
        else:
            hi = mid
    return lo, True


def scan_ahead(url_of, baseline):
    """編號有跳號的項目：從 baseline+1 往前探 SCAN_AHEAD 個，回最大存在編號與新發現清單。
    基準本身若不存在（舊基準灌水，如台版敵人圖基準 793 但台版目錄只有到 792），
    先往回退到真的存在的編號再往前探，避免把不存在的編號當最新。"""
    base = baseline
    steps = 0
    while base > 0 and steps < SCAN_AHEAD and head_status(url_of(base)) != 200:
        base -= 1
        steps += 1
    nums = list(range(base + 1, base + 1 + SCAN_AHEAD))
    with concurrent.futures.ThreadPoolExecutor(16) as ex:
        statuses = list(ex.map(lambda n: head_status(url_of(n)), nums))
    found = [n for n, s in zip(nums, statuses) if s == 200]
    ok = any(s is not None for s in statuses)
    return (max(found) if found else base), found, ok


def build_watchers(prev):
    """回傳監測項目清單，每項含 region/key/name/url_of/baseline/mode。"""
    prev_max = {}
    for w in (prev or {}).get("watchers", []):
        prev_max[(w["region"], w["key"])] = w.get("current")

    watchers = []
    for region, label, seg in [("jp", "日版", ""), ("tw", "台版", "tw/")]:
        for prefix, name in STAGE_PREFIXES:
            watchers.append({
                "region": region, "regionLabel": label, "key": prefix,
                "name": name, "mode": "seq",
                "url_of": (lambda seg, prefix: lambda n:
                           f"{PONOS}stage/{seg}{prefix}{n:03d}.html")(seg, prefix),
                "baseline": prev_max.get((region, prefix)),
            })
        # 新角禮包頁：purchase/{tw/}android/intro_chara{n}.html，編號有跳號
        watchers.append({
            "region": region, "regionLabel": label, "key": "intro_chara",
            "name": "新角禮包", "mode": "scan",
            "url_of": (lambda seg: lambda n:
                       f"{PONOS}purchase/{seg}android/intro_chara{n}.html")(seg),
            "baseline": prev_max.get((region, "intro_chara")) or (890 if region == "jp" else 866),
        })
        # 敵人 icon（各地區探自己的目錄判斷新敵人；顯示圖用日版路徑優先）
        watchers.append({
            "region": region, "regionLabel": label, "key": "enemy_icon",
            "name": "新敵人", "mode": "scan", "image": True,
            "url_of": (lambda region: lambda n: enemy_icon_url(n, region))(region),
            "baseline": prev_max.get((region, "enemy_icon")) or (803 if region == "jp" else 792),
        })
        # 轉蛋獎池頁：稀有 R（gacha/rare/{tw/}R###.html）、
        # 招福 E（gacha/event/{tw/}E###.html）。編號有跳號，只從已知最高往後探。
        # 種子最高編號 2026-12-17 實測：JA R1093／E055、TW R1088／E055。
        for key, name, path, seed in [
                ("gacha_rare", "稀有轉蛋池", f"gacha/rare/{seg}R", 1093 if region == "jp" else 1088),
                ("gacha_event", "招福轉蛋池", f"gacha/event/{seg}E", 55)]:
            watchers.append({
                "region": region, "regionLabel": label, "key": key,
                "name": name, "mode": "scan",
                "url_of": (lambda path: lambda n: f"{PONOS}{path}{n:03d}.html")(path),
                "baseline": prev_max.get((region, key)) or seed,
            })
        # 頁面型監測（幫助選單／貓咪圖鑑）：只看還抓不抓得到
        for key, name, path in [
                ("help", "幫助選單", f"help/{seg}index.html"),
                ("zukan_page", "貓咪圖鑑", f"zukan/{seg}index.html")]:
            watchers.append({
                "region": region, "regionLabel": label, "key": key,
                "name": name, "mode": "page",
                "url_of": (lambda path: lambda n: PONOS + path)(path),
                "baseline": None,
            })
    # 效果能力 icon：日版 zukan/img/、台版共用同一目錄，
    # 但台版圖鑑頁只列到台版已實裝的，用圖鑑頁解析判斷各地區最新能力
    for region, label, base in [("jp", "日版", 52), ("tw", "台版", 51)]:
        watchers.append({
            "region": region, "regionLabel": label, "key": "zukan_icon",
            "name": "新能力", "mode": "ability", "image": True,
            "url_of": lambda n: f"{PONOS}zukan/img/zukan_icon{n:02d}.png",
            "baseline": prev_max.get((region, "zukan_icon")) or base,
        })
    return watchers


def fetch_abilities(region):
    """從 PONOS 官方圖鑑頁解析效果能力 {編號: {name, desc}}。失敗回 {}。"""
    url = f"{PONOS}zukan/{'tw/' if region == 'tw' else ''}index.html"
    try:
        html = get_html(url)
    except Exception:
        return {}
    out = {}
    for num, name, desc in re.findall(
            r'zukan_icon(\d+)\.png"[^>]*>\s*<span[^>]*>(.*?)</span><br\s*/?>(.*?)</p>',
            html, re.S):
        out[int(num)] = {"name": strip_tags(name), "desc": strip_tags(desc)}
    return out


def check_watcher(w):
    url_of = w["url_of"]
    new_found = []
    abilities = {}
    if w["mode"] == "seq":
        # 有上次基準就從基準開始探，通常只要查下一號
        current, ok = find_max_sequential(url_of, lo=w["baseline"] or 1)
        if ok and w["baseline"] and current > w["baseline"]:
            new_found = list(range(w["baseline"] + 1, current + 1))
    elif w["mode"] == "page":
        current, ok = None, head_status(url_of(0)) == 200
    elif w["mode"] == "ability":
        abilities = fetch_abilities(w["region"])
        ok = bool(abilities)
        current = max(abilities) if abilities else w["baseline"]
        if ok and current > w["baseline"]:
            new_found = [n for n in sorted(abilities) if n > w["baseline"]]
    else:
        current, new_found, ok = scan_ahead(url_of, w["baseline"])
    is_stage = w["key"] in {p for p, _ in STAGE_PREFIXES}
    # 敵人圖顯示用日版路徑優先（最齊），地區路徑放 altUrl
    if w["key"] == "enemy_icon" and current:
        item_url, item_alt = enemy_icon_url(current, "jp"), enemy_icon_url(current, "tw")
    else:
        item_url = url_of(current) if current else (url_of(0) if w["mode"] == "page" else None)
        item_alt = None
    item = {
        "region": w["region"], "regionLabel": w["regionLabel"],
        "key": w["key"], "name": w["name"],
        "current": current, "next": (current + 1) if current else None,
        "url": item_url, "altUrl": item_alt,
        "ok": ok, "image": bool(w.get("image")),
        # 最新一頁的關卡內容直接解析好，網頁不用點去看空白頁
        "detail": parse_stage_page(url_of(current)) if (is_stage and current) else None,
        "ability": abilities.get(current) if abilities else None,
        "abilities": {str(k): v for k, v in abilities.items()},
    }
    finds = []
    for n in new_found:
        f = {
            "region": w["region"], "regionLabel": w["regionLabel"],
            "key": w["key"], "name": w["name"], "num": n,
            "url": url_of(n), "altUrl": None, "image": bool(w.get("image")),
            "detail": parse_stage_page(url_of(n)) if is_stage else None,
            "ability": abilities.get(n) if abilities else None,
        }
        if w["key"] == "enemy_icon":
            f["url"] = enemy_icon_url(n, "jp")
            f["altUrl"] = enemy_icon_url(n, "tw")
        finds.append(f)
    return item, finds


def fetch_versions(prev):
    """遊戲版本：App Store 官方查詢（日版/台版分開）。失敗沿用舊值。"""
    versions = dict((prev or {}).get("versions", {}))
    for region, app_id, country in [("jp", 547145938, "jp"), ("tw", 971601423, "tw")]:
        try:
            d = get_json(f"https://itunes.apple.com/lookup?id={app_id}&country={country}")
            r = d["results"][0]
            versions[region] = {"version": r["version"],
                                "releaseDate": r.get("currentVersionReleaseDate")}
        except Exception:
            pass
    return versions


def short_version(v):
    """16.1.0 -> 16.1（版本分區）。"""
    if not v:
        return None
    parts = str(v).split(".")
    return ".".join(parts[:2]) if len(parts) >= 2 else str(v)


def version_key(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except Exception:
        return (0,)


def clean_source(old, generic):
    """來源標示只留誠實的官方說法；舊的非官方推導標示換成 generic。"""
    if old and old.startswith("PONOS"):
        return old
    return generic


def build_log(prev, items, fresh, versions, now):
    """版本 Log：地區 -> 版本（16.0 起）-> 關卡/敵人/能力/禮包圖/轉蛋圖五區。
    只保留官方頁面存在驗證得到的既有紀錄（來源標示改誠實），
    之後的新發現歸到當時版本累積保存、去重。"""
    log = (prev or {}).get("log") or {}
    by_region_key = {(i["region"], i["key"]): i for i in items}
    cleaned = {}
    for region in ("jp", "tw"):
        secs = []
        for sec in log.get(region, []):
            if version_key(sec.get("version")) < (16, 0):
                continue
            out = {"version": sec["version"]}
            # 新關卡：官方關卡頁
            stages, seen = [], set()
            for x in sec.get("stages", []):
                k = (x.get("key"), x.get("num"))
                if k in seen or not x.get("url"):
                    continue
                seen.add(k)
                stages.append({
                    "key": x["key"], "name": x.get("name"), "num": x["num"],
                    "url": x["url"], "detail": normalize_detail(x.get("detail")),
                    "baseline": bool(x.get("baseline")),
                    "foundAt": x.get("foundAt") or now,
                    "source": clean_source(x.get("source"),
                                           "PONOS 官網關卡頁探測／編號範圍"),
                })
            out["stages"] = stages
            # 新敵人：官方敵人 icon，名稱官方抓不到、只留編號
            enemies, seen = [], set()
            for x in sec.get("enemies", []):
                if x.get("num") in seen:
                    continue
                seen.add(x["num"])
                enemies.append(dict(
                    enemy_entry_icon(x["num"]),
                    baseline=bool(x.get("baseline")),
                    foundAt=x.get("foundAt") or now,
                    source=clean_source(x.get("source"),
                                        "PONOS 官網敵人圖探測／編號範圍")))
            out["enemies"] = enemies
            # 新能力：官方圖鑑
            abilities, seen = [], set()
            for x in sec.get("abilities", []):
                if x.get("num") in seen:
                    continue
                seen.add(x["num"])
                abilities.append({
                    "num": x["num"], "name": x.get("name"), "desc": x.get("desc"),
                    "url": f"{PONOS}zukan/img/zukan_icon{x['num']:02d}.png",
                    "baseline": bool(x.get("baseline")),
                    "foundAt": x.get("foundAt") or now,
                    "source": clean_source(x.get("source"), "PONOS 官方圖鑑"),
                })
            out["abilities"] = abilities
            # 禮包圖：官網新角禮包圖
            gachas, seen = [], set()
            for x in sec.get("gachaImages", []):
                if x.get("num") in seen:
                    continue
                seen.add(x["num"])
                suffix = "_tw" if region == "tw" else ""
                gachas.append({
                    "num": x["num"], "baseline": bool(x.get("baseline")),
                    "foundAt": x.get("foundAt") or now,
                    "url": f"{PONOS}purchase/img/ticket/img_intro_chara{x['num']}{suffix}.png",
                    "page": f"{PONOS}purchase/{'tw/' if region == 'tw' else ''}android/intro_chara{x['num']}.html",
                    "note": "官網新角禮包圖",
                    "source": clean_source(x.get("source"), "PONOS 官網新角禮包頁探測"),
                })
            out["gachaImages"] = gachas
            # 轉蛋圖：稀有 R 頁內官方橫幅，保留舊紀錄並補已確認歸屬
            banners, seen = [], set()
            seed = VERSION_GACHA_BANNERS.get((region, sec["version"]), [])
            for x in list(sec.get("gachaBanners", [])) + seed:
                # 一池可有多張圖，R1083/R1084 同組圖各顯示一次：
                # 去重鍵用編號+圖網址，不能只看編號
                k = (x.get("num"), x.get("url"))
                if k in seen or not x.get("url"):
                    continue
                seen.add(k)
                banners.append({
                    "num": x["num"], "title": x.get("title"),
                    "url": x["url"],
                    "page": x.get("page") or
                    f"{PONOS}gacha/rare/{'tw/' if region == 'tw' else ''}R{x['num']:03d}.html",
                    "foundAt": x.get("foundAt") or now,
                    "source": clean_source(x.get("source"),
                                           "PONOS 官網稀有轉蛋頁橫幅圖"),
                })
            out["gachaBanners"] = sorted(banners, key=lambda x: x["num"])
            secs.append(out)
        cleaned[region] = secs

    def section(region, version):
        for s in cleaned[region]:
            if s["version"] == version:
                return s
        s = {"version": version, "stages": [], "enemies": [],
             "abilities": [], "gachaImages": [], "gachaBanners": []}
        for x in VERSION_GACHA_BANNERS.get((region, version), []):
            s["gachaBanners"].append(dict(
                x, page=f"{PONOS}gacha/rare/"
                        f"{'tw/' if region == 'tw' else ''}R{x['num']:03d}.html",
                foundAt=now, source="PONOS 官網稀有轉蛋頁橫幅圖"))
        cleaned[region].append(s)
        return s

    # 現行版本區先建好，沒新發現也看得到
    for region in ("jp", "tw"):
        cur = short_version((versions.get(region) or {}).get("version"))
        if cur and version_key(cur) >= (16, 0):
            section(region, cur)

    # 新發現歸到當時版本（去重）
    for f in fresh:
        region = f["region"]
        cur = short_version((versions.get(region) or {}).get("version")) or "16.0"
        if version_key(cur) < (16, 0):
            continue
        sec = section(region, cur)
        if f["key"] in {p for p, _ in STAGE_PREFIXES}:
            if not any(s["key"] == f["key"] and s["num"] == f["num"]
                       for s in sec["stages"]):
                sec["stages"].insert(0, {
                    "key": f["key"], "name": f["name"], "num": f["num"],
                    "url": f["url"], "detail": normalize_detail(f.get("detail")),
                    "baseline": False, "foundAt": now,
                    "source": "PONOS 官網關卡頁探測新發現"})
        elif f["key"] == "enemy_icon":
            if not any(e["num"] == f["num"] for e in sec["enemies"]):
                sec["enemies"].insert(0, dict(
                    enemy_entry_icon(f["num"]), baseline=False, foundAt=now,
                    source="PONOS 官網敵人圖探測新發現"))
        elif f["key"] == "intro_chara":
            if not any(g["num"] == f["num"] for g in sec["gachaImages"]):
                suffix = "_tw" if region == "tw" else ""
                sec["gachaImages"].insert(0, {
                    "num": f["num"], "baseline": False, "foundAt": now,
                    "url": f"{PONOS}purchase/img/ticket/img_intro_chara{f['num']}{suffix}.png",
                    "page": f["url"],
                    "note": "官網新角禮包圖",
                    "source": "PONOS 官網新角禮包頁探測新發現"})
        elif f["key"] == "gacha_rare":
            title, banners = pool_info(f["url"])
            for url in banners:
                if not any(b["num"] == f["num"] and b.get("url") == url
                           for b in sec["gachaBanners"]):
                    sec["gachaBanners"].append({
                        "num": f["num"], "title": title, "url": url,
                        "page": f["url"], "foundAt": now,
                        "source": "PONOS 官網稀有轉蛋頁橫幅圖新發現"})
            sec["gachaBanners"].sort(key=lambda x: x["num"])
        elif f["key"] == "zukan_icon":
            item = by_region_key.get((region, "zukan_icon"), {})
            ab = (item.get("abilities") or {}).get(str(f["num"])) or f.get("ability") or {}
            if not any(a["num"] == f["num"] for a in sec["abilities"]):
                sec["abilities"].insert(0, {
                    "num": f["num"], "name": ab.get("name"), "desc": ab.get("desc"),
                    "url": f"{PONOS}zukan/img/zukan_icon{f['num']:02d}.png",
                    "baseline": False, "foundAt": now,
                    "source": "PONOS 官方圖鑑新發現"})

    for region in ("jp", "tw"):
        cleaned[region] = sorted(cleaned[region],
                                 key=lambda s: version_key(s["version"]),
                                 reverse=True)
    return cleaned


POOL_KEYS = {"gacha_rare": "rare", "gacha_event": "event"}
POOL_KEEP = 30


def pool_info(url):
    """轉蛋池頁標題＋官方轉蛋橫幅圖。橫幅在稀有 R 頁內：
    img/series/{tw/}*_gacha*.png（960x480，如 legend_2020_gacha01_tw.png），
    招福 E 頁沒有橫幅。E 頁 <title> 只有「PONOS」等於沒填，
    真標題在 h1（如 E035 台版「春節 活動轉蛋」），title 抓不到就改抓 h1-h3。"""
    try:
        html = get_html(url)
    except Exception:
        return None, []
    m = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
    title = strip_tags(m.group(1)) if m else None
    if not title or title.upper().startswith("PONOS"):
        h = re.search(r"<h[1-3][^>]*>(.*?)</h[1-3]>", html, re.S | re.I)
        title = strip_tags(h.group(1)) if h else None
        if title and title.upper().startswith("PONOS"):
            title = None
    banners = []
    for src in re.findall(r'src=["\']([^"\']+)["\']', html):
        if "/img/series/" in src and "_gacha" in src:
            full = urllib.parse.urljoin(url, src)
            if full not in banners:
                banners.append(full)
    return title, banners


def build_gacha_pools(prev, items, fresh, now):
    """轉蛋池清單：地區 -> rare/event -> [{num,title,url,foundAt,new}]（新到舊）。
    沿用舊清單；新發現加在最前面標 new（舊的 new 取消）。
    首次沒有清單時，從目前最高編號往回探存在頁面種子（最多 POOL_KEEP 頁）。"""
    pools = (prev or {}).get("gachaPools") or {}
    by_rk = {(i["region"], i["key"]): i for i in items}
    out = {}
    for region in ("jp", "tw"):
        out[region] = {}
        for key, kind in POOL_KEYS.items():
            item = by_rk.get((region, key)) or {}
            lst = [dict(x, new=False) for x in (pools.get(region) or {}).get(kind, [])]
            if not lst and item.get("current"):
                cur = item["current"]
                nums = list(range(cur, max(0, cur - 60), -1))
                with concurrent.futures.ThreadPoolExecutor(16) as ex:
                    statuses = list(ex.map(
                        lambda n: head_status(
                            f"{PONOS}gacha/{kind}/{'tw/' if region == 'tw' else ''}"
                            f"{'R' if kind == 'rare' else 'E'}{n:03d}.html"), nums))
                exist = [n for n, s in zip(nums, statuses) if s == 200][:POOL_KEEP]
                for n in exist:
                    url = (f"{PONOS}gacha/{kind}/{'tw/' if region == 'tw' else ''}"
                           f"{'R' if kind == 'rare' else 'E'}{n:03d}.html")
                    title, banners = pool_info(url)
                    lst.append({"num": n, "title": title, "url": url,
                                "banners": banners,
                                "foundAt": now, "new": False})
            seen = {x["num"] for x in lst}
            for f in fresh:
                if f["region"] == region and f["key"] == key and f["num"] not in seen:
                    title, banners = pool_info(f["url"])
                    lst.insert(0, {"num": f["num"], "title": title,
                                   "url": f["url"], "banners": banners,
                                   "foundAt": now, "new": True})
                    seen.add(f["num"])
            lst = sorted(lst, key=lambda x: -x["num"])[:POOL_KEEP]
            # 標題沒抓到（舊版 E 頁只看 <title>）或缺橫幅欄位的回填
            missing = [x for x in lst if "banners" not in x or not x.get("title")]
            if missing:
                with concurrent.futures.ThreadPoolExecutor(8) as ex:
                    for x, (title, banners) in zip(
                            missing, ex.map(lambda x: pool_info(x["url"]), missing)):
                        if "banners" not in x or banners:
                            x["banners"] = banners
                        if title:
                            x["title"] = title
            out[region][kind] = lst
    return out


def main():
    prev = None
    if os.path.exists(OUT):
        try:
            with open(OUT, encoding="utf-8") as f:
                prev = json.load(f)
        except Exception:
            prev = None

    now = datetime.now(timezone.utc).isoformat()
    errors = []

    watchers = build_watchers(prev)
    items, finds = [], []
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        for item, f in ex.map(check_watcher, watchers):
            items.append(item)
            finds.extend(f)
            if not item["ok"]:
                errors.append(f"PONOS {item['regionLabel']}{item['name']} 抓取失敗")

    # 新發現：舊紀錄保留（最多 200 筆），新的加在前面並標時間
    old_finds = (prev or {}).get("finds", [])
    seen = {(f["region"], f["key"], f["num"]) for f in old_finds}
    fresh = [dict(f, foundAt=now, kind="new",
                  title=(f.get("detail") or {}).get("mapName")) for f in finds
             if (f["region"], f["key"], f["num"]) not in seen]
    all_finds = (fresh + old_finds)[:200]

    versions = fetch_versions(prev)
    for f in all_finds:
        normalize_detail(f.get("detail"))
        if f.get("key") == "enemy_icon":
            f["url"] = enemy_icon_url(f["num"], "jp")
            f["altUrl"] = enemy_icon_url(f["num"], "tw")
        f.setdefault("version", (versions.get(f["region"]) or {}).get("version"))

    log = build_log(prev, items, fresh, versions, now)
    gacha_pools = build_gacha_pools(prev, items, fresh, now)
    for item in items:
        item.pop("abilities", None)  # 全表不存進 data.json，Log 裡已有名稱

    data = {
        "updatedAt": now,
        "versions": versions,
        "watchers": items,
        "finds": all_finds,
        "log": log,
        "gachaPools": gacha_pools,
        "errors": errors,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)

    ok_count = sum(1 for i in items if i["ok"])
    print(f"watchers ok {ok_count}/{len(items)}, new finds {len(fresh)}")
    for i in items:
        print(i["region"], i["key"], i["current"], "ok" if i["ok"] else "FAIL")
    if errors:
        print("errors:", errors, file=sys.stderr)
    return 0 if ok_count else 1


if __name__ == "__main__":
    sys.exit(main())
