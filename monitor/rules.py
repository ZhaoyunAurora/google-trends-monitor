"""读取词根、过滤规则、白名单；给词打方向标签。"""
import os
import re
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG = ROOT_DIR / "config"
# 结果写到哪里：GitHub Actions 里指向私有数据仓库的目录，本地默认写在代码目录
OUT_DIR = Path(os.getenv("OUT_DIR") or ROOT_DIR).resolve()


def _lines(name):
    p = CONFIG / name
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


FEEDBACK_LINE = re.compile(r"^(root\+|root-|\+|-)\s*([\x20-\x7e]+?)\s*(?:[|｜#:：]|(?=[^\x00-\x7f])|$)(.*)$", re.I)
_FEEDBACK = None


def load_feedback():
    """读私有仓库根目录的 feedback.md（你在 GitHub 网页 / 手机上随手改）。每行一条：
      + 关键词  备注     这个词做了 / 想要 → 它和它的来源词变成词根，同一条链路优先查，Claude 同类放宽
      - 关键词  备注     不要这个词 / 这一类 → 以后直接过滤，Claude 同类归进「不做」
      root+ 词根          加词根
      root- 词根          删词根
    关键词写英文，后面跟中文备注即可（也可以用 | 隔开）。"""
    global _FEEDBACK
    if _FEEDBACK is not None:
        return _FEEDBACK
    fb = {"like": {}, "dislike": {}, "root_add": [], "root_del": []}
    p = OUT_DIR / "feedback.md"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip().lstrip("*").strip()
            if line.startswith("```"):
                continue
            m = FEEDBACK_LINE.match(line)
            if not m:
                continue
            op, kw, note = m.group(1).lower(), m.group(2).strip().lower(), m.group(3).strip()
            if not kw:
                continue
            if op == "+":
                fb["like"][kw] = note
            elif op == "-":
                fb["dislike"][kw] = note
            elif op == "root+":
                fb["root_add"].append(kw)
            else:
                fb["root_del"].append(kw)
    _FEEDBACK = fb
    return fb


def disliked(kw):
    for d in load_feedback()["dislike"]:
        if kw == d or re.search(r"(^|\s)" + re.escape(d) + r"($|\s)", kw):
            return d
    return None


def load_roots():
    """roots.txt 里 [daily] 段每次都查，[rotate] 段轮换查。返回 (daily, rotate)。"""
    daily, rotate, cur = [], [], None
    seen = set()
    for line in _lines("roots.txt"):
        if line.startswith("["):
            cur = line.strip("[]").strip().lower()
            continue
        kw = line.lower()
        if kw in seen:
            continue
        seen.add(kw)
        (daily if cur == "daily" else rotate).append(kw)
    fb = load_feedback()
    rotate += [r for r in fb["root_add"] if r not in seen]
    drop = set(fb["root_del"])
    return [r for r in daily if r not in drop], [r for r in rotate if r not in drop]


def load_filters():
    rules = []
    for line in _lines("filters.txt"):
        if "|" not in line:
            continue
        reason, pattern = [x.strip() for x in line.split("|", 1)]
        rules.append((reason, re.compile(pattern, re.I)))
    return rules


ALLOW = None
FILTERS = None

QUESTION = re.compile(r"^(how|what|when|where|why|who|which|is|are|does|do|can|will|should|was|were)\b", re.I)
DOMAIN = re.compile(r"(\.(com|io|ai|net|org|app|co)\b|\bwww\.|\s(io|com)$)", re.I)


def filter_reason(kw):
    """返回过滤原因；None 表示保留。"""
    if is_game(kw):
        return "游戏"
    global ALLOW, FILTERS
    if ALLOW is None:
        ALLOW = {x.lower() for x in _lines("allow.txt")}
        FILTERS = load_filters()
    if kw in ALLOW or kw in load_feedback()["like"]:
        return None
    if disliked(kw):
        return "你反馈过不要"
    if any(ord(c) > 0x24F for c in kw):
        return "非英文"
    if sum(1 for c in kw if ord(c) > 127) >= 2:
        return "非英文"
    if QUESTION.match(kw) or len(kw.split()) > 7:
        return "问句长句"
    if DOMAIN.search(kw):
        return "网址导航"
    if re.fullmatch(r"[\d\s+\-x*/=.]+|whats? [\dx+\-*/ ]+", kw):
        return "算式"
    for reason, pat in FILTERS:
        if pat.search(kw):
            return reason
    return None


