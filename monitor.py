"""
多公司月度新品监测脚本
========================
监测以下公司的新品动态，重点关注是否使用 Abcam 抗体/蛋白：
1. 艾德生物（AmoyDx） - 厦门艾德生物
2. 迈杰转化医学研究（苏州）有限公司（迈杰医学）
3. 广州安必平医药科技股份有限公司（安必平）

每月1号自动运行，输出 Markdown 报告。
"""

import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# ============================================================
# 时区 & 时间
# ============================================================
TZ = timezone(timedelta(hours=8))
NOW = datetime.now(TZ)
THIS_MONTH = NOW.strftime("%Y-%m")
LAST_MONTH = (NOW.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")

# 报告目录
REPORT_DIR = Path("reports")
REPORT_DIR.mkdir(exist_ok=True)

# 上次监测结果缓存文件（用于对比）
CACHE_FILE = REPORT_DIR / ".last_result.json"


# ============================================================
# 公司配置
# ============================================================
COMPANIES = [
    {
        "id": "amoydx",
        "name": "厦门艾德生物",
        "full_name": "厦门艾德生物医药科技股份有限公司",
        "short_names": ["艾德生物", "艾德", "AmoyDx", "Amoy Diagnostics", "爱德生物"],
        "stock_code": "300685",
        "website": "https://www.amoydx.com",
        "news_url": "https://www.amoydx.com/index.php?s=/article/category/index/class_id/17.html",
        "search_queries_news": [
            "艾德生物 300685 新产品 获批 公告",
            "AmoyDx 新产品 试剂盒 上市",
            "艾德生物 IHC 抗体 伴随诊断",
            "AmoyDx new product launch kit NMPA",
        ],
        "search_queries_nmpa": [
            "厦门艾德生物 医疗器械注册证 获批",
            "AmoyDx NMPA 注册 获批",
            "艾德生物 新产品 获批 NMPA",
        ],
        "priority": 1,
    },
    {
        "id": "medxtmc",
        "name": "迈杰转化医学",
        "full_name": "迈杰转化医学研究（苏州）有限公司",
        "short_names": ["迈杰转化医学", "迈杰医学", "迈杰", "MedX", "medxtmc"],
        "stock_code": "",
        "website": "http://www.medxtmc.com",
        "news_url": "http://www.medxtmc.com",
        "search_queries_news": [
            "迈杰转化医学 新产品 伴随诊断 获批",
            "迈杰医学 试剂盒 上市 公告",
            "迈杰转化医学 IHC 抗体 试剂",
            "MedX translational medicine new product",
            "苏州迈杰 医疗器械 注册证",
        ],
        "search_queries_nmpa": [
            "迈杰转化医学 医疗器械注册证 NMPA",
            "苏州迈杰 获批 NMPA 注册证",
            "迈杰医学 体外诊断 试剂 注册",
        ],
        "priority": 2,
    },
    {
        "id": "anbiping",
        "name": "安必平",
        "full_name": "广州安必平医药科技股份有限公司",
        "short_names": ["安必平", "安比平", "Anbiping", "广州安必平", "688393"],
        "stock_code": "688393",
        "website": "https://www.gzlbp.com",
        "news_url": "https://www.gzlbp.com",
        "search_queries_news": [
            "安必平 688393 新产品 获批 公告",
            "安必平 IHC 抗体 试剂盒 注册证",
            "安必平 HER2 PD-L1 伴随诊断",
            "安必平 新产品 上市 公告",
            "Anbiping diagnostic kit NMPA approval",
        ],
        "search_queries_nmpa": [
            "安必平 医疗器械注册证 NMPA 获批",
            "广州安必平 体外诊断 注册 获批",
            "安必平 三类医疗器械 注册证",
        ],
        "priority": 3,
    },
]


# ============================================================
# 工具函数
# ============================================================

def fetch_page(url: str, timeout: int = 15) -> str | None:
    """获取网页内容，失败返回 None"""
    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        resp = requests.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        resp.encoding = resp.apparent_encoding or "utf-8"
        return resp.text
    except Exception as e:
        print(f"  [WARN] 请求失败: {url} — {e}")
        return None


def search_bing(query: str, max_results: int = 10) -> list[dict]:
    """通过 Bing 搜索，返回结果列表"""
    results = []
    try:
        url = f"https://www.bing.com/search?q={requests.utils.quote(query)}&count={max_results}"
        html = fetch_page(url)
        if html:
            soup = BeautifulSoup(html, "lxml")
            for item in soup.select("li.b_algo"):
                title_el = item.select_one("h2 a")
                snippet_el = item.select_one(".b_caption p")
                if title_el:
                    title = title_el.get_text(strip=True)
                    href = title_el.get("href", "")
                    snippet = snippet_el.get_text(strip=True) if snippet_el else ""
                    results.append({
                        "title": title,
                        "url": href,
                        "snippet": snippet[:300],
                    })
    except Exception as e:
        print(f"  [WARN] Bing搜索失败 ({query[:20]}...): {e}")
    return results


def extract_nmpa_numbers(text: str) -> list[str]:
    """从文本中提取 NMPA 注册证号"""
    if not text:
        return []
    patterns = [
        r"国械注[准许]\d{9,12}",
        r"国械注准\d{9,12}",
        r"闽厦械备\d{8,12}",
        r"苏苏械备\d{8,12}",
        r"粤械注准\d{8,12}",
        r"\d{4}第\d{4,8}号",
    ]
    found = set()
    for p in patterns:
        for m in re.findall(p, text):
            found.add(m)
    return sorted(found)


def contains_abcam(text: str) -> bool:
    """检查文本中是否提到 Abcam 相关关键词"""
    if not text:
        return False
    pattern = re.compile(
        r"(Abcam|abcam|abcam\.cn|EPR\d+|abcom|Abcam's)",
        re.IGNORECASE,
    )
    return bool(pattern.search(text))


def is_company_related(text: str, company: dict) -> bool:
    """判断文本是否与指定公司相关"""
    if not text:
        return False
    text_lower = text.lower()
    for name in company["short_names"]:
        if name.lower() in text_lower:
            return True
    # 股票代码
    if company.get("stock_code") and company["stock_code"] in text:
        return True
    return False


def has_antibody_keywords(text: str) -> bool:
    """检查文本是否包含抗体/蛋白相关关键词"""
    if not text:
        return False
    pattern = re.compile(
        r"(抗体|单克隆抗体|重组抗体|重组蛋白|免疫组化|IHC|"
        r"试剂盒|Kit|蛋白|Protein|伴随诊断|CDx|"
        r"免疫组织化学|原位杂交|FISH|PCR|NGS|"
        r"抗原|一抗|二抗|标记抗体)",
        re.IGNORECASE,
    )
    return bool(pattern.search(text))


# ============================================================
# 采集器
# ============================================================

class DataCollector:
    """采集各渠道信息"""

    @staticmethod
    def fetch_company_news(company: dict) -> list[dict]:
        """从公司官网抓取新闻"""
        print(f"  [INFO] 正在抓取 {company['name']} 官网新闻...")
        news = []
        html = fetch_page(company["website"])
        if html:
            soup = BeautifulSoup(html, "lxml")
            text = soup.get_text(separator="\n", strip=True)
            # 提取包含新品/获批/上市等关键词的段落
            keywords = re.compile(
                r"(新品|获批|上市|注册|批准|发布|新适应症|试剂盒|抗体试剂|"
                r"医疗器械|注册证|三类证|取证|拿证)",
                re.IGNORECASE,
            )
            seen = set()
            for line in text.split("\n"):
                line = line.strip()
                if keywords.search(line) and len(line) > 8:
                    dedup_key = line[:50]
                    if dedup_key not in seen:
                        seen.add(dedup_key)
                        news.append({
                            "company_id": company["id"],
                            "company_name": company["name"],
                            "source": f"{company['name']}官网",
                            "title": line[:200],
                            "content": line[:500],
                            "url": company["news_url"],
                            "registration_numbers": extract_nmpa_numbers(line),
                        })
        print(f"    -> {len(news)} 条")
        return news

    @staticmethod
    def search_nmpa_registrations(company: dict) -> list[dict]:
        """搜索 NMPA 注册信息"""
        print(f"  [INFO] 正在搜索 {company['name']} NMPA 注册...")
        results = []
        for q in company["search_queries_nmpa"]:
            print(f"    [SEARCH] {q}")
            items = search_bing(q)
            for item in items:
                title = item.get("title", "")
                snippet = item.get("snippet", "")
                text = title + " " + snippet
                results.append({
                    "company_id": company["id"],
                    "company_name": company["name"],
                    "source": "NMPA搜索",
                    "query": q,
                    "title": title,
                    "content": snippet,
                    "url": item.get("url", ""),
                    "registration_numbers": extract_nmpa_numbers(text),
                })
        print(f"    -> {len(results)} 条")
        return results

    @staticmethod
    def search_news(company: dict) -> list[dict]:
        """搜索行业新闻与公告"""
        print(f"  [INFO] 正在搜索 {company['name']} 新闻...")
        results = []
        for q in company["search_queries_news"]:
            print(f"    [SEARCH] {q}")
            items = search_bing(q)
            for item in items:
                results.append({
                    "company_id": company["id"],
                    "company_name": company["name"],
                    "source": "新闻/公告",
                    "query": q,
                    "title": item.get("title", ""),
                    "content": item.get("snippet", ""),
                    "url": item.get("url", ""),
                    "registration_numbers": [],
                })
        print(f"    -> {len(results)} 条")
        return results

    @staticmethod
    def collect_all(company: dict) -> list[dict]:
        """对一个公司执行全渠道采集"""
        all_items = []
        try:
            news = DataCollector.fetch_company_news(company)
            all_items.extend(news)
        except Exception as e:
            print(f"    [ERROR] 官网采集失败: {e}")
        try:
            nmpa = DataCollector.search_nmpa_registrations(company)
            all_items.extend(nmpa)
        except Exception as e:
            print(f"    [ERROR] NMPA搜索失败: {e}")
        try:
            news_items = DataCollector.search_news(company)
            all_items.extend(news_items)
        except Exception as e:
            print(f"    [ERROR] 新闻搜索失败: {e}")
        return all_items


# ============================================================
# 产品分析器
# ============================================================

class ProductAnalyzer:
    """分析产品是否包含 Abcam 抗体/蛋白"""

    @staticmethod
    def analyze_item(item: dict) -> dict:
        """分析单条结果，判断是否涉及 Abcam"""
        title = item.get("title", "")
        content = item.get("content", "")
        text = title + " " + content

        has_abcam = contains_abcam(text)
        is_antibody = has_antibody_keywords(text)
        is_company = is_company_related(
            text,
            next(c for c in COMPANIES if c["id"] == item["company_id"]),
        )

        # 检测是否为 NMPA 获批产品
        has_nmpa = bool(item.get("registration_numbers"))

        return {
            **item,
            "has_abcam": has_abcam,
            "is_antibody_related": is_antibody,
            "is_company_related": is_company,
            "has_nmpa_registration": has_nmpa,
        }


# ============================================================
# 报告生成器
# ============================================================

class ReportGenerator:
    """生成监测报告"""

    @staticmethod
    def load_last_result() -> dict | None:
        """读取上次监测结果"""
        if CACHE_FILE.exists():
            try:
                return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, Exception):
                return None
        return None

    @staticmethod
    def save_current_result(data: dict):
        """保存本次监测结果"""
        CACHE_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def generate_company_report(
        company: dict, items: list[dict], last_result: dict | None
    ) -> str:
        """生成单个公司的监测报告"""
        company_items = [i for i in items if i["company_id"] == company["id"]]
        antibody_items = [i for i in company_items if i["is_antibody_related"]]
        abcam_items = [i for i in company_items if i["has_abcam"]]
        nmpa_items = [i for i in company_items if i["has_nmpa_registration"]]

        lines = []
        lines.append(f"# {company['name']} 新品监测报告\n")
        lines.append(f"**监测周期**：{LAST_MONTH} → {THIS_MONTH}")
        lines.append(f"**报告生成时间**：{NOW.strftime('%Y-%m-%d %H:%M')}\n")
        lines.append("---\n")

        # ---- 概览 ----
        lines.append("## 一、监测概览\n")
        lines.append(f"| 指标 | 数量 |")
        lines.append(f"|------|------|")
        lines.append(f"| 总线索 | {len(company_items)} 条 |")
        lines.append(f"| 抗体/蛋白相关 | {len(antibody_items)} 条 |")
        lines.append(f"| NMPA注册/备案产品 | {len(nmpa_items)} 条 |")
        lines.append(f"| 含 Abcam 抗体/蛋白 | {len(abcam_items)} 条 |")
        lines.append("")

        # ---- Abcam 使用情况 ----
        lines.append("## 二、Abcam 抗体/蛋白使用情况\n")
        if abcam_items:
            lines.append("> ⚠️ **发现可能涉及 Abcam 的产品线索，请重点关注！**\n")
            for item in abcam_items:
                title = item.get("title", "未知")
                url = item.get("url", "无")
                source = item.get("source", "未知")
                lines.append(f"### 🔍 {title}")
                lines.append(f"- **来源**：{source}")
                lines.append(f"- **链接**：{url}")
                lines.append(f"- **匹配依据**：文本中包含 Abcam 相关关键词")
                if item.get("registration_numbers"):
                    lines.append(
                        f"- **注册证号**：{', '.join(item['registration_numbers'])}"
                    )
                lines.append("")
        else:
            lines.append(
                "✅ **本期未发现使用 Abcam 抗体/蛋白的新产品。**\n"
            )

        # ---- NMPA 注册产品 ----
        lines.append("## 三、NMPA 注册/备案产品\n")
        if nmpa_items:
            for i, item in enumerate(nmpa_items, 1):
                lines.append(f"### {i}. {item.get('title', '未知')}")
                lines.append(f"- **来源**：{item.get('source', '未知')}")
                lines.append(f"- **链接**：{item.get('url', '无')}")
                if item.get("registration_numbers"):
                    lines.append(
                        f"- **注册证号**：{', '.join(item['registration_numbers'])}"
                    )
                lines.append(f"- **Abcam 相关**：{'✅ 是' if item['has_abcam'] else '❌ 否'}")
                lines.append(f"- **抗体/蛋白相关**：{'✅ 是' if item['is_antibody_related'] else '❌ 否'}")
                lines.append("")
        else:
            lines.append("本期未发现 NMPA 注册/备案产品信息。\n")

        # ---- 详细线索 ----
        lines.append("## 四、全部相关线索\n")
        if company_items:
            for i, item in enumerate(company_items, 1):
                lines.append(f"{i}. {item.get('title', '未知')}")
                lines.append(f"   - 来源: {item.get('source', '未知')}")
                lines.append(f"   - Abcam: {'✅' if item['has_abcam'] else '❌'}  |  "
                             f"抗体/蛋白: {'✅' if item['is_antibody_related'] else '❌'}  |  "
                             f"NMPA: {'✅' if item['has_nmpa_registration'] else '❌'}")
                lines.append("")
        else:
            lines.append("本期未发现相关线索。\n")

        # ---- 历史对比 ----
        lines.append("## 五、与上次监测对比\n")
        if last_result and company["id"] in last_result:
            prev = last_result[company["id"]]
            prev_count = prev.get("total_items", 0)
            cur_count = len(company_items)
            diff = cur_count - prev_count
            if diff > 0:
                lines.append(
                    f"📈 较上次监测新增 **{diff}** 条相关线索。\n"
                )
            elif diff < 0:
                lines.append(
                    f"📉 较上次监测减少 **{abs(diff)}** 条。\n"
                )
            else:
                lines.append("➡️ 与上次监测持平。\n")
        else:
            lines.append("*首次监测，无历史对比数据。*\n")

        # ---- 结论 ----
        lines.append("## 六、结论\n")
        if abcam_items:
            lines.append(
                "⚠️ **本期监测到可能涉及 Abcam 的产品线索，建议人工核实。**\n"
            )
        elif antibody_items:
            lines.append(
                "📌 **本期有抗体/蛋白类新品线索，但未发现 Abcam 成分。**\n"
            )
        else:
            lines.append(
                "✅ **本期未发现值得关注的新品动态。**\n"
            )

        lines.append(
            "\n---\n"
            "*注：本报告基于公开信息自动采集，不保证覆盖所有未公开的研发管线。"
            "如有疑似 Abcam 相关线索，建议进一步人工核实。*\n"
        )

        return "\n".join(lines)

    @staticmethod
    def generate_combined_report(
        all_company_data: dict[str, list[dict]]
    ) -> str:
        """生成汇总概览报告"""
        lines = []
        lines.append(f"# 🔬 多公司新品监测汇总报告\n")
        lines.append(f"**监测周期**：{LAST_MONTH} → {THIS_MONTH}")
        lines.append(f"**报告生成时间**：{NOW.strftime('%Y-%m-%d %H:%M')}\n")
        lines.append("---\n")

        lines.append("## 各公司概览\n")
        lines.append("| 公司 | 总线索 | 抗体/蛋白相关 | NMPA注册 | 含Abcam |")
        lines.append("|------|--------|--------------|----------|---------|")

        total_items = 0
        total_abcam = 0
        total_nmpa = 0

        for company in COMPANIES:
            items = all_company_data.get(company["id"], [])
            company_items = [i for i in items if i["company_id"] == company["id"]]
            abcam_count = sum(1 for i in company_items if i["has_abcam"])
            nmpa_count = sum(1 for i in company_items if i["has_nmpa_registration"])
            antibody_count = sum(1 for i in company_items if i["is_antibody_related"])
            total_items += len(company_items)
            total_abcam += abcam_count
            total_nmpa += nmpa_count
            lines.append(
                f"| {company['name']} | {len(company_items)} | "
                f"{antibody_count} | {nmpa_count} | {abcam_count} |"
            )

        lines.append(f"| **合计** | **{total_items}** | | **{total_nmpa}** | **{total_abcam}** |")
        lines.append("")

        # Abcam 重点提醒
        lines.append("## ⚠️ Abcam 相关线索\n")
        abcam_all = []
        for company in COMPANIES:
            items = all_company_data.get(company["id"], [])
            for item in items:
                if item["has_abcam"]:
                    abcam_all.append(item)
        if abcam_all:
            lines.append("> 以下线索可能涉及 Abcam 抗体/蛋白使用：\n")
            for item in abcam_all:
                lines.append(f"- **{item['company_name']}**：{item.get('title', '未知')[:100]}")
                lines.append(f"  🔗 {item.get('url', '无')}")
                lines.append("")
        else:
            lines.append("✅ 三家公司均未发现使用 Abcam 抗体/蛋白的新产品线索。\n")

        # NMPA 重点
        lines.append("## 📋 NMPA 注册/备案\n")
        nmpa_all = []
        for company in COMPANIES:
            items = all_company_data.get(company["id"], [])
            for item in items:
                if item["has_nmpa_registration"]:
                    nmpa_all.append(item)
        if nmpa_all:
            for item in nmpa_all:
                lines.append(f"- **{item['company_name']}**：{item.get('title', '未知')[:100]}")
                if item.get("registration_numbers"):
                    lines.append(f"  注册证号：{', '.join(item['registration_numbers'])}")
                lines.append(f"  🔗 {item.get('url', '无')}")
                lines.append("")
        else:
            lines.append("本期未发现 NMPA 注册产品线索。\n")

        lines.append("---\n")
        lines.append("*各公司详细报告请查看对应文件。*\n")

        return "\n".join(lines)


