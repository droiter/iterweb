#!/usr/bin/env python3
"""
WebInfo / Law-firm crawler (agent-browser)

新流程（默认）：在浏览器中完成「入口菜单 → 地域筛选 → 搜索 → 分页列表 →
逐个点开律师详情 → 仅在介绍文本命中关键字时记录」。

兼容旧流程：传入 --legacy 时使用原先的列表关键词 + 点详情逻辑。

新流程示例：
  python crawler.py \\
    --url https://www.dacheng.com/ \\
    --region 北京 \\
    --intro-keywords 法官,法院 \\
    --menu-candidates 专业团队,律师团队 \\
    --location-label-candidates 办公地点,工作地点

或使用 JSON：
  python crawler.py --config lawfirm.json

Linux/容器若 Chrome 沙箱失败，可先执行 agent-browser close，再：
  agent-browser --args \"--no-sandbox\" open about:blank
或在环境中设置 AGENT_BROWSER_ARGS（参见 agent-browser --help）。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse


def _run_agent_browser(
    argv: List[str], timeout: int = 120
) -> Tuple[str, str, int]:
    """Run agent-browser with argv (no shell). argv example: ['open', url]."""
    cmd = ["agent-browser", *argv]
    try:
        proc = subprocess.run(
            cmd,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.stdout.strip(), proc.stderr.strip(), proc.returncode
    except subprocess.TimeoutExpired as e:
        err = str(e)
        return "", err, 124
    except Exception as e:
        return "", str(e), 1


class WebInfoCrawler:
    """旧版：列表关键词匹配链接并抓取详情（--legacy）。"""

    def __init__(self) -> None:
        self.session_id = f"crawler_{int(time.time())}"

    def run_command(self, command: str) -> Tuple[str, str, int]:
        try:
            result = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=60,
            )
            return result.stdout.strip(), result.stderr.strip(), result.returncode
        except Exception as e:
            print(f"Error running command: {e}")
            return "", str(e), 1

    def open_browser(self, url: str) -> bool:
        print(f"Opening browser to: {url}")
        stdout, stderr, returncode = self.run_command(f"agent-browser open {url}")
        if returncode != 0:
            print(f"Error opening browser: {stderr}")
            return False
        return True

    def get_snapshot(self) -> Optional[dict]:
        stdout, stderr, returncode = self.run_command(
            "agent-browser snapshot --format json"
        )
        if returncode != 0:
            print(f"Error getting snapshot: {stderr}")
            return None
        try:
            return json.loads(stdout)
        except json.JSONDecodeError as e:
            print(f"Error parsing snapshot: {e}")
            return None

    def apply_filters(self, filters: List[dict]) -> bool:
        if not filters:
            return True
        print(f"Applying filters: {json.dumps(filters, indent=2)}")
        for filter_item in filters:
            keyword = filter_item.get("keyword")
            value = filter_item.get("value")
            filter_type = filter_item.get("type", "input")
            snapshot = self.get_snapshot()
            if not snapshot:
                continue
            filter_element = None
            for element in snapshot.get("elements", []):
                text = element.get("text", "").lower()
                if keyword and keyword.lower() in text:
                    filter_element = element
                    break
            if not filter_element:
                print(f"Filter element for '{keyword}' not found")
                continue
            element_ref = filter_element.get("ref")
            if not element_ref:
                print(f"No reference found for filter element '{keyword}'")
                continue
            if filter_type == "dropdown":
                _, stderr, returncode = self.run_command(
                    f"agent-browser select {element_ref} '{value}'"
                )
            else:
                _, stderr, returncode = self.run_command(
                    f"agent-browser fill {element_ref} '{value}'"
                )
            if returncode != 0:
                print(f"Error applying filter {keyword}: {stderr}")
        time.sleep(2)
        return True

    def extract_list_items(self, snapshot: dict) -> List[dict]:
        items: List[dict] = []
        if not snapshot:
            return items
        for element in snapshot.get("elements", []):
            role = element.get("role", "").lower()
            class_name = element.get("class", "").lower()
            if role in ["listitem", "menuitem"] or any(
                k in class_name for k in ["item", "card", "product"]
            ):
                items.append(element)
        if not items:
            items = snapshot.get("elements", [])
        return items

    def find_matching_links(self, item: dict, keywords: List[str]) -> List[dict]:
        links: List[dict] = []
        if item.get("role") == "link":
            link_text = item.get("text", "").lower()
            for keyword in keywords:
                if keyword.lower() in link_text:
                    links.append(item)
                    break
        for child in item.get("children", []):
            if child.get("role") == "link":
                link_text = child.get("text", "").lower()
                for keyword in keywords:
                    if keyword.lower() in link_text:
                        links.append(child)
                        break
        return links

    def extract_detail_content(self, link_element: dict) -> str:
        link_ref = link_element.get("ref")
        if not link_ref:
            return ""
        _, stderr, returncode = self.run_command(
            f"agent-browser click {link_ref}"
        )
        if returncode != 0:
            print(f"Error clicking link: {stderr}")
            return ""
        time.sleep(3)
        stdout, stderr, returncode = self.run_command("agent-browser get html body")
        if returncode != 0:
            print(f"Error getting page content: {stderr}")
            return ""
        self.run_command("agent-browser back")
        time.sleep(2)
        return stdout

    def find_pagination_button(self, button_name: str) -> Optional[str]:
        snapshot = self.get_snapshot()
        if not snapshot:
            return None
        for element in snapshot.get("elements", []):
            text = element.get("text", "")
            if button_name in text:
                return element.get("ref")
        return None

    def crawl(
        self,
        url: str,
        keywords: List[str],
        filters: Optional[List[dict]] = None,
        button_name: Optional[str] = None,
    ) -> dict:
        results: dict = {
            "pages": [],
            "summary": {"totalPages": 0, "totalItems": 0, "matchedItems": 0},
        }
        if not self.open_browser(url):
            return results
        current_page = 1
        while True:
            print(f"Crawling page {current_page}")
            if current_page == 1 and filters:
                self.apply_filters(filters)
            snapshot = self.get_snapshot()
            if not snapshot:
                break
            items = self.extract_list_items(snapshot)
            page_items: List[dict] = []
            for item in items:
                links = self.find_matching_links(item, keywords)
                for link in links:
                    content = self.extract_detail_content(link)
                    matched_keywords = [
                        kw for kw in keywords if kw.lower() in content.lower()
                    ]
                    page_items.append(
                        {
                            "sourceUrl": url,
                            "detailUrl": link.get("href", ""),
                            "content": content[:500] + "..."
                            if len(content) > 500
                            else content,
                            "matchedKeywords": matched_keywords,
                            "extractedData": {},
                        }
                    )
            results["pages"].append({"url": url, "items": page_items})
            results["summary"]["totalPages"] = current_page
            results["summary"]["totalItems"] += len(page_items)
            results["summary"]["matchedItems"] += sum(
                1 for it in page_items if it["matchedKeywords"]
            )
            if button_name:
                next_button_ref = self.find_pagination_button(button_name)
                if next_button_ref:
                    _, stderr, returncode = self.run_command(
                        f"agent-browser click {next_button_ref}"
                    )
                    if returncode != 0:
                        print(f"Error clicking next page: {stderr}")
                        break
                    time.sleep(3)
                    current_page += 1
                else:
                    print("Pagination button not found, stopping")
                    break
            else:
                break
        self.run_command("agent-browser close")
        return results


def _split_csv(s: Optional[str]) -> List[str]:
    if not s:
        return []
    return [x.strip() for x in s.split(",") if x.strip()]


def _default_lawfirm_config() -> Dict[str, Any]:
    return {
        "start_url": "",
        "menu_link_candidates": ["专业团队", "律师团队"],
        "location": {
            "value": "",
            "label_candidates": ["办公地点", "工作地点"],
            "select_css": "select#address, select[name='address']",
        },
        "search_button_texts": ["搜索"],
        "intro_must_include": [],
        "intro_match": "any",
        "case_sensitive": False,
        "intro_selectors": [".txt_t", ".ph_lay", ".page1", "body"],
        "lawyer_card_link_selector": "li.wow.fadeInUp .name.fnt_30 a",
        "pagination_mode": "eval",
        "pagination_eval": "(function(){var p=document.querySelector('a.Pnext'); if(!p) return false; p.click(); return true;})()",
        "max_pages": 100,
        "max_lawyers": 0,
        "wait_after_navigation_ms": 1500,
        "wait_after_search_ms": 2500,
        "wait_after_detail_ms": 1200,
    }


def _merge_dict(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge_dict(out[k], v)
        else:
            out[k] = v
    return out


class LawFirmKeywordCrawler:
    """律所：可配置菜单/地域文案 → 搜索 → 分页 → 详情关键字过滤。"""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.cfg = _merge_dict(_default_lawfirm_config(), cfg)

    def _wait_ms(self, ms: int) -> None:
        if ms <= 0:
            return
        _run_agent_browser(["wait", str(ms)])

    def _get_url(self) -> str:
        out, _, code = _run_agent_browser(["get", "url"])
        if code != 0:
            return ""
        return out.strip()

    def _eval(self, js: str, timeout: int = 120) -> Tuple[str, int]:
        return _run_agent_browser(["eval", js], timeout=timeout)[:2]

    def _intro_matches(self, text: str) -> Tuple[bool, List[str]]:
        terms: List[str] = [t for t in self.cfg["intro_must_include"] if t]
        if not terms:
            return True, []
        hay = text if self.cfg.get("case_sensitive") else text.lower()
        hits: List[str] = []
        for t in terms:
            needle = t if self.cfg.get("case_sensitive") else t.lower()
            if needle and needle in hay:
                hits.append(t)
        mode = (self.cfg.get("intro_match") or "any").lower()
        if mode == "all":
            return len(hits) == len(terms), hits
        return len(hits) > 0, hits

    def _snippet(self, text: str, terms: List[str], window: int = 80) -> str:
        if not text or not terms:
            return text[:500]
        hay = text if self.cfg.get("case_sensitive") else text.lower()
        for t in terms:
            needle = t if self.cfg.get("case_sensitive") else t.lower()
            i = hay.find(needle)
            if i != -1:
                a = max(0, i - window)
                b = min(len(text), i + len(needle) + window)
                return text[a:b]
        return text[:500]

    def _js_click_menu(self) -> str:
        menus = self.cfg.get("menu_link_candidates") or []
        return f"""(() => {{
  const menus = {json.dumps(menus, ensure_ascii=False)};
  const links = Array.from(document.querySelectorAll('a'));
  for (const m of menus) {{
    const a = links.find(x => {{
      const t = (x.textContent || '').trim();
      return t === m || t.includes(m);
    }});
    if (a) {{ a.click(); return 'clicked:' + m; }}
  }}
  return 'not_found';
}})()"""

    def _js_select_location(self) -> str:
        loc = self.cfg.get("location") or {}
        value = loc.get("value") or ""
        labels = loc.get("label_candidates") or []
        select_css = loc.get("select_css") or ""
        return f"""(() => {{
  const value = {json.dumps(value, ensure_ascii=False)};
  const labelTexts = {json.dumps(labels, ensure_ascii=False)};
  const selectCss = {json.dumps(select_css, ensure_ascii=False)};
  let sel = null;
  if (selectCss) {{
    sel = document.querySelector(selectCss);
  }}
  if (!sel) {{
    for (const t of labelTexts) {{
      const labs = Array.from(document.querySelectorAll('label'));
      const lab = labs.find(l => (l.textContent || '').includes(t));
      if (!lab) continue;
      if (lab.htmlFor) sel = document.getElementById(lab.htmlFor);
      if (!sel) sel = lab.parentElement && lab.parentElement.querySelector('select');
      if (!sel) sel = lab.closest('div') && lab.closest('div').querySelector('select');
      if (sel && sel.tagName === 'SELECT') break;
      sel = null;
    }}
  }}
  if (!sel || sel.tagName !== 'SELECT') return 'no_select';
  let opt = Array.from(sel.options).find(o =>
    (o.text || '').includes(value) || o.value === value
  );
  if (!opt) return 'no_option';
  sel.value = opt.value;
  sel.dispatchEvent(new Event('input', {{ bubbles: true }}));
  sel.dispatchEvent(new Event('change', {{ bubbles: true }}));
  return 'ok';
}})()"""

    def _js_click_search(self) -> str:
        texts = self.cfg.get("search_button_texts") or ["搜索"]
        return f"""(() => {{
  const texts = {json.dumps(texts, ensure_ascii=False)};
  const candidates = Array.from(document.querySelectorAll('button, a, input[type="submit"]'));
  const btn = candidates.find(el => {{
    const tx = (el.textContent || '').trim();
    const val = el.value || '';
    return texts.some(t => tx.includes(t) || val === t);
  }});
  if (btn) {{ btn.click(); return 'ok'; }}
  return 'fail';
}})()"""

    def _js_collect_lawyers(self) -> str:
        sel = self.cfg.get("lawyer_card_link_selector") or "a"
        return f"""(() => {{
  const sel = {json.dumps(sel, ensure_ascii=False)};
  const as = Array.from(document.querySelectorAll(sel));
  const out = as.map(a => ({{
    name: (a.textContent || '').trim(),
    href: a.href || ''
  }})).filter(x => x.href);
  return JSON.stringify(out);
}})()"""

    def _js_extract_intro(self) -> str:
        sels: List[str] = list(self.cfg.get("intro_selectors") or ["body"])
        return f"""(() => {{
  const sels = {json.dumps(sels, ensure_ascii=False)};
  for (const s of sels) {{
    const el = document.querySelector(s);
    if (el) {{
      const t = (el.innerText || '').trim();
      if (t.length > 40) return t;
    }}
  }}
  return (document.body && document.body.innerText) ? document.body.innerText.trim() : '';
}})()"""

    def _js_pagination(self) -> str:
        mode = (self.cfg.get("pagination_mode") or "eval").lower()
        if mode == "eval":
            expr = (
                self.cfg.get("pagination_eval")
                or "(function(){var p=document.querySelector('a.Pnext'); if(!p) return false; p.click(); return true;})()"
            )
            # expr 应为一个返回 boolean 的 JS 表达式
            return (
                "(() => { try { const ok = !!("
                + expr
                + "); return JSON.stringify({ ok }); } catch (e) { return JSON.stringify({ ok: false, err: String(e) }); } })()"
            )
        return "JSON.stringify({ ok: false })"

    def run(self) -> Dict[str, Any]:
        start = self.cfg.get("start_url") or ""
        if not start:
            return {"error": "start_url required"}

        out: Dict[str, Any] = {
            "config": {
                "start_url": start,
                "region": (self.cfg.get("location") or {}).get("value"),
                "intro_must_include": self.cfg.get("intro_must_include"),
            },
            "matchedLawyers": [],
            "pages": [],
            "summary": {
                "pagesVisited": 0,
                "lawyersInspected": 0,
                "lawyersMatched": 0,
                "stoppedReason": "",
            },
        }

        w_nav = int(self.cfg.get("wait_after_navigation_ms") or 1500)
        w_search = int(self.cfg.get("wait_after_search_ms") or 2500)

        stdout, stderr, code = _run_agent_browser(["open", start])
        if code != 0:
            out["error"] = f"open failed: {stderr or stdout}"
            return out

        self._wait_ms(w_nav)
        res, _ = self._eval(self._js_click_menu())
        if "not_found" in (res or ""):
            out["summary"]["stoppedReason"] = f"menu_not_found: {res}"
            _run_agent_browser(["close"])
            return out
        self._wait_ms(w_nav)

        res, _ = self._eval(self._js_select_location())
        if res and not str(res).endswith("ok"):
            out["summary"]["stoppedReason"] = f"location_select_failed: {res}"
            _run_agent_browser(["close"])
            return out

        res, _ = self._eval(self._js_click_search())
        if res and "ok" not in (res or ""):
            out["summary"]["stoppedReason"] = f"search_click_failed: {res}"
            _run_agent_browser(["close"])
            return out

        self._wait_ms(w_search)

        max_pages = int(self.cfg.get("max_pages") or 100)
        max_lawyers = int(self.cfg.get("max_lawyers") or 0)
        inspected = 0
        matched = 0
        seen_profile_urls: set = set()

        for page_idx in range(1, max_pages + 1):
            list_url = self._get_url()
            raw, _ = self._eval(self._js_collect_lawyers())
            lawyers: List[Dict[str, str]] = []
            try:
                lawyers = json.loads(raw or "[]")
            except json.JSONDecodeError:
                lawyers = []

            page_records: List[dict] = []
            for law in lawyers:
                if max_lawyers and inspected >= max_lawyers:
                    out["summary"]["stoppedReason"] = "max_lawyers"
                    break
                href = (law or {}).get("href") or ""
                name = (law or {}).get("name") or ""
                if not href:
                    continue
                abs_url = href if urlparse(href).netloc else urljoin(list_url, href)
                if abs_url in seen_profile_urls:
                    continue
                seen_profile_urls.add(abs_url)

                inspected += 1
                _, perr, ocode = _run_agent_browser(["open", abs_url])
                if ocode != 0:
                    page_records.append(
                        {
                            "name": name,
                            "url": abs_url,
                            "error": "open_profile_failed",
                            "detail": perr or "",
                        }
                    )
                    continue
                self._wait_ms(int(self.cfg.get("wait_after_detail_ms") or 1200))
                intro, _ = self._eval(self._js_extract_intro())
                ok, hit_terms = self._intro_matches(intro or "")
                rec = {
                    "name": name,
                    "listPageUrl": list_url,
                    "profileUrl": abs_url,
                    "introLength": len(intro or ""),
                    "matched": ok,
                    "matchedTerms": hit_terms,
                    "introSnippet": self._snippet(intro or "", hit_terms)
                    if ok
                    else "",
                }
                page_records.append(rec)
                if ok:
                    matched += 1
                    out["matchedLawyers"].append(rec)

                _run_agent_browser(["open", list_url])
                self._wait_ms(w_nav)

                if max_lawyers and inspected >= max_lawyers:
                    out["summary"]["stoppedReason"] = "max_lawyers"
                    break

            out["pages"].append(
                {
                    "listUrl": list_url,
                    "pageIndex": page_idx,
                    "lawyersOnPage": len(lawyers),
                    "records": page_records,
                }
            )
            out["summary"]["pagesVisited"] = page_idx
            out["summary"]["lawyersInspected"] = inspected
            out["summary"]["lawyersMatched"] = matched

            if out["summary"]["stoppedReason"]:
                break

            before = list_url
            praw, _ = self._eval(self._js_pagination())
            try:
                pobj = json.loads(praw)
            except json.JSONDecodeError:
                pobj = {}
            if not pobj.get("ok"):
                out["summary"]["stoppedReason"] = "pagination_end"
                break
            self._wait_ms(w_search)
            after = self._get_url()
            if after == before:
                out["summary"]["stoppedReason"] = "pagination_no_url_change"
                break

        if not out["summary"]["stoppedReason"]:
            out["summary"]["stoppedReason"] = "completed"

        _run_agent_browser(["close"])
        return out


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Law-firm / WebInfo crawler via agent-browser"
    )
    parser.add_argument(
        "--legacy",
        action="store_true",
        help="使用旧版关键词列表 + 点详情逻辑",
    )
    parser.add_argument(
        "--config",
        help="新流程 JSON 配置文件（与 CLI 合并，CLI 优先覆盖 start_url/region/intro）",
    )

    parser.add_argument("--url", help="起始 URL（新/旧流程均可用）")
    parser.add_argument("--region", help="地域选项文本（新流程），如 北京")
    parser.add_argument(
        "--intro-keywords",
        dest="intro_keywords",
        help="介绍中需包含的关键字，逗号分隔（新流程）",
    )
    parser.add_argument(
        "--intro-match",
        choices=["any", "all"],
        default=None,
        help="关键字匹配模式：any=任一，all=全部（默认 any）",
    )
    parser.add_argument(
        "--case-sensitive",
        action="store_true",
        help="介绍关键字大小写敏感",
    )
    parser.add_argument(
        "--menu-candidates",
        help="入口菜单候选，逗号分隔，默认 专业团队,律师团队",
    )
    parser.add_argument(
        "--location-label-candidates",
        help="地域标签候选，逗号分隔，默认 办公地点,工作地点",
    )
    parser.add_argument(
        "--location-select-css",
        help="优先使用的 select CSS，如 select#address",
    )
    parser.add_argument(
        "--search-texts",
        help="搜索按钮文案候选，逗号分隔，默认 搜索",
    )
    parser.add_argument(
        "--intro-selectors",
        help="详情页介绍区域 CSS，逗号分隔，按顺序取首个足够长的 innerText",
    )
    parser.add_argument(
        "--lawyer-selector",
        help="列表页律师链接 CSS，默认适配 dacheng 结构",
    )
    parser.add_argument(
        "--pagination-mode",
        default=None,
        help="分页模式，默认 eval",
    )
    parser.add_argument(
        "--pagination-eval",
        help="分页 JS 表达式，需在有下一页时返回 truthy",
    )
    parser.add_argument("--max-pages", type=int, default=None)
    parser.add_argument(
        "--max-lawyers",
        type=int,
        default=None,
        help="0 表示不限制；不传则使用配置文件或内置默认",
    )
    parser.add_argument("--wait-nav-ms", type=int, default=None)
    parser.add_argument("--wait-search-ms", type=int, default=None)
    parser.add_argument("--wait-detail-ms", type=int, default=None)

    parser.add_argument(
        "--keywords",
        help="(legacy) 逗号分隔关键词，用于匹配列表链接",
    )
    parser.add_argument("--filters", help="(legacy) JSON 过滤条件")
    parser.add_argument("--button", help="(legacy) 分页按钮文案")

    args = parser.parse_args()
    if args.url is None:
        args.url = "https://www.dacheng.com/"
        args.region = "北京"
        args.intro_keywords = "法官,法院"
        args.menu_candidates = "专业团队,律师团队"
        args.location_label_candidates = "办公地点,工作地点"
    breakpoint()
    if args.legacy:
        if not args.url or not args.keywords:
            parser.error("legacy 模式需要 --url 与 --keywords")
        filters = None
        if args.filters:
            try:
                filter_data = json.loads(args.filters)
                filters = filter_data.get("filters", [])
            except json.JSONDecodeError as e:
                print(f"Error parsing filters: {e}")
                return
        keywords = _split_csv(args.keywords)
        crawler = WebInfoCrawler()
        results = crawler.crawl(args.url, keywords, filters, args.button)
        print(json.dumps(results, indent=2, ensure_ascii=False))
        return

    cfg: Dict[str, Any] = _default_lawfirm_config()
    if args.config:
        with open(args.config, encoding="utf-8") as f:
            file_cfg = json.load(f)
        cfg = _merge_dict(cfg, file_cfg)
    if args.url:
        cfg["start_url"] = args.url
    if args.region:
        cfg.setdefault("location", {})
        cfg["location"]["value"] = args.region
    if args.menu_candidates:
        cfg["menu_link_candidates"] = _split_csv(args.menu_candidates)
    if args.location_label_candidates:
        cfg.setdefault("location", {})
        cfg["location"]["label_candidates"] = _split_csv(
            args.location_label_candidates
        )
    if args.location_select_css:
        cfg.setdefault("location", {})
        cfg["location"]["select_css"] = args.location_select_css
    if args.search_texts:
        cfg["search_button_texts"] = _split_csv(args.search_texts)
    if args.intro_keywords is not None:
        cfg["intro_must_include"] = _split_csv(args.intro_keywords)
    if args.intro_match is not None:
        cfg["intro_match"] = args.intro_match
    if args.case_sensitive:
        cfg["case_sensitive"] = True
    if args.intro_selectors:
        cfg["intro_selectors"] = _split_csv(args.intro_selectors)
    if args.lawyer_selector:
        cfg["lawyer_card_link_selector"] = args.lawyer_selector
    if args.pagination_mode is not None:
        cfg["pagination_mode"] = args.pagination_mode
    if args.pagination_eval is not None:
        cfg["pagination_eval"] = args.pagination_eval
    if args.max_pages is not None:
        cfg["max_pages"] = int(args.max_pages)
    if args.max_lawyers is not None:
        cfg["max_lawyers"] = int(args.max_lawyers)
    if args.wait_nav_ms is not None:
        cfg["wait_after_navigation_ms"] = int(args.wait_nav_ms)
    if args.wait_search_ms is not None:
        cfg["wait_after_search_ms"] = int(args.wait_search_ms)
    if args.wait_detail_ms is not None:
        cfg["wait_after_detail_ms"] = int(args.wait_detail_ms)
    if cfg.get("intro_match") is None:
        cfg["intro_match"] = "any"
    if not cfg.get("start_url"):
        parser.error("新流程需要 --url 或在 --config 中提供 start_url")
    if not (cfg.get("location") or {}).get("value"):
        parser.error("新流程需要 --region 或在 --config.location.value 中提供地域")
    if not cfg.get("intro_must_include"):
        parser.error("新流程需要 --intro-keywords 或在配置中提供 intro_must_include")

    crawler2 = LawFirmKeywordCrawler(cfg)
    results2 = crawler2.run()
    print(json.dumps(results2, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
