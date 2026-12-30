"""Unit tests for filesystem tools, system tools, and tool registry."""

import os
from pathlib import Path

import pytest

from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.schemas.tool import ToolUpdate
from app.tools.base.tool_context import ToolContext
from app.tools.filesystem.directory_manager import DirectoryManagerTool
from app.tools.filesystem.file_manager import FileManagerTool
from app.tools.filesystem.file_reader import FileReaderTool
from app.tools.filesystem.file_search import FileSearchTool
from app.tools.filesystem.file_writer import FileWriterTool
from app.tools.registry import build_default_tool_registry
from app.tools.system.process_manager import ProcessManagerTool
from app.tools.system.resource_monitor import ResourceMonitorTool
from app.tools.system.system_info import SystemInfoTool


@pytest.mark.unit
def test_filesystem_tools_confined_crud_and_search(tmp_path: Path) -> None:
    ctx = ToolContext(allowed_roots=(tmp_path,))
    dir_tool = DirectoryManagerTool()
    writer = FileWriterTool()
    reader = FileReaderTool()
    searcher = FileSearchTool()
    manager = FileManagerTool()

    # Create directory and file
    dir_res = dir_tool.execute(dir_tool.validate_parameters({"action": "create", "path": "docs"}), ctx)
    assert dir_res.success is True

    write_res = writer.execute(
        writer.validate_parameters({"path": "docs/note.txt", "content": "hello automation", "mode": "create"}),
        ctx,
    )
    assert write_res.success is True

    with pytest.raises(ConflictError):
        writer.execute(
            writer.validate_parameters({"path": "docs/note.txt", "content": "dup", "mode": "create"}),
            ctx,
        )

    read_res = reader.execute(reader.validate_parameters({"path": "docs/note.txt"}), ctx)
    assert read_res.data["content"] == "hello automation"

    search_res = searcher.execute(
        searcher.validate_parameters({"directory": ".", "pattern": "*.txt", "contains": "automation"}),
        ctx,
    )
    assert search_res.data["count"] == 1

    # Copy, stat, move, delete
    copy_res = manager.execute(
        manager.validate_parameters(
            {"action": "copy", "source": "docs/note.txt", "destination": "docs/copy.txt"}
        ),
        ctx,
    )
    assert copy_res.success is True
    stat_res = manager.execute(manager.validate_parameters({"action": "stat", "source": "docs/copy.txt"}), ctx)
    assert stat_res.data["size_bytes"] > 0

    del_res = manager.execute(manager.validate_parameters({"action": "delete", "source": "docs/copy.txt"}), ctx)
    assert del_res.success is True

    # Confined escape rejected
    with pytest.raises(PermissionDeniedError):
        reader.execute(reader.validate_parameters({"path": "../../outside.txt"}), ctx)


@pytest.mark.unit
def test_system_tools_return_live_metrics(tmp_path: Path) -> None:
    ctx = ToolContext(allowed_roots=(tmp_path,))

    sys_tool = SystemInfoTool()
    sys_res = sys_tool.execute({}, ctx)
    assert sys_res.success is True
    assert sys_res.data["cpu_cores_logical"] >= 1

    res_tool = ResourceMonitorTool()
    res_out = res_tool.execute({}, ctx)
    assert res_out.success is True
    assert res_out.data["memory_total_mb"] > 0

    proc_tool = ProcessManagerTool()
    list_res = proc_tool.execute(proc_tool.validate_parameters({"action": "list", "limit": 5}), ctx)
    assert len(list_res.data["processes"]) <= 5

    inspect_res = proc_tool.execute(
        proc_tool.validate_parameters({"action": "inspect", "pid": os.getpid()}),
        ctx,
    )
    assert inspect_res.data["pid"] == os.getpid()

    with pytest.raises(NotFoundError):
        proc_tool.execute(proc_tool.validate_parameters({"action": "inspect", "pid": 99999999}), ctx)


@pytest.mark.unit
def test_tool_registry_sync_preserves_enabled_state(db_session) -> None:
    registry = build_default_tool_registry()
    records = registry.sync_to_database(db_session)
    assert len(records) == 13

    # High-risk newly registered tools start disabled by default
    by_name = {rec.name: rec for rec in records}
    assert by_name["filesystem_organizer"].enabled is False
    assert by_name["windows_input"].enabled is False

    updated = registry.update_record(db_session, "file_reader", ToolUpdate(enabled=False))
    assert updated.enabled is False

    # Re-sync must not reset user disabled state
    registry.sync_to_database(db_session)
    refetched = registry.get_record(db_session, "file_reader")
    assert refetched.enabled is False
