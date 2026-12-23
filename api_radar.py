"""Read-only catalog polling. No inference or model downloads."""
import os, re, json, sys, datetime as dt
from pathlib import Path
from urllib.parse import urlsplit
from concurrent.futures import ThreadPoolExecutor
import requests

ROOT = Path("store/api-radar")
MEDIA = re.compile(r"image|photo|picture|video|audio|music|sound|speech|voice|avatar|lip.?sync|animat|3d|matting|upscal|reli[gt]h|inpaint|outpaint|diffusion|recraft|flux|suno|veo[0-9-]|kling|seedance|whisper|segmentation|background|portrait|texture|tts|wan[-.0-9]", re.I)
SAFE = re.compile(r"[\w./-]{2,180}")
PREFIX = dict(fal="https://fal.ai/models/", Replicate="https://replicate.com/",
              WaveSpeed="https://wavespeed.ai/models/", Kie="https://docs.kie.ai/",
              HF="https://huggingface.co/")

def get(url, key="", **params):
    token = os.getenv(key, "").strip()
    headers = {"Authorization": ("Key " if key=="FAL_KEY" else "Bearer ")+token} if token else {}
    res = requests.get(url, params=params, headers=headers, timeout=(8,35))
    res.raise_for_status()
    return res

def collect(name):
    rows = {}
    def add(key, desc="", price=None):
        if SAFE.fullmatch(key) and ".." not in key and not key.startswith("/"):
            rows[key] = {"media": bool(MEDIA.search(key+" "+str(desc))), "base_usd": price}
    try:
        if name=="HF":
            for task in ("text-to-image","image-to-image","image-to-video","text-to-video",
                         "text-to-speech","automatic-speech-recognition","text-to-audio","image-segmentation"):
                data=get("https://huggingface.co/api/models","HF_TOKEN",inference_provider="all",
                         pipeline_tag=task,limit=500,expand=["inferenceProviderMapping","pipeline_tag"]).json()
                for m in data:
                    mapping=m.get("inferenceProviderMapping") or {}
                    providers = mapping.values() if isinstance(mapping,dict) else mapping
                    if any(p.get("status")=="live" for p in providers):
                        add(m["id"],task)
        elif name=="Kie":
            for line in get("https://docs.kie.ai/llms.txt").text.splitlines():
                match=re.search(r"https://docs\.kie\.ai/([\w./-]+)\.md\)",line)
                if match and not re.search(r"^(cn|zh|ja|ko)/|callback|quickstart|record-info|task-detail|query-|^get-",match[1]):
                    if MEDIA.search(line) or match[1].startswith("market/"):
                        add(match[1], line)
        elif name=="WaveSpeed":
            for m in get("https://api.wavespeed.ai/api/v3/models","WAVESPEED_API_KEY").json()["data"]:
                add(m["model_id"],m.get("type"),m.get("base_price"))
        elif name=="fal":
            cursor=None
            for _ in range(70):
                page=get("https://api.fal.ai/v1/models","FAL_KEY",limit=100,cursor=cursor).json()
                for m in page["models"]:
                    add(m["endpoint_id"],m.get("metadata"))
                cursor=page.get("next_cursor")
                if not cursor: break
        else:
            url="https://api.replicate.com/v1/models"
            for _ in range(10):
                if urlsplit(url).hostname!="api.replicate.com": raise ValueError()
                page=get(url,"REPLICATE_API_TOKEN").json()
                for m in page["results"]:
                    if m.get("latest_version") or m.get("is_official"):
                        add(m["owner"]+"/"+m["name"],m.get("description"))
                url=page.get("next")
                if not url: break
        if not rows: raise ValueError()
        return ("文档" if name=="Kie" else "API"),rows
    except Exception as exc:
        if name not in ("fal","Replicate","WaveSpeed"): raise
        rows.clear()
        pages={"fal":"https://fal.ai/changelog","Replicate":"https://replicate.com/explore",
               "WaveSpeed":"https://wavespeed.ai/models"}
        html=get(pages[name]).text
        path=urlsplit(PREFIX[name]).path
        for tag,label in re.findall(r'<a\b([^>]+)>(.*?)</a>',html,re.S|re.I):
            match=re.search(r'href=["\'](?:https?://'+re.escape(urlsplit(PREFIX[name]).hostname)+')?'+path+r'([\w.-]+/[\w./-]+)',tag)
            if not match: continue
            key=match[1].rstrip("/")
            if name=="Replicate" and (key.count("/")!=1 or key.split("/")[0] in
                ("collections","docs","blog","explore","account","pricing","changelog","topics","models","guides")): continue
            add(key,re.sub("<[^>]+>"," ",label))
        if name=="fal":
            for match in re.finditer(r"<code[^>]*>([\w.-]+/[\w./-]+)</code>",html):
                add(match[1],re.sub("<[^>]+>"," ",html[max(0,match.start()-650):match.start()]))
            try:
                catalog=get("https://fal.ai/explore/search").text
                for m in re.finditer(r'["\x27]/models/([\w.-]+/[\w./-]+)["\x27]',catalog):
                    add(m[1],catalog[m.start():m.end()+650])
            except requests.RequestException: pass
        if name in ("fal","WaveSpeed"):
            try:
                domain=urlsplit(PREFIX[name]).hostname
                sitemap=get("https://"+domain+"/sitemap.xml").text
                maps=re.findall(r"<loc>\s*(https://"+re.escape(domain)+r"/[^<\s]*model[^<\s]*\.xml)\s*</loc>",sitemap)
                for link in maps[:6]:
                    sitemap+="\n"+get(link).text
                keys=re.findall(r"<loc>\s*"+re.escape(PREFIX[name])+r"([\w.-]+/[\w./-]+?)\s*</loc>",sitemap)
                for key in keys:
                    key=key.rstrip("/")
                    if key not in rows and key.split("/")[-1] not in ("api","examples","mcp","playground","schema","logs"):
                        add(key)
                if keys: return "公开目录（含站点地图）",rows
            except requests.RequestException: pass
        if not rows: raise exc
        return ("更新日志与搜索页" if name=="fal" else "公开页面（部分）"),rows

