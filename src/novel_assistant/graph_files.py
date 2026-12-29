import json
import re

# 模板里的占位符一次性替换，替换进去的内容不会被再次扫描。
_PLACEHOLDER_RE = re.compile(r"\{(agent_id|agent_name)\}")


def render_graph_file(agent_id: str, agent_name: str) -> str:
    """按模板生成某个智能体自己的 graph 文件。

    名称来自用户输入，可能含引号、反斜杠或换行，必须用 json.dumps 生成合法的
    Python 字符串字面量；不能直接拼进源码，也不能拼进文档字符串。
    """
    template = '''# -*- coding: utf-8 -*-
"""本智能体的 LangGraph 定义。每个智能体各自一份，对话调度会加载并执行本文件。"""
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

AGENT_ID = {agent_id}
AGENT_NAME = {agent_name}
RUNTIME_HANDLER = None


class AgentState(TypedDict, total=False):
    novel_id: str
    user_input: str
    shared_context: str
    output: str
    reply: str
    writes: list[dict[str, Any]]
    invoked_agents: list[str]


def prepare(state: AgentState) -> AgentState:
    """进入本智能体 graph 后的工作节点。运行时由调度器注入具体处理函数。"""
    if RUNTIME_HANDLER is not None:
        return RUNTIME_HANDLER(state)
    return state


def build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("prepare", prepare)
    graph.set_entry_point("prepare")
    graph.add_edge("prepare", END)
    return graph.compile()


graph = build_graph()
'''
    literals = {
        "agent_id": json.dumps(agent_id, ensure_ascii=False),
        "agent_name": json.dumps(agent_name, ensure_ascii=False),
    }
    return _PLACEHOLDER_RE.sub(lambda match: literals[match.group(1)], template)
