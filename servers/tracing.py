"""LLM 调用追踪。

LangChain 的回调会沿着 config 往下传，所以只要在 graph.astream 的 config 里
挂上这个 handler，所有节点里的模型调用都会被记录，不用改任何节点。

输出：
1. 终端打印每次调用的模型、输入摘要、输出内容、耗时；
2. 完整内容落盘到 logs/llm/，方便事后翻。
"""

import json
import time
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler

LOG_DIR = Path("logs") / "llm"


def _short(text: str, n: int = 100) -> str:
    text = (text or "").replace("\n", " ").strip()
    return text[:n] + ("…" if len(text) > n else "")


def _dump(name: str, content: str) -> None:
    """落盘失败不影响主流程（比如目录只读）。"""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        (LOG_DIR / name).write_text(content, encoding="utf-8")
    except Exception as e:
        print(f"[trace] 落盘失败 {name}: {type(e).__name__}")


class LLMTraceHandler(BaseCallbackHandler):
    """把每次模型调用的输入输出打印并落盘。"""

    def __init__(self) -> None:
        self._seq = 0
        self._start: dict[str, float] = {}

    # ---- 调用开始 ----
    def on_chat_model_start(self, serialized, messages, **kwargs):
        self._seq += 1
        run_id = str(kwargs.get("run_id") or self._seq)
        self._start[run_id] = time.time()

        inv = kwargs.get("invocation_params") or {}
        model = (
            inv.get("model")
            or (serialized or {}).get("kwargs", {}).get("model")
            or (serialized or {}).get("name")
            or "?"
        )
        flat = messages[0] if messages else []
        system = next((m.content for m in flat if m.type == "system"), "")
        human = next((m.content for m in flat if m.type == "human"), "")

        print(f"\n[LLM #{self._seq}] {model}")
        if system:
            print(f"  system: {_short(system, 60)}")
        print(f"  input : {_short(human, 90)}")

        body = "\n\n".join(f"== {m.type} ==\n{m.content}" for m in flat)
        _dump(f"{self._seq:03d}_in.txt", body)

    # ---- 调用结束 ----
    def on_llm_end(self, response, **kwargs):
        run_id = str(kwargs.get("run_id") or "")
        cost = time.time() - self._start.get(run_id, time.time())

        text, tool_args, tool_name = "", None, None
        try:
            gen = response.generations[0][0]
            msg = getattr(gen, "message", None)
            if msg is not None:
                text = msg.content or ""
                calls = getattr(msg, "tool_calls", None)
                if calls:
                    tool_name = calls[0].get("name")
                    tool_args = calls[0].get("args")
                elif getattr(msg, "additional_kwargs", None):
                    raw = msg.additional_kwargs.get("tool_calls") or []
                    if raw:
                        try:
                            tool_args = json.loads(raw[0]["function"]["arguments"])
                        except Exception:
                            tool_args = raw[0]["function"]["arguments"]
            else:
                text = getattr(gen, "text", "")
        except Exception as e:
            text = f"<解析输出失败: {e}>"

        usage = (response.llm_output or {}).get("token_usage") or {}
        tokens = usage.get("total_tokens")

        head = f"[LLM #{self._seq}] ← {cost:.1f}s"
        if tokens:
            head += f" tokens={tokens}"
        print(head)
        if tool_name:
            print(f"  tool      : {tool_name} {_short(json.dumps(tool_args or {}, ensure_ascii=False), 160)}")
        elif tool_args is not None:
            print(f"  structured: {_short(json.dumps(tool_args, ensure_ascii=False), 200)}")
        if text:
            print(f"  output    : {_short(text, 160)}")

        payload = text or json.dumps(tool_args, ensure_ascii=False)
        _dump(f"{self._seq:03d}_out.txt", payload)


def trace_config() -> dict:
    """给 astream / ainvoke 用的 config 片段。"""
    return {"callbacks": [LLMTraceHandler()]}