def poll(name):
    try: return collect(name)
    except Exception as e:
        return "失败 "+type(e).__name__+" "+str(getattr(getattr(e,"response",None),"status_code","")),{}

def merge(state,name,mode,rows,stamp):
    if not rows: return []
    db=state.setdefault(name,{"seen":{},"sources":[]})
    initial=mode not in db["sources"]
    if initial: db["sources"].append(mode)
    new=[]
    lookups=0
    for key,item in rows.items():
        if key in db["seen"]: continue
        db["seen"][key]=stamp
        if not initial and not item["media"] and name in ("fal","WaveSpeed") and mode.startswith("公开目录") and lookups<15:
            lookups+=1
            try:
                page=get(PREFIX[name]+key).text
                item["media"]=any(MEDIA.search(tag) for tag in re.findall(r'<(?:title|meta [^>]*name="description")[^>]*>[^<]*',page,re.I))
            except requests.RequestException: pass
        if not initial and item["media"]:
            new.append([name,key,stamp,item["base_usd"]])
    return new

def save(state):
    (ROOT/"state.json").write_text(json.dumps(state,ensure_ascii=False,indent=1,sort_keys=True)+"\n")

def candidate_id(row):
    return "|".join(row[:3])

def reviewed_digest(state, day, reviews, send):
    """Send only individually reviewed pending candidates; never link raw history."""
    if not isinstance(reviews, dict):
        return False
    pending = state.get("pending", [])
    rejected, approved, chosen = set(), [], set()
    for row in pending:
        if not isinstance(row, list) or len(row) != 4:
            continue
        name, key, stamp, _ = row
        if not all(isinstance(v, str) for v in (name, key, stamp)):
            continue
        if name not in PREFIX or not SAFE.fullmatch(key) or ".." in key or key.startswith("/"):
            continue
        cid = candidate_id(row)
        review = reviews.get(cid)
        if not isinstance(review, dict):
            continue
        if review.get("decision") == "reject":
            rejected.add(cid)
            continue
        summary = review.get("summary")
        if (review.get("decision") != "approve" or not isinstance(summary, str)
                or not summary.strip() or re.search(r"https?://|www\.", summary, re.I)):
            continue
        if len(approved) < 5 and cid not in chosen:
            approved.append((name, key, " ".join(summary.split())[:240]))
            chosen.add(cid)

    # Unreviewed rows and reviewed overflow stay pending for later rounds.
    sent = set()
    if approved and state.get("last") != day:
        lines = [f"【AI API 雷达】审核通过 {len(approved)} 条（北京时间）",
                 "已核对托管 API 和用途；实际调用与成本仍需测试。"]
        for name, key, summary in approved:
            lines.extend([name + " · " + PREFIX[name] + key, summary])
        if not send("\n".join(lines)):
            raise RuntimeError("Feishu delivery failed")
        sent = chosen
        state["last"] = day
    remove = rejected | sent
    if remove:
        state["pending"] = [
            r for r in pending
            if not (isinstance(r, list) and len(r) == 4
                    and all(isinstance(v, str) for v in r[:3])
                    and candidate_id(r) in remove)
        ]
    return bool(remove)

def main():
    now=dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    stamp=now.strftime("%Y-%m-%d %H:%M")
    day=stamp[:10]
    ROOT.mkdir(parents=True,exist_ok=True)
    path=ROOT/"state.json"
    state=json.loads(path.read_text()) if path.exists() else {"pending":[],"last":day}
    if "notify" in sys.argv:
        if not state.get("pending") or now.hour < 8:
            return
        review_path = ROOT / "reviews.json"
        try:
            reviews = json.loads(review_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Fail closed: no reviewed list, no message.
            return
        from monitor import feishu
        if reviewed_digest(state, day, reviews, feishu.send):
            save(state)
        return
    status=["# API 雷达 · "+stamp+" 北京时间","","平台 | 来源 | 条目 | 新增候选","---|---|---:|---:"]
    failures=0
    with ThreadPoolExecutor(5) as pool:
        for name,(mode,rows) in zip(PREFIX,pool.map(poll,PREFIX)):
            new=merge(state,name,mode,rows,stamp)
            failures+=not rows
            state["pending"].extend(new)
            status.append(f"{name} | {mode} | {len(rows)} | {len(new)}")
            print(name,mode,len(rows),len(new))
            with (ROOT/"history.md").open("a") as f:
                for _,key,_,price in new:
                    cost=f" · 基础价 USD {price}" if isinstance(price,(float,int)) else ""
                    f.write(f"- {stamp} {name} [{key}]({PREFIX[name]+key}){cost}\n")
    save(state)
    (ROOT/"README.md").write_text("\n".join(status)+"\n\n[新增记录](history.md) · 每个来源首次只建基线。条目数为本轮样本，非平台总数。仅供筛选，未验证商用及调用。时间为首次发现。\n")
    if failures: print("::warning::Incomplete sources:",failures)
    if failures==len(PREFIX): sys.exit(2)

if __name__=="__main__": main()
