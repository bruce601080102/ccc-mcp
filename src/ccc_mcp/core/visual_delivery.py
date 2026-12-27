"""Presentation quality belongs to the deliverable, regardless of who produced it."""
import hashlib
import json
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.security import safe_path

# Identifying a format and deciding how to verify it are separate. For example,
# spreadsheets and PDF need different guides, but both require inspecting every page/sheet.
_PAGE_TERMS = r"導覽列|導航列|导航栏|網頁|网页|菜單頁|菜单页|首頁|首页|登入頁|登录页|表單|表单|頁面|页面|網站|网站|按鈕|按钮|選單|选单"
_FORMATS = {
    "ui": r"ui[ /-]*ux|ui|ux|landing page|dashboard|web ?page|website|user interface|design system|"
          rf"網頁遊戲|報名頁|預約頁|{_PAGE_TERMS}|registration page|booking page|(?:單檔|單一)?\s*index\.html|"
          r"browser game|介面|界面|網頁|网页|儀表板|仪表盘|操作畫面|設計系統",
    "slides": r"keynote|\.key\b|pptx?|powerpoint|slide decks?|slides?|presentations?|簡報|简报|投影片|幻灯片",
    "sheet": r"xlsx?|excel|spreadsheet|workbook|試算表|电子表格|工作表",
    "pdf": r"pdf",
    "word": r"\.pages\b|apple pages|docx|word documents?|word\s*(?:文件|[\u3400-\u9fff]{0,12}(?:紀錄表|記錄表|手冊|報告|說明書|申請書|履歷))|文件排版|文件設計|報告排版",
    "banner": r"banner|橫幅|横幅",
    "graphic": r"draw\.io|infographics?|posters?|logo|標誌設計|商標|charts?|海報|海报|圖表|图表|資訊圖|視覺設計",
}
_SKILLS = {
    "ui": ("ui-ux-pro-max", "impeccable", "ui-styling", "design-system", "design"),
    "slides": ("ppt-master", "presentations", "slides"),
    "sheet": ("spreadsheets", "spreadsheet", "excel"),
    "pdf": ("pdf", "documents", "design"),
    "word": ("documents", "docx"),
    "banner": ("banner-design", "design"),
    "graphic": ("design", "brand"),
}
VISUAL_IDS = frozenset(name for names in _SKILLS.values() for name in names)
_ACTION = re.compile(
    r"做\s*[\d一二三四五六七八九十百兩两]+\s*[頁页份張张個个套]|"
    r"(?:更新|修改)(?=[^，。；\n]{0,48}(?:查詢|使用者|用戶|互動|圖形)[介界]面)|"
    r"設計|设计|製作|制作|做[一個份張套个]|幫我做|做(?=簡報|投影片|海報|網頁|圖表|ppt|ui)|產[出生]|生成|新增|修正|重做|建立|排版|改[善版]|優化|优化|"
    r"(?:簡報|投影片)[，、：,:\s]*(?:請)?(?:寫明|列出|寫上|附上)|"
    r"改成|做成|繪圖|翻新|重繪|美化|調整|呈現|顯示|繪製|畫一|整理成|轉成|输出|輸出|匯出|"
    r"\b(?:create|build|design|redesign|improve|style|make|draft|layout|polish|render|produce|generate|draw|format)\b", re.I)
_DATA_ONLY = re.compile(
    r"(?:pdf|pptx?|excel|xlsx?|docx|試算表|簡報)\s*(?=(?:的資料)?(?:整理|改|做|轉)(?:換)?成)|"
    r"(?:from|parse|read|extract from)\s+(?:an?\s+)?(?:pdf|xlsx?|pptx?|docx|excel|powerpoint)|"
    r"(?:pdf|xlsx?|pptx?|docx|excel|powerpoint)[ -]*(?:parser|reader|import|extract|解析|讀取|匯入|擷取|轉文字)|"
    r"(?:解析|讀取|匯入|擷取|從)\s*(?:pdf|xlsx?|pptx?|docx|excel)|"
    r"(?:api|cli|程式|命令列|命令行|指令列|終端機?|服務|資料庫|網路|函式|函數|函数|方法|模組|模块|套件|類別|類庫|"
    r"類型|型別|呼叫|调用|協定|协议|參數|参数|後端|后端|SDK|RPC|ABI)(?:\s*的)?\s*(?:公開|對外|查詢|操作|輸入輸出|管理)?[介界]面|"
    r"(?:api|cli)\s+(?:ui|interface)\s+parser", re.I)
_PATTERNS = {key: re.compile(r"(?<![a-z])(?:" + pattern + r")(?![a-z])", re.I)
             for key, pattern in _FORMATS.items()}


_WEB_FILE = re.compile(r"\.(?:html?|vue|jsx|tsx|svelte|astro|cshtml|razor)(?![a-z0-9])", re.I)
_LAYOUT_EDIT = re.compile(
    r"(?:加上?|新增|修改|改成|改動|調整|更換|移動|重排|更新|換掉|移除|補上).{0,40}"
    r"(?:頁尾|頁首|區塊|標題|版面|排版|樣式|顏色|字體|間距|段落|內容|文案|側欄|評價|連結|輪播|卡片|首頁|欄位|價格|一段|一行)|"
    r"\b(?:add|edit|update|change|move|remove)\b.{0,40}\b(?:layout|content|title|header|footer|color|font|section|style|navigation)\b",
    re.I)


_PROGRAM_FILE = re.compile(r"\.(?:py|go|rs|java|rb|cpp|cs|kt|ts|js|php)(?![a-z0-9_])", re.I)


