from typing import Literal
from langchain_core.messages import SystemMessage
from servers.prompt import SUPERVISOR_PROMPT
from langgraph.constants import END
from langgraph.types import Command
from servers.llm import get_supervisor
from servers.tools import product_agent, reset_agent
from state import OverAllState

model = get_supervisor()

model_with_tools = model.bind_tools(
    [product_agent, reset_agent],
    parallel_tool_calls=False,  # 一次只选一个工具
)


def _sanitize(messages):
    """去掉孤立的 ToolMessage（没有对应的 tool_call）"""
    out = []
    seen_ids = set()

    for m in messages:
        calls = getattr(m, "tool_calls", None)
        if calls:
            seen_ids.update(tc["id"] for tc in calls)
            out.append(m)
            continue

        if getattr(m, "type", "") == "tool":
            if getattr(m, "tool_call_id", None) not in seen_ids:
                print(f"[sanitize] 丢弃孤立 ToolMessage {getattr(m, 'tool_call_id', None)}")
                continue

        out.append(m)

    return out


async def supervisor_node(state: OverAllState) -> Command[Literal[
    "product_agent",
    "reset_agent",
    "__end__",
]]:
    messages = [SystemMessage(content=SUPERVISOR_PROMPT)] + _sanitize(state["messages"])
    res = await model_with_tools.ainvoke(messages)

    if res.tool_calls:
        goto = res.tool_calls[0]["name"]
    else:
        goto = END

    return Command(
        goto=goto,
        update={"messages": [res]}
    )