AI_WORDS = re.compile(
    r"\b(ai|gpt\w*|chatgpt|claude|gemini|grok|openai|anthropic|llm|model|sora|veo|kling|seedance|"
    r"higgsfield|viggle|hailuo|pixverse|nano banana|qwen|flux|midjourney|runway|pika|luma|wan|minimax|"
    r"dreamina|hedra|vidu|krea|suno|udio|elevenlabs|heygen|deepseek|kimi|glm|llama|mistral|"
    r"stable diffusion|comfyui|lora|prompt|text to|image to|to video|to image|upscal\w*|"
    r"face swap|deepfake|avatar|headshot|filter|trend)\b", re.I)
TOOL_WORDS = re.compile(
    r"\b(generator|maker|creator|converter|convert|editor|checker|detector|calculator|translator|"
    r"downloader|remover|changer|enhancer|upscaler|extractor|analyzer|tracker|planner|builder|viewer|"
    r"tester|finder|counter|solver|template|online|tool|app|humanizer|summarizer|transcriber|"
    r"paraphraser|rewriter|resizer|compressor|cropper|merger|splitter|recorder|picker|randomizer|"
    r"spinner|wheel|font|emoji|sticker|wallpaper|coloring|logo|icon)\b", re.I)
# 不以 code、guide、browser、merge、skin 等跨领域单词判定游戏。
GAME_QUERY = re.compile(
    r"\b(games?|gaming|gameplay|gamers?|videogames?|esports?|roblox|minecraft|fortnite|pok[eé]mon|"
    r"genshin|nintendo|xbox|playstation|zelda|super mario|steam games?|valorant|league of legends|"
    r"gta|rpg|mmorpg|roguelike|roguelite|unblocked|multiplayer|tycoon|obby|wordle|crossword|"
    r"scrabble|tetris|chess|sudoku|solitaire|puzzles?|clicker|arcade|speedrun|walkthrough|"
    r"tier list|cheat codes?|dlc|pokesurvivor|pokebonk|poki|crazygames|itch\.io|"
    r"2 player|battle royale|idle runner|gaming simulator)\b|游戏|遊戲", re.I)
GAME_ROOTS = {"runner", "hack", "mod", "skin", "play", "battle", "parkour", "cheat"}


def is_game(kw, path=()):
    return any(s and (s.lower() in GAME_ROOTS or GAME_QUERY.search(s))
               for s in [kw, *(path or [])])


AI_MEDIA = re.compile(
    r"\b(video|videos|image|images|photo|photos|picture|pic|pics|art|anime|cartoon|avatar|headshot|portrait|"
    r"face swap|filter|edit|editor|upscal\w*|background|dance|hug|kiss|baby|tattoo|hairstyle|sticker|"
    r"veo|kling|seedance|sora|hailuo|pixverse|viggle|higgsfield|nano banana|midjourney|flux|seedream|"
    r"dreamina|vidu|krea|hedra|runway|pika|luma|wan|qwen image|gpt image|grok imagine|imagine|text to|image to)\b",
    re.I)
# 保留旧标签的优先级，兼容历史数据。
TAG_PRIORITY = {"AI 视频/图片": 0, "AI 工具": 1, "工具站": 2, "小游戏": 3,
                "AI 相关（词根）": 4, "其他": 5, "游戏攻略": 6}


def tag(kw, path):
    if AI_WORDS.search(kw):
        return "AI 视频/图片" if AI_MEDIA.search(kw) else "AI 工具"
    if TOOL_WORDS.search(kw):
        return "工具站"
    path_text = " ".join(path or [])
    if AI_WORDS.search(path_text):
        return "AI 相关（词根）"
    return "其他"
