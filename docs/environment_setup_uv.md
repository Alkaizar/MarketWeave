# 本机 Python 环境搭建记录（uv + Python 3.15）

> 记录日期：2026-12-04
> 适用范围：全局工具链 + Option（MarketWeave）项目 + Article（research-progress）项目
> 性质：操作记录与决策留痕，供后续复现、排错、换机器时参考

---

## 一、背景与决策

### 原状

- 项目实际使用 WorkBuddy 自带的全局 default 环境：
  - 解释器：`C:\Users\zky12\.workbuddy\binaries\python\envs\default\Scripts\python.exe`（Python 3.13.14）
  - 依赖库：`...\envs\default\Lib\site-packages`（578.6 MiB）
  - 合计约 670 MiB（含基础运行时 48 MiB）
  - `optionlab` 以 editable 方式注册，指向 `D:\WorkBuddy\Option`
- 缺点：全局共享、路径含 `zky12`、版本与 CI（3.11）不一致、混入大量非本项目库、无锁文件不可复现。

### 不考虑 Miniconda

评估过 `D:\miniconda3`（整体 5.39 GiB，含 `analysis` 3.15.2、`document` 3.12.16、`pkgs` 缓存 2.33 GiB）：

- 换过去**不省空间**，只是把约 670 MiB 从 C 盘搬到 D 盘；
- 已有环境缺 `pyarrow`、`Jinja2`、`PyYAML`，并非开箱即用；
- 会引入版本漂移，需重跑全部验证。结论：**不迁移到 Miniconda**。

### 目标方案（方案甲）

| 层 | 决策 |
|---|---|
| 包管理器 | uv 0.13.12（独立安装器） |
| 项目 Python | 精确版本 3.15.2 |
| 备用 Python | 3.12.16（当前最通用的稳定版，见下方说明） |
| 环境隔离 | 每个项目自带 `.venv`，不用全局共享环境 |
| CI | 后续升到 3.15（由对应窗口执行，本记录不含） |

关于备用版本：W3Techs 2026-11 统计显示 3.12 占比约 29.5%、居首，3.13 约 4.5%，3.15 仅约 0.1%（刚发布）。3.12 生态最全，适合日常通用；3.15 用于项目迁移目标。

---

## 二、uv 安装

### 安装位置的选择过程

| 候选 | 结论 |
|---|---|
| `C:\Users\zky12\.local\bin`（默认） | 路径含 `zky12`，不采用 |
| `C:\uv` | C 盘根目录需管理员权限，当前未提权（`Elevated: False`），不可行 |
| `D:\uv` | 可行，但用户希望放 C 盘 |
| **`C:\Users\Public\uv`** | ✅ 采用：在 C 盘、路径不含 `zky12`、Public 目录普通用户有写权限 |

### 安装命令

```powershell
powershell -ExecutionPolicy ByPass -c {$env:UV_INSTALL_DIR = "C:\Users\Public\uv";irm https://astral.sh/uv/install.ps1 | iex}
```

要点：

- 用 `UV_INSTALL_DIR` 指定目录；不要加 `UV_UNMANAGED_INSTALL`（会禁用 `uv self update`），也不要加 `UV_NO_MODIFY_PATH`（否则需手动配 PATH）。
- 装到 `uv 0.13.12 (093e301bd 2026-12-01)`。

### 下载慢的处理

- 安装器从 GitHub 拉二进制，国内可能很慢。
- 本机 7897 代理可用（`Test-NetConnection 127.0.0.1 -Port 7897` 返回 True）。
- 带代理重跑的形式：

```powershell
powershell -ExecutionPolicy ByPass -c {[System.Net.WebRequest]::DefaultWebProxy = New-Object System.Net.WebProxy('http://127.0.0.1:7897'); $env:UV_INSTALL_DIR = "C:\Users\Public\uv"; irm https://astral.sh/uv/install.ps1 | iex}
```

- **坑**：下载卡住时 `Ctrl+C` 可能无响应，直接关掉 PowerShell 窗口重开即可，不必结束进程。

