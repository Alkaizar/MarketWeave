"""按配置清单重建全部报告页面（本地与 CI/Pages 共用的唯一入口）。

读取 config/shared/report_categories.yaml 的 builders 段，按序执行各生成脚本。
新增页面：若由现有脚本产出，只改导航配置；若需新脚本，写好后在此配置的
builders 追加一行——CI/Pages 与本地都自动跟上，无需改 workflow。

用法：python scripts/web/build_all.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _d in (SCRIPTS_DIR, SCRIPTS_DIR / "options", SCRIPTS_DIR / "web", SCRIPTS_DIR / "shared"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))

from paths import CATEGORIES_YAML  # noqa: E402


def load_builders(config_path: Path = CATEGORIES_YAML) -> list[str]:
    """读取构建清单；缺失或损坏时明确报错，不静默跳过。"""
    cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    builders = cfg.get("builders")
    if not builders or not isinstance(builders, list):
        raise ValueError(f"{config_path} 缺少 builders 清单，无法重建页面")
    return [str(item) for item in builders]


def build_all(config_path: Path = CATEGORIES_YAML) -> list[str]:
    """按清单顺序执行生成脚本，返回执行过的脚本路径；任一失败立即中止。"""
    done: list[str] = []
    for rel in load_builders(config_path):
        script = PROJECT_ROOT / rel
        if not script.exists():
            raise FileNotFoundError(f"builders 中的脚本不存在: {rel}")
        print(f"[build_all] {rel}", flush=True)
        subprocess.run([sys.executable, str(script)], check=True, cwd=PROJECT_ROOT)
        done.append(rel)
    return done


def main() -> None:
    done = build_all()
    print(f"[build_all] 完成 {len(done)} 个生成脚本")


if __name__ == "__main__":
    main()
