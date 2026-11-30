"""全站共享导航样式与生成器（唯一真相源）。

所有页面生成器 import 本模块，不再互相 import 具体生成器。
导航页面配置来自 config/shared/report_categories.yaml。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml
from paths import CATEGORIES_YAML as CATEGORY_CONFIG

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
.mast .date { font-family:Arial,sans-serif; font-size:10px; color:var(--muted); }
@media (max-width:900px) { .mast { padding:14px 20px; } }
@media (max-width:640px) { .mast { padding:12px 16px 10px; }
  .mast .brand { font-size:16px; } .mast .date { font-size:9px; } }
.tabbar { position:sticky; top:0; z-index:100; background:rgba(244,241,232,.97);
  backdrop-filter:blur(8px); border-bottom:2px solid var(--ink); }
.tabbar-inner { max-width:1180px; margin:0 auto; padding:0 32px; display:flex; align-items:stretch; gap:0;
  flex-wrap:wrap; overflow:visible; }
.nav-home { font-family:Arial,sans-serif; font-size:13px; font-weight:700; color:var(--muted);
  text-decoration:none; padding:11px 20px 11px 0; margin-right:12px; border-bottom:3px solid transparent;
  margin-bottom:-2px; white-space:nowrap; }
.nav-home:hover { color:var(--accent); }
.nav-home.active { color:var(--accent); border-bottom-color:var(--accent); }
.nav-item { position:relative; display:flex; align-items:stretch; }
.nav-top { font-family:Arial,sans-serif; font-size:13px; font-weight:700; color:var(--muted);
  text-decoration:none; padding:11px 18px; border-bottom:3px solid transparent; margin-bottom:-2px;
  white-space:nowrap; display:flex; align-items:center; gap:5px; }
.nav-item.current .nav-top { color:var(--accent); border-bottom-color:var(--accent); }
.nav-top.active { color:var(--accent); }
.caret { font-size:9px; opacity:.7; transition:transform .15s; }
/* hover 展开只在真正支持悬停的设备生效，避免触屏上 hover 状态粘滞关不掉 */
@media (hover:hover) and (pointer:fine) {
  .nav-item:hover .nav-top { color:var(--accent); }
  .nav-item:hover .caret { transform:rotate(180deg); }
  .nav-item:hover .nav-dropdown { display:block; }
}
.nav-item.open .caret { transform:rotate(180deg); }
.nav-dropdown { display:none; position:absolute; top:100%; left:0; min-width:150px;
  background:var(--paper); border:1px solid var(--rule); border-top:none;
  box-shadow:0 8px 24px rgba(0,0,0,.10); z-index:200; }
.nav-item.open .nav-dropdown { display:block; }
.nav-sub { display:block; font-family:Arial,sans-serif; font-size:12px; font-weight:500;
  color:var(--muted); text-decoration:none; padding:10px 16px; border-bottom:1px solid var(--rule); }
.nav-sub:last-child { border-bottom:none; }
.nav-sub:hover { color:var(--accent); background:rgba(184,39,45,.05); }
.nav-sub.active { color:var(--accent); font-weight:700; border-left:3px solid var(--accent); padding-left:13px; }
@media (max-width:900px) { .tabbar-inner { padding:0 20px; } .nav-home { padding-right:14px; margin-right:6px; }
  .nav-top { padding:10px 12px; font-size:12px; } }
@media (max-width:640px) { .tabbar-inner { padding:0 12px; flex-wrap:nowrap;
    overflow-x:auto; -webkit-overflow-scrolling:touch; scrollbar-width:none; }
  .tabbar-inner::-webkit-scrollbar { display:none; }
  .tabbar { backdrop-filter:none; } /* backdrop-filter 会裁剪 sticky 容器内的绝对定位下拉 */
  .nav-home { padding:10px 8px 10px 0; font-size:12px; margin-right:4px; flex-shrink:0; }
  .nav-top { padding:10px 8px; font-size:12px; }
  .nav-item { flex-shrink:0; }
  .nav-dropdown { min-width:130px; } }
"""



