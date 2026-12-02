import asyncio

from langchain_core.messages import HumanMessage, SystemMessage

from servers.llm import get_parser_chain
from servers.prompt import PARSER_PROMPT
from state import OverAllState

# 绑定结构化输出
model = get_parser_chain()


def _history_text(messages) -> str:
    """把最近几轮对话压成纯文本。

    不能直接传消息对象 —— 里面带着工具调用，模型会模仿着输出
    transfer_to_product，导致「Unknown tool type」和 400 错误。
    """
    lines = []
    for m in messages[-6:]:
        if getattr(m, "tool_calls", None):      # 跳过主管的工具调用
            continue
        if getattr(m, "type", "") == "tool":    # 跳过工具结果
            continue
        content = (m.content or "").strip()
        if not content:
            continue
        role = "用户" if m.type == "human" else "助手"
        lines.append(f"{role}：{content[:120]}")
    return "\n".join(lines)


async def parser_node(state: OverAllState) -> dict:
    """把用户的话解析成结构化需求。"""

    text = ""
    for msg in reversed(state["messages"]):
        if isinstance(msg, HumanMessage):
            text = msg.content
            break

    if not text:
        return {"requirement": {}}

    # 带上文，才能解析「那它值得买吗」里的指代；但只给纯文本
    context = _history_text(state["messages"][:-1])
    human = f"上文：\n{context}\n\n现在用户说：{text}" if context else text

    req = await model.ainvoke([
        SystemMessage(content=PARSER_PROMPT),
        HumanMessage(content=human),
    ])
    return {"requirement": req.model_dump()}
