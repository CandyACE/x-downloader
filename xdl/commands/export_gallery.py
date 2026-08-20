"""'export-gallery' 命令 - 将 SQLite DB 导出为 .xgal 二进制格式。"""
from __future__ import annotations

from pathlib import Path

import click

from .._helpers import console


@click.command("export-gallery")
@click.argument("db_path", type=click.Path(exists=True))
@click.option("-o", "--output", default=None, help="输出路径（默认：同名 .xgal）")
@click.option(
    "--update",
    "update_path",
    type=click.Path(exists=True, dir_okay=False),
    default=None,
    help="增量更新已有 .xgal，只写入其中缺少的媒体。",
)
def cmd_export_gallery(db_path: str, output: str | None, update_path: str | None) -> None:
    """将 SQLite 画廊 DB 导出为 .xgal 二进制格式（供鸿蒙 App 读取）。"""
    from rich.progress import (
        BarColumn,
        Progress,
        SpinnerColumn,
        TaskProgressColumn,
        TextColumn,
        TimeElapsedColumn,
    )

    from ..format.xgal_writer import update_xgal, write_xgal

    db = Path(db_path).expanduser().resolve()
    if output and update_path:
        raise click.UsageError("--output 和 --update 不能同时使用。")
    out = (
        Path(update_path).expanduser().resolve()
        if update_path
        else Path(output).expanduser().resolve() if output else db.with_suffix(".xgal")
    )

    console.print(f"[cyan]导出中:[/cyan] {db}")
    console.print(f"[cyan]输出到:[/cyan] {out}")

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("打包媒体数据…", total=None)

        def on_progress(description: str, current: int, total: int) -> None:
            progress.update(task, description=description, completed=current, total=total)

        if update_path:
            count = update_xgal(db, out, progress_cb=on_progress)
        else:
            count = write_xgal(db, out, progress_cb=on_progress)

    size_mb = out.stat().st_size / 1048576
    console.print(
        f"\n[green]✓ 完成[/green] {count} 个媒体，{size_mb:.1f} MB\n"
        f"  [dim]{out}[/dim]"
    )
