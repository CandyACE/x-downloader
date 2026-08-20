# xdl 开发指南

## 环境与验证

- 要跑完整本地检查，安装开发依赖：`pip install -e ".[dev]"`。Python 最低版本为 3.10。
- 基础安装刻意不包含 AI/ML 依赖；涉及 CLIP 或向量检索时使用 `pip install -e ".[dev,ai]"`。AI 相关逻辑必须仍能在未安装这些依赖时导入并给出明确错误。
- CI 的基础矩阵为 Python 3.10、3.11、3.12，覆盖 Linux、Windows、macOS；验证顺序为 `ruff check .` 后 `pytest -v`。AI extras 仅在 Linux/Python 3.11 额外安装并运行测试。
- 聚焦测试可用 `pytest tests/test_client.py -k cursor`；pytest 已配置 `asyncio_mode = "auto"`，不要手动管理测试事件循环。
- Ruff 目标为 Python 3.10，行宽 100；启用 `E`、`F`、`W`、`I`，但忽略 `E501`。

## CLI 与配置

- 安装入口是 `xdl.cli:main`；命令必须在 `xdl/cli.py` 导入并通过 `cli.add_command()` 注册。以该文件为实际命令清单，README 中的 `xdl convert` 示例当前未被注册。
- Cookie 及本地配置绝不提交。配置优先级是环境变量 > 当前工作目录的 `.env` > `~/.x-downloader/config.json` > 内置默认值；`X_AUTH_TOKEN`、`X_CT0`、`X_PROXY`、`X_CONCURRENCY` 等环境变量会覆盖下层配置。
- X 前端更新后，GraphQL query ID 可能失效并导致 400/404。优先用 `xdl update-ids` 更新；默认 ID 位于 `xdl/config.py`。

## 结构与约束

- 网络路径保持异步：`xdl/client.py` 使用 `httpx.AsyncClient`，下载由 `xdl/downloader.py` 调度；Pillow、ffmpeg 等 CPU/阻塞工作放进 `asyncio.to_thread()`。
- `user` 和 `likes` 的公共扫描、续传、增量逻辑在 `xdl/commands/_feed.py` 的 `FeedSpec` / `run_feed()`。新增同类 feed 命令应复用它，而非复制分页和下载循环。
- 当前 `user`、`likes` 与 `tweet` 实际上都要求 `--db`，并使用 `SQLiteStore` 保存媒体和游标；不要按 README 的旧“默认文件夹模式”说明实现新功能。
- SQLite 模式下 `xdl/store.py` 同时承担媒体 BLOB、嵌入和去重；`KVStore` 是游标/续传状态的抽象。修改存储接口时要同时考虑这些状态键。
- X API 返回结构由 `xdl/media_parser.py` 归一化为 `MediaItem`；解析变更应补充 `tests/test_media_parser.py` 的嵌套推文、图片、视频/GIF 覆盖。

## 前端与发布

- 画廊源码在 `frontend/`（Vue/Vite）。运行 `npm ci` 后在该目录执行 `npm run build`；Vite 会直接清空并重建 `xdl/static/dist/`，该目录才是 Python 包随发布携带、`xdl serve` 实际提供的资源。
- 发版由推送 `v*` 标签触发：Python 3.12 执行 `python -m build`，再上传 `dist/`；修改包数据或前端产物时应确认 wheel/sdist 包含所需文件。