def formats(text, *, output=False, root=None, code_outputs=False):
    if not isinstance(text, str):
        return []
    if (not output and _WEB_FILE.search(text)
            and re.search(r"結構測試|單元測試|整合測試|(?:撰寫|新增|補上|加|寫).{0,60}測試|\b(?:write|add|update)\b.{0,40}\btests?\b", text, re.I)
            and not re.search(r"改版|改成|修改.{0,10}版面|(?:製作|設計|建立).{0,18}網頁|修改.{0,24}\.html", text)):
        return []
    text = _DATA_ONLY.sub(" ", text)
    # An unchanged function interface is a compatibility constraint. Retain
    # independent UI markers (e.g. a web form in the very same request).
    if code_outputs or _PROGRAM_FILE.search(text) or re.search(r"函式|函數|方法|(?<![a-z])api(?![a-z])", text, re.I):
        # Plans and acceptance criteria also refer to a callable by signature
        # or to a source file's exported API. Match only the adjacent contract.
        text = re.sub(
            r"(?P<symbol>(?<![a-z0-9_])[a-z_][a-z0-9_.]{0,127}\([^()。；\n]{0,256}\)"
            rf"|{_PROGRAM_FILE.pattern})\s*的?\s*(?:公開|對外|公共)?[介界]面",
            r"\g<symbol> ", text, flags=re.I)
        # A signature paired with an unchanged public interface is an API constraint.
        text = re.sub(r"(?:函式|函數|方法|簽名|签名|參數|参数|API)\s*(?:與|与|和|及|、)\s*"
                      r"(?:原有|現有|既有)?(?:公開|對外|公共)[介界]面(?=\s*(?:不變|不变|相容|不改))",
                      "", text, flags=re.I)
        # A compatibility clause may list files or data contracts before the interface.
        # Only remove the qualified program interface, not an adjacent request for a UI.
        text = re.sub(
            r"(?:(?:函式|函數|(?<!應用)程式|方法|模組|套件|API)的?\s*(?:公開|對外|公共)?|"
            r"(?:保留|維持|保持|沿用|不變更|不改動?)\s*(?:[^，。；,;\n]{1,48}[、和與及])?\s*"
            r"(?:原有|現有|既有)?的?\s*(?:公開|對外|公共))[介界]面"
            r"(?=[，。；、,;\s]|不變|相容|[和及與]|$)", lambda m: m[0][:-2], text, flags=re.I)
        text = re.sub(
            r"(?:保留|維持|保持|沿用|不變更)\s*(?:原有|現有|既有)?的?\s*(?:公開|對外|公共)?[介界]面"
            r"(?=[，。；、,;\s]|不變|相容|[和及與]|$)", "", text)
    # Recognising a topic without seeing a logo is a design criterion, not a logo order.
    text = re.sub(r"(?:不看|不靠|沒有|without(?: its| the)?)\s*logo\b", "", text, flags=re.I)
    # Headless is a property of the preview tool, not a second deliverable.
    text = re.sub(r"(?:無|无|沒有|没有|不開啟?|不开启?|無頭|无头)\s*(?:圖形|图形|使用者|用戶|用户)?"
                  r"(?:介面|界面|視窗|窗口|UI\b)|\bheadless\s+(?:GUI|UI|interface)\b", " ", text, flags=re.I)
    text = re.sub(r"(?:網站|網頁|首頁|website|web)\s*(?=橫幅|banner)", " ", text, flags=re.I)
    text = re.sub(r"(?:不要|不需|無需|不用|勿|do not |don't )(?:另外?|再)?(?:改動?|修改|製作|做|建立|開發|動|設計|change|edit|make|create)?"
                  rf"\s*(?:ui(?:/ux)?|簡報|介面|slides?|pdf|pptx?|網頁|{_PAGE_TERMS})", " ", text, flags=re.I)
    # A page of a report and an interactive page are different deliverables.
    document = r"(?:報告|簡報|投影片|頁碼|頁數|印刷|列印|文件|試算表|工作表|excel|xlsx?|word|pdf|docx?|pptx?|readme)"
    text = re.sub(document + r"\s*(?:裡|中)?的?\s*(?:首頁|首页|頁面|页面|表單|表单)",
                  lambda m: m[0][:-2], text, flags=re.I)
    text = re.sub(r"(?:頁面|页面)(?=\s*(?:排版|列印|頁碼|頁數|邊界))", "", text)
    text = re.sub(r"(?:表單|表单)(?=\s*的?\s*(?:填寫|申請|操作|使用)?(?:流程說明|流程文件|操作手冊|填寫說明))", "", text)
    if _WEB_FILE.search(text) or re.search(r"dashboard|做\s*(?:[a-z]+\s*)?[介界]面", text, re.I):
        text += " 網頁"
    elif root is not None and _LAYOUT_EDIT.search(text) and not any(p.search(text) for p in _PATTERNS.values()):
        from .workspace import DENIED
        for folder, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in DENIED and not d.startswith(".") and
                       d not in {"tests", "fixtures", "vendor", "__pycache__"}]
            if any(_web_source(name) for name in names):
                text += " 網頁"
                break
    # Short Chinese requests often omit a design verb, or use only 改 / 加.
    if not output and not (re.search(_PAGE_TERMS, text) or _ACTION.search(text)
                           or re.search(r"給[^，。\n]{1,32}的[^，。\n]{0,20}(?:簡報|投影片|PDF|Word)|PDF\s*菜單", text, re.I)
                           or re.search(r"UI\s*/?\s*UX|\.(?:pptx|xlsx|docx|key|pages)\b", text, re.I)):
        return []
    found = [key for key, pattern in _PATTERNS.items() if pattern.search(text)]
    if "ui" in found and "graphic" in found:
        # A visual reference for a site does not order an additional poster.
        rest = re.sub(
            r"(?:(?<![圖图影肖])像|如同|仿照|好比|猶如)[^，。、；\n]{0,18}?(?:海報|海报|資訊圖)|"
            r"(?:海報|海报|資訊圖)(?:風格|風|感|式)|"
            r"\b(?:like (?:an? )?(?:[\w-]+ ){0,3}(?:poster|infographic)|(?:poster|infographic)[- ](?:like|style))\b",
            "", text, flags=re.I)
        if not _PATTERNS["graphic"].search(rest):
            found.remove("graphic")
    # A chart in a dashboard or deck is part of that deliverable.
    if len(found) > 1 and "graphic" in found and not re.search(r"poster|logo|海報|海报|商標|資訊圖|infographic", text, re.I):
        found.remove("graphic")
    return found


def _kinds(formats_found):
    return list(dict.fromkeys(k if k in ("ui", "slides") else "document" for k in formats_found))


def kinds(text):
    return _kinds(formats(text))


def slide_output(outputs):
    """Plans can annotate a filename, for example deck.pptx（可編輯）."""
    return any(re.search(r"\.(?:pptx|key)(?=$|[\s（(【「，,、:：])", name, re.I) for name in outputs)


def phase_formats(phase, requirement=""):
    data = phase if isinstance(phase, dict) else vars(phase)
    outputs = data.get("outputs") or []
    code_outputs = any(_PROGRAM_FILE.search(item) for item in outputs)
    found = formats(" ".join((data.get("title", ""), data.get("scope", ""))), code_outputs=code_outputs)
    # "報名頁" can be one slide of a presentation. Preserve real mixed deliveries.
    deck = slide_output(outputs)
    for item in outputs:
        found.extend(formats(item, output=True))
    if deck and "ui" in found:
        context = " ".join([requirement, data.get("scope", ""), data.get("title", ""), *outputs])
        if not (_WEB_FILE.search(context) or re.search(
                r"網頁|網站|网页|网站|瀏覽器|web ?page|website|dashboard|landing page|(?:互動|使用者)介面", context, re.I)):
            found = [k for k in found if k != "ui"]
    if not found and not data.get("depends_on") and not outputs:
        return formats(requirement)
    return list(dict.fromkeys(found))


def phase_kinds(phase):
    return _kinds(phase_formats(phase))


_WEB = (".html", ".htm", ".vue", ".svelte", ".astro", ".jsx", ".tsx", ".cshtml", ".razor")


def _web_source(name):
    return name.lower().endswith(_WEB) or bool(re.search(
        r"(?:^|/)(?:pages/(?:[^/]+/)*[^/]+|app/(?:[^/]+/)*page|routes/(?:[^/]+/)*\+page)\.js$", name))


READABLE = (".pdf", ".xlsx", ".docx", ".pptx", ".numbers", ".pages", ".key")


def private_preview(name, requirement):
    """Keep an author's scratch render out of delivery, unless explicitly requested."""
    parts = name.replace("\\", "/").split("/")
    return (any(part.startswith(".") and part not in (".", "..") for part in parts[:-1])
            and name.replace("\\", "/") not in (requirement or "").replace("\\", "/"))


def reader_target(name, requirement):
    if private_preview(name, requirement):
        return False
    if not name.lower().endswith(READABLE) or Path(name).name.startswith(("~$", ".")):
        return False
    if name.lower().endswith(".key") and not re.search(r"keynote|簡報|投影片|presentation|slides?", requirement, re.I):
        return False
    if set(Path(name).parts) & {"test", "tests", "fixtures", "__tests__"}:
        return False
    if _DATA_ONLY.search(requirement) and not set(formats(requirement)) & {"sheet", "pdf", "word", "slides"}:
        return False
    return not re.search(r"(?:解析|讀取|擷取|匯入).{0,6}(?:PDF|Excel|試算表|簡報).*?(?:程式|函式|工具|套件)", requirement, re.I)


def web_outputs(hub, project, kind, work, source):
    return delivery_outputs(hub, project, kind, work, source, None)


