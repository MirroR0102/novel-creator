def render_graph_file(agent_id: str, agent_name: str) -> str:
    template = '''# -*- coding: utf-8 -*-
"""{agent_name} 的 LangGraph 定义。每个智能体各自一份，对话调度会加载并执行本文件。"""
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

AGENT_ID = "{agent_id}"
AGENT_NAME = "{agent_name}"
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
    return template.replace("{agent_id}", agent_id).replace("{agent_name}", agent_name)
