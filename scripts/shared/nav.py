"""全站共享导航样式与生成器（唯一真相源）。

所有页面生成器 import 本模块，不再互相 import 具体生成器。
导航页面配置来自 config/shared/report_categories.yaml（groups → families → pages 三层）。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml
from paths import CATEGORIES_YAML as CATEGORY_CONFIG
from universe import registry_symbols


def _order_symbol_pages(pages: list[dict]) -> list[dict]:
    """把形如 shortput_<6位标的> 的页面按展示顺序重排。

    其余页面（Overview / Specification 等）保持原位置；顺序经
    universe.registry_symbols() 取自 display_order.yaml，配置里标的页的先后不再决定展示。
    """
    import re

    rank = {s: i for i, s in enumerate(registry_symbols())}
    symbol_pages = [
        p for p in pages
        if re.fullmatch(r"shortput_\d{6}", str(p.get("key", "")))
        and str(p["key"]).removeprefix("shortput_") in rank
    ]
    if not symbol_pages:
        return pages
    ordered = sorted(
        symbol_pages, key=lambda p: rank[str(p["key"]).removeprefix("shortput_")]
    )
    symbol_ids = {id(p) for p in symbol_pages}
    result, cursor = [], 0
    for p in pages:
        result.append(ordered[cursor] if id(p) in symbol_ids else p)
        if id(p) in symbol_ids:
            cursor += 1
    return result


FAVICON = "data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2064%2064%22%3E%3Crect%20width%3D%2264%22%20height%3D%2264%22%20rx%3D%2212%22%20fill%3D%22%23b8272d%22%2F%3E%3Ctext%20x%3D%2232%22%20y%3D%2242%22%20font-family%3D%22Arial%2Csans-serif%22%20font-size%3D%2228%22%20font-weight%3D%22700%22%20fill%3D%22%23fff%22%20text-anchor%3D%22middle%22%3EOP%3C%2Ftext%3E%3C%2Fsvg%3E"


NAV_CSS = """
/* 全站移动端防溢出兜底：任何子元素不得撑破视口 */
html, body { max-width:100%; overflow-x:hidden; }
img, table, svg, canvas { max-width:100%; }
/* 全站统一报头：所有页面共享，避免切换时字体字号漂移 */
.mast { max-width:1180px; margin:0 auto; padding:18px 32px 12px;
  border-bottom:3px double var(--ink); display:flex; justify-content:space-between; align-items:center; }
.mast .brand { font-size:20px; font-weight:700; display:flex; align-items:center; gap:10px; }
.mast .brand-mark { display:inline-flex; align-items:center; justify-content:center;
  width:26px; height:26px; background:var(--accent); color:var(--paper);
  border-radius:6px; font-family:Arial,sans-serif; font-size:11px; font-weight:700; letter-spacing:.5px; }
.mast .brand em { color:var(--accent); font-style:normal; }
.mast .mast-right { display:flex; align-items:baseline; gap:20px; }
.mast .date { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }
.home-link { font-family:Georgia,Arial,sans-serif; font-size:15px; font-weight:700;
  letter-spacing:2px; color:var(--accent); text-decoration:none;
  border-bottom:2px solid var(--accent); padding-bottom:2px; white-space:nowrap; }
.home-link:hover { background:rgba(184,39,45,.06); }
.home-link.active { color:var(--ink); border-bottom-color:var(--ink); }
@media (max-width:900px) { .mast { padding:14px 20px; } }
@media (max-width:640px) { .mast { padding:12px 16px 10px; align-items:flex-start; gap:10px; }
  .mast .brand { font-size:16px; } .mast .brand-mark { width:22px; height:22px; font-size:10px; }
  .mast .mast-right { flex-direction:column; gap:6px; align-items:flex-end; }
  .mast .date { font-size:9px; } .home-link { font-size:13px; letter-spacing:1px; } }

/* 三层导航：类别块（左标签 + 右侧策略族行） */
.tabbar { position:sticky; top:0; z-index:100; background:rgba(244,241,232,.97);
  backdrop-filter:blur(8px); border-bottom:2px solid var(--ink); }
.tabbar-inner { max-width:1180px; margin:0 auto; padding:0 32px 4px; }
.nav-group { display:flex; align-items:stretch; border-top:1px solid var(--rule); padding:7px 0; }
.nav-group:first-child { border-top:none; }
.nav-group-label { width:104px; flex:none; display:flex; align-items:center; font-family:Georgia,Arial,sans-serif;
  font-size:13px; font-weight:700; color:var(--accent); border-right:1px solid var(--rule); padding-right:12px; }
.nav-families { flex:1; padding-left:16px; display:flex; flex-direction:column; gap:2px; }
.nav-family { display:flex; align-items:baseline; gap:12px; flex-wrap:wrap; padding:2px 0; }
.family-link { font-family:Georgia,Arial,sans-serif; font-size:13px; font-weight:700;
  color:var(--accent); text-decoration:none; min-width:88px; }
.family-link:hover { text-decoration:underline; }
.family-link.active { color:var(--ink); }
.nav-sep { width:1px; height:14px; background:var(--rule); align-self:center; }
.nav-page { font-family:Georgia,Arial,sans-serif; font-size:13px; color:var(--muted);
  text-decoration:none; padding:2px 1px; border-bottom:2px solid transparent; }