def delivery_outputs(hub, project, kind, work, source, requirement):
    """Use evidence for this delivery only, not every unrelated page in the repository."""
    from .workspace import DENIED, allowed_path

    def wanted(name):
        return _web_source(name) or (requirement is not None and reader_target(name, requirement))

    if kind == "task":
        root = Path(hub.task_root(project, work))
        started = hub.task(project, work)["created"]
        tasks = [work]
    else:
        root = Path(hub.goal_root(project, work))
        run = hub._goal_run(source)
        started = run["created"]
        tasks = [r["task_id"] for r in hub.store.all(
            "SELECT task_id FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND plan_version=?",
            (project, work, run["plan_version"]))]
    outputs = set()
    recorded = False
    for task in tasks:
        baseline = None
        for row in hub.store.all("SELECT options,result FROM agent_executions WHERE project_id=? AND task_id=? "
                                 "AND status='SUCCEEDED' ORDER BY created", (project, task)):
            options = json.loads(row["options"])
            if baseline is None and options.get("files_before"):
                baseline = options["files_before"].get("files", {})
            result = json.loads(row["result"] or "{}") or {}
            recorded |= "changed_files" in result or "untracked_files" in result
            for key in ("changed_files", "untracked_files"):
                for name in result.get(key) or []:
                    if not isinstance(name, str) or not wanted(name):
                        continue
                    try:
                        path = allowed_path(root, name)
                        if not path.is_file():
                            continue
                        if baseline and name in baseline:
                            with path.open("rb") as f:
                                if hashlib.file_digest(f, "sha256").hexdigest() == baseline[name]:
                                    continue
                        outputs.add(path.relative_to(root).as_posix())
                    except (BridgeError, OSError):
                        continue
    if not recorded:
        # A manually accepted delivery may have no developer execution or Git snapshot.
        since = datetime.fromisoformat(started).timestamp()
        if kind == "task":
            event = hub.store.one("SELECT created FROM task_events WHERE project_id=? AND task_id=? AND seq=?",
                                  (project, work, source))
            if not event:
                return []
            accepted = event["created"]
        else:
            accepted = run["finished"]
        until = datetime.fromisoformat(accepted).timestamp() if accepted else float("inf")
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in DENIED and not d.startswith(".")
                       and d not in {"coverage", "vendor", "__pycache__"} and not (Path(folder)/d).is_symlink()]
            for name in files:
                if name.lower().endswith(_WEB + READABLE + (".js",)) and not name.startswith("."):
                    rel = (Path(folder)/name).relative_to(root).as_posix()
                    if not wanted(rel):
                        continue
                    try:
                        path = allowed_path(root, rel)
                        if path.is_file() and since <= path.stat().st_mtime <= until:
                            outputs.add(rel)
                    except (BridgeError, OSError):
                        continue
    return sorted(outputs)


def preferences(targets):
    return [_SKILLS[target] for target in targets]


DESIGN = (
    "Preserve existing style and brand. Use natural copy. Never control desktop windows. Apply new rules only to new work. "
    "For new work compare two different compositions based on how the audience uses it and on the material or process. "
    "Vary structure, imagery and rhythm. Pick the one that communicates the subject even without its logo. "
    "Prefer a primary color with up to two accents, neutrals, two typefaces and five sizes. Use consistent spacing. "
)
_SPECS = {
    "ui": "Prefer a 4px spacing scale. Align labels and controls. Repeat one radius. Hover cards lift 2-4px + one shadow step, "
          "180ms ease-out (no movement with reduced motion). "
          "Avoid unless justified: purple-blue gradients, gradient type, colored glows, repeated glass, "
          "identical icon-heading-copy rows, emoji icons, all-centered heroes. ",
    "slides": "Honor supplied templates. Within user constraints leave illustration and layout to the maker. "
              "Show the subject in action on content slides. For a supplied series, match each category "
              "to a source value. Interpret a count matching the listed periods as their span unless a "
              "separate date is explicitly requested. No extra categories or placeholder bars. "
              "Use one unit throughout. Reserve space for font fallback. Keep numeric callouts short "
              "and allow two lines before adjacent text. "
              "Vary scale and framing. Avoid repeated card grids, decorative icons and redundant copy. "
              "Keep text contrast >=4.5:1. Reserve pale accents for art. ",
    "document": "Use flat rules, one text column and equal margins. Avoid unless justified: skipped headings, "
                "decorative blocks, pervasive bold. ",
}


DIRECTION_REQUEST = (
    ' Append to summary: 設計依據：「audience」「mood」「subject」 then 2-3 separate 設計方向： lines. '
    'Use the request language. Replace placeholders with exact user quotes, omit missing ones. '
    'Name a subject-specific visual, how it communicates a fact or action and how the reader follows it. '
    'Leave execution to the maker. No invented details.'
)


def _plain_deck(request):
    return bool(re.search(r"(?:不要|不需|不用|不得|禁止|不加|勿用).{0,8}(?:圖形|插畫|圖案|插圖)|"
                 r"純文字|只要圖表|\b(?:no illustrations?|text[- ]only|charts? only)\b", request, re.I))


def requested_artwork(request):
    """Respect plain or chart-only briefs. Apply the extra check only on explicit requests."""
    if _plain_deck(request):
        return False
    return bool(re.search(r"(?:自製|自行|自繪|原創|手繪|自制|自绘|原创).{0,9}(?:圖形|插畫|圖案|插圖|图形|插画|插图)|"
                          r"\b(?:draw|illustrate|custom illustrations?|original artwork)\b", request, re.I))


def original_deck(request):
    """Offer authoring aids for new work without making illustration a requirement."""
    if _plain_deck(request):
        return False
    if requested_artwork(request):
        return True
    request = re.sub(r"(?:避免|不要|別用|拒絕|不套用)(?:像|有|套用|用)?\s*(?:AI\s*)?(?:範本|模板|套版)感?", "", request, flags=re.I)
    return not re.search(
        r"沿用|套用|修改|更新|只改|保留原|範本|模板|修正|修復|修補|依照原|不改版|"
        r"(?:原有|既有)(?:的)?(?:[^，。、；：\n]{0,8}?)"
        r"(?:版型|風格|字體|配色|母片|頁面|檔案|簡報|投影片|排版|設計|格式|樣式|圖稿|圖表|品牌|視覺|架構|pptx?|keynote)|"
        r"\b(?:edit|revise|update|template|existing|repair|fix|preserve|amend)\b", request, re.I)


_MEDIUM = re.compile(
    r"剪紙|剪纸|版畫|版画|拼貼|拼贴|水彩|木刻|炭筆|粉彩|鉛筆|水墨|手繪|手绘|手寫|手写|"
    r"素描|刺繡|刺绣|速寫|剪影|油畫|油画|蠟筆|紙雕|藍曬|"
    r"\b(?:paper[ -]?cut(?:out)?s?|cut[ -]?paper|woodcut|watercolou?r|collage|hand[ -]?(?:drawn|written)|"
    r"charcoal|etching|pastel drawing|pen and ink|linocut|embroidery)\b", re.I)


def art_medium(request):
    """Extract a positive material reference without turning the subject into a style."""
    if not original_deck(request):
        return ""
    for clause in re.split(r"[，。！？；,;!\n]", request):
        for match in _MEDIUM.finditer(clause):
            before = clause[:match.start()]
            if re.search(r"不要|不用|不需|拒絕|避免|禁止|別用|\b(?:no|without|avoid|not)\b", before, re.I):
                continue
            if (re.search(r"像|感|風|风|效果|希望|要有|以|用|\b(?:like|style|feel|use|in)\b", clause, re.I)
                    or re.match(r"簡報|海報|插畫|插圖|\s+(?:deck|illustration|slides)\b", clause[match.end():], re.I)):
                return match.group()
    return ""


_ILLUSTRATION = re.compile(
    r"插畫|插圖|繪本|插画|插图|绘本|剖面圖|剖面图|剖視圖|剖视图|分解圖|分解图|爆炸圖|爆炸图|"
    r"\b(?:illustrations?|illustrated|cutaways?|cross[- ]section(?:al)? (?:drawing|diagram)s?|exploded views?)\b",
    re.I)


_DECISION = re.compile(
    r"圖表|图表|數據|数据|趨勢|走勢|統計|財報|成長率|指標|預測|比較.{0,12}(?:方案|變化|差異)|"
    r"損益|收支平衡|成本|回本|省多少|反轉|臨界|分界點|交叉點|"
    r"\b(?:charts?|plots?|metrics|trends?|forecasts?|statistics|data visualization|quantitative|"
    r"break[ -]?even|costs?|profit|crossover|tipping point)\b", re.I)