def load_categories() -> list[dict]:
    """加载报告分类配置，校验页面 key 唯一。"""
    cfg = yaml.safe_load(CATEGORY_CONFIG.read_text(encoding="utf-8")) or {}
    categories = sorted(cfg["categories"], key=lambda c: c.get("order", 999))
    keys = [p["key"] for c in categories for p in c["pages"]]
    if len(keys) != len(set(keys)):
        raise ValueError(f"报告页面 key 重复: {[k for k in keys if keys.count(k) > 1]}")
    return categories


def build_nav(
    active: str,
    symbols: list[str] | None = None,
    config_path: Path | None = None,
) -> str:
    """生成配置驱动的导航：总览入口 + 策略大类（多页自动带 hover/点击下拉）。

    config_path 可覆盖默认配置（测试用它注入临时配置）。
    """
    path = config_path or CATEGORY_CONFIG
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    home = cfg["home"]
    categories = sorted(cfg["categories"], key=lambda c: c.get("order", 999))

    # 校验 key 唯一（含 home）
    keys = [home["key"]] + [p["key"] for c in categories for p in c["pages"]]
    if len(keys) != len(set(keys)):
        raise ValueError(f"导航页面 key 重复: {[k for k in keys if keys.count(k) > 1]}")

    # 定位当前页
    active_cat = None
    if active in (home["key"], home["label"]):
        active_cat = home["key"]
    for cat in categories:
        if any(p["key"] == active or p["label"] == active for p in cat["pages"]):
            active_cat = cat["key"]
            break
    if active_cat is None:
        raise ValueError(f"导航 active 未匹配任何页面: {active}")

    # 总览入口
    home_html = (
        f'<a class="nav-home{" active" if active_cat == home["key"] else ""}" '
        f'href="{home["file"]}">{home["label"]}</a>'
    )

    # 策略大类：只有一个大类时平铺全部页面，省去"点大类→再点子项"两步；
    # 恢复多策略大类后自动回到下拉模式，配置项无需改动。
    cats_html = []
    flat = len(categories) == 1
    for cat in categories:
        if flat:
            for p in cat["pages"]:
                is_active = p["key"] == active or p["label"] == active
                cats_html.append(
                    f'<div class="nav-item{" current" if is_active else ""}">'
                    f'<a class="nav-top{" active" if is_active else ""}" '
                    f'href="{p["file"]}">{p["label"]}</a></div>'
                )
            continue
        multi = len(cat["pages"]) >= 2
        is_current = cat["key"] == active_cat
        if multi:
            first = cat["pages"][0]
            subs = "".join(
                f'<a class="nav-sub{" active" if (p["key"] == active or p["label"] == active) else ""}" '
                f'href="{p["file"]}">{p["label"]}</a>'
                for p in cat["pages"]
            )
            cats_html.append(
                f'<div class="nav-item has-sub{" current" if is_current else ""}">'
                f'<a class="nav-top" href="{first["file"]}">{cat["label"]}<span class="caret">▾</span></a>'
                f'<div class="nav-dropdown">{subs}</div>'
                f'</div>'
            )
        else:
            page = cat["pages"][0]
            cats_html.append(
                f'<div class="nav-item{" current" if is_current else ""}">'
                f'<a class="nav-top{" active" if is_current else ""}" href="{page["file"]}">'
                f'{cat["label"]}</a></div>'
            )
    nav_items = "".join(cats_html)
    return (
        '<div class="mast">'
        '<div class="brand"><span class="brand-mark">OP</span>ETF OPTIONS <em>RESEARCH</em></div>'
        f'<div class="date">{date.today().isoformat()} · Research Note</div>'
        '</div>'
        f'<nav class="tabbar"><div class="tabbar-inner">{home_html}{nav_items}</div></nav>'
        '<script>'
        'document.querySelectorAll(".has-sub > .nav-top").forEach(function(a){'
        'a.addEventListener("click",function(e){'
        'if(window.matchMedia("(hover: none)").matches){'
        'e.preventDefault();var p=a.parentElement;'
        'var wasOpen=p.classList.contains("open");'
        'document.querySelectorAll(".nav-item.open").forEach(function(x){x.classList.remove("open")});'
        'if(!wasOpen)p.classList.add("open");}});});'
        'document.addEventListener("click",function(e){'
        'if(!e.target.closest(".nav-item"))'
        'document.querySelectorAll(".nav-item.open").forEach(function(x){x.classList.remove("open")});});'
        '</script>'
    )

