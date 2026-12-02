import json
import os
from dotenv import load_dotenv
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from contextlib import AsyncExitStack
from langchain_mcp_adapters.tools import load_mcp_tools

from servers.llm import get_pick_list_chain
from servers.prompt import PICK_LIST_PROMPT

load_dotenv()
SHOPPING_MCP = os.getenv("SHOPPING_MCP")

client = MultiServerMCPClient(
    {
        "apify": {
            "transport": "stdio",
            "command": "npx",
            "args": [
                "mcp-remote",
                "https://mcp.apify.com/?tools=silentflow/jd-products-scraper",
                "--header",
                f"Authorization: Bearer {SHOPPING_MCP}",
            ]
        }
    },
)
_stack = AsyncExitStack()
_tools = None

CATEGORY_CN = {
    "phone": "手机",
    "laptop": "笔记本电脑",
    "headphone": "耳机",
    "tablet": "平板电脑",
    "keyboard": "机械键盘",
    "mouse": "鼠标",
}

async def close_tools():
    """关闭 MCP 会话，必须在打开它的同一个 task 里调用。"""
    global _tools
    _tools = None
    await _stack.aclose()

async def get_tools():
    global _tools
    if _tools is None:
        # 只开一次会话，之后一直复用（npx 进程常驻）
        session = await _stack.enter_async_context(client.session("apify"))
        _tools = await load_mcp_tools(session)
    return _tools


def _category_cn(requirement: dict) -> str:
    """优先拿中文分类，拿不到就查表翻译成中文"""
    name = (requirement.get("category_cn") or "").strip()
    if name:
        return name
    return CATEGORY_CN.get(requirement.get("category") or "", "")

def build_query(requirement: dict) -> str:
    """按关键词搜商品时的查询词。"""
    parts = []
    cat = _category_cn(requirement)
    if cat:
        parts.append(cat)
    for value in (requirement.get("hard_specs") or {}).values():
        parts.append(str(value))
    for pref in (requirement.get("soft_prefs") or []):
        parts.append(str(pref))
    return " ".join(parts) or "商品"


RUNNER_TOOL = "silentflow--jd-products-scraper"
ITEMS_TOOL = "get-dataset-items"


async def _search(keyword: str, limit: int = 8,
                  min_price: float | None = None,
                  max_price: float | None = None) -> list[dict] | None:
    """两步：先跑采集拿 datasetId，再取数据行。"""

    tools = await get_tools()
    runner = next(t for t in tools if t.name == RUNNER_TOOL)

    args = {
        "keywords": [keyword],          # 是数组
        "maxItems": limit,
        "includeDetails": False,        # 只要价格，不逐页打开详情
        "waitSecs": 45,
    }
    if min_price:
        args["minPrice"] = int(min_price)
    if max_price:
        args["maxPrice"] = int(max_price)

    run = json.loads((await runner.ainvoke(args))[0]["text"])
    dataset = run.get("storages", {}).get("datasets", {}).get("default", {})
    if not dataset.get("itemCount"):
        print(f"[apify] {keyword} 没有采到商品")
        return []

    items_tool = next(t for t in tools if t.name == ITEMS_TOOL)
    res = await items_tool.ainvoke({"datasetId": dataset["id"]})
    data = json.loads(res[0]["text"])
    return data.get("items", [])


def to_offer(item: dict, index: int) -> dict:
    """把京东的字段映射成下游认识的结构。"""
    specs = {}
    if item.get("brand"):
        specs["品牌"] = item["brand"]
    if item.get("model"):
        specs["型号"] = item["model"]

    return {
        "id": str(item.get("id") or index),
        "name": item.get("title") or "",
        "price": float(item.get("price") or 0),
        "shipping": 0,
        "coupon": 0,
        "stock": item.get("inStock", True) is not False,
        "specs": specs,
        "platform": item.get("shopName") or "",
        "source": item.get("url") or "",
        "reviews": item.get("reviewsCount"),
        "good_rate": item.get("goodRate"),
    }


async def find_products(requirement: dict, limit: int = 8) -> list[dict]:
    """查询产品"""
    budget = requirement.get("budget")
    min_budget = requirement.get("min_budget")

    items = await _search(
        build_query(requirement),
        limit,
        min_price=min_budget,
        max_price=budget
    )
    offers = [to_offer(x, i) for i, x in enumerate(items, 1)]
    # 采集端已经按价格筛过，这里再兜一次（防止 actor 忽略参数）
    if min_budget:
        offers = [o for o in offers if o["price"] >= min_budget]
    if budget:
        offers = [o for o in offers if o["price"] <= budget]
    return offers

async def _pick_all(product: str, items: list[dict]) -> list[dict]:
    """挑出所有同型号的候选。"""
    if len(items) == 1:
        return items

    candidates = "\n".join(
        f"{i}. {x.get('title', '')}  ¥{x.get('price')}" for i, x in enumerate(items)
    )

    try:
        res = await get_pick_list_chain().ainvoke([
            SystemMessage(content=PICK_LIST_PROMPT.format(product=product, candidates=candidates)),
            HumanMessage(content="选哪些？"),
        ])
        picked = [items[i] for i in res.indices if 0 <= i < len(items)]
        print(f"[pick_all] {product} -> {res.indices} ({res.reason})")
        return picked
    except Exception as e:
        print(f"[pick_all] 失败: {type(e).__name__} - {e}")
        return items[:1]
