"""商品 Agent：有型号走 ReAct 子 Agent，没型号走确定性检索。"""

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.prebuilt import create_react_agent

from servers.llm import get_worker
from servers.price_mcp import find_products
from servers.tools import check_price, search_products
from servers.prompt import PRODUCT_AGENT_PROMPT
from state import OverAllState

_agent = create_react_agent(
    get_worker(),
    tools=[check_price, search_products],
    prompt=PRODUCT_AGENT_PROMPT,
)


def _task(req: dict) -> str:
    """把结构化需求写成一句任务，交给子 Agent。"""
    parts = []
    if req.get("product"):
        parts.append(f"查一下「{req['product']}」的价格")
    else:
        name = req.get("category_cn") or "商品"
        parts.append(f"找一些「{name}」的商品")

    if req.get("budget"):
        parts.append(f"预算上限 {int(req['budget'])} 元")
    if req.get("min_budget"):
        parts.append(f"价格不低于 {int(req['min_budget'])} 元")
    for value in (req.get("hard_specs") or {}).values():
        parts.append(str(value))
    for pref in (req.get("soft_prefs") or []):
        parts.append(str(pref))

    return "，".join(parts)


async def product_node(state: OverAllState) -> dict:
    req = state.get("requirement") or {}
    last = state["messages"][-1]
    tool_call_id = last.tool_calls[0]["id"] if getattr(last, "tool_calls", None) else None

    # ① 没给型号 → 仍用确定性检索，返回结构化候选给流水线
    if not req.get("product"):
        offers = await find_products(req)
        return {"offers": offers}

    # ② 给了型号 → 交给子 Agent（自己决定查几次、怎么换词）
    try:
        res = await _agent.ainvoke(
            {"messages": [HumanMessage(content=_task(req))]},
            config={"recursion_limit": 12},
        )
        text = (res["messages"][-1].content or "").strip() or "没有查到报价"
    except Exception as e:
        print(f"[product_agent] 失败: {type(e).__name__} - {e}")
        text = "查询商品时出错了，请稍后再试"

    # 拿不到 tool_call_id 就不要发工具消息 —— 否则历史里会出现孤立的 tool 消息
    if not tool_call_id:
        print("[product_agent] 缺少 tool_call_id，跳过工具消息")
        return {"offers": []}

    return {
        "offers": [],
        "messages": [ToolMessage(content=text, tool_call_id=tool_call_id)],
    }
