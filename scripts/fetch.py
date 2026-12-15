#!/usr/bin/env python3
"""抓《貓咪大戰爭》PONOS 官網新頁面編號 + 台版/日版活動排程，寫入 data.json。

PONOS 與 battlecatsstats 都沒有 CORS，瀏覽器不能直接抓，
所以由 GitHub Actions 每 5 分鐘跑這支，網頁只讀 data.json。
"""
import concurrent.futures
import json
import os
import re
import sys
import urllib.error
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
    ("A", "強襲關卡"),
    ("V", "貓咪塔"),
    ("NA", "真・傳奇關卡"),
    ("ND", "零傳奇關卡"),
    ("N", "傳奇關卡"),
    ("B", "地底迷宮"),
    ("CA", "合作強襲"),
]

# 編號有跳號的項目，從基準往前探測的範圍
SCAN_AHEAD = 40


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
            "enemies": enemies,
        })
    if not map_name and not stages:
        return None
    return {"mapName": map_name, "total": total, "stages": stages}


def find_max_sequential(url_of, lo=1):
    """編號連續的項目：從 lo 指數探測＋二分，找最大存在的編號。回 (max, ok)。"""
    if head_status(url_of(lo)) != 200:
        if lo == 1:
            return None, False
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
    """編號有跳號的項目：從 baseline+1 往前探 SCAN_AHEAD 個，回最大存在編號與新發現清單。"""
    nums = list(range(baseline + 1, baseline + 1 + SCAN_AHEAD))
    with concurrent.futures.ThreadPoolExecutor(16) as ex:
        statuses = list(ex.map(lambda n: head_status(url_of(n)), nums))
    found = [n for n, s in zip(nums, statuses) if s == 200]
    ok = any(s is not None for s in statuses)
    return (max(found) if found else baseline), found, ok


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
    # 敵人 icon（日台共用同一目錄）
    watchers.append({
        "region": "jp", "regionLabel": "日版", "key": "enemy_icon",
        "name": "敵人圖示", "mode": "scan", "image": True,
        "url_of": lambda n: f"{PONOS}stage/img/enemy/enemy_icon_{n}.png",
        "baseline": prev_max.get(("jp", "enemy_icon")) or 803,
    })
    return watchers


def check_watcher(w):
    url_of = w["url_of"]
    new_found = []
    if w["mode"] == "seq":
        # 有上次基準就從基準開始探，通常只要查下一號
        current, ok = find_max_sequential(url_of, lo=w["baseline"] or 1)
        if ok and w["baseline"] and current > w["baseline"]:
            new_found = list(range(w["baseline"] + 1, current + 1))
    else:
        current, new_found, ok = scan_ahead(url_of, w["baseline"])
    is_stage = w["key"] in {p for p, _ in STAGE_PREFIXES}
    item = {
        "region": w["region"], "regionLabel": w["regionLabel"],
        "key": w["key"], "name": w["name"],
        "current": current, "next": (current + 1) if current else None,
        "url": url_of(current) if current else None,
        "ok": ok, "image": bool(w.get("image")),
        # 最新一頁的關卡內容直接解析好，網頁不用點去看空白頁
        "detail": parse_stage_page(url_of(current)) if (is_stage and current) else None,
    }
    finds = [{
        "region": w["region"], "regionLabel": w["regionLabel"],
        "key": w["key"], "name": w["name"], "num": n,
        "url": url_of(n), "image": bool(w.get("image")),
        "detail": parse_stage_page(url_of(n)) if is_stage else None,
    } for n in new_found]
    return item, finds


def fetch_enemy_names(prev):
    """敵人名稱：PONOS 圖鑑只有貓咪角色、沒有敵人名稱，改從
    Battle Cats Stats 敵人資料檔抓（編號=enemy_icon 編號）。
    資產檔名帶 hash，每次從頁面 JS 重新探測。失敗沿用舊對照。"""
    names = {r: dict((prev or {}).get("enemyNames", {}).get(r, {})) for r in ("jp", "tw")}
    try:
        html = get_html("https://battlecatsstats.com/jp/enemies")
        js_urls = sorted(set(re.findall(r'/assets/[A-Za-z0-9_-]+\.js', html)))
        bundle = ""
        for u in js_urls:
            try:
                bundle += get_html("https://battlecatsstats.com" + u)
            except Exception:
                pass
        # loader 只 import fetchIndexes，再往下一層
        for u in sorted(set(re.findall(r'\./(fetchIndexes-[A-Za-z0-9_-]+\.js)', bundle))):
            bundle += get_html("https://battlecatsstats.com/assets/" + u)
        var_file = dict(re.findall(r'([a-z])=`(/assets/enemies-[A-Za-z0-9_-]+\.json)`', bundle))
        region_var = {}
        for region, var in re.findall(r'"\.\./\.\./data/(jp|tw)/enemies\.json":([a-z])', bundle):
            region_var[region] = var
        for region, var in region_var.items():
            path = var_file.get(var)
            if not path:
                continue
            rows = get_json("https://battlecatsstats.com" + path)
            got = {str(int(r["enemyId"])): r["name"] for r in rows if r.get("name")}
            if got:
                names[region] = got
    except Exception:
        pass
    return names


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


