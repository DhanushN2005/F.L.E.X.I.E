from typing import Any

from adapters.browser_adapter import LegacyBrowserAdapter
from agents.base import BaseAgent
from engines.browser import BrowserEngine


class BrowserAgent(BaseAgent):
    """Browser agent receiving browser-automation task events and orchestrating through legacy adapters."""
    def __init__(self, browser_adapter: LegacyBrowserAdapter = None):
        super().__init__("browser", "Browser Automation Agent")
        self.adapter = browser_adapter or LegacyBrowserAdapter(BrowserEngine())

    @staticmethod
    def _brain(payload):
        """The running Flexie's brain; a second one would load its models and keys again."""
        brain = payload.get("brain")
        if brain is None:
            from core.brain import Brain
            brain = Brain()
        return brain

    def execute_task(self, payload: dict[str, Any]) -> str:
        action = payload.get("action", "").lower().strip()
        target = payload.get("target", "").strip()
        value = payload.get("value", "").strip()

        self.logger.info(f"BrowserAgent executing action: {action} on {target}")

        if "navigate" in action or "open website" in action:
            return self.adapter.navigate(target)
        elif "click" in action:
            return self.adapter.click(target)
        elif "fill" in action or "type" in action:
            return self.adapter.fill(target, value)
        elif "summary" in action or "summarize" in action:
            return self.adapter.get_summary(self._brain(payload))
        elif action == "multi_tab_research":
            return self.adapter.engine.multi_tab_research(target or value or "latest technology news", self._brain(payload))
        else:
            return f"Action '{action}' is not supported by BrowserAgent."