def decision_graphics(request):
    """A numerical comparison can also call for a particular illustration style."""
    return bool(_DECISION.search(request))


def evidence_deck(request):
    """When the drawing is a comparison, avoid commissioning separate decorative scenes."""
    if (not original_deck(request) or art_medium(request) or requested_artwork(request)
            or any(_MEDIUM.fullmatch(part.strip()) for part in re.split(r"[，。；,;\n]", request))
            or _ILLUSTRATION.search(request)):
        return False
    return decision_graphics(request)


def situated_graphics(request):
    """A quantitative brief can also specify a visual world, even without naming a medium."""
    return bool(re.search(
        r"風格|風貌|質感|氣質|氛圍|情境|意象|視覺|調性|專業感|現場感|風情|負空間|圖錄|刊物|像.{1,12}一樣|"
        r"风格|质感|氛围|视觉|专业感|\b(?:aesthetic|inspired|motif|look and feel|style|evoke|atmosphere)\b",
        request, re.I))


def material_execution(request, role):
    """Respect the scope of editability. A label requirement does not dictate the art medium."""
    if not art_medium(request):
        return ""
    if role in {"SA", "SD"}:
        return (" State exactly which elements must stay editable. Keep inferred techniques out of "
                "the requirements. Describe how the medium helps the audience read the subject.")
    if role in {"REVIEW", "QA"}:
        return (" Test the requested medium at reading size, independently of construction method. "
                "Confirm meaningful edges, continuity and legibility survive revisions. Never require "
                "a specific technique, object or feature suggested only by a prior role. "
                "Test color and craft separately: cover the words and ignore the palette. Identify "
                "where physical marks or material structure visibly describe the subject. A tint "
                "alone fails an explicit texture request even on recheck. For visual exercises solve "
                "from the picture before checking the answer. Cite the distinguishing marks and location.")
    if role not in {"RD", "SD/RD", "SW", "WR", "ED"}:
        return ""
    return (
        " Separate artwork from labels. A request for editable TEXT alone does not require editable "
        "art. For a material illustration prefer an original high-resolution image drawn locally, "
        "with native text placed separately. Design its light, contours and surface at large scale. "
        "Build subject-specific detail into the illuminated and shadow areas. Downsample and inspect "
        "the picture alone before placing it: a palette, grain overlay or default primitives alone "
        "cannot deliver a material illustration. If editable artwork or vector output is specified, "
        "use layered curves instead. Test the most detailed area at projection size before reuse. "
        "Make the material visible without breaking outlines, joins or other explanatory details. "
        "When revising, change the drawing technique if necessary rather than layering cosmetic "
        "patches over a failed illustration. Keep unaffected work intact.")


def medium_focus(medium, role):
    if role in {"REVIEW", "QA"}:
        return (f" Check the requested medium «{medium}» on the actual pages at normal size. If absent, "
                "report [major] with page evidence and request revision. Describe the missing effect "
                "on the focal subject. Tiny marks visible only on zoom cannot convey a requested style.")
    if role in {"SA", "SD", "PM"}:
        return f" Preserve «{medium}» as part of the request. Name one observable feature of that medium."
    return (f" Make «{medium}» recognizable at thumbnail size. Let the material shape the main subject's "
            "silhouette, light and negative space. Make a finished illustration before composing text. "
            "Choose physical marks specific to the medium and follow the form with them. Use live labels. "
            "For charts, put expressive marks in the margins clear of data and labels. "
            "Keep numbers with units. Preserve unrelated work on revisions.")


def illustrated_deck(request):
    if not original_deck(request):
        return False
    if _ILLUSTRATION.search(request):
        return True
    return requested_artwork(request) or bool(art_medium(request)) or bool(re.search(r"招生|品牌|故事|招募|推廣|海報|展覽|活潑|創意|封面|宣傳|旅遊|行銷|新品|科普|解說|圖解|親子|導覽|示範|教學|"
                          r"\b(?:creative|explain|field guide|playful|pitch|brand|launch|recruitment|storytelling)\b",
                          request, re.I))


def creative_handoff(role, points):
    """Use the normal analyst turn to pass an optional visual idea to the maker."""
    if role in {"SA", "SD"}:
        return (
            " For each 設計方向： line in summary, quote an exact phrase from the "
            "request in 「」. Name a subject, its gesture and one small detail "
            "to draw up close. Show how a fact can be seen in the picture. Omit layout, cards and copy. "
            "Omit brand logos, icons and abstract adjectives. These are options, never acceptance tests. "
            "Keep the rest short. Avoid restating the brief or tool status.")
    choices = [p.split(" · ", 1)[-1] for p in points[:3]]
    if choices:
        return " Ideas for the artwork, subordinate to the user brief: " + " ".join(choices)
    return ""


def introduction_focus(request):
    """A request to introduce something calls for meaning beyond its name."""
    if re.search(r"只列|僅列|只寫名稱|(?:不要|不用|不需(?:要)?|不必|無需|无需)(?:介紹|介绍|解說|解说)|"
                 r"names? only|(?:do not|don't) (?:introduce|describe|explain)",
                 request, re.I):
        return ""
    if re.search(r"介紹|介绍|解說|解说|\b(?:introduce|describe|explain|introduction to)\b", request, re.I):
        return (
            " The brief asks for an introduction. For each named subject give one short plain-language "
            "explanation of what it means to this audience, alongside a distinctive illustration. "
            "Names and times alone do not explain the subject. Use definitions where details are missing. "
            "Do not claim specific materials, methods, activities, benefits or outcomes without a source.")
    return ""


def comparison_pairs(request):
    """Explicit recognition tasks only. These anchors are user text, never extracted deck copy."""
    pairs = []
    pattern = (
        r"(?:分清楚?|分辨|辨別|區分|区别|辨别|区分)\s*"
        r"([^，。：；、！？\n]{1,16}?)\s*(?:和|與|跟|及|与|、|或)\s*"
        r"([^，。：；、！？\n]{1,16}?)(?:的(?:差別|不同|區別|特徵))?(?=[，。：；、！？\n]|$)|"
        r"\b(?:distinguish|differentiate) (?:between )?([a-z0-9 -]{1,32}?) (?:and|from) "
        r"([a-z0-9 -]{1,32}?)(?=[.,;!?\n]|$)")
    for match in re.finditer(pattern, request, re.I):
        a, b = (v.strip() for v in match.groups() if v)
        if a and b and a != b:
            pairs.append((a, b))
    return pairs[:3]


