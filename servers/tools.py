from langchain_core.tools import tool
from servers.price_mcp import _pick_all, _search
from services.cache import cache_get, cache_set

# ============ 路由工具（只给主管看，不会真的执行）============
@tool
def product_agent() -> str:
    """当用户问商品的价格、或者想找某类商品（如「300 以内的耳机」「iPhone 多少钱」）时，
    转给商品 Agent。它会按需查一个报价，或者找一批候选。"""
    return "transferred"


@tool
def reset_agent() -> str:
    """当用户问某个商品的口碑、评测、缺点、值不值得买时，转给评测 Agent。"""
    return "transferred"

# ============ 真实工具（给商品子 Agent 用）============
async def _price_lines(product: str) -> str:
    """查同型号的多条报价（带缓存）。"""
    key = f"pricelist::{product}"
    hit = await cache_get(key)
    if hit is not None:
        print(f"[cache] 命中 {key}")
        return hit

    items = await _search(product, 12)
    if not items:
        return f"没有查到「{product}」的报价"

    same = await _pick_all(product, items)
    if not same:
        return f"搜到了商品，但没有和「{product}」完全对应的型号"

    # 价格从低到高，自营优先展示在前面
    same = sorted(same, key=lambda x: (not x.get("isSelfOperated"), x.get("price") or 0))

    lines = []
    for x in same[:6]:
        # 京东标题常把「12GB+256GB」放在中段，截太短会丢掉配置
        title = (x.get("title") or "")[:60]
        price = x.get("price")
        shop = x.get("shopName") or ""
        tag = "自营" if x.get("isSelfOperated") else shop
        lines.append(f"- {title}：¥{price}（{tag}）")

    prices = [x.get("price") for x in same if x.get("price")]
    if prices:
        lines.append(f"价格区间：¥{min(prices):.0f} ~ ¥{max(prices):.0f}")

    text = "\n".join(lines)
    await cache_set(key, text)
    return text

@tool
async def check_price(product: str) -> str:
    """查询某个**具体型号**在京东的多个报价。

    product 传完整型号，例如「小米15」「iPhone 16 Pro」「索尼 WH-1000XM5」。
    会返回同型号不同配置/店铺的价格，以及价格区间。
    不要传品类名（如「手机」），那种情况请用 search_products。
    """
    return await _price_lines(product)

@tool
async def search_products(keyword: str, min_price: int = 0, max_price: int = 0) -> str:
    """按关键词搜索京东商品，返回若干候选（编号、标题、价格、店铺）。

    keyword 传搜索词，例如「头戴式游戏耳机」「笔记本电脑」。
    min_price / max_price 是价格区间（元），0 表示不限。
    """
    items = await _search(
        keyword,
        8,
        min_price=min_price or None,
        max_price=max_price or None,
    )
    if not items:
        return f"没有搜到「{keyword}」的商品"

    lines = []
    for i, item in enumerate(items, 1):
        lines.append(
            f"{i}. {item.get('title', '')}  ¥{item.get('price')}  {item.get('shopName', '')}"
        )
    return "\n".join(lines)