.nav-page:hover { color:var(--accent); text-decoration:underline; }
/* active 只改颜色与下划线颜色：不加粗、不改 border 宽度，避免切换页面时导航行文字位移 */
.nav-page.active { color:var(--accent); border-bottom-color:var(--accent); }
.nav-group.disabled .nav-group-label,
.nav-group.disabled .family-link { color:var(--muted); }
.family-placeholder { font-family:Georgia,Arial,sans-serif; font-size:13px; color:var(--muted); }
@media (max-width:900px) { .tabbar-inner { padding:0 20px 4px; } .nav-group-label { width:88px; } }
@media (max-width:640px) { .tabbar-inner { padding:0 12px 4px; }
  .tabbar { backdrop-filter:none; }
  .nav-group-label { width:76px; font-size:12px; padding-right:8px; }
  .nav-families { padding-left:10px; }
  .family-link, .nav-page { font-size:12px; }
  .family-link { min-width:0; } }
@media (max-width:380px) { .nav-group-label { width:66px; font-size:11px; padding-right:6px; }
  .nav-families { padding-left:8px; }
  .nav-family { gap:8px; } }
"""


def load_categories() -> list[dict]:
    """加载 groups 配置并校验三层 key 唯一。

    返回 groups 列表（按 order 升序）；每个 group 含 key/label/families，
    每个 family 含 key/label/pages。保留函数名以兼容现有调用点。
    """
    cfg = yaml.safe_load(CATEGORY_CONFIG.read_text(encoding="utf-8")) or {}
    groups = sorted(cfg["groups"], key=lambda g: g.get("order", 999))
    page_keys = [p["key"] for g in groups for f in g["families"] for p in f["pages"]]
    if len(page_keys) != len(set(page_keys)):
        raise ValueError(f"报告页面 key 重复: {[k for k in page_keys if page_keys.count(k) > 1]}")
    return groups


def build_nav(
    active: str,
    config_path: Path | None = None,
) -> str:
    """生成配置驱动的三层导航：报头 HOME + 资产类别块 + 策略族行 + 页面链接。

    config_path 可覆盖默认配置（测试用它注入临时配置）。
    active 匹配 page key 或 label，反查所属 family 与 group。
    """
    path = config_path or CATEGORY_CONFIG
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    home = cfg["home"]
    groups = sorted(cfg["groups"], key=lambda g: g.get("order", 999))

    # 校验 key 唯一（含 home / group / family / page）
    all_keys = [home["key"]]
    for g in groups:
        all_keys.append(g["key"])
        for f in g["families"]:
            all_keys.append(f["key"])
            all_keys.extend(p["key"] for p in f["pages"])
    if len(all_keys) != len(set(all_keys)):
        raise ValueError(f"导航 key 重复: {[k for k in all_keys if all_keys.count(k) > 1]}")

    # 定位当前页：匹配 page key 或 label，反查 group/family
    active_family = active_page = None
    if active in (home["key"], home["label"]):
        active_page = home["key"]
    for g in groups:
        for f in g["families"]:
            for p in f["pages"]:
                if active in (p["key"], p["label"]):
                    active_family, active_page = f["key"], p["key"]
                    break
            if active_page and active_page != home["key"]:
                break
        if active_page and active_page != home["key"]:
            break
    if active_page is None:
        raise ValueError(f"导航 active 未匹配任何页面: {active}")

    # 报头：右侧日期 + HOME（HOME 从导航行移入报头）
    home_active = " active" if active_page == home["key"] else ""
    mast_html = (
        '<div class="mast">'
        '<div class="brand"><span class="brand-mark">OP</span>ETF OPTIONS <em>RESEARCH</em></div>'
        '<div class="mast-right">'
        f'<div class="date">{date.today().isoformat()} · Research Note</div>'
        f'<a class="home-link{home_active}" href="{home["file"]}">{home["label"]}</a>'
        '</div></div>'
    )

    # 导航区：每个 group 一块
    groups_html = []
    for g in groups:
        disabled = g.get("disabled", False)
        label_cls = " disabled" if disabled else ""
        if disabled:
            # 占位块：无 family，不产生可点链接
            fam_inner = f'<span class="family-placeholder">{g.get("placeholder", "")}</span>'
        else:
            fam_rows = []
            for f in g["families"]:
                first_file = f["pages"][0]["file"]
                fam_cls = " active" if active_family == f["key"] else ""
                links = []
                # 标的页展示顺序由注册表唯一决定（真相源），配置中的排列仅作声明。
                # 保持首项（Overview）与末项（Specification 等）位置不变，只重排中间的标的页。
                ordered_pages = _order_symbol_pages(f["pages"])
                for p in ordered_pages:
                    hit = active_page == p["key"]
                    links.append(
                        f'<a class="nav-page{" active" if hit else ""}" '
                        f'href="{p["file"]}">{p["label"]}</a>'
                    )
                fam_rows.append(
                    '<div class="nav-family">'
                    f'<a class="family-link{fam_cls}" href="{first_file}">{f["label"]}</a>'
                    '<span class="nav-sep"></span>'
                    + "".join(links)
                    + '</div>'
                )
            fam_inner = "".join(fam_rows)
        groups_html.append(
            f'<div class="nav-group{label_cls}">'
            f'<div class="nav-group-label">{g["label"]}</div>'
            f'<div class="nav-families">{fam_inner}</div>'
            '</div>'
        )

    return mast_html + '<nav class="tabbar"><div class="tabbar-inner">' + "".join(groups_html) + '</div></nav>'
