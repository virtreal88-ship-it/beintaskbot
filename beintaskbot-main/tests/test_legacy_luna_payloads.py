"""No provider calls: verify the exact legacy payloads and preserved contracts."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from legacy_ai_model import LUNA, legacy_completion_limits, legacy_model
from linear_news_policy import classify_news_source


@pytest.mark.parametrize('value',[None, '', 'gpt-4.1', 'gpt-4.1-2025-04-14', ' gpt-4o-mini-2024-07-18 ', 'gpt-4o-mini'])
def test_legacy_retired_selectors_choose_luna(value):
    assert legacy_model(value)==LUNA


def test_explicit_sol_and_separate_asr_are_not_rewritten():
    assert legacy_model('gpt-6.2-sol')=='gpt-6.2-sol'
    assert legacy_model('whisper-1')=='whisper-1'


def test_all_worker_chat_completion_requests_set_luna_mode():
    path=Path(__file__).resolve().parents[1]/'bot.py'
    tree=ast.parse(path.read_text(encoding='utf-8-sig'))
    calls=[node for node in ast.walk(tree) if isinstance(node,ast.Call) and any(
        keyword.arg=='model' and ast.unparse(keyword.value)=='LLM_MODEL' for keyword in node.keywords)]
    assert len(calls)==6
    for node in calls:
        kw=next(item for item in node.keywords if item.arg is None)
        limits=eval(compile(ast.Expression(body=kw.value),'<mocked-worker-limits>','eval'),
                    {'legacy_completion_limits':legacy_completion_limits,'LLM_MODEL':LUNA})
        assert limits['reasoning_effort']=='none' and 'max_tokens' not in limits
    assert sorted(kw.value.args[1].value for n in calls for kw in n.keywords
                  if kw.arg is None and len(kw.value.args)==2)==[500,500,1200,1800]


@pytest.mark.parametrize('kind',['feature','bug_fix'])
def test_feature_and_bug_are_classified_from_completed_luna_json(kind):
    api=Mock()
    api.chat.completions.create.return_value=SimpleNamespace(choices=[
        SimpleNamespace(message=SimpleNamespace(content='{"kind":"'+kind+'"}'))])
    result=classify_news_source({'parent_id':None,'description':'Synthetic customer change'},api,LUNA)
    assert result['kind']==kind and result['source_key']
    wire=api.chat.completions.create.call_args.kwargs
    assert wire['model']==LUNA and wire['reasoning_effort']=='none'
    assert wire['max_completion_tokens']==100 and 'max_tokens' not in wire
