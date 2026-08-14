"""Bundled cold-start cognition for CORDIS.

These seeds let any model query provider/host lessons with ``cordis_query``
instead of re-discovering them by reading prose documents.  They are data,
not machinery: importing them never changes behavior by itself.
"""

from __future__ import annotations

from typing import Any, Dict, List


SEED_SOURCE_ID = "cordis-seed:cross-provider:v1"


def cross_provider_seeds() -> List[Dict[str, Any]]:
    """Return cross-provider and host-integration knowledge items."""
    return [
        {
            "kind": "knowledge",
            "subject": "CORDIS 定位：L4 记忆与自我上下文层",
            "content": (
                "Codex/DeepSeek 适配是分层问题：L0 模型行为（训练层，靠 prompt/AGENTS.md 缓解）、"
                "L1 接入配置（provider/model/catalog）、L2 协议转换（Responses/Completions，CC Switch 等代理负责）、"
                "L3 多 agent 子代理投递（openai/codex 上游+源码补丁负责）、L4 记忆与自我上下文、"
                "L5 工具/能力探测。CORDIS 只做 L4+L5，不修 L0/L2/L3。"
            ),
            "scope": "global",
            "source_id": SEED_SOURCE_ID,
            "confidence": 0.9,
            "metadata": {"topic": "adaptation", "layers": "L4/L5"},
        },
        {
            "kind": "knowledge",
            "subject": "DeepSeek × Codex 子代理投递未闭合（L3）",
            "content": (
                "非 OpenAI provider 下 spawn/followup 的任务正文放在 OpenAI 私有 encrypted_content 里，"
                "第三方后端解不了，子代理会收到空 Payload。简单改 input_text 仍可能无效；"
                "可靠格式是普通 role=user 消息。现有可行修复只有源码级补丁："
                "CCanxue/codex-deepseek-subagent-fix（非 OpenAI provider 下把 V2 任务退化为 user 消息）。"
                "上游 issue：openai/codex #36376 #36586 #36382；PR #35845 只覆盖部分场景。"
            ),
            "scope": "global",
            "source_id": SEED_SOURCE_ID,
            "confidence": 0.9,
            "metadata": {"topic": "provider-limit", "provider": "deepseek"},
        },
        {
            "kind": "pattern",
            "subject": "Codex MCP 工具按会话创建时加载",
            "content": (
                "改 ~/.codex/config.toml 的 [mcp_servers.*] 后，MCP 工具只在应用启动时加载："
                "必须完全退出并重启 Codex Desktop，且旧会话/旧线程不会补挂新工具，需要新开会话。"
            ),
            "scope": "global",
            "source_id": SEED_SOURCE_ID,
            "confidence": 0.9,
            "metadata": {"topic": "host-integration"},
        },
        {
            "kind": "capability",
            "subject": "codex-deepseek-adapter",
            "content": (
                "deepseek-adapter.ps1 支持 Status/PlugIn/PlugOut；只碰 ~/.codex/config.toml 顶层 "
                "model/model_provider/model_catalog_json、[model_providers.deepseek] 块和 ~/.codex/models.json，"
                "其余配置不动；切换前自动备份。切换 provider 后旧 Codex 线程可能不可见，数据不丢。"
            ),
            "scope": "global",
            "source_id": SEED_SOURCE_ID,
            "confidence": 0.9,
            "metadata": {"topic": "adapter", "tool": "codex-deepseek-adapter"},
        },
        {
            "kind": "knowledge",
            "subject": "MNE / Hermes Mnemosyne 记忆库",
            "content": (
                "Hermes Agent 的 Mnemosyne 记忆库是本地 SQLite（memories/working_memory/episodic_memory/triples），"
                "MNE Dashboard 是只读查看层：HTTP API 127.0.0.1:8765（/api/search、/api/memories、/api/triples 等）。"
                "CORDIS 通过直读 SQLite 或 HTTP 做只读适配，不重实现存储。"
            ),
            "scope": "global",
            "source_id": SEED_SOURCE_ID,
            "confidence": 0.9,
            "metadata": {"topic": "memory-source", "source": "mnemosyne"},
        },
        {
            "kind": "principle",
            "subject": "学习不能推断权限",
            "content": (
                "权限必须在任务开始前预先声明（authorization status/basis/allowed_actions）；"
                "认知记忆和策略学习永远不能推断或扩大权限。"
            ),
            "scope": "global",
            "source_id": SEED_SOURCE_ID,
            "confidence": 0.95,
            "metadata": {"topic": "authorization"},
        },
        {
            "kind": "principle",
            "subject": "完成度优先，小包主义",
            "content": (
                "每个机制必须有闭环、有证据、能改变下一次行为；三样半成品不如一样完整的。"
                "小包独立演进，不做大面积重构，不做控制平面。"
            ),
            "scope": "global",
            "source_id": SEED_SOURCE_ID,
            "confidence": 0.95,
            "metadata": {"topic": "engineering"},
        },
        {
            "kind": "knowledge",
            "subject": "Hermes MemoryProvider 抽象（可借鉴）",
            "content": (
                "Hermes Agent agent/memory_provider.py 定义 MemoryProvider ABC：is_available/initialize/"
                "system_prompt_block/prefetch/queue_prefetch/sync_turn/get_tool_schemas/handle_tool_call/"
                "shutdown，可选钩子 on_session_end/on_memory_write/on_delegation/backup_paths；"
                "MemoryManager 统一编排，同时只允许一个外部 provider，mem0 是懒加载依赖。"
            ),
            "scope": "global",
            "source_id": SEED_SOURCE_ID,
            "confidence": 0.9,
            "metadata": {"topic": "memory-provider", "source": "hermes"},
        },
    ]
