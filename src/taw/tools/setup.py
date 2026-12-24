"""Built-in tool catalog assembly shared by CLI and API runtimes."""

from __future__ import annotations

from collections.abc import Callable

from taw.adapters.browser_driver import Browser, choose_browser
from taw.adapters.sandbox import choose_sandbox
from taw.adapters.test_runner import choose_test_runner
from taw.domain.execution import Capabilities
from taw.tools.action_tools import register_action_tools
from taw.tools.browser_tool import register_browser_tool
from taw.tools.builtin import register_builtin_tools
from taw.tools.catalog import ToolCatalog
from taw.tools.delegate_tool import register_delegate_tool
from taw.tools.disclosure import register_more_tools
from taw.tools.memory_tools import register_memory_tools
from taw.tools.shell_tool import register_shell_tool
from taw.tools.skill_tools import register_skill_tools
from taw.tools.table_tool import register_table_tool
from taw.tools.test_tool import register_test_tool


def build_catalog(
    setting: Callable[[str], str],
) -> tuple[ToolCatalog, Capabilities, Capabilities, Browser]:
    """The built-in tools; shell, tests and browser only where they can run (5.15, 5.16, 5.25)."""
    catalog = ToolCatalog()
    register_builtin_tools(catalog)
    tests = register_test_tool(catalog, choose_test_runner(setting))
    register_action_tools(catalog, tests=tests.available)
    register_memory_tools(catalog)
    register_skill_tools(catalog)
    register_table_tool(catalog)
    register_delegate_tool(catalog)
    sandbox = register_shell_tool(catalog, choose_sandbox(setting), tests=tests.available)
    register_more_tools(catalog)  # after every grouped tool, so it names only what exists
    browser = choose_browser(setting)
    register_browser_tool(catalog, browser)
    return catalog, sandbox, tests, browser