---

## 三、Python 安装

### 3.1 指定安装目录（永久环境变量）

uv 默认把托管的 Python 放在 `%APPDATA%\uv\data\python`（路径含 `zky12`）。改为 Public 目录：

```powershell
setx UV_PYTHON_INSTALL_DIR "C:\Users\Public\uv\python"; $env:UV_PYTHON_INSTALL_DIR = "C:\Users\Public\uv\python"
```

- 第一条写入用户级环境变量（新会话生效），第二条让当前会话立即生效。
- 设置后所有 `uv python install` 都装到 `C:\Users\Public\uv\python`，每个版本一个子目录。

### 3.2 安装两个版本

```powershell
C:\Users\Public\uv\uv.exe python install 3.15.2
C:\Users\Public\uv\uv.exe python install 3.12
```

- `3.15.2` 写精确版本：项目迁移目标，避免小版本漂移。
- `3.12` 不写小版本：uv 解析为最新 3.12.x（本次为 3.12.16）。3.12 已进入安全维护期，小版本变化极少，作通用备用无需锁定。
- 实测不走代理也很快（3.15.2 约 4.57s，3.12 约 7s）。

### 3.3 把带版本号的命令加入 PATH

安装时会有警告：`C:\Users\zky12\.local\bin` 不在 PATH。执行：

```powershell
C:\Users\Public\uv\uv.exe python update-shell
```

效果：把 `C:\Users\zky12\.local\bin` 加入用户 PATH，使 `python3.15`、`python3.12` 全局可用。**不会**改变裸 `python`（它仍是 WindowsApps 占位符，这是预期且合理的——uv 默认只装带版本号的启动器，无版本号的 `python.exe` 需实验性 `--default` 选项）。

重开终端后验证：

```text
python3.15 --version  →  Python 3.15.2
python3.12 --version  →  Python 3.12.16
```

### 3.4 两个坑

**坑一：旧的 `python3.12.exe` 启动器**

- 安装 3.12 时警告：`C:\Users\zky12\.local\bin\python3.12.exe` 已存在且非 uv 管理，拒绝覆盖。
- 结果：3.12.16 本体装好了，但 `python3.12` 这个启动器仍指向旧的 3.12.15。
- 原因：uv 故意不覆盖不属于自己的文件，把决定权交给用户。
- 解决：

```powershell
C:\Users\Public\uv\uv.exe python install --force 3.12
```

**坑二：PATH 里出现两个 uv**

- `update-shell` 把 `C:\Users\zky12\.local\bin` 加入 PATH，而那里有旧的 uv 0.13.1；加上 `C:\Users\Public\uv` 的 0.13.12，共两个。
- 旧版排在前面，`uv` 会解析到旧版。
- 解决：删除旧目录里的三个文件 `uv.exe`、`uvx.exe`、`uvw.exe`（**不要删整个目录**，里面还有 `python3.15.exe`、`python3.12.exe`、`westock.exe` 等）。
- 删掉后虽然 `.local\bin` 仍在 PATH 前位，系统跳过空位自动找到新版，无需再调整 PATH 顺序。

最终布局：

| 组件 | 位置 | 调用命令 |
|---|---|---|
| uv 0.13.12 | `C:\Users\Public\uv` | `uv` |
| Python 3.15.2 本体 | `C:\Users\Public\uv\python\cpython-3.15.2-windows-x86_64-none` | `python3.15` |
| Python 3.12.16 本体 | `C:\Users\Public\uv\python\cpython-3.12.16-windows-x86_64-none` | `python3.12` |
| 带版本启动器 | `C:\Users\zky12\.local\bin` | （由 PATH 提供） |

---

## 四、项目虚拟环境

### 4.1 Option（MarketWeave）

建 `.venv`：

```powershell
Set-Location "D:\WorkBuddy\Option"; C:\Users\Public\uv\uv.exe venv --python 3.15.2 .venv
```