def composition_brief(request, role):
    """Choose the visual reasoning from the reader's job, independently of topic and brand."""
    quantitative = re.search(
        r"走勢|趨勢|成長率|指標|產能|統計|銷量|財報|營收|銷售額|年增|經營|預算|損益|"
        r"\b(?:trend|growth|capacity|forecast|metrics|revenue|sales|budget|kpi)\b", request, re.I)
    process = re.search(
        r"步驟|解說|流程|如何|歷程|怎麼|原理|過程|教學|實作|機制|"
        r"\b(?:explain|procedure|mechanism|tutorial|process|how to|how it works)\b", request, re.I)
    continuity = bool(re.search(
        r"累積|積壓|順延|庫存|結轉|餘額|期初|期末|在途|滾動|累計|"
        r"\b(?:backlog|inventory|rolling|balance|carry.?over|cumulative)\b", request, re.I))
    if quantitative or continuity or (decision_graphics(request) and not process):
        aim = ("Which measured difference changes the decision? Start the handoff with the reader's "
               "answer in one sentence, including quantity, unit and baseline when known.")
        direction = (
            " Unless the brief specifies another sequence, open with the answer: the action, key "
            "quantity and difference from baseline. Make this readable without the chart. "
            "Use a shared scale and direct labels for the evidence. Distinguish history from forecast. "
            "Keep key figures clear of artwork. Give the reader one actionable closing reference.")
        verify = (" Independently recompute conclusions including carry-over, units and rounding. "
                  "Can you tell what to do and by how much before decoding a chart? Check values, "
                  "labels and projections against the marks. Point to specific ambiguities.")
    elif process:
        aim = "What visible change lets a beginner distinguish the stages?"
        direction = (
            " Show the transformation itself. Keep a recognizable subject through the stages, varying scale "
            "from setting to close-up. Preserve anatomy and proportions. Show what moves between steps "
            "instead of repeating a symbol. Draw the distinguishing detail where it changes and point to it with "
            "a short, precise label. End on what the reader should now notice or do.")
        verify = (" Trace the change in order. Check that each label and drawing identifies the right part "
                  "and the reader can distinguish the stages from the evidence. When a visual explanation "
                  "is requested, hide the captions mentally. Identify the visible change between successive "
                  "pictures. If the drawing contradicts the text or leaves out the requested change, name the "
                  "missing part and the page. Respect intentional abstraction when the distinction is clear.")
    else:
        aim = "What should the reader remember and do?"
        direction = (
            " Give the opening a recognizable point of view. Put options and their deciding differences "
            "together. Let the strongest example take up space. Close with the exact next action if supplied.")
        verify = " Verify each choice, its distinguishing detail and any next action against the request."
    boundary = ""
    if comparison_pairs(request):
        boundary = (
            " Preserve both sides of the requested distinction. Use separate name labels if appropriate. "
            "Draw the distinguishing features and point to each with its own short caption. "
            "Keep this comparison through revisions. Common observable differences may be explained "
            "unless restricted to supplied text. Correct doubtful wording without losing the requested distinction.")

    if continuity:
        boundary += (
            " Each continuation starts from the previous ending balance unless reset explicitly. "
            "Compute actual history once. All alternatives share it until the effective date. "
            "Verify first and last projected periods. Never change past figures for a future decision.")
    if role in {"SA", "SD", "PM"}:
        return (" " + aim + " Use one design direction to connect a supplied fact to its visual proof."
                + (medium_focus(medium, role) if (medium := art_medium(request)) else "")
                + (" In acceptance specify the source inputs and calculation rule. Never freeze a "
                   "computed forecast as a requirement." if quantitative or continuity else "") + boundary)
    if role in {"REVIEW", "QA"}:
        return verify + boundary
    return direction + boundary + (
        " One focal point per page. Fit labels with padding. Keep names, dates and units intact.")


def editorial_focus(request):
    """Turn the audience's decision into a composition, keeping user choices first."""
    guidance = (
        " Compose a full-scale illustration around a physical action unique to the subject. Layer "
        "recognizable contours, texture and small telling details with a clear text area. Vary viewpoint. "
        "Build a reusable drawing function with pose, scale and detail parameters. Work in layers: an "
        "environment, an asymmetric silhouette, overlapping working parts, an area of reflected light, "
        "a family of fine surface marks following the form. Show the requested action at the point of contact. "
        "Avoid default shape shadows. Keep claims grounded in the request, never in proposed artwork.")
    if re.search(r"招生|報名|課程|活動時段|报名|课程|enrol+l?ment|registration|class schedule", request, re.I):
        guidance += (
            " Draw the tools touching the work in progress. Pair choices with the schedule. "
            "Keep shared facts together and close with a clear invitation.")
    elif re.search(r"趨勢|人次|營收|經營|銷量|業績|增长|经营|trend|metrics|revenue|sales", request, re.I):
        guidance += (
            " Echo the real process in the chart's setting. Keep the plot undistorted and labels clear. "
            "On the decision page picture the proposed intervention alongside a prominent measurement.")
    clock = r"(?<![0-9])(?:[01]?\d|2[0-3])[:：][0-5]\d(?![0-9])"
    spans = re.findall(rf"{clock}\s*(?:[-–—~～至到]|to)\s*{clock}", request, re.I)
    timeline = re.search(r"時間軸|時間線|甘特|時序|时间轴|timeline|gantt|time scale", request, re.I)
    if 2 <= len(spans) <= 4 and not timeline:
        guidance += (
            " Make the first interior spread an illustrated comparison. Keep the name, one short "
            "explanation and the exact day and time together for each option. Align times on one line. "
            "Draw one distinct object per choice, in the same style. Omit floating bars and axes. "
            "Give shared terms once. Other pages must answer new questions. "
            "Use a natural invitation, never print the audience brief as a subtitle. "
            "Use a short closing headline. Set the deadline and contact details separately.")
    elif timeline or len(set(re.findall(clock, request))) >= 3:
        guidance += (
            " Give time a visual scale. Align intervals to labelled ticks and attach the name, day "
            "and exact time to each interval. Keep shared facts together.")
    return guidance


def deck_direction(request, language):
    """A proposed visual outcome visible before approval. Never edit an approved plan."""
    if not illustrated_deck(request):
        return ""
    if language == "zh-TW":
        return ("讓讀者能直接比較關鍵資訊，共通內容只說一次。用原創插畫呈現主題特有的動作和細節，"
                "遮住標題也看得出在做什麼。避免只用色塊、圖表或圖示裝飾。")
    if language == "ch":
        return ("让读者能直接比较关键信息，共同内容只说一次。用原创插画呈现主题特有的动作和细节，"
                "遮住标题也看得出在做什么。避免只用色块、图表或图标装饰。")
    return ("Compare key facts at a glance and state shared information once. Show the subject in action "
            "in a detailed original illustration recognizable without its title. Avoid relying on blocks "
            "of color, charts or icons alone.")


def visual_identity(request):
    """A public-facing creative brief can ask for art. Never impose it on a maintenance task."""
    if re.search(r"沿用|保留既有|不改版|維持原|既有|現有|只改|修復|純文字|"
                 r"(?:不要|不需|不用|禁止|勿加).{0,6}(?:圖形|插圖|插畫|圖片|裝飾)|"
                 r"\b(?:existing|preserve|fix|text.only|no (?:graphics|images|illustrations))\b", request, re.I):
        return False
    return bool(re.search(r"品牌|形象|主視覺|有個性|美感|手繪|風格化|插畫|自製圖形|光影|實體操作感|材質感|"
                          r"抽象圖案|負空間|海報風|像[^，。；\n]{0,18}海報|\b(?:negative space|poster[- ]style)\b|"
                          r"\b(?:brand(?:ed|ing)?|illustrat(?:ed|ion)|visual identity|art direction)\b",
                          request, re.I))


def identity_direction(language):
    if language == "zh-TW":
        return ("第一眼就看得出品牌和使用情境，還沒操作也能看到完整的主題圖。"
                "在手機上也能完成主要操作，看清楚結果。")
    if language == "ch":
        return ("第一眼就看得出品牌和使用情境，还没操作也能看到完整的主题图。"
                "在手机上也能完成主要操作，看清楚结果。")
    return ("Make the brand and its setting recognizable at a glance. Show a complete illustration "
            "before interaction. Make the main action and its result clear on mobile.")


def propose_visual_scope(plan, request, language):
    """Clarify the proposed design only on the relevant deliverable, before the user decides."""
    from ..infra.config import LONG_TEXT

    for phase in plan["phases"]:
        scope, outputs = phase["scope"], phase["outputs"]
        if slide_output(outputs):
            direction = deck_direction(request, language)
        elif any(_WEB_FILE.search(name) for name in outputs) and visual_identity(request):
            direction = identity_direction(language)
        else:
            continue
        if scope.strip() and direction and direction not in scope and len(scope) + len(direction) + 1 <= LONG_TEXT:
            phase["scope"] = scope + "\n" + direction


