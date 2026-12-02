import asyncio
import os
import sys

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.constants import START
from langgraph.graph import StateGraph
from langgraph.types import RetryPolicy

from agents.product_agent import product_node
from agents.reset_agent import reset_node
from agents.supervisor_agent import supervisor_node
from nodes.decide_node import decide_node
from nodes.evaluate_node import evaluate_node
from nodes.finance_node import finance_node
from nodes.filter_node import filter_node
from nodes.parser_node import parser_node
from state import OverAllState

load_dotenv()

DB_URI = os.getenv("DB_URI")


builder = StateGraph(state_schema=OverAllState)

builder.add_node("parser", parser_node)
builder.add_node(
    "supervisor_node",
    supervisor_node,
    retry_policy=RetryPolicy(
    max_attempts=3,
    initial_interval=1.0
    )
)
builder.add_node(
    "product_agent",
     product_node,
     retry_policy=RetryPolicy(
     max_attempts=3,
     initial_interval=1.0
     )
)
builder.add_node("reset_agent", reset_node)
builder.add_node("pipeline_filter", filter_node)
builder.add_node("pipeline_evaluate", evaluate_node)
builder.add_node("pipeline_finance", finance_node)
builder.add_node("pipeline_decide", decide_node)

builder.add_edge(START, "parser")
builder.add_edge("parser", "supervisor_node")
builder.add_edge("reset_agent", "supervisor_node")
builder.add_edge("pipeline_filter", "pipeline_evaluate")
builder.add_edge("pipeline_evaluate", "pipeline_finance")
builder.add_edge("pipeline_finance", "pipeline_decide")
builder.add_edge("pipeline_decide", "supervisor_node")


def after_product(state: OverAllState) -> str:
    """有具体型号 = 查价，直接回答；只给品类/预算 = 找商品，进决策流水线。"""
    req = state.get("requirement") or {}
    if req.get("product"):
        return "supervisor_node"
    return "pipeline_filter"


builder.add_conditional_edges(
    "product_agent",
    after_product,
    {
        "supervisor_node": "supervisor_node",
        "pipeline_filter": "pipeline_filter"
    },
)


def build_graph(checkpointer=None):
    return builder.compile(checkpointer=checkpointer)


graph = build_graph()


async def main():
    # async with AsyncPostgresSaver.from_conn_string(DB_URI) as saver:
    #     await saver.setup()
    #     g = builder.compile(checkpointer=saver)
    #     config = {"configurable": {"thread_id": "1"}}
    #
    #     r1 = await g.ainvoke({"messages": [HumanMessage(content="iPhone 16 Pro 多少钱")]}, config)
    #     r2 = await g.ainvoke({"messages": [HumanMessage(content="那它值得买吗")]}, config)
    #
    #     print(r1["messages"][-1].content)
    #     print(r2["messages"][-1].content)
    graph.get_graph().draw_mermaid_png(output_file_path="graph.png")


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
