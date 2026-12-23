"""Observe a local page without changing it or sending anything to the model."""
import re
import time

MAX_WAIT = 8.0
QUIET = 0.8
# Look for visible progress labels rather than matching prose mentioning a loading state.
PENDING = re.compile(
    r"(?:^|\n)\s*(?:(?:正在)?(?:送出|提交|載入|加载|處理|处理|傳送|傳輸|發送|发送|儲存|保存|上傳|上传|讀取|查詢|等待|報名|預約)中"
    r"|正在(?:送出|提交|載入|處理|傳送|儲存|等待)|請稍候|请稍候|please wait|loading|processing|sending|submitting|saving|uploading)"
    r"(?=[\s.…。，,！!：:]|$)", re.I)
SAMPLE = """() => {
  const visible = e => e.getClientRects().length && getComputedStyle(e).visibility !== "hidden"
    && getComputedStyle(e).opacity !== "0";
  return [
    document.body?.innerText || "",
    [...document.querySelectorAll('[aria-busy=true],progress:not([value]),[role=progressbar]:not([aria-valuenow])')].some(visible),
    [...document.querySelectorAll('button,input[type=submit],[role=status],[role=alert]')].filter(visible)
        .map(e=>e.innerText || e.value || e.getAttribute('aria-label') || '').join('\\n')
  ];
}"""


class PageActivity:
    """Track requests from before navigation, including ones that finish between samples."""

    def __init__(self, page):
        self.page = page
        self.pending = set()
        self.last_change = time.monotonic()
        page.on("request", self.begin)
        page.on("requestfinished", self.end)
        page.on("requestfailed", self.end)

    def begin(self, request):
        # Long-lived event streams don't signal completion of a page action.
        if request.resource_type not in ("eventsource", "websocket"):
            self.pending.add(request)
            self.last_change = time.monotonic()

    def end(self, request):
        if request in self.pending:
            self.pending.remove(request)
            self.last_change = time.monotonic()

    def settle(self, started):
        """Report a deadline with outstanding requests or visible progress."""
        from playwright.sync_api import Error

        previous = None
        changed = started
        while True:
            try:
                current = self.page.evaluate(SAMPLE)
            except Error as exc:
                if "Execution context was destroyed" not in str(exc) or time.monotonic() - started >= MAX_WAIT:
                    raise
                self.page.wait_for_timeout(80)
                continue
            now = time.monotonic()
            if previous is not None and previous != current:
                changed = now
            previous = current
            text, busy, controls = current
            progress = busy or PENDING.search(text) or PENDING.search(controls)
            if not self.pending and not progress and now - max(changed, self.last_change) >= QUIET:
                return 0
            remaining = MAX_WAIT - (now - started)
            if remaining <= 0:
                return int(MAX_WAIT) if progress or self.pending else 0
            self.page.wait_for_timeout(min(100, remaining * 1000))