def interaction_focus(request, role):
    """Keep state transitions testable in the existing build and review turns."""
    if not re.search(r"試算|估價|報價|總價|總額|小計|結帳|購物車|合計|\b(?:calculator|subtotal|quote|cart|pricing)\b",
                     request, re.I):
        return ""
    if role in {"REVIEW", "QA"}:
        return (" Check a mixed selection by independent arithmetic. Change one option and verify existing "
                "lines update, then reset and repeat. Check zero and disabled states on a narrow screen.")
    if role in {"RD", "SD/RD", "SW", "WR", "ED"}:
        return (" Derive each displayed value and visual state from one selection. Keep units, quantity, "
                "unit rate and line total distinguishable. Make changed totals visible beside the controls "
                "on a phone without covering content. Check empty, mixed, option change and reset.")
    return ""


def identity_focus(role):
    if role in {"SA", "SD", "PM"}:
        return (" In scope preserve creative freedom. Specify a recognizable scene from the user's setting "
                "as part of the first view with a concrete change when the primary action is taken. "
                "Describe the physical objects involved. Do not prescribe a wireframe or reduce brand "
                "to a stripe, an index number or colors. Keep supplied facts and controls exact.")
    if role in {"RD", "SD/RD", "SW", "WR", "ED"}:
        return (" Treat analyst layout ideas as suggestions unless explicitly approved. Make a custom "
                "art-directed masthead with a substantial responsive illustration visible before interaction. "
                "Depict physical objects in use with specific contours, layered light and fine material detail. "
                "Integrate the controls into this composition and make the main action change the illustration "
                "as well as the selection summary. Compose an evocative scene people recognize at first sight. "
                "Show light and shadow, fine textures, tools in use and a finished example before interaction. "
                "No empty stage or placeholder. Make it feel like a crafted brand experience. On a phone "
                "keep the first choice and result together in view. Undo must clear ALL selection text "
                "including inside SVG. Report the scene and the code that changes it.")
    if role in {"REVIEW", "QA"}:
        return (" Locate the actual scene and its visible size and response to interaction in source. "
                "Compare with the plan and user request. A comment, CSS name, thin accent, brand color "
                "or list numbering alone cannot establish a claimed illustration. Cite concrete gaps between "
                "claims and implementation. Check reset clears all labels, even inside artwork. Prioritize visible "
                "defects. Never block on taste, spacing increments, font counts or corner radii.")
    return ""


def team_focus(role, targets, *, single_deck=False):
    """Give the maker creative ownership and ask reviewers for observable evidence."""
    if not set(targets).intersection({"ui", "slides", "pdf", "word"}):
        return ""
    if "slides" in targets:
        if role in {"SA", "SD"}:
            workspace = ("Keep working files private inside the project. " if single_deck else
                         "No outside writes, even for scratch files. For a deck alone, plan inline code in the workspace. ")
            return ("Keep the plan short. Give the reader's decision, the facts to compare and the "
                    "evidence of success. Leave layout, slide count, visual metaphor, headlines and "
                    "implementation open unless required. Never dictate a design in acceptance. "
                    "Distinguish user facts from optional ideas. Leave slide order open. "
                    + workspace + "For metrics, match population and reporting period. A subset cannot use an overall "
                    "total as its baseline. Distinguish observations from future measures.")
        if role in {"RD", "SD/RD", "SW", "WR", "ED"}:
            method = (
                "Unless the user restricts intermediate files, develop repeatable artwork and layout in "
                "a fresh private scratch folder inside the authorized workspace. Inspect the saved result, "
                "refine the affected part and remove only your own scratch files before delivery."
                if single_deck else
                "For a deck alone, pipe inline code to the interpreter from the workspace. No script file. Revise in place.")
            return ("You are the author and art director. Start with the original request and approved constraints. "
                    "Use your own strongest concept. Make each page answer a different reader question "
                    "at a glance. Write natural headlines in the reader's language. Make essential details "
                    "large and clear. Keep text and data as editable parts. Honor any further editability requirements. "
                    "Allow for CJK width. All text incl. captions >=16pt unless "
                    "specified. No meta captions. Combine repeated facts. Never infer counts from limits. "
                    "Only write inside the workspace, even if a handoff suggests a temporary directory. " + method)
        if role in {"QA", "REVIEW"}:
            return ("Check the actual output against the visual request. Locate the subject-specific artwork "
                    "in the slide objects or an authorized in-project source. Check captions against the "
                    "original request. Verify stated counts, not just limits. A drawing is not evidence "
                    "of an offering. Flag comparisons across "
                    "incompatible periods or denominators. Keep review and correction "
                    "instructions within the workspace. Cite slide numbers and objects, never require "
                    "a temporary generator. If a requested illustration is missing, identify "
                    "the page and supporting evidence. Estimates of text width alone cannot establish "
                    "overlap. Missing preview alone is not evidence of a defect. A drawing can use only "
                    "simple shapes. Do not require a specific shape type, drawing method or grid unless "
                    "explicitly requested. When shape metadata is inconclusive, verify the saved slide "
                    "objects before returning a major finding.")
    if "ui" in targets:
        if role in {"SA", "SD"}:
            return ("Keep handoff short. Identify the main choice and the facts to compare. Propose one "
                    "subject-specific interaction: what a person touches, what changes, what that proves. "
                    "Leave layout to the maker. Don't add features or copy.")
        if role in {"RD", "SD/RD", "SW", "WR", "ED"}:
            return ("You own the composition. Preserve existing UI and functional density in tools. For a new "
                    "branded site or game, turn the subject's physical process into the interface. Compose "
                    "a prominent original SVG or canvas scene in the first viewport: distinctive silhouette, "
                    "material texture, light and fine working parts. Make choices visibly change the scene. "
                    "Keep comparable facts aligned, no decorative card grids. On mobile crop art, not text. "
                    "Keep the first action in reach. Show the result and undo beside the action without hunting. "
                    "Keep disabled text readable. Support keyboard and reduced motion. After reset or cancel "
                    "remove stale controls from layout and keyboard focus, restore focus and verify reuse.")
        if role in {"QA", "REVIEW"}:
            return ("Trace the main interaction through selection, undo and a second choice with keyboard and "
                    "touch. Check sticky regions, first action and visible feedback on short screens. Look for "
                    "concrete evidence of the requested visual identity in the actual output. Cite specific "
                    "defects only. Do not block on taste or a preview delegated to the host.")
    if role in {"SA", "SD"}:
        return ("Keep handoff short. Resolve facts from supplied data first. Describe what the viewer "
                "must see or do. Leave composition to the maker unless the user specified it.")
    if role in {"RD", "SD/RD", "SW", "WR", "ED"}:
        return ("You own the composition. Treat prior visual suggestions as options within approved scope. "
                "In new work make the subject visible through a specific object, action or relationship drawn "
                "from the material. Integrate it into the main comparison or interaction. Color, generic boxes "
                "and title alone cannot do that. Cite the result and where to find it in one sentence.")
    if role in {"QA", "REVIEW"}:
        return ("Locate the maker's claimed visual in the actual output. Check how it explains the user's "
                "subject or action. A design description alone proves nothing. Report concrete gaps with "
                "locations, preserve working choices and distinguish unviewed output from a defect.")
    return ""


def story(request, summary):
    """Share the analyst's verified audience, mood and subject across all design decisions."""
    result = []
    # Some analysts return one paragraph, even when asked for one line per idea.
    summary = re.sub(r"(?<=[。；.!?])[^\S\n]*(?=(?:設計依據|設計方向|Design direction)\s*[一二三123ABC]?\s*[:：])",
                     "\n", summary or "", flags=re.I)
    basis = re.search(r"(?m)^\s*設計依據\s*[:：](.*)$", summary)
    anchors = []
    if basis:
        anchors = [q for q in re.findall(r"「([^」]{1,48})」", basis[1]) if q in request][:3]
    for line in summary.splitlines():
        match = re.fullmatch(r"\s*(?:(?:[-*]|\d+[.)、])\s*)?(?:設計方向|Design direction)\s*[一二三123ABC]?\s*[:：]\s*(.{3,180})", line, re.I)
        if not match:
            continue
        point = match[1].strip()
        quotes = re.findall(r"「([^」]+)」", point)
        if not (anchors or quotes) or any(q not in request for q in quotes):
            continue
        prefix = " ".join(f"「{q}」" for q in anchors if q not in point)
        line = f"{prefix} · {point}" if prefix else point
        if line not in result:
            result.append(line)
    return result[:3]


