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
        # 敵人 icon（台版有自己的目錄，編號落後日版）
        watchers.append({
            "region": region, "regionLabel": label, "key": "enemy_icon",
            "name": "新敵人", "mode": "scan", "image": True,
            "url_of": (lambda seg: lambda n:
                       f"{PONOS}stage/{seg}img/enemy/enemy_icon_{n}.png")(seg),
            "baseline": prev_max.get((region, "enemy_icon")) or (803 if region == "jp" else 793),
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
    # 效果能力 icon：日版 zukan/img/、台版共用 ../img/（同一目錄），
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
    """從 PONOS 圖鑑頁解析效果能力 {編號: {name, desc}}。失敗回 {}。"""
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
    item = {
        "region": w["region"], "regionLabel": w["regionLabel"],
        "key": w["key"], "name": w["name"],
        "current": current, "next": (current + 1) if current else None,
        "url": url_of(current) if current else (url_of(0) if w["mode"] == "page" else None),
        "ok": ok, "image": bool(w.get("image")),
        # 最新一頁的關卡內容直接解析好，網頁不用點去看空白頁
        "detail": parse_stage_page(url_of(current)) if (is_stage and current) else None,
        "ability": abilities.get(current) if abilities else None,
        "abilities": {str(k): v for k, v in abilities.items()},
    }
    finds = [{
        "region": w["region"], "regionLabel": w["regionLabel"],
        "key": w["key"], "name": w["name"], "num": n,
        "url": url_of(n), "image": bool(w.get("image")),
        "detail": parse_stage_page(url_of(n)) if is_stage else None,
        "ability": abilities.get(n) if abilities else None,
    } for n in new_found]
    return item, finds


def fetch_bcs_bundle():
    """Battle Cats Stats 資產檔名帶 hash，每次從頁面 JS 重新探測。"""
    html = get_html("https://battlecatsstats.com/jp/enemies")
    bundle = ""
    for u in sorted(set(re.findall(r'/assets/[A-Za-z0-9_-]+\.js', html))):
        try:
            bundle += get_html("https://battlecatsstats.com" + u)
        except Exception:
            pass
    for u in sorted(set(re.findall(r'\./(fetchIndexes-[A-Za-z0-9_-]+\.js)', bundle))):
        bundle += get_html("https://battlecatsstats.com/assets/" + u)
    return bundle


STAT_FIELDS = [("hp", "HP"), ("attackPower", "攻擊力"), ("attackRange", "射程"),
               ("cost", "生產成本"), ("rechargeTime", "再生產"), ("speed", "移動速度")]


def unit_snapshot(rows):
    """把 units 資料檔壓成快照：{unitId: {name, forms, talents, ultra, stats}}。
    formNumber 2=三階、3=四階；talents/ultraTalents 在 unit 欄位裡。"""
    snap = {}
    for r in rows:
        uid = str(int(r["unitId"]))
        e = snap.setdefault(uid, {"name": r.get("displayName"), "forms": [],
                                  "talents": [], "ultra": [], "stats": {}})
        form = r["formNumber"]
        if form not in e["forms"]:
            e["forms"].append(form)
        e["forms"].sort()
        if form == max(e["forms"]):
            e["name"] = r.get("displayName") or e["name"]
        u = r.get("unit") or {}
        for t in u.get("talents") or []:
            if t.get("abilityId") not in e["talents"]:
                e["talents"].append(t.get("abilityId"))
        for t in u.get("ultraTalents") or []:
            if t.get("abilityId") not in e["ultra"]:
                e["ultra"].append(t.get("abilityId"))
        e["stats"][str(form)] = [u.get(f) for f, _ in STAT_FIELDS]
    return snap


def diff_units(prev_snap, snap):
    """比對上次快照，回 {units, form3, form4, talents, ultraTalents, statChanges}。
    第一次（無快照）只建基準、不報新增，避免把既有內容冒充新發現。"""
    out = {"units": [], "form3": [], "form4": [], "talents": [],
           "ultraTalents": [], "statChanges": []}
    if not prev_snap:
        return out
    for uid in sorted(snap, key=int):
        e = snap[uid]
        old = prev_snap.get(uid)
        entry = {"num": int(uid), "name": e["name"]}
        if old is None:
            out["units"].append(entry)
            continue
        if 2 in e["forms"] and 2 not in old["forms"]:
            out["form3"].append(entry)
        if 3 in e["forms"] and 3 not in old["forms"]:
            out["form4"].append(entry)
        if e["talents"] and not old["talents"]:
            out["talents"].append(entry)
        if e["ultra"] and not old["ultra"]:
            out["ultraTalents"].append(entry)
        changes = []
        for form, vals in e["stats"].items():
            old_vals = old["stats"].get(form)
            if not old_vals:
                continue
            for (field, label), nv, ov in zip(STAT_FIELDS, vals, old_vals):
                if nv != ov:
                    changes.append(f"{int(form)+1}階{label} {ov}→{nv}")
        if changes:
            out["statChanges"].append(dict(entry, changes=changes))
    return out


def fetch_bcs(prev):
    """敵人名稱＋貓咪快照：PONOS 圖鑑沒有敵人名稱、也沒有完整貓咪數值，
    改從 Battle Cats Stats 資料檔抓（遊戲伺服器下發資料整理版）。
    失敗沿用舊對照/舊快照，diff 為空。回 (enemy_names, snapshots, diffs)。"""
    names = {r: dict((prev or {}).get("enemyNames", {}).get(r, {})) for r in ("jp", "tw")}
    snapshots = {r: (prev or {}).get("unitSnapshot", {}).get(r) for r in ("jp", "tw")}
    diffs = {r: diff_units(None, {}) for r in ("jp", "tw")}
    try:
        bundle = fetch_bcs_bundle()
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
        # units 檔：{en:`/assets/units-*.json`,jp:...,tw:...}
        m = re.search(r'\{en:`(/assets/units-[A-Za-z0-9_-]+\.json)`,jp:`(/assets/units-[A-Za-z0-9_-]+\.json)`,kr:`/assets/units-[A-Za-z0-9_-]+\.json`,tw:`(/assets/units-[A-Za-z0-9_-]+\.json)`\}', bundle)
        if m:
            for region, path in [("jp", m.group(2)), ("tw", m.group(3))]:
                rows = get_json("https://battlecatsstats.com" + path)
                snap = unit_snapshot(rows)
                if snap:
                    diffs[region] = diff_units(snapshots[region], snap)
                    snapshots[region] = snap
    except Exception:
        pass
    return names, snapshots, diffs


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


def short_version(v):
    """16.1.0 -> 16.1（JDB 式版本分區）。"""
    if not v:
        return None
    parts = str(v).split(".")
    return ".".join(parts[:2]) if len(parts) >= 2 else str(v)


def version_key(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except Exception:
        return (0,)


def build_log(prev, items, fresh, versions, enemy_names, unit_diffs, now):
    """版本 Log：地區 -> 版本（16.0 起）-> {stages, enemies, abilities}。
    新發現歸到當時版本累積保存；第一次建立時把目前最新關卡/敵人/能力
    歸到現行版本標「基準」，16.0 區只放能確認的，確認不到誠實留空。"""
    log = (prev or {}).get("log") or {}
    for region in ("jp", "tw"):
        log.setdefault(region, [])
    by_region_key = {(i["region"], i["key"]): i for i in items}
    for region in ("jp", "tw"):
        for sec in log[region]:
            for k in ("units", "form3", "form4", "talents", "ultraTalents",
                      "statChanges", "gachaImages"):
                sec.setdefault(k, [])

    def section(region, version):
        for s in log[region]:
            if s["version"] == version:
                return s
        s = {"version": version, "stages": [], "enemies": [], "abilities": [],
             "units": [], "form3": [], "form4": [], "talents": [],
             "ultraTalents": [], "statChanges": [], "gachaImages": []}
        log[region].append(s)
        return s

    def enemy_entry(region, num, baseline=False):
        table = enemy_names.get(region) or enemy_names.get("jp") or {}
        return {"num": num, "name": table.get(str(num)),
                "url": f"{PONOS}stage/img/enemy/enemy_icon_{num}.png",
                "baseline": baseline, "foundAt": now}

    def ability_entry(item, num, baseline=False):
        ab = (item.get("abilities") or {}).get(str(num)) or {}
        return {"num": num, "name": ab.get("name"), "desc": ab.get("desc"),
                "url": f"{PONOS}zukan/img/zukan_icon{num:02d}.png",
                "baseline": baseline, "foundAt": now}

    def gacha_entry(region, num, baseline=False):
        suffix = "_tw" if region == "tw" else ""
        return {"num": num, "baseline": baseline, "foundAt": now,
                "url": f"{PONOS}purchase/img/ticket/img_intro_chara{num}{suffix}.png",
                "page": f"{PONOS}purchase/{'tw/' if region == 'tw' else ''}android/intro_chara{num}.html"}

    def stage_entry(f, baseline=False):
        return {"key": f["key"], "name": f["name"], "num": f["num"],
                "url": f["url"], "detail": f.get("detail"),
                "baseline": baseline, "foundAt": now}

    first = not (prev or {}).get("log")
    if first:
        for region in ("jp", "tw"):
            cur = short_version((versions.get(region) or {}).get("version")) or "16.0"
            sec = section(region, cur)
            # 最新關卡頁（每種前綴最新一張）當基準
            for prefix, _name in STAGE_PREFIXES:
                item = by_region_key.get((region, prefix))
                if item and item.get("current") and item.get("detail"):
                    sec["stages"].append(stage_entry(
                        {"key": prefix, "name": item["name"],
                         "num": item["current"], "url": item["url"],
                         "detail": item["detail"]}, baseline=True))
            # 最新能力當基準
            ab_item = by_region_key.get((region, "zukan_icon"))
            if ab_item and ab_item.get("current"):
                sec["abilities"].append(
                    ability_entry(ab_item, ab_item["current"], baseline=True))
            # 16.0 區先建好（從 16.0 開始記）
            section(region, "16.0")
        # 最新敵人歸日版現行版本基準（敵人 icon 日台共用）
        jp_cur = short_version((versions.get("jp") or {}).get("version")) or "16.1"
        en_item = by_region_key.get(("jp", "enemy_icon"))
        if en_item and en_item.get("current"):
            section("jp", jp_cur)["enemies"].append(
                enemy_entry("jp", en_item["current"], baseline=True))
        # 能確認屬於 16.0 的：台版 16.0 圖鑑已有能力 51，
        # 代表日版 16.0 時也已有，歸日版 16.0 基準
        jp_ab = by_region_key.get(("jp", "zukan_icon"))
        tw_ab = by_region_key.get(("tw", "zukan_icon"))
        if jp_ab and tw_ab and tw_ab.get("current"):
            n = tw_ab["current"]
            if n < (jp_ab.get("current") or 0):
                section("jp", "16.0")["abilities"].append(
                    ability_entry(jp_ab, n, baseline=True))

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
                sec["stages"].insert(0, stage_entry(f))
        elif f["key"] == "enemy_icon":
            if not any(e["num"] == f["num"] for e in sec["enemies"]):
                sec["enemies"].insert(0, enemy_entry(region, f["num"]))
        elif f["key"] == "intro_chara":
            if not any(g["num"] == f["num"] for g in sec["gachaImages"]):
                sec["gachaImages"].insert(0, gacha_entry(region, f["num"]))
        elif f["key"] == "zukan_icon":
            item = by_region_key.get((region, "zukan_icon"), {})
            if not any(a["num"] == f["num"] for a in sec["abilities"]):
                sec["abilities"].insert(0, ability_entry(item, f["num"]))

    # 轉蛋圖基準：最新一張新角禮包圖（之後新圖由 fresh 進來）
    for region in ("jp", "tw"):
        cur = short_version((versions.get(region) or {}).get("version")) or "16.0"
        item = by_region_key.get((region, "intro_chara"))
        sec = section(region, cur)
        if item and item.get("current") and not sec["gachaImages"]:
            sec["gachaImages"].append(gacha_entry(region, item["current"], baseline=True))

    # 貓咪快照 diff 歸到當時版本（去重）
    for region in ("jp", "tw"):
        cur = short_version((versions.get(region) or {}).get("version")) or "16.0"
        if version_key(cur) < (16, 0):
            continue
        sec = section(region, cur)
        for cat, entries in (unit_diffs.get(region) or {}).items():
            for e in entries:
                if not any(x["num"] == e["num"] for x in sec[cat]):
                    sec[cat].insert(0, dict(e, baseline=False, foundAt=now))

    # 只留 16.0 起，版本由新到舊
    for region in ("jp", "tw"):
        log[region] = sorted(
            [s for s in log[region] if version_key(s["version"]) >= (16, 0)],
            key=lambda s: version_key(s["version"]), reverse=True)
    return log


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

    enemy_names, unit_snapshots, unit_diffs = fetch_bcs(prev)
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

    # 版本 Log：地區 -> 版本（16.0 起）-> 關卡/敵人/能力，累積不覆蓋
    log = build_log(prev, items, fresh, versions, enemy_names, unit_diffs, now)
    for item in items:
        item.pop("abilities", None)  # 全表不存進 data.json，Log 裡已有名稱

    data = {
        "updatedAt": now,
        "versions": versions,
        "enemyNames": enemy_names,
        "unitSnapshot": unit_snapshots,
        "watchers": items,
        "finds": all_finds,
        "log": log,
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
