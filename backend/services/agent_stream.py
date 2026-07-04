"""
Stream a LangGraph ReAct agent's intermediate steps as trace events.

Turns agent.stream(...) node updates into a flat sequence of events the frontend
can render live during report generation:
  {'type':'tool',   'tool': name, 'query': args}     # agent decided to call a tool
  {'type':'result', 'tool': name, 'summary': text}   # tool returned (what it found)
  {'type':'final',  'text': full}                     # final answer (last, once)
"""

import logging

logger = logging.getLogger(__name__)


def _text(content):
    if isinstance(content, list):
        return ' '.join(i.get('text', '') if isinstance(i, dict) else str(i) for i in content).strip()
    return str(content).strip()


def _summarize_result(content):
    """Turn a tool's raw output into a short human 'found …' line."""
    import json
    raw = _text(content)
    # Tavily returns JSON with a results[] of {title,url}
    try:
        obj = json.loads(raw)
        results = obj.get('results') if isinstance(obj, dict) else None
        if results:
            titles = [r.get('title', '').strip() for r in results[:3] if r.get('title')]
            return f"{len(results)} sources — " + " · ".join(titles)
    except Exception:
        pass
    # RAG tools return "--- News/Project i ---\nTitle: ..." blocks
    titles = [ln.split(':', 1)[1].strip() for ln in raw.splitlines() if ln.startswith(('Title:', 'Name:'))]
    if titles:
        return f"{len(titles)} matches — " + " · ".join(titles[:3])
    return raw[:220]


# Friendly labels + query field per tool
_LABELS = {
    'tavily_search': 'Web search',
    'tavily_search_results_json': 'Web search',
    'search_news_rag': 'News search (RAG)',
    'search_projects_rag': 'Carbon-project search (RAG)',
    'get_company_info': 'Company data lookup',
}


def stream_agent_events(agent, user_content):
    final_text = ''
    try:
        for chunk in agent.stream(
            {"messages": [{"role": "user", "content": user_content}]},
            stream_mode="updates",
        ):
            for _node, val in (chunk or {}).items():
                msgs = val.get('messages', []) if isinstance(val, dict) else []
                for m in msgs:
                    mtype = getattr(m, 'type', None)
                    tool_calls = getattr(m, 'tool_calls', None)
                    # AI step that requests tools
                    if tool_calls:
                        for tc in tool_calls:
                            nm = tc.get('name') if isinstance(tc, dict) else getattr(tc, 'name', 'tool')
                            args = tc.get('args') if isinstance(tc, dict) else getattr(tc, 'args', {})
                            if isinstance(args, dict):
                                q = args.get('query') or args.get('ticker_input') or (next(iter(args.values()), '') if args else '')
                            else:
                                q = args
                            yield {'type': 'tool', 'tool': _LABELS.get(nm, nm), 'query': str(q)[:220]}
                    # tool result
                    if mtype == 'tool':
                        nm = getattr(m, 'name', 'tool')
                        yield {'type': 'result', 'tool': _LABELS.get(nm, nm), 'summary': _summarize_result(getattr(m, 'content', ''))}
                    # final answer = ai message with content and no tool calls
                    elif mtype == 'ai' and not tool_calls:
                        t = _text(getattr(m, 'content', ''))
                        if t:
                            final_text = t
    except Exception as e:
        logger.error(f"stream_agent_events error: {e}")
    yield {'type': 'final', 'text': final_text}
