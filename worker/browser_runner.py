import base64
from typing import Optional
from playwright.async_api import Browser, BrowserContext, Page, async_playwright


_DISTILL_JS = """
() => {
  const interactiveSelector = [
    "a[href]",
    "button",
    "input",
    "textarea",
    "select",
    "[role='button']",
    "[role='link']",
    "[role='checkbox']",
    "[role='radio']",
    "[role='tab']",
    "[role='menuitem']",
    "[contenteditable='true']"
  ].join(",");

  const isVisible = (el) => {
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return false;
    const style = window.getComputedStyle(el);
    return style.display !== "none" && style.visibility !== "hidden" && parseFloat(style.opacity || "1") > 0;
  };

  let idx = 1;
  const lines = [];
  const elements = Array.from(document.querySelectorAll(interactiveSelector));

  for (const el of elements) {
    if (!isVisible(el)) continue;
    const id = `el_${idx++}`;
    el.setAttribute("data-agent-id", id);

    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute("role") || tag;
    const type = el.getAttribute("type") || "";
    const name = (
      el.getAttribute("aria-label") ||
      el.getAttribute("placeholder") ||
      el.innerText ||
      el.getAttribute("value") ||
      ""
    ).trim().replace(/\\s+/g, " ").slice(0, 80);

    const parts = [`[${id}]`, `<${tag}`];
    if (role !== tag) parts.push(`role="${role}"`);
    if (type) parts.push(`type="${type}"`);
    if (name) parts.push(`label="${name}"`);
    if (tag === "a" && el.getAttribute("href")) {
      parts.push(`href="${el.getAttribute("href").slice(0, 60)}"`);
    }
    parts.push("/>");
    lines.push(parts.join(" "));
  }

  const pageText = (document.body ? document.body.innerText : "")
    .replace(/\\s+/g, " ")
    .trim()
    .slice(0, 1200);

  return `URL: ${window.location.href}\\nTITLE: ${document.title}\\nTEXT: ${pageText}\\nINTERACTIVE_ELEMENTS:\\n${lines.join("\\n")}`;
}
"""


class BrowserRunner:
    def __init__(self, headless: bool = False) -> None:
        self.headless = headless
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None

    async def start(self, start_url: str) -> None:
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=self.headless)
        self._context = await self._browser.new_context(viewport={"width": 1280, "height": 800})
        self._page = await self._context.new_page()
        await self._page.goto(start_url, wait_until="domcontentloaded", timeout=30000)

    async def stop(self) -> None:
        if self._context is not None:
            await self._context.close()
            self._context = None
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
        self._page = None

    def _require_page(self) -> Page:
        if self._page is None:
            raise RuntimeError("Browser page is not initialized.")
        return self._page

    async def get_distilled_dom(self) -> str:
        page = self._require_page()
        return await page.evaluate(_DISTILL_JS)

    async def take_screenshot_base64(self) -> Optional[str]:
        page = self._require_page()
        raw = await page.screenshot(type="png", full_page=False)
        return base64.b64encode(raw).decode("ascii")

    async def _resolve_locator(self, element_id: Optional[str]):
        page = self._require_page()
        if not element_id:
            raise ValueError("element_id is required for this browser action.")
        clean_id = element_id.strip("[]")
        by_attr = page.locator(f'[data-agent-id="{clean_id}"]')
        if await by_attr.count() > 0:
            return by_attr.first
        return page.locator(element_id).first

    async def execute_action(
        self,
        action: str,
        element_id: Optional[str] = None,
        value: Optional[str] = None,
    ) -> str:
        page = self._require_page()

        if action == "goto":
            if not value:
                raise ValueError("goto action requires a target URL in value.")
            await page.goto(value, wait_until="domcontentloaded", timeout=30000)
            return f"Navigated to {page.url}"

        if action == "click":
            locator = await self._resolve_locator(element_id)
            await locator.click(timeout=10000)
            return f"Clicked {element_id} on {page.url}"

        if action == "fill":
            locator = await self._resolve_locator(element_id)
            await locator.fill(value or "", timeout=10000)
            return f"Filled {element_id} with '{value or ''}'"

        if action == "select":
            locator = await self._resolve_locator(element_id)
            await locator.select_option(value or "", timeout=10000)
            return f"Selected option '{value or ''}' on {element_id}"

        if action == "press":
            key = value or "Enter"
            if element_id:
                locator = await self._resolve_locator(element_id)
                await locator.press(key, timeout=10000)
            else:
                await page.keyboard.press(key)
            return f"Pressed key '{key}'"

        if action == "finish":
            return f"Goal completed on {page.url}: {value or 'done'}"

        if action == "fail":
            raise RuntimeError(value or "Agent declared task failure.")

        raise ValueError(f"Unsupported action: {action}")
