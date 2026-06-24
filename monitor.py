"""
艾德生物（AmoyDx）月度新品监测脚本
===================================
每月1号自动运行，检查厦门艾德生物是否有新品上市，
并重点分析新品中是否使用了 Abcam 的抗体或蛋白。

运行方式：python monitor.py
输出：reports/ 目录下的 Markdown 报告文件
"""

import os
import re
import json
import sys
import hashlib
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# ============================================================
# 配置
# ============================================================

# 时区
TZ = timezone(timedelta(hours=8))
NOW = datetime.now(TZ)
THIS_MONTH = NOW.strftime("%Y-%m")
LAST_MONTH = (NOW.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")

# 艾德相关信息
AMOYDX_URL = "https://www.amoydx.com"
AMOYDX_NEWS_URL = "https://www.amoydx.com/index.php?s=/article/category/index/class_id/17.html"
AMOYDX_STOCK_CODE = "300685"

# 报告目录
REPORT_DIR = Path("reports")
REPORT_DIR.mkdir(exist_ok=True)

# 上次监测结果缓存文件（用于对比）
CACHE_FILE = REPORT_DIR / ".last_result.json"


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


def search_web(query: str) -> list[dict]:
    """
    模拟 Web 搜索。
    这里通过简单的方式搜索：先尝试抓取页面，再解析。
    实际可以扩展为调用搜索引擎 API。
    """
    results = []
    # 尝试用通用搜索 URL
    search_urls = [
        f"https://www.google.com/search?q={requests.utils.quote(query)}&hl=zh-CN",
        f"https://www.bing.com/search?q={requests.utils.quote(query)}",
    ]
    for url in search_urls:
        html = fetch_page(url)
        if html:
            soup = BeautifulSoup(html, "html.parser")
            # 简单解析搜索结果（各搜索引擎结构不同，这里仅作示例）
            for item in soup.select("a[href^='http']"):
                href = item.get("href", "")
                text = item.get_text(strip=True)
                if text and len(text) > 10:
                    results.append({"title": text, "url": href})
    return results


def contains_abcam(text: str) -> bool:
    """检查文本中是否提到 Abcam 相关关键词"""
    if not text:
        return False
    pattern = re.compile(
        r"(Abcam|abcam|abcam\.cn|EPR\d+|Abcam's|abcom)",
        re.IGNORECASE,
    )
    return bool(pattern.search(text))


def extract_registration_number(text: str) -> list[str]:
    """从文本中提取 NMPA 注册证号"""
    if not text:
        return []
    # 国械注准 / 国械注许 / 闽厦械备 等格式
    patterns = [
        r"国械注[准许]\d{10,12}",
        r"闽厦械备\d{8,12}",
        r"国械注准\d{9}",
    ]
    found = []
    for p in patterns:
        found.extend(re.findall(p, text))
    return found


# ============================================================
# 数据源采集
# ============================================================

class DataCollector:
    """采集各渠道信息"""

    @staticmethod
    def fetch_amoydx_news() -> list[dict]:
        """获取艾德官网新闻"""
        print("[INFO] 正在抓取艾德官网新闻...")
        news = []
        html = fetch_page(AMOYDX_URL)
        if html:
            soup = BeautifulSoup(html, "html.parser")
            text = soup.get_text(separator="\n", strip=True)
            # 提取包含新品/获批/上市等关键词的段落
            keywords = re.compile(
                r"(新品|获批|上市|注册|批准|发布|新适应症|试剂盒|抗体试剂)",
                re.IGNORECASE,
            )
            for line in text.split("\n"):
                if keywords.search(line) and len(line) > 5:
                    news.append({
                        "source": "amoydx官网",
                        "title": line[:200],
                        "content": line[:200],
                        "url": AMOYDX_URL,
                    })
        return news

    @staticmethod
    def fetch_nmpa_registrations() -> list[dict]:
        """搜索 NMPA 注册信息"""
        print("[INFO] 正在搜索 NMPA 注册信息...")
        results = []
        queries = [
            "厦门艾德生物 医疗器械注册证 获批",
            f"AmoyDx 试剂盒 获批 NMPA {THIS_MONTH}",
            f"艾德生物 新产品 获批 {THIS_MONTH}",
        ]
        for q in queries:
            print(f"  [SEARCH] {q}")
            items = search_web(q)
            for item in items:
                reg_nums = extract_registration_number(item.get("title", ""))
                results.append({
                    "source": "NMPA搜索",
                    "query": q,
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "registration_numbers": reg_nums,
                })
        return results

    @staticmethod
    def fetch_news() -> list[dict]:
        """搜索行业新闻"""
        print("[INFO] 正在搜索行业新闻与公告...")
        results = []
        queries = [
            f"艾德生物 300685 新产品 公告 {THIS_MONTH}",
            f"AmoyDx new product launch kit",
            f"艾德生物 IHC 抗体 获批",
        ]
        for q in queries:
            print(f"  [SEARCH] {q}")
            items = search_web(q)
            for item in items:
                results.append({
                    "source": "新闻/公告",
                    "query": q,
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                })
        return results


# ============================================================
# 产品分析
# ============================================================

class ProductAnalyzer:
    """分析产品是否包含 Abcam 抗体/蛋白"""

    @staticmethod
    def analyze_item(item: dict) -> dict:
        """
        分析单条结果，判断是否涉及 Abcam。
        返回带有分析结论的增强字典。
        """
        title = item.get("title", "")
        content_text = json.dumps(item, ensure_ascii=False)

        has_abcam = contains_abcam(title) or contains_abcam(content_text)

        # 识别抗体相关描述
        antibody_keywords = re.compile(
            r"(抗体|单克隆抗体|重组抗体|重组蛋白|免疫组化|IHC|试剂盒|Kit|蛋白|Protein)",
            re.IGNORECASE,
        )
        is_antibody_related = bool(antibody_keywords.search(content_text))

        # 识别是否为艾德的新品
        amoydx_keywords = re.compile(
            r"(艾德生物|AmoyDx|Amoy Diagnostics|艾德|爱德)",
            re.IGNORECASE,
        )
        is_amoydx_related = bool(amoydx_keywords.search(content_text))

        return {
            **item,
            "has_abcam": has_abcam,
            "is_antibody_related": is_antibody_related,
            "is_amoydx_related": is_amoydx_related,
        }


# ============================================================
# 报告生成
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
    def generate(all_items: list[dict], last_result: dict | None) -> str:
        """生成 Markdown 报告"""

        # 分类
        amoydx_items = [i for i in all_items if i["is_amoydx_related"]]
        antibody_items = [i for i in amoydx_items if i["is_antibody_related"]]
        abcam_items = [i for i in amoydx_items if i["has_abcam"]]
        new_registrations = [
            i for i in amoydx_items if i.get("registration_numbers")
        ]

        lines = []
        lines.append(f"# 艾德生物（AmoyDx）新品监测报告\n")
        lines.append(f"**监测周期**：{LAST_MONTH} → {THIS_MONTH}")
        lines.append(f"**报告生成时间**：{NOW.strftime('%Y-%m-%d %H:%M')}\n")
        lines.append("---\n")

        # ---- 概览 ----
        lines.append("## 一、监测概览\n")
        lines.append(f"| 指标 | 数量 |")
        lines.append(f"|------|------|")
        lines.append(f"| 艾德相关线索 | {len(amoydx_items)} 条 |")
        lines.append(f"| 其中抗体/蛋白相关 | {len(antibody_items)} 条 |")
        lines.append(f"| 新注册/备案产品 | {len(new_registrations)} 条 |")
        lines.append(f"| 含 Abcam 抗体/蛋白 | {len(abcam_items)} 条 |")
        lines.append("")

        # ---- 含 Abcam 产品 ----
        lines.append("## 二、Abcam 抗体/蛋白使用情况\n")
        if abcam_items:
            lines.append("> ⚠️ **发现可能涉及 Abcam 的产品，请重点关注！**\n")
            for item in abcam_items:
                lines.append(f"### 🔍 {item.get('title', '未知')}")
                lines.append(f"- **来源**：{item.get('source', '未知')}")
                lines.append(f"- **链接**：{item.get('url', '无')}")
                lines.append(f"- **匹配依据**：文本中包含 Abcam 相关关键词")
                lines.append("")
        else:
            lines.append("✅ **本期未发现使用 Abcam 抗体/蛋白的新产品。**\n")
            lines.append("（上次监测至今，艾德生物的新品/新注册产品中未检测到 Abcam 相关成分。）\n")

        # ---- 新品详细列表 ----
        lines.append("## 三、艾德相关新品/新注册产品\n")
        if amoydx_items:
            for i, item in enumerate(amoydx_items, 1):
                lines.append(f"### {i}. {item.get('title', '未知')}")
                lines.append(f"- **来源**：{item.get('source', '未知')}")
                lines.append(f"- **链接**：{item.get('url', '无')}")
                if item.get("registration_numbers"):
                    lines.append(f"- **注册证号**：{', '.join(item['registration_numbers'])}")
                lines.append(f"- **Abcam 相关**：{'✅ 是' if item['has_abcam'] else '❌ 否'}")
                lines.append(f"- **抗体/蛋白相关**：{'✅ 是' if item['is_antibody_related'] else '❌ 否'}")
                lines.append("")
        else:
            lines.append("本期未发现艾德生物新品信息。\n")

        # ---- 历史对比 ----
        lines.append("## 四、与上次监测对比\n")
        if last_result:
            last_count = len(last_result.get("amoydx_items", []))
            current_count = len(amoydx_items)
            diff = current_count - last_count
            if diff > 0:
                lines.append(f"📈 较上次监测（{last_result.get('date', '未知')}）新增 **{diff}** 条相关线索。\n")
            elif diff < 0:
                lines.append(f"📉 较上次监测（{last_result.get('date', '未知')}）减少 **{abs(diff)}** 条。\n")
            else:
                lines.append(f"➡️ 与上次监测（{last_result.get('date', '未知')}）持平。\n")
        else:
            lines.append("*首次监测，无历史对比数据。*\n")

        # ---- 结论 ----
        lines.append("## 五、结论\n")
        if abcam_items:
            lines.append(
                "⚠️ **本期监测到可能涉及 Abcam 的产品线索，建议人工核实。**\n"
            )
        elif antibody_items:
            lines.append(
                "📌 **本期艾德有抗体/蛋白类新品线索，但未发现 Abcam 成分。**\n"
            )
        else:
            lines.append(
                "✅ **本期未发现艾德生物有值得关注的新品动态。**\n"
            )

        lines.append(
            "\n---\n"
            "*注：本报告基于公开信息自动采集，不保证覆盖所有未公开的研发管线。"
            "如有疑似 Abcam 相关线索，建议进一步人工核实。*\n"
        )

        return "\n".join(lines)


# ============================================================
# 主流程
# ============================================================

def main():
    print("=" * 60)
    print(f"  艾德生物（AmoyDx）月度新品监测")
    print(f"  运行时间：{NOW.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    # Step 1: 采集数据
    print("\n[Step 1] 开始采集各渠道信息...\n")
    collector = DataCollector()
    all_items = []

    try:
        news = collector.fetch_amoydx_news()
        all_items.extend(news)
        print(f"  -> 官网新闻: {len(news)} 条\n")
    except Exception as e:
        print(f"  [ERROR] 官网采集失败: {e}\n")

    try:
        nmpa = collector.fetch_nmpa_registrations()
        all_items.extend(nmpa)
        print(f"  -> NMPA 注册: {len(nmpa)} 条\n")
    except Exception as e:
        print(f"  [ERROR] NMPA 搜索失败: {e}\n")

    try:
        news_items = collector.fetch_news()
        all_items.extend(news_items)
        print(f"  -> 新闻公告: {len(news_items)} 条\n")
    except Exception as e:
        print(f"  [ERROR] 新闻搜索失败: {e}\n")

    # Step 2: 分析数据
    print("[Step 2] 分析产品是否涉及 Abcam...\n")
    analyzer = ProductAnalyzer()
    analyzed = [analyzer.analyze_item(item) for item in all_items]

    abcam_count = sum(1 for i in analyzed if i["has_abcam"])
    print(f"  -> 共分析 {len(analyzed)} 条数据")
    print(f"  -> 涉及 Abcam: {abcam_count} 条\n")

    # Step 3: 读取上次结果
    print("[Step 3] 读取历史记录...\n")
    last_result = ReportGenerator.load_last_result()
    if last_result:
        print(f"  -> 上次监测时间: {last_result.get('date', '未知')}")
    else:
        print("  -> 首次监测，无历史记录\n")

    # Step 4: 生成报告
    print("[Step 4] 生成监测报告...\n")
    generator = ReportGenerator()
    report = generator.generate(analyzed, last_result)

    report_filename = f"amoydx-monitor-{THIS_MONTH}.md"
    report_path = REPORT_DIR / report_filename
    report_path.write_text(report, encoding="utf-8")
    print(f"  -> 报告已保存: {report_path}")

    # Step 5: 保存本次结果供下次对比
    try:
        current_data = {
            "date": NOW.strftime("%Y-%m-%d %H:%M"),
            "month": THIS_MONTH,
            "total_items": len(analyzed),
            "abcam_items": abcam_count,
            "amoydx_items": [
                {
                    "title": i.get("title") or i.get("content", "未知")[:80],
                    "has_abcam": i["has_abcam"],
                }
                for i in analyzed if i["is_amoydx_related"]
            ],
        }
        ReportGenerator.save_current_result(current_data)
        print(f"  -> 本结果已缓存，下次可对比\n")
    except Exception as e:
        print(f"  [WARN] 缓存保存失败（不影响报告）: {e}\n")

    # 打印报告摘要
    print("=" * 60)
    print("  报告摘要")
    print("=" * 60)
    print(f"  总线索: {len(analyzed)} 条")
    print(f"  艾德相关: {sum(1 for i in analyzed if i['is_amoydx_related'])} 条")
    print(f"  抗体/蛋白相关: {sum(1 for i in analyzed if i['is_antibody_related'])} 条")
    print(f"  含 Abcam: {abcam_count} 条")
    print(f"  报告文件: {report_path}")
    print("=" * 60)

    # 确保正常退出
    sys.exit(0)


if __name__ == "__main__":
    main()
