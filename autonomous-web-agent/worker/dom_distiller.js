(() => {
  const interactiveSelector = [
    "a[href]",
    "button",
    "input:not([type='hidden'])",
    "select",
    "textarea",
    "[role='button']",
    "[role='link']",
    "[contenteditable='true']"
  ].join(",");

  let counter = 1;
  const lines = [];

  function isVisible(el) {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return (
      rect.width > 0 &&
      rect.height > 0 &&
      style.visibility !== "hidden" &&
      style.display !== "none"
    );
  }

  function describeElement(el, id) {
    const tag = el.tagName.toLowerCase();
    const attrs = [];
    const text = (el.innerText || el.value || "").trim().replace(/\s+/g, " ").slice(0, 60);

    for (const attr of ["id", "name", "type", "placeholder", "aria-label", "role"]) {
      const val = el.getAttribute(attr);
      if (val) attrs.push(`${attr}="${val.slice(0, 40)}"`);
    }

    const attrStr = attrs.length ? " " + attrs.join(" ") : "";
    const textStr = text ? ` "${text}"` : "";
    return `[${id}] <${tag}${attrStr}>${textStr}`;
  }

  document.querySelectorAll(interactiveSelector).forEach((el) => {
    if (!isVisible(el)) return;
    const id = counter++;
    el.setAttribute("data-agent-id", String(id));
    lines.push(describeElement(el, id));
  });

  return lines.join("\n");
})();