def attach_enemy_names(detail, region, enemy_names):
    """把 detail 裡的敵人編號補上名稱，統一成 {num, name}。"""
    if not detail:
        return detail
    table = enemy_names.get(region) or enemy_names.get("jp") or {}
    for st in detail.get("stages", []):
        fixed = []
        for e in st.get("enemies", []):
            num = e["num"] if isinstance(e, dict) else e
            fixed.append({"num": num, "name": table.get(str(num))})
        st["enemies"] = fixed
    return detail


def schedule_signature(sched):
    sig = set()
    for g in sched.get("gachas", []):
        sig.add(("g", g.get("setId"), g.get("startDate"), g.get("endDate")))
    for s_ in sched.get("stages", []):
        sig.add(("s", tuple(s_.get("mapIds", [])), s_.get("startDate"), s_.get("endDate")))
    return sig


def fetch_schedule(region):
    d = get_json(f"https://battlecatsstats.com/api/events?region={region}")
    today = int(datetime.now(timezone.utc).strftime("%Y%m%d"))

    def keep(e):
        return e.get("endDate", 0) >= today

    gachas = sorted([g for g in d.get("gachas", []) if keep(g)],
                    key=lambda g: (g["startDate"], g.get("startTime", 0)))
    stages = sorted([s for s in d.get("stages", []) if keep(s)],
                    key=lambda s: (s["startDate"], s.get("startTime", 0)))
    return {"gachas": gachas, "stages": stages}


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
    fresh = [dict(f, foundAt=now) for f in finds
             if (f["region"], f["key"], f["num"]) not in seen]
    all_finds = (fresh + old_finds)[:200]

    enemy_names = fetch_enemy_names(prev)
    versions = fetch_versions(prev)
    for item in items:
        attach_enemy_names(item.get("detail"), item["region"], enemy_names)
    for f in all_finds:
        attach_enemy_names(f.get("detail"), f["region"], enemy_names)
        f.setdefault("version", (versions.get(f["region"]) or {}).get("version"))

    schedule = {}
    for region in ("tw", "jp"):
        try:
            schedule[region] = fetch_schedule(region)
        except Exception as e:
            errors.append(f"排程 {region} 抓取失敗：{e}")
            schedule[region] = (prev or {}).get("schedule", {}).get(region,
                                                                   {"gachas": [], "stages": []})

    # 更新紀錄：每次抓取有新東西就獨立一筆，台版/日版分開，舊紀錄保留
    updates = list((prev or {}).get("updates", []))
    prev_versions = (prev or {}).get("versions", {})
    for region, label in [("jp", "日版"), ("tw", "台版")]:
        region_fresh = [f for f in fresh if f["region"] == region]
        old_sig = schedule_signature((prev or {}).get("schedule", {}).get(region, {}))
        new_sched = [g for g in schedule[region]["gachas"]
                     if ("g", g.get("setId"), g.get("startDate"), g.get("endDate")) not in old_sig] if prev else []
        new_stage_count = sum(1 for s_ in schedule[region]["stages"]
                              if ("s", tuple(s_.get("mapIds", [])), s_.get("startDate"), s_.get("endDate")) not in old_sig) if prev else 0
        version = (versions.get(region) or {}).get("version")
        version_changed = bool(prev and version and
                               (prev_versions.get(region) or {}).get("version") not in (None, version))
        if region_fresh or new_sched or new_stage_count or version_changed or not (prev or {}).get("updates"):
            updates.insert(0, {
                "at": now, "region": region, "regionLabel": label,
                "version": version,
                "versionChanged": version_changed,
                "finds": [{k: f.get(k) for k in ("key", "name", "num", "url", "image", "detail")}
                          for f in region_fresh],
                "newGachas": [g.get("text") for g in new_sched],
                "newStageCount": new_stage_count,
                "baseline": not prev or not (prev or {}).get("updates"),
            })
    updates = updates[:100]

    data = {
        "updatedAt": now,
        "versions": versions,
        "enemyNames": enemy_names,
        "watchers": items,
        "finds": all_finds,
        "updates": updates,
        "schedule": schedule,
        "errors": errors,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)

    ok_count = sum(1 for i in items if i["ok"])
    print(f"watchers ok {ok_count}/{len(items)}, new finds {len(fresh)}, "
          f"gachas tw={len(schedule['tw']['gachas'])} jp={len(schedule['jp']['gachas'])}, "
          f"stages tw={len(schedule['tw']['stages'])} jp={len(schedule['jp']['stages'])}")
    for i in items:
        print(i["region"], i["key"], i["current"], "ok" if i["ok"] else "FAIL")
    if errors:
        print("errors:", errors, file=sys.stderr)
    return 0 if ok_count else 1


if __name__ == "__main__":
    sys.exit(main())
