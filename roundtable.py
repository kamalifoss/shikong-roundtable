#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import errno
import json
import os
import re
import sys
import threading
import time
import uuid
import webbrowser
from datetime import datetime
from html import escape as html_escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlparse
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    from dotenv import load_dotenv
except ImportError:
    print("缺少依赖库，请运行: pip3 install python-dotenv")
    sys.exit(1)

ROOT = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(ROOT, ".env"))
APP_NAME = "时空圆桌"


def configured_path(name, default):
    return os.path.abspath(os.path.expanduser(os.environ.get(name) or default))


VAULT_PATH = configured_path("ROUNDTABLE_VAULT", os.path.join(ROOT, "data"))
OUTPUT_DIR = configured_path("ROUNDTABLE_OUTPUT_DIR", os.path.join(VAULT_PATH, "roundtables"))
CARD_DIR = configured_path("ROUNDTABLE_CARD_DIR", os.path.join(VAULT_PATH, "roundtable-cards"))
ASSET_DIR = configured_path("ROUNDTABLE_ASSET_DIR", os.path.join(ROOT, "assets"))
LOGO_PATH = os.path.join(ASSET_DIR, "roundtable-logo.png")
STICKER_DIR = os.path.join(ASSET_DIR, "stickers")
WEB_HOST = "127.0.0.1"
WEB_PORT = int(os.environ.get("ROUNDTABLE_PORT") or "8766")
if not 1 <= WEB_PORT <= 65535:
    raise ValueError("ROUNDTABLE_PORT 需要 1 到 65535 之间的端口。")
WEB_HEALTH = {"service": "shikong-roundtable", "status": "ok"}
DEEPSEEK_API_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = os.environ.get("ROUNDTABLE_MODEL") or "deepseek-flash"
MODEL_OPTIONS = [
    (DEFAULT_MODEL, "DeepSeek（默认）"),
    (os.environ.get("ROUNDTABLE_LONG_MODEL") or "deepseek-v4-pro", "DeepSeek（深度讨论）"),
]
SPEECH_LENGTH_OPTIONS = {
    "short": "短：120-220 字，观点集中，不展开长例子。",
    "medium": "中：300-500 字，给出清晰论点和必要解释。",
    "long": "长：700-1000 字，充分展开论证、例子和反思。",
}
EMOJI_MAP = {
    "思考": "thinking.png",
    "挑眉": "raised_eyebrow.png",
    "笑哭": "tears_of_joy.png",
    "墨镜": "sunglasses.png",
    "震惊": "exploding_head.png",
    "捂嘴": "hand_over_mouth.png",
    "搞怪": "zany.png",
    "微笑": "slight_smile.png",
    "惊叫": "screaming.png",
    "围观": "eyes.png",
    "灵感": "light_bulb.png",
}
TRAD_TO_SIMP = str.maketrans({
    "擇": "择", "選": "选", "與": "与", "這": "这", "個": "个", "為": "为", "來": "来", "會": "会",
    "議": "议", "論": "论", "歷": "历", "長": "长", "數": "数", "據": "据", "時": "时", "間": "间",
    "線": "线", "觀": "观", "點": "点", "實": "实", "體": "体", "驗": "验", "錄": "录", "複": "复",
    "雜": "杂", "結": "结", "構": "构", "規": "规", "則": "则", "執": "执", "徑": "径", "語": "语",
    "氣": "气", "質": "质", "參": "参", "圓": "圆", "桌": "桌", "層": "层", "觸": "触", "潛": "潜",
    "識": "识", "經": "经", "驗": "验", "應": "应", "關": "关", "聯": "联", "檔": "档", "館": "馆",
    "師": "师", "總": "总", "監": "监", "聲": "声", "問": "问", "題": "题", "續": "续", "寫": "写",
    "內": "内", "蘊": "蕴", "啟": "启", "動": "动", "壓": "压", "視": "视", "聽": "听", "輕": "轻",
    "簡": "简", "體": "体", "網": "网", "頁": "页", "發": "发", "現": "现", "彙": "汇", "彈": "弹",
})
AVATAR_CACHE = {}
SUMMARY_CACHE = {}
WIKI_CACHE = {}