def direction(requirement, plan=None):
    targets = formats(requirement) if kinds(requirement) else []
    for phase in (plan or {}).get("phases", []):
        if phase_kinds(phase):
            targets.extend(phase_formats(phase))
    if not set(targets) & {"ui", "word", "pdf", "slides"}:
        return []
    return story(requirement, (plan or {}).get("summary"))


def task_direction(hub, project, task, requirement):
    if not set(formats(requirement, root=hub.task_root(project, task))) & {"ui", "word", "pdf", "slides"}:
        return []
    if phase := hub._phase_run_of_task(project, task):
        goal, _, _, plan = hub._bound_phase(phase)
        return direction(goal["requirement"], plan)
    row = hub.store.one(
        "SELECT json_extract(result,'$.report.summary') AS summary FROM agent_executions "
        "WHERE project_id=? AND task_id=? AND role='SA' AND status='SUCCEEDED' ORDER BY created DESC,rowid DESC LIMIT 1",
        (project,task))
    return story(requirement, row["summary"]) if row else []


_OTHER_DESIGN = (
    "Preserve the existing brand and the user's constraints. For new designs or redesigns, silently "
    "compare two different compositions anchored in the audience's actual decision. Pick the one that "
    "communicates the subject even without its logo. Let a distinctive detail from the material shape "
    "the hierarchy, imagery and natural copy. Derive one direction from how the audience uses the result, "
    "the other from the material or process. Vary structure, imagery and rhythm. Reject the first "
    "literal genre motif and its stock palette unless requested. Choose a precise point of view, "
    "use original craft, legible type, whitespace and contrast. Keep natural copy factual. "
    "Apply matching guides within permissions. "
    "Do not control an active desktop window. "
)
INSPECTION = (
    "Use a headless renderer in the workspace. Inspect the rendered result at delivery size, "
    "correct visible defects and recheck. Use evidence tags only after actual inspection. Report missing evidence honestly. A build cannot prove visual quality."
)
CHECK = {
    "ui": "Prioritize the primary action. Exercise it in the running interface. Check focus, loading, empty and error states, "
          "readability, clipping and responsive layout. View desktop (>=960px wide) and narrow (<=600px wide) "
          "screenshots. Check keyboard operation, wrapped headings, and mobile instructions. Name the action or field instead of pointing left or right. Report VISUAL_UI: followed by both sizes, the action tested and its observed result.",
    "slides": "Deliver editable slides. Build a narrative with one takeaway per slide. Use evidence-led titles, "
              "vary composition with the argument and keep margins consistent. Render and view every slide. "
              "Specify actual installed Latin and CJK font families, including for numbers. Leave extra width for "
              "font substitution. Keep numbers with their units on one line. Check the final exported pages for "
              "collisions and isolated punctuation. If editable charts are requested, verify native chart parts "
              "and embedded workbook data in the final PPTX. Compare series, labels and units to the source. "
              "Do not rebuild from scratch on a layout error. Adjust the affected text boxes and verify again. "
              "Report VISUAL_SLIDES: N followed by observations, N = slides viewed.",
    "document": "Use headings, captions and breaks to guide reading. For charts choose a scale that preserves "
                "comparisons, label units and verify figures against source data. Render and view every page or "
                "sheet. Check clipping, legibility and print layout. Report VISUAL_DOCUMENT: N followed by "
                "observations, N = pages or sheets viewed.",
}


def guidance(types, design=DESIGN):
    return design + INSPECTION + " " + " ".join(CHECK[k] for k in types) if types else ""


def external_inspection(text):
    """Only delegate a preview when explicitly assigned. A second reviewer alone is insufficient."""
    return bool(re.search(
        r"(?<!不)(?<!勿)(?<!無須)(?:只由外部|交由外部|全由外部)(?:驗收|檢查)|"
        r"外部驗收程式會統一檢查實際畫面|external verifier (?:only|alone)|"
        r"do not (?:render|preview)|不要(?:渲染|預覽)", text, re.I))


def relative_date_hint(request):
    """Copy supplied scheduling language in a publication. Never schedule an action from it."""
    if not re.search(
        r"下(?:個|个)?(?:禮拜|星期|週|周)[一二三四五六日天]|明天|後天|后天|"
        r"\b(?:tomorrow|next (?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", request, re.I
    ) or re.search(r"確切日期|實際日期|具体日期|年月日|換算.*日期|(?:exact|absolute|calendar) date", request, re.I):
        return ""
    return (
        " Keep relative dates verbatim. Do not invent a date or ask for one."
    )


def _period_hint(request):
    """Ground ambiguous Chinese duration phrases in the actual labels of a supplied series."""
    for unit, maximum in (("月", 12), ("季", 4), ("週", 52)):
        labels = re.findall(rf"(?<![\d.])([1-9]\d?)\s*{unit}\s*[:：]?\s*(?=[+-]?\d)", request)
        n = len(labels)
        if not 2 <= n <= 12 or len(set(labels)) != n or any(int(x) > maximum for x in labels):
            continue
        numeral = "零一二三四五六七八九"[n] if n < 10 else ("十", "十一", "十二")[n - 10]
        if not re.search(rf"(?:比較|比较|對比|对比|分析|呈現|呈现|顯示|显示)\s*(?:這|这)?{numeral}{unit}", request):
            continue
        names = ", ".join(x + unit for x in labels)
        return (f" The {n} supplied periods are {names}. Read {numeral}{unit} in the comparison as "
                "their count unless another date is explicitly requested. Do not add missing-data "
                "placeholders for unrequested periods.")
    return ""