# ============================================================
# 主流程
# ============================================================

def main():
    print("=" * 60)
    print(f"  🔬 多公司月度新品监测")
    print(f"  监测对象: {' / '.join(c['name'] for c in COMPANIES)}")
    print(f"  运行时间: {NOW.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    # Step 1: 采集数据
    print("\n[Step 1] 采集各公司信息...\n")
    all_company_data = {}
    all_analyzed = []

    for company in COMPANIES:
        print(f"\n{'='*40}")
        print(f"  📌 {company['name']}")
        print(f"{'='*40}")
        items = DataCollector.collect_all(company)
        all_company_data[company["id"]] = items
        print(f"\n  -> {company['name']}: 共 {len(items)} 条原始数据")

    # Step 2: 分析
    print(f"\n[Step 2] 分析产品是否涉及 Abcam...\n")
    for company in COMPANIES:
        analyzed = [
            ProductAnalyzer.analyze_item(item)
            for item in all_company_data[company["id"]]
        ]
        all_company_data[company["id"]] = analyzed
        all_analyzed.extend(analyzed)
        abcam_count = sum(1 for i in analyzed if i["has_abcam"])
        print(f"  {company['name']}: 分析 {len(analyzed)} 条, "
              f"涉及 Abcam: {abcam_count} 条")

    # Step 3: 读取上次结果
    print(f"\n[Step 3] 读取历史记录...\n")
    last_result = ReportGenerator.load_last_result()
    if last_result:
        print(f"  -> 上次监测时间: {last_result.get('date', '未知')}")
    else:
        print("  -> 首次监测，无历史记录")

    # Step 4: 生成报告
    print(f"\n[Step 4] 生成监测报告...\n")

    # 4a: 各公司单独报告
    report_files = []
    for company in COMPANIES:
        report = ReportGenerator.generate_company_report(
            company,
            all_analyzed,
            last_result,
        )
        filename = f"{company['id']}-monitor-{THIS_MONTH}.md"
        filepath = REPORT_DIR / filename
        filepath.write_text(report, encoding="utf-8")
        report_files.append(filepath)
        print(f"  ✅ {company['name']} 报告: {filepath}")

    # 4b: 汇总报告
    combined = ReportGenerator.generate_combined_report(all_company_data)
    combined_path = REPORT_DIR / f"combined-monitor-{THIS_MONTH}.md"
    combined_path.write_text(combined, encoding="utf-8")
    report_files.append(combined_path)
    print(f"  ✅ 汇总报告: {combined_path}")

    # Step 5: 缓存本次结果
    print(f"\n[Step 5] 缓存结果供下次对比...\n")
    try:
        current_data = {
            "date": NOW.strftime("%Y-%m-%d %H:%M"),
            "month": THIS_MONTH,
        }
        for company in COMPANIES:
            items = all_company_data[company["id"]]
            current_data[company["id"]] = {
                "total_items": len(items),
                "abcam_count": sum(1 for i in items if i["has_abcam"]),
                "nmpa_count": sum(1 for i in items if i["has_nmpa_registration"]),
                "items": [
                    {
                        "title": i.get("title", "未知")[:80],
                        "has_abcam": i["has_abcam"],
                        "has_nmpa": i["has_nmpa_registration"],
                    }
                    for i in items if i["is_company_related"]
                ],
            }
        ReportGenerator.save_current_result(current_data)
        print("  ✅ 结果已缓存")
    except Exception as e:
        print(f"  [WARN] 缓存保存失败: {e}")

    # 打印摘要
    print("\n" + "=" * 60)
    print("  📊 报告摘要")
    print("=" * 60)
    for company in COMPANIES:
        items = all_company_data[company["id"]]
        abcam = sum(1 for i in items if i["has_abcam"])
        nmpa = sum(1 for i in items if i["has_nmpa_registration"])
        print(f"  {company['name']}: {len(items)}条 | "
              f"Abcam: {abcam} | NMPA: {nmpa}")
    print(f"\n  报告文件:")
    for fp in report_files:
        print(f"    📄 {fp}")
    print("=" * 60)

    sys.exit(0)


if __name__ == "__main__":
    main()
