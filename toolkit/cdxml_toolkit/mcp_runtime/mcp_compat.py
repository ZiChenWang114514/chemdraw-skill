"""MCP Python SDK 1.x and 2.x helpers. The one copy lives beside the core server."""

from __future__ import annotations

from cdxml_toolkit.mcp_server._compat import (  # noqa: F401
    SUPPORTED_MCP_MAJORS,
    install_legacy_fastmcp_alias,
    sdk_major,
    sdk_version,
    server_class,
    tool_error_class,
)