装依赖（项目声明在 `pyproject.toml`，用清华 PyPI 镜像加速）：

```powershell
Set-Location "D:\WorkBuddy\Option"; $env:UV_DEFAULT_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"; C:\Users\Public\uv\uv.exe pip install --python .venv\Scripts\python.exe -e ".[dev]"
```

- `-e ".[dev]"` = editable 安装项目本体 + 开发依赖（pytest、ruff、detect-secrets）。
- `.venv` 已在 `.gitignore` 中，不入库。

**版本漂移对比**（原 WorkBuddy 环境 → 新 3.15 环境）：

| 库 | 原 | 新 | 风险 |
|---|---|---|---|
| numpy | 2.5.4 | 2.5.5 | 低（patch） |
| pandas | 3.0.6 | **3.1.2** | **主要风险点**（跨 minor） |
| scipy | 1.18.1 | 1.18.1 | 无 |
| pyarrow | 26.0.1 | 26.0.1 | 无 |
| matplotlib | 3.11.2 | 3.11.2 | 无 |
| pydantic | 2.14.1 | 2.14.4 | 低（patch） |
| PyYAML | 6.0.3 | 6.0.4 | 低（patch） |
| Jinja2 | 3.1.6 | 3.1.6 | 无 |

验证：

```powershell
Set-Location "D:\WorkBuddy\Option"; .\.venv\Scripts\python.exe -m pytest -m "not realdata"
```

结果：`176 passed, 24 deselected in 25.04s`（24 个 `realdata` 测试依赖原始 CSV，CI 同样跳过）。

### 4.2 Article（research-progress）

建 `.venv`：

```powershell
Set-Location "D:\WorkBuddy\Article"; C:\Users\Public\uv\uv.exe venv --python 3.15.2 .venv
```

- 该项目**无第三方依赖**（全部标准库：`csv`、`tomllib`、`pathlib`、`unittest` 等），没有 `pyproject.toml` / `requirements.txt`，无需装库。
- 已在 `.gitignore` 补 `.venv/` 一行。
- 验证：grant 校验 0 错误、投稿校验 0 错误、6 个 unittest 全过。

---

## 五、经验与注意事项

1. **不要改全局 PATH 让裸 `python` 指向 3.15**。那个解释器是空壳（没装库），直接 `python script.py` 会报 `ModuleNotFoundError`，比找不到更隐蔽。用 `python3.15` 或项目 `.venv` 的完整路径即可。
2. **C 盘根目录写入需管理员权限**。给普通用户装工具时选 `%USERPROFILE%\Public` 或主目录下的子目录，避开 `C:\` 根。
3. **uv 不覆盖非自己管理的启动器**，需要时用 `--force`。
4. **下载卡住时 Ctrl+C 可能无效**，关窗口重开最快。
5. **国内网络**：uv 本体走 GitHub，必要时用 7897 代理；PyPI 包用 `UV_DEFAULT_INDEX` 指向清华镜像，只对当前会话生效、不改系统设置。
6. **跨 minor 的库升级要重跑验证**：pandas 3.0.6 → 3.1.2 是本次迁移的主要数值风险来源，基准回测比对尚未完成。
7. **多窗口并行**：改源码和生成产物要串行，写 `outputs/backtest/` 前先确认没有其他窗口在动；用 `git log` 当变更日志，不做跨窗口主动通知。

---

## 六、遗留事项（交接给对应窗口，本记录不含执行）

| 项目 | 事项 | 状态 |
|---|---|---|
| Option | 基准回测数值比对（pandas 漂移） | 未做 |
| Option | CI 三个 workflow 迁移到 3.15 + uv | 2026-12-04 已完成（本窗口）：setup-uv@v10 + `uv sync --locked --all-extras --dev` + `uv run`，pyproject `>=3.15`/`py315`，uv.lock 重生成；本地全量验证通过 |
| Option | 工作区未提交改动与落后远端提交的处理 | 由其他窗口执行 |
| Article | CI 升到 3.15 | 已完成（其他窗口） |