def brief(targets, request="", *, external=False, planning=False, points=(), reader=False, single_maker=False):
    if not targets:
        return ""
    scoped = [t for t in targets if t in {"ui", "slides", "word", "pdf"}]
    design = _OTHER_DESIGN
    if scoped:
        design = DESIGN + "".join(_SPECS[t] for t in _kinds(scoped))
        if single_maker and not planning and targets == ["slides"]:
            design = (
                "Respect the existing brand and explicit constraints. Never control desktop windows. "
                "Let the subject determine the artwork, typography and whitespace. Imagine two ways "
                "to tell this story, choose one that would make little sense for another subject. "
                "Carry its distinctive visual language through the evidence and closing pages. "
                "Choose the medium freely within the brief. Build texture into the subject itself. "
                "Disable default shape outlines and shadows unless intentional. "
                "Vary distance, density and composition to match the reader's changing task. "
                "Make an exercise solvable before revealing its answer. Keep production notes off the slide. "
                "A reader should learn something from the image even with all text covered. "
                "Use natural spoken copy, strong text contrast and room for font fallback. "
                "Keep one unit per series, no invented categories. ")
        if planning:
            if scoped == ["slides"]:
                # A maker's palette, grid or drawing technique is not a user acceptance criterion.
                design = ("Preserve the brand and explicit instructions. Set acceptance criteria from "
                          "the requested facts, decisions and output only. Put visual ideas in the summary "
                          "as suggestions. Do not impose a grid, specific scenes, slide order, fonts, "
                          "palette or exact layouts unless the user specified them. ")
            design += DIRECTION_REQUEST
            if "slides" in targets and original_deck(request):
                design += composition_brief(request, "PM")
            if "ui" in targets and visual_identity(request):
                design += identity_focus("PM")
            if "slides" in targets:
                design += (" State the reader's decision, what to compare and what the visuals must explain. "
                           "Leave page counts, colors and layouts open unless specified by the user. "
                           "Describe the reader's journey. Do not turn suggested visuals into acceptance "
                           "criteria or prescribe objects unless explicitly requested. "
                           "Plan only requested outputs, never a generator outside the workspace.")
                if requested_artwork(request):
                    design += " Preserve the requested artwork and editability. Let the artist decide its form. "
        elif points:
            design += " Design direction: " + " ".join(points) + " "
    if external and scoped:
        # An independent final check does not prohibit the author from seeing a draft.
        # Explicit external-only instructions still apply to every role.
        if reader and scoped == ["slides"] and not external_inspection(request):
            text = design + (
                "Final preview assigned externally. The maker should inspect the draft before handoff "
                "with available noninteractive tools. Never control desktop apps. "
                "Verify source, layout and data. Report any unviewed pages honestly. ")
        else:
            text = design + "Preview assigned externally. Do not render. Check sources, structure and data. Report inspection pending. "
        if "slides" in targets:
            text += "Verify native charts and workbook values. Allow font fallback. "
    elif external:
        # Never send both a command to render and a command to delegate the same renders.
        text = design + (
            "Rendering and visual inspection have been assigned externally. Do not launch a browser, "
            "take screenshots, render or preview. Check source, data, accessibility and output structure together without printing entire files. "
            "Report visual inspection pending without evidence tags. ")
        if "slides" in targets:
            text += ("Check native charts and embedded workbook values for editable charts. Allow font fallback "
                     "and keep numbers with units. ")
    else:
        text = guidance(_kinds(targets), design)
    if not scoped and external:
        text += ("For self-contained files, write directly, share repeated structures and run permitted "
                 "source checks in the same operation when possible. Avoid unrequested scaffolding. ")
    if "ui" in targets:
        text += (" Preserve keyboard access and focus. On mobile keep the first choice in view. Keep values and units "
                 "together, reflow adjacent controls first.")
        if re.search(r"遊戲|游戏|\bgame\b", request, re.I):
            text += (" Keep progress visible on the playfield. Let outcomes transform the object in place. "
                     "For immediate replay, start a running round and verify the next scoring input works "
                     "without pressing Start again. Resetting counters alone is insufficient.")
    if not scoped and "sheet" in targets:
        text += (" Use one source of truth across files. Prefer native editable elements. Reopen saved files "
                 "and reconcile figures independently. Where advice is requested, tie it to a specific "
                 "observation and its limits.")
    elif "word" in targets or "sheet" in targets:
        text += " Reopen saved files and reconcile figures. Prefer native editable elements."
    if "slides" in targets:
        text += _period_hint(request)
        text += (" Show stories with original scenes, trends with scaled charts, procedures with illustrated steps. "
                 "Link each proposed change to evidence and a way to check it without inventing targets. "
                 "Verify contrast, slide geometry and enumerated data including units. Never invent facts.")
    if "sheet" in targets:
        text += " Separate inputs and results. Use consistent number formats and inspect formulas and print areas."
    if "graphic" in targets or "banner" in targets:
        text += (" Check the visual hierarchy, crop, typography and legibility at actual placement "
                 "size. Count each standalone image as a page.")
    return text


def visual_check(bridge, run, plan, root):
    """Only count evidence tied to the latest successful build of each relevant stage."""
    from .delivery import records

    project, goal = run["project_id"], run["goal_id"]
    request = bridge.store.one("SELECT requirement FROM goals WHERE project_id=? AND id=?", (project, goal))
    targets = {p["id"]: phase_kinds(p) for p in plan["phases"]}
    needed = set(kinds(request["requirement"] if request else "")) | {t for ts in targets.values() for t in ts}
    if not needed:
        return []
    rows = bridge.store.all(
        "SELECT p.phase_id,e.id,e.role,json_extract(e.result,'$.invocation.resources.visual_views') AS views,"
        "json_extract(e.result,'$.untracked_files') AS added,json_extract(e.result,'$.changed_files') AS changed,"
        "json_extract(e.result,'$.delivery.files') AS products,"
        "json_extract(e.result,'$.report.summary') AS summary FROM goal_phase_runs p JOIN agent_executions e "
        "ON e.project_id=p.project_id AND e.task_id=p.task_id WHERE p.goal_run_id=? AND e.status='SUCCEEDED' "
        "AND e.role IN ('RD','SD/RD','REVIEW','QA') ORDER BY e.created,e.rowid", (run["id"],))
    checks = []
    for kind in sorted(needed):
        phases = [phase for phase, ts in targets.items() if kind in ts]
        for phase in phases or [None]:
            current = []
            for row in rows:
                if phase and row["phase_id"] != phase:
                    continue
                if row["role"] in ("RD", "SD/RD"):
                    current.clear()
                current.append(row)
            files = set()
            if kind != "ui":
                for row in current:
                    for key in ("added", "changed", "products"):
                        files.update(json.loads(dict(row).get(key) or "[]"))
                if not files and len(phases) <= 1 and kind == "slides":
                    files.update(records(bridge, project, goal))
            phase_data = next((p for p in plan["phases"] if p["id"] == phase), {})
            scope = " ".join([request["requirement"] if request else "", phase_data.get("scope", ""),
                              *(a.get("statement", "") for a in phase_data.get("acceptance", []) if isinstance(a, dict))])
            proof = []
            for row in current:
                count = inspected(kind, row["summary"] or "", row["views"], files, root, scope)
                if count:
                    proof.append({"execution": row["id"], "views": row["views"], "reported": count})
            checks.append({"kind": kind, "phase": phase, "evidence": proof})
    return checks


def inspected(kind, text, views, files, root, scope=""):
    """A report needs independent view events. Never use one set for several deliverables."""
    if type(views) is not int or views <= 0:
        return 0
    matches = list(re.finditer(r"VISUAL_(UI|SLIDES|DOCUMENT):[ \t]*([^\n]+)", text))
    counts = {}
    for item in matches:
        label, notes = item[1].lower(), item[2].strip()
        if label in counts or re.search(r"not (?:tested|viewed|verified)|unverified|未(?:檢視|驗證|測試)", notes, re.I):
            return 0
        if label == "ui":
            size = r"(\d{3,4})\s*[×x]\s*\d{3,4}"
            widths = [int(w) for w in re.findall(size, notes)]
            if not widths or min(widths) > 600 or max(widths) < 960:
                return 0
            notes = re.sub(size, "", notes)
            counts[label] = 2
        else:
            number = re.match(r"([1-9]\d{0,8})\s+(.+)", notes)
            if not number:
                return 0
            counts[label], notes = int(number[1]), number[2]
        if len(notes.strip()) < 8:
            return 0
    if kind not in counts or sum(counts.values()) > views:
        return 0
    if kind == "ui":
        return 2
    extension, pattern = ((".pptx", r"ppt/slides/slide\d+\.xml") if kind == "slides" else
                          (".xlsx", r"xl/worksheets/sheet\d+\.xml"))
    paths = [name for name in files if name.lower().endswith(extension)]
    if not paths:
        return 0 if kind == "slides" else counts[kind]
    try:
        pages = 0
        chart = False
        for path in paths:
            with zipfile.ZipFile(safe_path(root, path)) as package:
                units = {n for n in package.namelist() if re.fullmatch(pattern, n)}
                if not units:
                    return 0
                pages += len(units)
                names = package.namelist()
                if (any(re.fullmatch(r"ppt/charts/chart\d+\.xml", n) for n in names)
                        and any(n.startswith("ppt/embeddings/") and n.lower().endswith(".xlsx") for n in names)):
                    chart = True
        if kind == "slides" and native_chart_requested(scope) and not chart:
            return 0
    except (OSError, ValueError, BridgeError, zipfile.BadZipFile):
        return 0
    return pages if pages == counts[kind] else 0


def native_chart_requested(scope):
    scope = re.sub(r"(?:不用|不要|不需要?|無需)\s*(?:原生|可編輯)|"
                   r"\b(?:without|no|do not (?:use|need)) (?:an? )?(?:editable|native)\b", "", scope, flags=re.I)
    return bool(re.search(r"(?:原生|可編輯)[^。；\n]{0,30}(?:圖表|長條圖|折線圖|圓餅圖)|"
                          r"\b(?:editable|native) (?:bar |line |pie )?charts?\b", scope, re.I))
