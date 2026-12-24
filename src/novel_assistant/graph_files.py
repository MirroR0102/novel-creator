def render_graph_file(agent_id: str, agent_name: str) -> str:
    template = '''# -*- coding: utf-8 -*-
"""{agent_name} 的 LangGraph 定义。每个智能体各自一份，后续对话调度会加载本文件。"""
from typing import TypedDict

from langgraph.graph import END, StateGraph

AGENT_ID = "{agent_id}"
AGENT_NAME = "{agent_name}"


class AgentState(TypedDict, total=False):
    novel_id: str
    user_input: str
    shared_context: str
    output: str


def prepare(state: AgentState) -> AgentState:
    """读取共享资料后的准备步骤。具体模型调用在对话调度阶段接入。"""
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
