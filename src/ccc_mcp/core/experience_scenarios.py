"""Ground optional form exercises in the request and the actual screen."""
import re

_FORM = re.compile(r"表單|填写|填寫|填入|未填|不填|漏填|空白送出|提交|送出|輸入|填錯|報名|預約|註冊|登入|"
                   r"下單|結帳|留言|訂閱|\b(?:forms?|input|fill|submit|register|registration|sign ?up|booking|checkout)\b", re.I)
_NEGATIVE = re.compile(r"(?:不需要?|不用|沒有|無|不要)\s*(?:提供|製作|加上)?(?:表單|輸入|送出|提交)|"
                       r"\b(?:no|without)\s+(?:a\s+)?forms?\b", re.I)
_CONTROLS = re.compile(r"(?m)^\s*-\s*(?:textbox|searchbox|combobox|listbox|spinbutton|radio|checkbox|slider)\b")
_FIELDS = ("input:not([type=hidden]):visible,textarea:visible,select:visible,[contenteditable=true]:visible,"
           "form:visible,[role=form]:visible")


def form_available(request, screen, page):
    return bool(_FORM.search(_NEGATIVE.sub("", request)) or _CONTROLS.search(screen)
                or page.locator(_FIELDS).count())


def invented_form(text, actions=()):
    return bool(_FORM.search(text) or any(a and a[0] == "fill" for a in actions if isinstance(a, list)))


def skip_form(flow, actions, screen):
    if not invented_form(flow, actions):
        return False
    if not actions:
        return True
    first = actions[0]
    if not isinstance(first, list) or not first:
        return False
    return first[0] == "fill" or (first[0] == "click" and len(first) > 1
                                  and invented_form(str(first[1])) and str(first[1]) not in screen)


_SUBMIT = re.compile(r"送出|提交|結帳|下單|\b(?:submit|checkout)\b", re.I)
_DISCREPANCY = re.compile(
    r"與需求不符|和需求不符|未依需求|不符合需求|需求(?:要求|指定)|位置不符|"
    r"(?:頁尾|頁首|footer|header).{0,45}(?:主內容|主區|main|放在|位於|放到|位置)|"
    r"(?:主內容|主區|main|放在|位於|放到|位置).{0,45}(?:頁尾|頁首|footer|header)", re.I)


def unsupported_submit(request, screen, flow, actions=()):
    """Adding to a list does not imply a separate checkout or submission."""
    return bool(_SUBMIT.search(flow + " " + str(actions)) and
                not _SUBMIT.search(_NEGATIVE.sub("", request)) and not _SUBMIT.search(screen))


def mismatch(issue):
    return issue.get("type") == "死路" and _DISCREPANCY.search(issue.get("observed", ""))


def same_placement(previous, issue):
    """A missing footer section can be described differently at the two widths."""
    if not (previous.get("type") == issue.get("type") == "和需求不符" and previous["width"] != issue["width"]):
        return False
    def labels(item):
        text = " ".join(str(item.get(k, "")) for k in ("observed", "expected", "flow"))
        if not (re.search("頁尾|footer", text, re.I) and re.search("主內容|主要內容|main", text, re.I)):
            return set()
        return set(re.findall(r"[「『“]([^」』”]{2,48})[」』”]", text))
    return bool(labels(previous) & labels(issue))


def pointer_action(page, action):
    """Resolve a named occurrence afresh for this viewport. Never infer a defect from a missed tap."""
    match action:
        case ["click", str(label), int(number)] if type(number) is int and number > 0:
            buttons = page.get_by_role("button", name=label, exact=True).filter(visible=True)
            # A product-specific accessible name may differ from the shared
            # visible label. Never replace an unambiguous name with a fuzzy match.
            if not buttons.count():
                buttons = page.get_by_role("button").filter(visible=True, has_text=re.compile(
                    r"^\s*" + re.escape(label) + r"\s*$"))
            if number > buttons.count():
                return None
            target = buttons.nth(number - 1)
            target.scroll_into_view_if_needed()
            point = target.evaluate("""e => {
                const rect = e.getBoundingClientRect();
                const x = Math.floor(rect.left + rect.width/2), y = Math.floor(rect.top + rect.height/2);
                return e.contains(document.elementFromPoint(x,y)) ? [x,y] : null;
            }""")
            return ["click_at", *point] if point else None
        case ["click_at", int(x), int(y)]:
            hit = page.evaluate("""([x,y]) => {
                const e = document.elementFromPoint(x,y);
                return !!e && (!!e.closest('button,a,input,textarea,label,select,summary,canvas,svg,video,' +
                    '[onclick],[tabindex],[contenteditable],[role=button],[role=link],[role=checkbox],[role=radio]') ||
                    getComputedStyle(e).cursor === 'pointer');
            }""", [x, y])
            return action if hit else None
    return action