def deepseek_chat(messages, model_name=DEFAULT_MODEL, max_tokens=2400, json_output=False):
    credential = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not credential:
        raise RuntimeError("请在环境或项目的 .env 中设置 DEEPSEEK_API_KEY。")
    body = {
        "model": model_name,
        "messages": messages,
        "thinking": {"type": "disabled"},
        "max_tokens": max_tokens,
        "stream": False,
    }
    if json_output:
        body["response_format"] = {"type": "json_object"}

    req = Request(
        DEEPSEEK_API_URL,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {credential}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except HTTPError as e:
        raise RuntimeError(f"DeepSeek HTTP {e.code}") from e
    except URLError as e:
        raise RuntimeError(f"DeepSeek 网络错误: {e.reason}") from e

    choices = data.get("choices") or []
    content = ((choices[0].get("message") or {}).get("content") if choices else "") or ""
    if not content.strip():
        raise RuntimeError("DeepSeek 未返回可用文本")
    return content.strip()

DEFAULT_PERSONAS = {
    "研究员": {
        "name": "研究员",
        "role": "历史与证据",
        "prompt": "请从历史案例、数据和长期趋势出发。区分已知事实、推测和需要验证的证据。",
        "intro": "从历史案例和数据里寻找可验证的规律。",
        "avatar": "研",
        "color": "#2f7f73",
    },
    "工程师": {
        "name": "工程师",
        "role": "系统与实现",
        "prompt": "请分析问题的约束、依赖和实际取舍。给出可以小步验证的实现方案。",
        "intro": "把讨论中的观点拆成约束、取舍和可验证的方案。",
        "avatar": "工",
        "color": "#4f6fa8",
    },
    "观察员": {
        "name": "观察员",
        "role": "行为与体验",
        "prompt": "请考虑不同参与者的处境、动机与需求。指出容易被忽略的影响，并提出验证问题。",
        "intro": "从多方参与者的视角观察需求和可能的影响。",
        "avatar": "观",
        "color": "#b66f52",
    },
}


def safe_topic_name(topic):
    safe_topic = re.sub(r"[\\/:*?\"<>|]", "", topic)[:15].strip()
    return safe_topic or "未命名议题"


def to_simplified(text):
    return str(text or "").translate(TRAD_TO_SIMP)


def strip_role_suffix(name):
    clean = str(name or "").strip()
    clean = re.split(r"\s*\(时空圆桌嘉宾", clean, maxsplit=1)[0].strip()
    return re.sub(r"\s*\([^)]*\)\s*$", "", clean).strip()


def split_custom_chars(custom_chars):
    if not custom_chars:
        return []
    return [n.strip() for n in re.split(r"[\u3001,\uFF0C,\s]+", custom_chars) if n.strip()]


def create_dynamic_persona(name):
    name_clean = name.strip()
    return {
        "name": name_clean,
        "role": f"时空圆桌嘉宾 ({name_clean})",
        "prompt": f"你现在扮演【{name_clean}】。请完全带入这个角色的世界观、语言风格、时代背景和核心哲学/商业思想。当讨论问题时，你必须用符合该角色身份的口吻、经典语录或认知框架来发表看法，不要出戏，不要有违和感。你的语言要生动、符合人物性格。",
        "avatar": name_clean[:1] or "客",
        "color": "#7d6a55",
    }


def persona_intro(persona, topic):
    name = persona.get("name", "嘉宾")
    if persona.get("intro"):
        return persona["intro"]
    summary = lookup_person_summary(name)
    if summary:
        return to_simplified(f"{name}：{summary} 请他来，是为了让「{topic or '当前议题'}」获得一个来自其真实经历、作品或思想坐标的侧面照明。")
    return f"{name}是本次被召入圆桌的跨时空嘉宾，会按其代表性思想与语言气质参与讨论。请他来，是为了给「{topic or '当前议题'}」增加一个不同于默认三位主持人的外部视角。"


def get_active_personas(custom_chars=None):
    names = split_custom_chars(custom_chars)
    if names:
        return [create_dynamic_persona(name) for name in names]
    return list(DEFAULT_PERSONAS.values())


def lookup_wiki_page(name):
    if not name or name in DEFAULT_PERSONAS:
        return {}
    if name in WIKI_CACHE:
        return WIKI_CACHE[name]
    try:
        url = f"https://zh.wikipedia.org/api/rest_v1/page/summary/{quote(name)}"
        req = Request(url, headers={"User-Agent": "SpaceTimeRoundtable/1.0"})
        with urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        data = {}
    WIKI_CACHE[name] = data
    return data


def lookup_avatar_url(name):
    if not name:
        return ""
    if name in AVATAR_CACHE:
        return AVATAR_CACHE[name]
    data = lookup_wiki_page(name)
    thumb = data.get("thumbnail") or {}
    avatar_url = thumb.get("source") or ""
    AVATAR_CACHE[name] = avatar_url
    return avatar_url


def lookup_person_summary(name):
    if not name:
        return ""
    if name in SUMMARY_CACHE:
        return SUMMARY_CACHE[name]
    data = lookup_wiki_page(name)
    extract = re.sub(r"\s+", " ", data.get("extract") or "").strip()
    summary = to_simplified(re.split(r"(?<=[。！？])", extract)[0].strip()[:96])
    SUMMARY_CACHE[name] = summary
    return summary


def recommend_persona_names(topic, model_name=DEFAULT_MODEL):
    clean_topic = (topic or "").strip()
    if not clean_topic:
        return []
    try:
        prompt = (
            "你是时空圆桌主持人。请根据议题推荐 4 到 6 位最适合参与讨论的嘉宾。"
            "可以包含历史人物、思想家、企业家、心理学家、科学家或虚拟角色，但必须具体到人名。"
            "只输出 JSON 对象，格式为 {\"names\":[\"人名1\",\"人名2\"]}，不要解释。\n"
            f"议题：{clean_topic}"
        )
        text = deepseek_chat(
            [{"role": "user", "content": prompt}],
            model_name=model_name,
            max_tokens=500,
            json_output=True,
        )
        data = json.loads(text)
        names = data.get("names") or []
        return [str(n).strip() for n in names if str(n).strip()][:6]
    except Exception as e:
        return [compact_api_error(e)]


def resolve_background_file(bg_file_path):
    if not bg_file_path or not bg_file_path.strip():
        return "", ""

    target = bg_file_path.strip()
    vault = os.path.realpath(VAULT_PATH)

    def read_note(candidate):
        path = os.path.realpath(candidate)
        if os.path.commonpath((vault, path)) != vault:
            return "", ""
        relative = os.path.relpath(path, vault)
        if any(part.startswith(".") for part in relative.split(os.sep)):
            return "", ""
        if os.path.splitext(path)[1].lower() not in {".md", ".markdown", ".txt"}:
            return "", ""
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                return f.read(), path
        return "", ""

    possible_paths = [os.path.join(vault, target), os.path.join(vault, target + ".md")]
    for path in possible_paths:
        result = read_note(path)
        if result[1]:
            return result

    if os.path.basename(target) == target:
        search_name = target if os.path.splitext(target)[1] else target + ".md"
        for root, directories, files in os.walk(vault):
            directories[:] = [name for name in directories if not name.startswith(".")]
            if search_name in files:
                result = read_note(os.path.join(root, search_name))
                if result[1]:
                    return result
    return "", ""


def list_history_files(limit=30):
    if not os.path.isdir(OUTPUT_DIR):
        return []
    items = []
    for name in os.listdir(OUTPUT_DIR):
        if not name.endswith(".md") or not name.startswith(f"{APP_NAME}_"):
            continue
        if any(token in name for token in ("开发记录", "议题储备库", "会议模板", "模板")):
            continue
        path = os.path.join(OUTPUT_DIR, name)
        if not os.path.isfile(path):
            continue
        stem = name[:-3].replace(f"{APP_NAME}_", "", 1)
        match = re.match(r"(.+)_\d{8}_\d{6}$", stem)
        title = match.group(1) if match else stem
        items.append(
            {
                "path": path,
                "title": title,
                "mtime": os.path.getmtime(path),
            }
        )
    items.sort(key=lambda item: item["mtime"], reverse=True)
    return items[:limit]


def resolve_history_file(history_path):
    if not history_path:
        return "", ""
    target = str(history_path).strip()
    allowed = {item["path"] for item in list_history_files(limit=200)}
    if target not in allowed:
        return "", ""
    try:
        with open(target, "r", encoding="utf-8") as f:
            content = f.read()
        if len(content) > 80000:
            content = content[-80000:] + "\n\n[历史讨论过长，仅保留末尾 80000 字符作为续聊上下文。]"
        return content, target
    except Exception:
        return "", ""


def parse_history_markdown(content, history_path=""):
    messages = []
    names = []
    topic = ""
    title_match = re.search(r"^#\s+圆桌：(.+)$", content, flags=re.M)
    if title_match:
        topic = title_match.group(1).strip()
    topic_match = re.search(r"\*\*讨论议题\*\*：(.+)", content)
    if topic_match:
        topic = topic_match.group(1).strip()

    blocks = re.split(r"\n(?=###\s+)", content)
    for block in blocks:
        head = re.match(r"###\s+(.+?)\n\n([\s\S]*)", block.strip())
        if not head:
            continue
        heading = head.group(1).strip()
        body = re.sub(r"\n---\s*$", "", head.group(2).strip())
        body = re.sub(r"\n##\s+概要知识卡[\s\S]*$", "", body).strip()
        if not body:
            continue
        quote_data = None
        quote_match = re.match(r">\s*引用【([^】]+)】：(.+?)\n\n([\s\S]*)", body, flags=re.S)
        if quote_match:
            quote_data = {"speaker": quote_match.group(1).strip(), "text": quote_match.group(2).strip()}
            body = quote_match.group(3).strip()
        if "用户插话" in heading:
            messages.append({"type": "user", "speaker": "用户", "text": body, "quote": quote_data, "avatar": "我", "color": "#5d8c42"})
            continue
        speaker = heading
        speaker = re.sub(r"^[🎙️\s]+", "", speaker).strip()
        speaker = strip_role_suffix(speaker)
        speaker = speaker or "嘉宾"
        if speaker not in names:
            names.append(speaker)
        persona = create_dynamic_persona(speaker)
        messages.append(
            {
                "type": "persona",
                "speaker": speaker,
                "role": persona["role"],
                "avatar": persona["avatar"],
                "avatar_url": lookup_avatar_url(speaker),
                "color": persona["color"],
                "text": body,
                "round": 0,
            }
        )

    return {
        "topic": topic,
        "custom_chars": "，".join(names),
        "messages": messages,
        "personas": [
            {
                "name": p["name"],
                "role": p["role"],
                "avatar": p.get("avatar", p["name"][:1]),
                "avatar_url": lookup_avatar_url(p["name"]),
                "color": p.get("color", "#7d6a55"),
                "intro": persona_intro(p, topic),
            }
            for p in get_active_personas("，".join(names))
        ],
        "filename": history_path,
    }


def load_history_payload(history_path):
    content, resolved = resolve_history_file(history_path)
    if not content:
        return {}
    return parse_history_markdown(content, resolved)


def normalize_uploaded_background(upload):
    if not upload or not isinstance(upload, dict):
        return "", [], ""

    name = str(upload.get("name") or "上传素材").strip()
    content = upload.get("content") or ""
    kind = upload.get("kind") or ""

    if kind == "text":
        text = str(content)
        if not text.strip():
            return "", [], ""
        notice = f"已将背景素材加入本次讨论：{name}"
        if len(text) > 120000:
            text = text[:120000] + "\n\n[背景素材过长，已保留前 120000 字符。]"
            notice += "（已保留前 120000 字符）"
        return f"\n【上传背景素材：{name}】\n{text}\n", [], notice

    if kind == "data_url":
        note = f"\n【上传背景素材：{name}】\nDeepSeek 当前接口仅支持文本消息，本二进制文件未加入讨论上下文。\n"
        return note, [], ""

    return "", [], ""


def compact_api_error(error):
    text = str(error)
    if "429" in text or "rate limit" in text.lower():
        return "[API 限流：DeepSeek 当前请求过多，请稍后重试。]"
    if "401" in text or "authentication" in text.lower() or "invalid api key" in text.lower():
        return "[API Key 无效：请检查 DEEPSEEK_API_KEY。]"
    if "402" in text or "insufficient balance" in text.lower():
        return "[API 余额不足：请检查 DeepSeek 账户余额。]"
    if "not found" in text.lower() and "model" in text.lower():
        return "[模型不可用：当前 DeepSeek 账户无法调用所选模型。]"
    return f"[API 调用错误: {text[:500]}]"


def call_persona(persona, topic, history, model_name=DEFAULT_MODEL, attachments=None, speech_length="medium"):
    try:
        name = persona["name"]
        length_rule = SPEECH_LENGTH_OPTIONS.get(speech_length, SPEECH_LENGTH_OPTIONS["medium"])
        prompt = (
            f"当前讨论的议题是：【{topic}】\n\n"
            f"以下是会议的上下文记录：\n{history}\n\n"
            f"现在请你作为【{name}】发表你的看法。请直接输出发言内容，不要包含额外的旁白说明。"
            "如果上下文中有【用户发言】或【用户插话】，必须优先回应或吸收其中的关切。"
            "表达方式要像微信群或飞书群里的真实发言：更口语、更有现场感，不要论文腔、报告腔。"
            "可以在正文里自然插入 0-2 个表情标记，只能从这个白名单选择：[思考] [挑眉] [笑哭] [墨镜] [震惊] [捂嘴] [搞怪] [微笑] [惊叫] [围观] [灵感]。"
            "不要连续堆表情，不要使用白名单以外的表情标记。"
            "保留角色的思想深度，但用更像真人发消息的语气说出来。"
            f"本次发言长度要求：{length_rule}"
        )
        return deepseek_chat(
            [
                {"role": "system", "content": persona["prompt"]},
                {"role": "user", "content": prompt},
            ],
            model_name=model_name,
            max_tokens=2400,
        )
    except Exception as e:
        return compact_api_error(e)


def create_output_file(topic, bg_path=""):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    dt_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_topic = safe_topic_name(topic)
    filename = f"{OUTPUT_DIR}/{APP_NAME}_{safe_topic}_{timestamp}.md"
    lines = [
        f"# 圆桌：{safe_topic}",
        "",
        f"**讨论议题**：{topic}",
        f"**会议时间**：{dt_str}",
    ]
    if bg_path:
        rel = bg_path.replace(VAULT_PATH + "/", "")
        lines.append(f"**背景素材**：[[{rel}]]")
    lines.extend(["", "---", ""])

    with open(filename, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return filename


def append_markdown(filename, text):
    with open(filename, "a", encoding="utf-8") as f:
        f.write(text)


def wrap_svg_text(text, max_chars=26, max_lines=2):
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    lines = []
    while clean and len(lines) < max_lines:
        lines.append(clean[:max_chars])
        clean = clean[max_chars:]
    return lines


def summarize_for_card(topic, context, model_name=DEFAULT_MODEL):
    try:
        prompt = (
            "请把以下时空圆桌讨论整理成一张概要知识卡。"
            "只输出 JSON：{\"title\":\"短标题\",\"subtitle\":\"一句话总结\",\"points\":[\"关键点1\",\"关键点2\",\"关键点3\",\"关键点4\"],\"question\":\"一个值得继续追问的问题\"}。"
            "不要输出 Markdown，不要解释。\n\n"
            f"议题：{topic}\n\n讨论记录：\n{context[-30000:]}"
        )
        text = deepseek_chat(
            [{"role": "user", "content": prompt}],
            model_name=model_name,
            max_tokens=1000,
            json_output=True,
        )
        data = json.loads(text)
        points = [str(p).strip() for p in data.get("points", []) if str(p).strip()][:4]
        if not points:
            raise ValueError("empty points")
        return {
            "title": str(data.get("title") or topic)[:32],
            "subtitle": str(data.get("subtitle") or "关键观点概要")[:60],
            "points": points,
            "question": str(data.get("question") or "下一步最值得追问的问题是什么？")[:80],
        }
    except Exception:
        snippets = re.findall(r"【[^】]+ 发言】：\n(.+?)(?=\n【|$)", context, flags=re.S)
        points = []
        for item in snippets[:4]:
            clean = re.sub(r"\s+", " ", item).strip()
            if clean:
                points.append(clean[:70])
        return {
            "title": safe_topic_name(topic),
            "subtitle": "讨论关键点概要",
            "points": points or ["本次讨论已完成，建议回看纪要提炼可行动结论。"],
            "question": "下一步最值得继续追问的问题是什么？",
        }


def create_knowledge_card_image(topic, context, filename, model_name=DEFAULT_MODEL):
    os.makedirs(CARD_DIR, exist_ok=True)
    summary = summarize_for_card(topic, context, model_name=model_name)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_topic = safe_topic_name(topic)
    card_path = f"{CARD_DIR}/{APP_NAME}知识卡_{safe_topic}_{stamp}.svg"
    w, h = 1280, 720
    title = html_escape(summary["title"])
    subtitle = html_escape(summary["subtitle"])
    question = html_escape(summary["question"])
    point_blocks = []
    y = 240
    for i, point in enumerate(summary["points"], 1):
        lines = wrap_svg_text(point, max_chars=31, max_lines=2)
        text_lines = "".join(
            f'<tspan x="190" dy="{0 if j == 0 else 34}">{html_escape(line)}</tspan>'
            for j, line in enumerate(lines)
        )
        point_blocks.append(
            f'<g><circle cx="134" cy="{y-8}" r="22" fill="#2f7f73"/><text x="134" y="{y}" text-anchor="middle" font-size="24" fill="#fff" font-weight="800">{i}</text>'
            f'<text x="190" y="{y}" font-size="28" fill="#22312d" font-weight="700">{text_lines}</text></g>'
        )
        y += 94
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">
<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#dcefe8"/><stop offset="0.48" stop-color="#f8f2e7"/><stop offset="1" stop-color="#d9e5f2"/></linearGradient>
  <filter id="shadow"><feDropShadow dx="0" dy="18" stdDeviation="22" flood-color="#31413c" flood-opacity=".18"/></filter>
</defs>
<rect width="1280" height="720" fill="url(#bg)"/>
<circle cx="1130" cy="112" r="190" fill="#ffffff" opacity=".22"/>
<circle cx="98" cy="630" r="240" fill="#2f7f73" opacity=".10"/>
<rect x="70" y="58" width="1140" height="604" rx="42" fill="#fffef8" opacity=".92" filter="url(#shadow)"/>
<text x="110" y="132" font-size="28" fill="#2f7f73" font-weight="900">时空圆桌 · 概要知识卡</text>
<text x="110" y="190" font-size="44" fill="#182622" font-weight="900">{title}</text>
<text x="112" y="232" font-size="24" fill="#66766f">{subtitle}</text>
{''.join(point_blocks)}
<rect x="110" y="590" width="1060" height="52" rx="18" fill="#edf5ef"/>
<text x="136" y="625" font-size="24" fill="#2f625b" font-weight="800">继续追问：{question}</text>
</svg>'''
    with open(card_path, "w", encoding="utf-8") as f:
        f.write(svg)
    rel = card_path.replace(VAULT_PATH + "/", "")
    append_markdown(filename, f"\n## 概要知识卡\n\n![[{rel}]]\n\n")
    return card_path


def run_spacetime_roundtable(topic, rounds=3, custom_chars=None, bg_context_content="", model_name=DEFAULT_MODEL):
    filename = create_output_file(topic)
    context = ""
    if bg_context_content:
        context += f"\n【背景素材】：\n{bg_context_content}\n"

    print(f"\n会议开始。正在将纪要实时写入: {filename}\n")
    print(f"讨论议题: {topic}\n")

    active_personas = get_active_personas(custom_chars)
    names = split_custom_chars(custom_chars)
    if names:
        print(f"嘉宾已入席: {', '.join(names)}")
    else:
        print("默认 C 级别合伙人团队已就位")

    for r in range(1, rounds + 1):
        separator = "=" * 20
        print(f"\n{separator} 第 {r} 回合 {separator}")
        append_markdown(filename, f"## 第 {r} 回合\n\n")

        for persona in active_personas:
            name = persona["name"]
            role = persona["role"]
            print(f"{name} 思考中...")
            reply = call_persona(persona, topic, context, model_name=model_name)

            speech = f"### 🎙️ {name} ({role})\n\n{reply}\n\n---\n\n"
            context += f"\n【{name} 发言】：\n{reply}\n"
            append_markdown(filename, speech)

            print(f"{name} 发言完毕。")
            time.sleep(3)

    create_knowledge_card_image(topic, context, filename, model_name=model_name)
    print(f"\n{APP_NAME}结束。纪要与概要知识卡已生成并保存至 Obsidian：\n{filename}")


class RoundtableSession:
    def __init__(self, topic, rounds, custom_chars, bg_path, policy, model_name, speech_length, bg_upload=None, history_path=""):
        self.id = str(uuid.uuid4())
        self.topic = topic.strip()
        self.rounds = max(1, int(rounds or 3))
        self.policy = policy if policy in {"immediate", "round_end", "manual"} else "immediate"
        self.speech_length = speech_length if speech_length in SPEECH_LENGTH_OPTIONS else "short"
        allowed_models = {value for value, _ in MODEL_OPTIONS}
        self.model_name = model_name if model_name in allowed_models else DEFAULT_MODEL
        self.personas = get_active_personas(custom_chars)
        self.bg_content, self.bg_resolved_path = resolve_background_file(bg_path)
        self.history_content, self.history_resolved_path = resolve_history_file(history_path)
        upload_context, self.attachments, upload_notice = normalize_uploaded_background(bg_upload)
        if upload_context:
            self.bg_content += upload_context
        self.filename = self.history_resolved_path or create_output_file(self.topic, self.bg_resolved_path)
        self.context = ""
        self.messages = []
        self.pending_user_messages = []
        self.round_index = 1
        self.persona_index = 0
        self.finished = False
        self.card_path = ""
        self.lock = threading.Lock()

        if self.bg_content:
            self.context += f"\n【背景素材】：\n{self.bg_content}\n"
        if self.history_content:
            self.context += f"\n【历史讨论记录，供本次继续讨论参考】：\n{self.history_content}\n"
        if self.history_resolved_path:
            append_markdown(self.filename, f"\n## 继续讨论（{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}）\n\n")
            self.add_system_message(f"历史讨论已恢复，后续内容将继续写入：{self.filename}")
        else:
            self.add_system_message(f"会议已开始，纪要写入：{self.filename}")
        if self.bg_resolved_path:
            self.add_system_message(f"已加载背景素材：{self.bg_resolved_path}")
        if upload_notice:
            self.add_system_message(upload_notice)
        if self.history_resolved_path:
            self.add_system_message(f"已接入历史讨论：{self.history_resolved_path}")

    def add_system_message(self, text):
        self.messages.append({"type": "system", "speaker": "系统", "text": text})

    def persona_payload(self):
        return [
            {
                "name": p["name"],
                "role": p["role"],
                "avatar": p.get("avatar", p["name"][:1]),
                "avatar_url": lookup_avatar_url(p["name"]),
                "color": p.get("color", "#7d6a55"),
                "intro": persona_intro(p, self.topic),
            }
            for p in self.personas
        ]

    def flush_pending_users(self):
        if not self.pending_user_messages:
            return
        append_markdown(self.filename, "### 🧑 用户插话（回合边界汇入）\n\n")
        for text in self.pending_user_messages:
            self.context += f"\n【用户发言】：\n{text}\n"
            append_markdown(self.filename, f"{text}\n\n")
        append_markdown(self.filename, "---\n\n")
        self.pending_user_messages = []

    def mention_indexes(self, text):
        hits = []
        for idx, persona in enumerate(self.personas):
            if "@" + persona["name"] in text:
                hits.append(idx)
        return hits

    def add_user_message(self, text, quote_data=None):
        with self.lock:
            clean = text.strip()
            if not clean:
                return
            quote_data = quote_data if isinstance(quote_data, dict) else None
            quoted_text = str((quote_data or {}).get("text") or "").strip()
            quoted_speaker = str((quote_data or {}).get("speaker") or "").strip()
            msg = {"type": "user", "speaker": "用户", "text": clean, "quote": quote_data}
            self.messages.append(msg)
            context_text = clean
            if quoted_text:
                context_text = f"用户引用了【{quoted_speaker or '前文'}】：{quoted_text}\n用户回应：{clean}"
            mention_hits = self.mention_indexes(clean)
            if self.policy == "round_end":
                self.pending_user_messages.append(context_text)
                self.add_system_message("用户发言已排队，将在本回合结束后汇入上下文。")
                return
            self.context += f"\n【用户发言】：\n{context_text}\n"
            quote_block = f"> 引用【{quoted_speaker or '前文'}】：{quoted_text}\n\n" if quoted_text else ""
            append_markdown(self.filename, f"### 🧑 用户插话\n\n{quote_block}{clean}\n\n---\n\n")
            if mention_hits:
                self.persona_index = mention_hits[0]

    def finish_meeting(self):
        self.finished = True
        if not self.card_path:
            self.add_system_message("正在生成概要知识卡...")
            self.card_path = create_knowledge_card_image(
                self.topic,
                self.context,
                self.filename,
                model_name=self.model_name,
            )
            self.add_system_message(f"概要知识卡已生成：{self.card_path}")
        else:
            self.add_system_message("会议已结束。")

    def next_turn(self):
        with self.lock:
            if self.finished:
                return {"finished": True, "message": "会议已结束。"}

            if self.persona_index == 0:
                if self.round_index > self.rounds:
                    self.flush_pending_users()
                    self.finish_meeting()
                    return {"finished": True, "message": "会议已结束。"}
                self.flush_pending_users()
                append_markdown(self.filename, f"## 第 {self.round_index} 回合\n\n")
                self.add_system_message(f"第 {self.round_index} 回合开始。")

            persona = self.personas[self.persona_index]
            reply = call_persona(
                persona,
                self.topic,
                self.context,
                model_name=self.model_name,
                attachments=self.attachments,
                speech_length=self.speech_length,
            )
            msg = {
                "type": "persona",
                "speaker": persona["name"],
                "role": persona["role"],
                "avatar": persona.get("avatar", persona["name"][:1]),
                "avatar_url": lookup_avatar_url(persona["name"]),
                "color": persona.get("color", "#7d6a55"),
                "text": reply,
                "round": self.round_index,
            }
            self.messages.append(msg)
            self.context += f"\n【{persona['name']} 发言】：\n{reply}\n"
            append_markdown(self.filename, f"### 🎙️ {persona['name']} ({persona['role']})\n\n{reply}\n\n---\n\n")

            self.persona_index += 1
            if self.persona_index >= len(self.personas):
                self.persona_index = 0
                self.round_index += 1

            if self.round_index > self.rounds and self.persona_index == 0:
                self.flush_pending_users()
                self.finish_meeting()

            return {"finished": self.finished, "message": msg, "card_path": self.card_path}


SESSIONS = {}


WEB_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
	<title>时空圆桌</title>
<style>
:root{--bg:#edf2ed;--panel:#fbfaf4;--ink:#1f2a2a;--muted:#70807b;--line:#d8dfd7;--accent:#2f7f73;--me:#d7f3c5;--ui-font:"Songti SC","Noto Serif CJK SC",serif;--chat-font:"Microsoft YaHei","微软雅黑","PingFang SC",sans-serif;--display-font:"LXGW WenKai Screen","Songti SC","Noto Serif CJK SC","PingFang SC","Microsoft YaHei",serif;--page-bg:radial-gradient(circle at 15% 0,#d9efe9,transparent 36%),linear-gradient(135deg,#eef4ef,#e8eee5 46%,#f7f1e7);--panel-glass:rgba(251,250,244,.82);--topbar-bg:rgba(251,250,244,.55);--composer-bg:rgba(251,250,244,.96);--field-bg:#fffef9;--section-1:linear-gradient(135deg,rgba(255,254,249,.70),rgba(237,245,239,.58));--section-2:linear-gradient(135deg,rgba(255,252,244,.74),rgba(246,239,224,.55));--section-3:linear-gradient(135deg,rgba(246,251,249,.76),rgba(226,239,235,.58));--btn-bg:linear-gradient(135deg,#1f4b46,#2f7f73);--btn-hover:linear-gradient(135deg,#183b37,#286e64);--btn-shadow:rgba(31,75,70,.18);--btn-shadow-strong:rgba(31,75,70,.22);--secondary-bg:#fffef9;--secondary-ink:#2f625b;--accent-soft:rgba(47,127,115,.10);--accent-border:#b9d5cd;--focus-shadow:rgba(47,127,115,.13);--hover-border:#8bbdb3;--soft-shadow:rgba(75,88,74,.08);--card-shadow:rgba(75,88,74,.06);--label-ink:#51625d;--person-ink:#45544f;--meta-ink:#40514c;--tip-border:#c7d4cd;--quote-bg:rgba(232,238,231,.7);--quote-ink:#52635f;--system-bg:rgba(255,254,249,.68);--system-border:#c7d4cd;--subtle-border:rgba(216,223,215,.75);--disabled-opacity:.55}
body[data-theme="zen-clean"]{--ink:#24231f;--muted:#68645c;--line:#d8d3c8;--accent:#3a3934;--me:#e8e1d3;--page-bg:radial-gradient(circle at 18% 5%,rgba(255,254,249,.90),transparent 34%),radial-gradient(circle at 82% 92%,rgba(216,211,200,.34),transparent 32%),linear-gradient(135deg,#f7f5ef 0%,#fcfbf7 48%,#f0eee7 100%);--panel-glass:#fcfbf7;--topbar-bg:rgba(252,251,247,.92);--composer-bg:rgba(252,251,247,.98);--field-bg:#fcfbf7;--section-1:linear-gradient(135deg,rgba(252,251,247,.96),rgba(240,238,231,.70));--section-2:linear-gradient(135deg,rgba(250,249,245,.95),rgba(232,225,211,.58));--section-3:linear-gradient(135deg,rgba(252,251,247,.96),rgba(238,235,228,.72));--btn-bg:linear-gradient(135deg,#2f2e2a,#45423a);--btn-hover:linear-gradient(135deg,#1f1e1b,#34322d);--btn-shadow:rgba(36,35,31,.10);--btn-shadow-strong:rgba(36,35,31,.16);--secondary-bg:#fcfbf7;--secondary-ink:#3a3934;--accent-soft:rgba(184,170,145,.18);--accent-border:#d8d3c8;--focus-shadow:rgba(184,170,145,.22);--hover-border:#b8aa91;--soft-shadow:rgba(36,35,31,.045);--card-shadow:rgba(36,35,31,.035);--label-ink:#68645c;--person-ink:#3a3934;--meta-ink:#3a3934;--tip-border:#d8d3c8;--quote-bg:rgba(232,225,211,.42);--quote-ink:#68645c;--system-bg:rgba(252,251,247,.72);--system-border:#d8d3c8;--subtle-border:#e7e2d8;--disabled-opacity:.48}
body[data-theme="paper"]{--ink:#2d261b;--muted:#7c6c58;--line:#d8c5a6;--accent:#8b6230;--me:#ead9b9;--page-bg:radial-gradient(circle at 12% 0,#efe0c1,transparent 34%),linear-gradient(135deg,#efe4cf,#e5d0ad 52%,#f7edda);--panel-glass:rgba(246,235,214,.86);--topbar-bg:rgba(246,235,214,.62);--composer-bg:rgba(246,235,214,.96);--field-bg:#fff8e9;--section-1:linear-gradient(135deg,rgba(255,248,233,.78),rgba(232,212,176,.58));--section-2:linear-gradient(135deg,rgba(250,239,217,.80),rgba(214,185,139,.50));--section-3:linear-gradient(135deg,rgba(255,246,226,.78),rgba(225,202,164,.56))}
body[data-theme="blue"]{--ink:#182833;--muted:#657985;--line:#c9d8dd;--accent:#376f7c;--me:#cfe6ee;--page-bg:radial-gradient(circle at 18% 0,#d9edf1,transparent 36%),linear-gradient(135deg,#edf6f4,#e4edf0 48%,#f8f3e8);--panel-glass:rgba(248,250,244,.84);--topbar-bg:rgba(248,250,244,.60);--composer-bg:rgba(248,250,244,.96);--field-bg:#fffef8;--section-1:linear-gradient(135deg,rgba(255,254,248,.78),rgba(225,239,239,.60));--section-2:linear-gradient(135deg,rgba(248,252,251,.76),rgba(232,239,226,.58));--section-3:linear-gradient(135deg,rgba(242,249,250,.80),rgba(220,235,240,.58))}
	*{box-sizing:border-box}html,body{height:100%;overflow:hidden}body{margin:0;background:var(--page-bg);color:var(--ink);font:14.4px/1.42 var(--ui-font)}
			.app{height:100vh;height:100dvh;display:grid;grid-template-columns:315px minmax(0,1fr) 285px;overflow:hidden}
			aside,.sidecar{min-height:0;overflow:auto;padding:18px 22px;background:var(--panel-glass);backdrop-filter:blur(10px)}
			aside{border-right:1px solid var(--line)}.sidecar{border-left:1px solid var(--line)}
            main{min-height:0;min-width:0;overflow:hidden;display:grid;grid-template-rows:auto minmax(0,1fr) auto}
	.brand{margin:-8px 0 10px}.brand-logo{display:block;width:min(100%,286px);height:auto;border-radius:10px;filter:drop-shadow(0 10px 18px var(--soft-shadow))}.sub{margin:0 0 14px;color:var(--muted);font-size:13px}
	label{display:block;margin:11px 0 6px;color:var(--label-ink);font-weight:700;font-size:13px}
	input,textarea,select{width:100%;border:1px solid var(--line);border-radius:14px;background:var(--field-bg);color:var(--ink);padding:8px 10px;font:14px/1.4 var(--ui-font);outline:none}
	textarea{min-height:72px;resize:vertical}#topic,#chars{height:78px;min-height:78px}input:focus,textarea:focus,select:focus{border-color:var(--hover-border);box-shadow:0 0 0 3px var(--focus-shadow)}
#topic,#chars,#userText,.bubble{font-family:var(--chat-font)}
	.row{display:grid;grid-template-columns:1fr 1fr;gap:9px}.btn{border:0;border-radius:999px;background:var(--btn-bg);color:white;padding:10px 15px;font-weight:900;font-family:var(--display-font);cursor:pointer;box-shadow:0 10px 24px var(--btn-shadow);transition:transform .16s ease,box-shadow .16s ease,filter .16s ease,background .16s ease}.btn:hover:not(:disabled){transform:translateY(-1px);background:var(--btn-hover);box-shadow:0 14px 28px var(--btn-shadow-strong);filter:saturate(1.02)}.btn.secondary{background:var(--secondary-bg);color:var(--secondary-ink);border:1px solid var(--accent-border);box-shadow:0 8px 18px var(--soft-shadow)}.btn:disabled{opacity:var(--disabled-opacity);cursor:not-allowed}
            .actions{display:grid;gap:10px;margin-top:12px}.status{margin-top:10px;color:var(--muted);font-size:12px;line-height:1.35;word-break:break-all}.people-title{margin:18px 0 9px;padding-top:13px;border-top:1px solid var(--subtle-border);color:var(--secondary-ink);font-family:var(--display-font);font-size:13px;font-weight:900;letter-spacing:.10em}.people{display:grid;gap:10px;margin-top:8px}.person{position:relative;display:grid;grid-template-columns:42px 1fr;align-items:center;gap:10px;border:1px solid var(--line);border-radius:16px;background:var(--field-bg);padding:8px 10px;color:var(--person-ink);font-size:15px;font-weight:900;cursor:pointer;box-shadow:0 8px 18px var(--card-shadow)}.person:hover{border-color:var(--hover-border);transform:translateY(-1px)}.floating-tip{position:fixed;z-index:9999;max-width:310px;border:1px solid var(--tip-border);border-radius:14px;background:var(--field-bg);padding:10px 12px;color:var(--person-ink);font-size:13px;line-height:1.45;font-weight:600;box-shadow:0 14px 34px var(--btn-shadow-strong);pointer-events:none}.avatar{display:grid;place-items:center;width:40px;height:40px;border-radius:50%;color:white;font-weight:900;background-size:cover;background-position:center}.inline-action{float:right;border:1px solid var(--accent-border);border-radius:999px;background:var(--accent-soft);color:var(--secondary-ink);font-weight:900;cursor:pointer;padding:3px 9px;font-size:12px;box-shadow:0 4px 12px var(--accent-soft)}.inline-action:hover{background:var(--accent-soft)}.panel-title{margin:4px 0 13px;font-size:20px;line-height:1.15;color:var(--secondary-ink);font-family:var(--display-font);font-weight:900}.control-section{margin:0 0 13px;padding:13px;border:1px solid var(--subtle-border);border-radius:16px;background:var(--section-1);box-shadow:0 8px 20px var(--card-shadow)}.control-section:nth-of-type(2){background:var(--section-2)}.control-section:nth-of-type(3){background:var(--section-3)}.section-title{display:inline-flex;align-items:center;gap:6px;margin:0 0 9px;padding:3px 9px;border-radius:999px;background:var(--accent-soft);color:var(--secondary-ink);font-family:var(--display-font);font-size:12px;font-weight:900;letter-spacing:.08em}.side-note{margin:9px 0 0;color:var(--muted);font-size:12px;line-height:1.42}.file-input{display:none}.file-picker{display:flex;flex-wrap:wrap;gap:9px;align-items:center}.file-selection{overflow-wrap:anywhere}.file-selection[data-state]:not([data-state="empty"]){padding:8px 10px;border:1px solid var(--line);border-radius:12px;background:var(--field-bg)}.file-selection[data-state="ready"]{border-color:var(--accent-border)}.file-name{color:var(--secondary-ink);font-weight:800}.file-selection[data-state="error"]{color:var(--ink)}.file-btn{border:1px solid var(--accent-border);border-radius:13px;background:var(--field-bg);color:var(--secondary-ink);padding:6px 10px;font:12px/1.35 var(--ui-font);font-weight:800;cursor:pointer;box-shadow:0 8px 18px var(--soft-shadow)}.file-btn:disabled{opacity:var(--disabled-opacity);cursor:not-allowed}
		.topbar{padding:25px 24px 11px;border-bottom:1px solid var(--subtle-border);background:var(--topbar-bg);backdrop-filter:blur(8px)}.topic{margin:0;font-family:var(--display-font);font-size:25px;line-height:1.14;font-weight:900}.hint{margin-top:5px;color:var(--muted);font-size:12px}
			.chat{min-height:0;overflow:auto;padding:18px 24px 18px;display:flex;flex-direction:column;gap:12px}.msg{display:grid;grid-template-columns:50px minmax(0,760px);gap:12px;align-items:start}.msg .avatar{width:44px;height:44px;font-size:17px}.msg.user{grid-template-columns:minmax(0,760px) 50px;justify-content:end}.msg.user .bubble{background:var(--me);border-color:var(--accent-border)}.msg.user .meta{text-align:right}.bubble{position:relative;border:1px solid var(--line);border-radius:17px;background:var(--field-bg);padding:12px 14px;white-space:pre-wrap;box-shadow:0 8px 22px var(--soft-shadow);font:15px/1.52 var(--chat-font)}.meta{margin:0 0 5px;color:var(--meta-ink);font-weight:900;font-size:15px}.inline-emoji{width:1.25em;height:1.25em;vertical-align:-.25em;margin:0 .06em;object-fit:contain}.quote-btn{position:absolute;right:10px;bottom:7px;border:0;background:transparent;color:var(--muted);font-size:12px;font-weight:800;cursor:pointer}.quoted{border-left:3px solid var(--accent-border);margin:0 0 8px;padding:6px 8px;border-radius:8px;background:var(--quote-bg);color:var(--quote-ink);font-size:13px;white-space:pre-wrap}.system{align-self:center;max-width:760px;border:1px dashed var(--system-border);border-radius:999px;padding:6px 12px;color:var(--muted);background:var(--system-bg);font-family:var(--display-font);font-size:12px}
			.composer{border-top:1px solid var(--line);padding:10px 24px 12px;background:var(--composer-bg);backdrop-filter:blur(12px);display:grid;grid-template-columns:minmax(0,1fr) auto auto auto auto;gap:10px;align-items:end;box-shadow:0 -10px 28px var(--soft-shadow)}.composer .btn{min-width:74px;padding:8px 12px;font-size:12px;line-height:1.2;box-shadow:0 7px 16px var(--btn-shadow)}.composer textarea{min-height:44px;max-height:76px}.composer-main{min-width:0}.quote-preview{display:none;margin-bottom:6px;border-left:3px solid var(--accent);border-radius:8px;background:var(--accent-soft);color:var(--quote-ink);padding:6px 32px 6px 9px;font-size:13px;position:relative;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.quote-preview button{position:absolute;right:6px;top:4px;border:0;background:transparent;cursor:pointer;color:var(--muted);font-weight:900}.mention-bar{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:6px}.mention-chip{border:1px solid var(--accent-border);border-radius:999px;background:var(--field-bg);color:var(--secondary-ink);padding:3px 8px;font-size:12px;font-weight:800;cursor:pointer}.typing{opacity:.72;animation:pulse 1.4s infinite}::-webkit-scrollbar{width:10px;height:10px}::-webkit-scrollbar-thumb{background:var(--accent-border);border:3px solid transparent;border-radius:999px;background-clip:content-box}::-webkit-scrollbar-track{background:transparent}body[data-theme="zen-clean"] aside,body[data-theme="zen-clean"] .sidecar{backdrop-filter:none}body[data-theme="zen-clean"] .brand-logo{filter:drop-shadow(0 8px 14px rgba(36,35,31,.055));opacity:.96}body[data-theme="zen-clean"] input,body[data-theme="zen-clean"] textarea,body[data-theme="zen-clean"] select{border-radius:12px}body[data-theme="zen-clean"] .bubble,body[data-theme="zen-clean"] .person,body[data-theme="zen-clean"] .control-section{border-radius:14px}body[data-theme="zen-clean"] .topbar{box-shadow:inset 0 -1px 0 rgba(255,255,255,.55)}@keyframes pulse{50%{opacity:.38}}
			@media(max-width:1100px){.app{grid-template-columns:285px minmax(0,1fr) 250px}}
			@media(max-width:860px){html,body{overflow:auto}.app{height:auto;min-height:100dvh;grid-template-columns:1fr;overflow:visible}aside,.sidecar{max-height:none;border:0;border-bottom:1px solid var(--line)}main{min-height:70vh;padding-bottom:0}.chat{height:auto;min-height:42vh}.composer{position:sticky;left:auto;right:auto;bottom:0;grid-template-columns:1fr}.row{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="app">
<aside>
<div class="brand"><h1>__ROUNDTABLE_BRAND__</h1></div>
<p class="sub">浏览器群聊界面，本地运行，纪要实时写入 Obsidian。</p>
<label>议题</label><textarea id="topic">当我们在说本质的时候，我们在说什么？到底说到什么程度才是达到了本质？标准是什么？</textarea>
<label>角色 <button id="recommend" class="inline-action" type="button" title="根据议题推荐嘉宾">✦ 推荐</button></label><textarea id="chars" placeholder="留空=研究员、工程师、观察员；也可填：庄子，荣格，马斯克"></textarea>
<div class="people-title">嘉宾名单</div>
<div id="people" class="people"></div><div id="status" class="status">尚未开始。</div>
</aside>
<main>
<div class="topbar"><p id="topicTitle" class="topic">等待开会</p><div class="hint">用户发言会写入上下文；“随时插入”对下一位发言立即生效。</div></div>
<div id="chat" class="chat"></div>
<div class="composer"><div class="composer-main"><div id="mentionBar" class="mention-bar"></div><div id="quotePreview" class="quote-preview"></div><textarea id="userText" placeholder="作为用户插话；可 @嘉宾，按 Ctrl/⌘ + Enter 发送"></textarea></div><button id="start" class="btn">开始会议</button><button id="next" class="btn secondary" disabled>下一位</button><button id="send" class="btn secondary" disabled>发送插话</button><button id="auto" class="btn" disabled>自动继续</button></div>
</main>
<section class="sidecar">
<div class="panel-title">控制台</div>
<div class="control-section">
<div class="section-title">会议设置</div>
<label>主题</label><select id="theme"><option value="green" selected>松庭绿意</option><option value="zen-clean">禅意清爽</option><option value="paper">牛皮纸史感</option><option value="blue">晨雾蓝灰</option></select>
<label>模型</label><select id="model">__ROUNDTABLE_MODEL_OPTIONS__</select>
<div class="row"><div><label>回合数</label><input id="rounds" type="number" min="1" value="3"></div><div><label>插话规则</label><select id="policy"><option value="immediate">随时插入</option><option value="round_end">回合结束汇入</option><option value="manual">手动主持</option></select></div></div>
<label>发言长度</label><select id="speechLength"><option value="short" selected>短（120-220字）</option><option value="medium">中（300-500字）</option><option value="long">长（700-1000字）</option></select>
</div>
<div class="control-section">
<div class="section-title">背景素材</div>
<label for="filePick">上传背景素材</label>
<div class="file-picker">
  <button id="filePick" class="file-btn" type="button" aria-describedby="fileStatus">选择文件</button>
  <button id="fileClear" class="file-btn" type="button" hidden>移除文件</button>
  <input id="bgFile" class="file-input" type="file" accept="text/*,.md,.txt,.csv,.json">
</div>
<div id="fileSelection" class="side-note file-selection" data-state="empty" role="status" aria-atomic="true">
  <div id="fileName" class="file-name" hidden></div>
  <div id="fileStatus">支持 Markdown（.md）和其他文本文件。</div>
</div>
<label for="bg">手动填写素材路径（可选）</label><input id="bg" placeholder="知识库内的相对路径、绝对路径或文件名">
</div>
<div class="control-section">
<div class="section-title">历史讨论</div>
<label>选择历史记录</label><select id="history"><option value="">不接入历史讨论</option></select>
<p class="side-note">选中后会 100% 恢复历史聊天，并把后续讨论继续写回原 MD。</p>
</div>
</section>
</div>
<script>
let sid=null,busy=false,auto=false,policy="immediate",personas=[],quote=null,bgUpload=null,floatingTip=null;
const $=id=>document.getElementById(id);
const chat=$("chat");
const fileSelection=$("fileSelection");
let fileReadId=0,starting=false;
function setStatus(t){$("status").textContent=t}
function avatarStyle(m){const zen=document.body.dataset.theme==="zen-clean";const fallback=zen?"#6f6a5e":"#6b8f86";const color=zen&&!m.avatar_url?"#6f6a5e":(m.color||fallback);return m.avatar_url?`background-image:url('${m.avatar_url}');background-color:${color}`:`background:${color}`}
const EMOJIS={思考:"thinking.png",挑眉:"raised_eyebrow.png",笑哭:"tears_of_joy.png",墨镜:"sunglasses.png",震惊:"exploding_head.png",捂嘴:"hand_over_mouth.png",搞怪:"zany.png",微笑:"slight_smile.png",惊叫:"screaming.png",围观:"eyes.png",灵感:"light_bulb.png"};
function appendTextWithEmoji(parent,text){
 const re=/\[(思考|挑眉|笑哭|墨镜|震惊|捂嘴|搞怪|微笑|惊叫|围观|灵感)\]/g;let last=0,match;
 while((match=re.exec(text||""))){if(match.index>last)parent.appendChild(document.createTextNode(text.slice(last,match.index)));const img=document.createElement("img");img.className="inline-emoji";img.src="/assets/stickers/"+EMOJIS[match[1]];img.alt=match[1];img.title=match[1];parent.appendChild(img);last=re.lastIndex}
 if(last<(text||"").length)parent.appendChild(document.createTextNode((text||"").slice(last)));
}
function addSystem(t){const el=document.createElement("div");el.className="system";el.textContent=t;chat.appendChild(el);chat.scrollTop=chat.scrollHeight}
function setQuote(q){quote=q;const box=$("quotePreview");box.innerHTML="";box.style.display=q?"block":"none";if(!q)return;box.appendChild(document.createTextNode(`引用 ${q.speaker||"前文"}：${(q.text||"").slice(0,120)}`));const btn=document.createElement("button");btn.type="button";btn.title="取消引用";btn.textContent="×";btn.onclick=()=>setQuote(null);box.appendChild(btn)}
function hidePersonTip(){if(floatingTip){floatingTip.remove();floatingTip=null}}
function showPersonTip(anchor,text){
 hidePersonTip();
 floatingTip=document.createElement("div");floatingTip.className="floating-tip";floatingTip.textContent=text;document.body.appendChild(floatingTip);
 const r=anchor.getBoundingClientRect();const tip=floatingTip.getBoundingClientRect();
 let left=r.right+12;let top=r.top+Math.min(10,Math.max(0,(r.height-tip.height)/2));
 if(left+tip.width>window.innerWidth-10)left=Math.max(10,r.left-tip.width-12);
 if(top+tip.height>window.innerHeight-10)top=Math.max(10,window.innerHeight-tip.height-10);
 floatingTip.style.left=left+"px";floatingTip.style.top=top+"px";
}
function addMsg(m){
 if(m.type==="system"){addSystem(m.text);return}
 const wrap=document.createElement("div");wrap.className="msg "+(m.type==="user"?"user":"persona");
 const av=document.createElement("div");av.className="avatar";av.textContent=m.avatar_url?"":(m.avatar||"我");av.setAttribute("style",avatarStyle(m));
 const body=document.createElement("div");const meta=document.createElement("div");meta.className="meta";meta.textContent=m.speaker||"";
 const b=document.createElement("div");b.className="bubble";b.dataset.speaker=m.speaker||"";b.dataset.text=m.text||"";
 if(m.quote&&m.quote.text){const q=document.createElement("div");q.className="quoted";q.textContent=`引用 ${m.quote.speaker||"前文"}：${m.quote.text}`;b.appendChild(q)}
 const text=document.createElement("span");appendTextWithEmoji(text,m.text||"");b.appendChild(text);
 const qb=document.createElement("button");qb.className="quote-btn";qb.type="button";qb.textContent="引用";qb.onmousedown=e=>e.preventDefault();qb.onclick=()=>{const sel=String(window.getSelection&&window.getSelection()||"").trim();setQuote({speaker:m.speaker||"",text:sel||m.text||""});$("userText").focus()};b.appendChild(qb);
 body.appendChild(meta);body.appendChild(b);
 if(m.type==="user"){wrap.appendChild(body);wrap.appendChild(av)}else{wrap.appendChild(av);wrap.appendChild(body)}
 chat.appendChild(wrap);chat.scrollTop=chat.scrollHeight;
}
function renderPeople(list){
 personas=list||[];$("people").innerHTML="";$("mentionBar").innerHTML="";
 personas.forEach(p=>{const el=document.createElement("div");el.className="person";const av=document.createElement("span");av.className="avatar";av.setAttribute("style",avatarStyle(p));av.textContent=p.avatar_url?"":p.avatar;const nm=document.createElement("span");nm.textContent=p.name;const intro=p.intro||`${p.name}将从自己的代表性视角参与本次讨论。`;el.appendChild(av);el.appendChild(nm);el.onmouseenter=()=>showPersonTip(el,intro);el.onmouseleave=hidePersonTip;el.onclick=()=>insertAtCursor("@"+p.name+" ");$("people").appendChild(el);
 const chip=document.createElement("button");chip.className="mention-chip";chip.type="button";chip.textContent="@"+p.name;chip.onclick=()=>insertAtCursor("@"+p.name+" ");$("mentionBar").appendChild(chip)});
}
function insertAtCursor(text){const el=$("userText");const s=el.selectionStart??el.value.length;const e=el.selectionEnd??el.value.length;el.value=el.value.slice(0,s)+text+el.value.slice(e);el.selectionStart=el.selectionEnd=s+text.length;el.focus()}
async function post(path,data){const r=await fetch(path,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(data||{})});if(!r.ok)throw new Error(await r.text());return r.json()}
function updateStartButton(){
 const state=fileSelection.dataset.state;
 $("start").disabled=starting||state==="reading"||state==="error";
}
function showBackgroundFile(state,name,message){
 fileSelection.dataset.state=state;
 $("fileName").hidden=!name;
 $("fileName").textContent=name;
 $("fileStatus").textContent=message;
 $("filePick").textContent=name?"更换文件":"选择文件";
 $("fileClear").hidden=!name;
 if(state==="error") $("bgFile").value="";
 updateStartButton();
}
async function loadBackgroundFile(){
 const file=$("bgFile").files[0];
 const readId=++fileReadId;
 bgUpload=null;
 if(!file){
  showBackgroundFile("empty","","支持 Markdown（.md）和其他文本文件。");
  return;
 }
 showBackgroundFile("reading",file.name,"正在读取文件…");
 if(!file.type.startsWith("text/")&&!/\.(md|txt|csv|json)$/i.test(file.name)){
  showBackgroundFile("error",file.name,"请选择 Markdown（.md）或其他文本文件。");
  return;
 }
 let content;
 try{
  content=await file.text();
 }catch(e){
  if(readId===fileReadId) showBackgroundFile("error",file.name,"读取失败。请确认文件已下载到本机，再重新选择。");
  return;
 }
 if(readId!==fileReadId) return;
 if(!content.trim()){
  showBackgroundFile("error",file.name,"文件没有正文，请更换文件。");
  return;
 }
 bgUpload={name:file.name,kind:"text",content};
 showBackgroundFile("ready",file.name,"已读取，开始会议后会加入讨论。");
}
async function loadHistory(){
 try{const data=await post("/api/history",{});const sel=$("history");(data.items||[]).forEach(item=>{const opt=document.createElement("option");opt.value=item.path;opt.textContent=item.title;sel.appendChild(opt)})}catch(e){setStatus("历史记录加载失败："+e.message)}
}
function applyTheme(){const value=$("theme").value||"green";document.body.dataset.theme=value==="green"?"":value;if(value==="zen-clean"){document.querySelectorAll(".avatar").forEach(el=>{if(!el.style.backgroundImage)el.style.background="#6f6a5e";else el.style.backgroundColor="#6f6a5e"})}try{localStorage.setItem("roundtable_theme",value)}catch(e){}}
async function restoreHistory(){
 const path=$("history").value;if(!path){sid=null;chat.innerHTML="";renderPeople([]);$("topicTitle").textContent="等待开会";$("send").disabled=true;$("next").disabled=true;$("auto").disabled=true;setStatus("未接入历史讨论。");return}
 setStatus("正在恢复历史讨论...");chat.innerHTML="";
 try{const data=await post("/api/history_load",{path});$("topic").value=data.topic||$("topic").value;$("topicTitle").textContent=data.topic||"历史讨论";if(data.custom_chars)$("chars").value=data.custom_chars;renderPeople(data.personas||[]);(data.messages||[]).forEach(addMsg);setStatus("历史讨论已恢复；点击“开始会议”会继续写回原 MD。")}catch(e){setStatus("历史讨论恢复失败："+e.message)}
}
async function start(){
 if($("start").disabled) return;
 busy=true;
 starting=true;
 $("filePick").disabled=true;
 $("fileClear").disabled=true;
 updateStartButton();
 setStatus("正在创建会议...");
 let data;
 try{
  data=await post("/api/start",{topic:$("topic").value,custom_chars:$("chars").value,rounds:$("rounds").value,bg_path:$("bg").value,policy:$("policy").value,model_name:$("model").value,speech_length:$("speechLength").value,bg_upload:bgUpload,history_path:$("history").value});
 }catch(e){
  setStatus("会议创建失败："+e.message);
  return;
 }finally{
  busy=false;
  starting=false;
  $("filePick").disabled=false;
  $("fileClear").disabled=false;
  updateStartButton();
 }
 chat.innerHTML="";
 setQuote(null);
 sid=data.session_id;policy=data.policy;$("topicTitle").textContent=$("topic").value;$("send").disabled=false;$("next").disabled=false;$("auto").disabled=false;$("start").textContent="重新开会";
 renderPeople(data.personas);data.messages.forEach(addMsg);setStatus("会议已创建："+data.filename);
 if(policy!=="manual") nextTurn();
}
async function nextTurn(){
 if(!sid||busy)return;busy=true;$("next").disabled=true;const thinking=document.createElement("div");thinking.className="system typing";thinking.textContent="下一位思考中...";chat.appendChild(thinking);chat.scrollTop=chat.scrollHeight;
 try{const data=await post("/api/next",{session_id:sid});thinking.remove();if(data.message&&typeof data.message==="object")addMsg(data.message);if(data.finished){auto=false;$("auto").textContent="自动继续";setStatus("会议结束："+data.filename);$("next").disabled=true}else{setStatus("已写入："+data.filename);$("next").disabled=false;if(auto)setTimeout(nextTurn,450)}}catch(e){thinking.textContent="出错："+e.message;$("next").disabled=false}finally{busy=false}
}
async function sendUser(){
 const text=$("userText").value.trim();if(!sid||!text)return;$("userText").value="";const q=quote;setQuote(null);addMsg({type:"user",speaker:"用户",text,quote:q,avatar:"我",color:"#6f6a5e"});
 const data=await post("/api/user",{session_id:sid,text,quote:q});if(data.notice)addSystem(data.notice);setStatus("用户发言已处理。");
}
async function recommendRoles(){
 const topic=$("topic").value.trim();if(!topic){setStatus("先填写议题，再推荐角色。");return}
 $("recommend").disabled=true;setStatus("正在推荐角色...");
 try{const data=await post("/api/recommend_roles",{topic,model_name:$("model").value});const names=(data.names||[]).filter(n=>!String(n).startsWith("[API"));if(names.length){$("chars").value=names.join("，");setStatus("已填入推荐角色，可继续手动修改。")}else{setStatus((data.names||[])[0]||"未能推荐角色。")}}catch(e){setStatus("推荐失败："+e.message)}finally{$("recommend").disabled=false}
}
$("start").onclick=start;$("next").onclick=nextTurn;$("send").onclick=sendUser;$("recommend").onclick=recommendRoles;$("auto").onclick=()=>{auto=!auto;$("auto").textContent=auto?"暂停自动":"自动继续";if(auto)nextTurn()};
$("filePick").onclick=()=>$("bgFile").click();
$("bgFile").onchange=loadBackgroundFile;
$("fileClear").onclick=()=>{
 $("bgFile").value="";
 loadBackgroundFile();
 $("filePick").focus();
};
$("history").onchange=restoreHistory;
$("theme").onchange=applyTheme;try{let saved=localStorage.getItem("roundtable_theme");if(saved==="zen")saved="green";if(saved==="wabi")saved="zen-clean";if(saved&&$("theme").querySelector(`option[value="${saved}"]`))$("theme").value=saved}catch(e){}applyTheme();
$("userText").addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key==="Enter")sendUser()});
loadHistory();
</script>
</body>
</html>""".replace(
    "__ROUNDTABLE_MODEL_OPTIONS__",
    "".join(f'<option value="{html_escape(model)}">{html_escape(label)}</option>' for model, label in MODEL_OPTIONS),
).replace("__ROUNDTABLE_BRAND__", (
    '<img class="brand-logo" src="/assets/roundtable-logo.png" alt="时空圆桌">'
    if os.path.isfile(LOGO_PATH) else APP_NAME
))


class RoundtableHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def send_json(self, data, status=200):
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        return json.loads(raw or "{}")

    def valid_request(self):
        hosts = (f"{WEB_HOST}:{WEB_PORT}", f"localhost:{WEB_PORT}")
        host = self.headers.get("Host")
        if host not in hosts or self.headers.get("Origin") not in (None, f"http://{host}"):
            self.send_error(403)
            return False
        return True

    def do_GET(self):
        if not self.valid_request():
            return
        path = urlparse(self.path).path
        if path == "/healthz":
            self.send_json(WEB_HEALTH)
            return
        if path.startswith("/assets/stickers/"):
            name = os.path.basename(path)
            if name != path.rsplit("/", 1)[-1] or not re.match(r"^[a-z0-9_]+\.png$", name):
                self.send_error(404)
                return
            file_path = os.path.join(STICKER_DIR, name)
            if not os.path.isfile(file_path):
                self.send_error(404)
                return
            with open(file_path, "rb") as f:
                payload = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)
            return
        if path == "/assets/roundtable-logo.png":
            if not os.path.isfile(LOGO_PATH):
                self.send_error(404)
                return
            with open(LOGO_PATH, "rb") as f:
                payload = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)
            return
        if path != "/":
            self.send_error(404)
            return
        payload = WEB_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        if not self.valid_request():
            return
        try:
            path = urlparse(self.path).path
            data = self.read_json()
            if path == "/api/history":
                self.send_json({"items": list_history_files(limit=40)})
                return

            if path == "/api/history_load":
                payload = load_history_payload(data.get("path") or "")
                if not payload:
                    self.send_json({"error": "history not found"}, 404)
                    return
                self.send_json(payload)
                return

            if path == "/api/start":
                session = RoundtableSession(
                    data.get("topic") or "未命名议题",
                    data.get("rounds") or 3,
                    data.get("custom_chars") or "",
                    data.get("bg_path") or "",
                    data.get("policy") or "immediate",
                    data.get("model_name") or DEFAULT_MODEL,
                    data.get("speech_length") or "short",
                    data.get("bg_upload"),
                    data.get("history_path") or "",
                )
                SESSIONS[session.id] = session
                self.send_json(
                    {
                        "session_id": session.id,
                        "filename": session.filename,
                        "policy": session.policy,
                        "model_name": session.model_name,
                        "card_path": session.card_path,
                        "personas": session.persona_payload(),
                        "messages": session.messages,
                    }
                )
                return

            if path == "/api/recommend_roles":
                names = recommend_persona_names(
                    data.get("topic") or "",
                    data.get("model_name") or DEFAULT_MODEL,
                )
                self.send_json({"names": names})
                return

            sid = data.get("session_id")
            session = SESSIONS.get(sid)
            if not session:
                self.send_json({"error": "session not found"}, 404)
                return

            if path == "/api/next":
                result = session.next_turn()
                result["filename"] = session.filename
                result["card_path"] = session.card_path
                self.send_json(result)
                return

            if path == "/api/user":
                session.add_user_message(data.get("text") or "", data.get("quote"))
                notice = "用户发言已插入上下文。" if session.policy != "round_end" else "用户发言已排队，将在本回合结束后汇入。"
                self.send_json({"ok": True, "notice": notice, "filename": session.filename})
                return

            self.send_error(404)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)


def run_web_server(open_browser=True):
    url = f"http://{WEB_HOST}:{WEB_PORT}/"
    try:
        server = ThreadingHTTPServer((WEB_HOST, WEB_PORT), RoundtableHandler)
    except OSError as e:
        if e.errno == errno.EADDRINUSE:
            raise SystemExit(f"{APP_NAME}无法绑定 {url}：端口已被占用。") from None
        raise
    print(f"{APP_NAME} Web UI 已启动：{url}")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    server.serve_forever()


def cli_loop():
    print("=" * 50)
    print(f" 欢迎启动【{APP_NAME}：多角色跨时空会议 (基于 DeepSeek)】")
    print("=" * 50)

    while True:
        user_topic = input("\n👉 请输入本次圆桌需要探讨的议题（必填，例如：什么是本质？）：")
        if not user_topic.strip():
            user_topic = "当我们在说本质的时候，我们在说什么？到底说到什么程度才是达到了本质？标准是什么？"
            print(f"（使用默认议题：{user_topic}）")

        print("\n👉 请指定参加会议的角色。你可以输入名人名字（如：孔子，庄子，马斯克），用逗号或顿号隔开。")
        custom_input = input("   （直接按回车，则召唤 研究员、工程师、观察员）：")

        bg_file_path = input("\n👉 [可选] 是否需要提供背景素材？\n   （如有，请输入 Obsidian 里的知识库内的相对路径、绝对路径或文件名。如果没有，请直接回车）：")
        bg_context_content = ""
        if bg_file_path.strip():
            try:
                bg_context_content, bg_resolved_path = resolve_background_file(bg_file_path)
                if bg_resolved_path:
                    print(f"✅ 成功读取背景素材: {bg_resolved_path}")
                else:
                    print("⚠️ 未能找到或读取该素材文件，本次会议将不携带该背景信息。")
            except Exception as e:
                print(f"❌ 读取素材失败: {e}")

        try:
            round_input = input("\n👉 请输入讨论回合数 (按回车默认3回合): ")
            rounds = int(round_input) if round_input.strip() else 3
        except ValueError:
            rounds = 3

        run_spacetime_roundtable(user_topic, rounds, custom_input, bg_context_content, model_name=DEFAULT_MODEL)

        choice = input(f"\n🔄 {APP_NAME}已结束。按【回车键】开启新一轮会议，或输入【q】退出：")
        if choice.strip().lower() == "q":
            break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--web", action="store_true", help="启动本地浏览器交互界面")
    parser.add_argument("--no-open", action="store_true", help="启动 Web 服务但不自动打开浏览器")
    parser.add_argument("--print-web-url", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.print_web_url:
        print(f"http://{WEB_HOST}:{WEB_PORT}")
    elif args.web:
        run_web_server(open_browser=not args.no_open)
    else:
        cli_loop()