def before_reset(action, screen, initial):
    """Keep transient state that disappears on cancellation without another browser step."""
    if not (len(action) == 2 and action[0] == "click"
            and re.search(r"取消|清除|重設|撤銷|返回|\b(cancel|clear|reset|undo|back)\b", str(action[1]), re.I)):
        return ""
    original = set(initial.splitlines())
    return "\n".join(line for line in screen.splitlines() if line not in original)[-500:]


def missing_capture(text):
    """A gap in the observer's own records is not evidence of a broken interaction."""
    return bool(re.search(
        r"(?:截圖|圖片|畫面紀錄).{0,15}(?:只拍到|未拍到|沒拍到|未涵蓋|只記錄|未記錄|未捕捉|沒有拍到)"
        r".{0,100}(?:無法|不能|難以)(?:確認|判斷|驗證)|"
        r"(?:無法|不能)(?:確認|驗證).{0,65}(?:缺少截圖|沒有截圖|沒拍到)|"
        r"(?:screenshot|capture).{0,70}(?:only shows|did not capture|does not show).{0,90}cannot verify",
        text, re.I))


def below_fold(issue, evidence):
    """A screenshot ends at the viewport. A scrollable page does not end there."""
    if not evidence.get("可往下捲動") or issue.get("type") != "外觀瑕疵":
        return False
    text = issue.get("observed", "")
    return bool(re.search(r"(?:畫面|螢幕|截圖|視窗)(?:的)?(?:下緣|下方|底端|底部|下邊緣)", text)
                and re.search(r"切掉|切到|截斷|不完整|被截|看不[到見]|只顯示", text)
                and not re.search(r"遮住|擋住|重疊|固定|無法捲|不能捲|捲到底|左右|右側", text))


def keyboard_only(case, page):
    """Do not spend the touch pass trying to tap a focus-only skip link."""
    actions = case.get("actions")
    if not isinstance(actions, list) or not actions:
        return False
    # A tap on Start followed by key presses is still a keyboard exercise.
    inputs = [a for a in actions if a not in (["read"], ["shot"])]
    if (len(inputs) > 1 and isinstance(inputs[0], list) and inputs[0][:1] == ["click"]
            and all(isinstance(a, list) and a[:1] == ["press"] for a in inputs[1:])
            and re.search(r"空白鍵|方向鍵|按鍵|\b(?:space(?:bar)?|arrows?)\b", case["flow"], re.I)):
        return True
    if re.search(r"鍵盤|keyboard|\btab\b", case["flow"], re.I) or all(
            isinstance(a, list) and a[:1] == ["press"] for a in actions):
        return True
    first = actions[0]
    if not isinstance(first, list) or len(first) < 2 or first[0] != "click" or not isinstance(first[1], str):
        return False
    return page.evaluate("""label => {
        const links = [...document.querySelectorAll('a[href^="#"]')].filter(a =>
          (a.getAttribute('aria-label') || a.textContent).trim() === label);
        return links.length === 1 && links.every(a => {
          const r = a.getBoundingClientRect(), s = getComputedStyle(a);
          return s.display !== 'none' && (r.top + scrollY < 0 || r.right <= 0 ||
            (r.width <= 1 && r.height <= 1) || s.clip !== 'auto' || s.clipPath !== 'none');
        });
    }""", first[1])


def replay_actions(request, actions):
    """For immediate replay, probe the same gameplay input without another start.

    Only repeat an action the observer chose and the user named. Never synthesize
    clicks for forms, arbitrary controls, or a reset to a menu.
    """
    if not isinstance(actions, list) or not re.search(r"遊戲|游戏|\bgame\b", request, re.I):
        return actions
    if not re.search(r"(?:重玩|再玩|重新開始).{0,10}(?:直接|立即|馬上|自動)|"
                     r"(?:immediate(?:ly)?|directly).{0,16}(?:replay|restart)|"
                     r"(?:replay|restart).{0,16}immediately", request, re.I):
        return actions
    steps = [a for a in actions if a != ["read"]]
    if len(steps) < 3 or not all(isinstance(a, list) and len(a) == 2 and isinstance(a[1], str)
                                 and a[0] in ("click", "press") for a in steps):
        return actions
    if steps[0][0] != "click" or not re.fullmatch("開始|开始|start|play", steps[0][1], re.I):
        return actions
    if steps[-1][0] != "click" or not re.fullmatch("重玩|再玩一次|重新開始|replay|restart|play again", steps[-1][1], re.I):
        return actions
    first = steps[1]
    if first[0] != "click" or first[1] not in request or first in (steps[0], steps[-1]):
        return actions
    if any(step != first for step in steps[1:-1]) or invented_form(first[1]):
        return actions
    return [*steps, first]
