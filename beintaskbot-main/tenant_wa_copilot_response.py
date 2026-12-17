"""Bounded status and usage for one manual WhatsApp web Responses call."""
OUTCOMES=frozenset({'output_limit','content_filter','refusal','not_completed','invalid_shape','empty_output'})


class WaCopilotResponseError(ValueError):
    def __init__(self, outcome, usage=None):
        self.outcome=outcome if outcome in OUTCOMES else 'invalid_shape'
        self.usage=usage
        # Never store or stringify provider status strings, reason text or body.
        super().__init__(self.outcome)


def _usage(value):
    if not isinstance(value,dict):
        return None
    keys=('input_tokens','output_tokens','total_tokens')
    values=[value.get(k) for k in keys]
    if (any(type(v) is not int or v<0 or v>=2**31 for v in values)
            or values[0]==0 or values[2]!=values[0]+values[1]):
        return None
    return dict(zip(keys,values))


def parse(response):
    try:
        payload=response.json()
    except (ValueError,TypeError):
        raise WaCopilotResponseError('invalid_shape') from None
    if not isinstance(payload,dict):
        raise WaCopilotResponseError('invalid_shape')
    status=payload.get('status')
    if status=='incomplete':
        details=payload.get('incomplete_details')
        reason=details.get('reason') if isinstance(details,dict) else None
        outcome=('output_limit' if reason=='max_output_tokens' else
                 'content_filter' if reason=='content_filter' else 'not_completed')
        raise WaCopilotResponseError(outcome)
    if status!='completed':
        failure='not_completed' if status in ('failed','cancelled','queued','in_progress') else 'invalid_shape'
        raise WaCopilotResponseError(failure)
    if payload.get('error') is not None or payload.get('incomplete_details') is not None:
        raise WaCopilotResponseError('invalid_shape')
    usage=_usage(payload.get('usage'))
    outputs=payload.get('output')
    if not isinstance(outputs,list):
        raise WaCopilotResponseError('invalid_shape')
    final=[]
    legacy=[]
    explicit_final=False
    for item in outputs:
        if not isinstance(item,dict):
            raise WaCopilotResponseError('invalid_shape')
        if item.get('type')=='reasoning':
            continue
        if (item.get('type')!='message' or item.get('role')!='assistant'
                or item.get('status')!='completed' or not isinstance(item.get('content'),list)):
            raise WaCopilotResponseError('invalid_shape')
        phase=item.get('phase')
        if phase not in (None,'commentary','final_answer'):
            raise WaCopilotResponseError('invalid_shape')
        explicit_final = explicit_final or phase=='final_answer'
        for part in item['content']:
            if isinstance(part,dict) and part.get('type')=='refusal':
                raise WaCopilotResponseError('refusal',usage)
            if not isinstance(part,dict) or part.get('type')!='output_text' or not isinstance(part.get('text'),str):
                raise WaCopilotResponseError('invalid_shape')
            if phase=='final_answer':
                final.append(part['text'])
            elif phase is None:
                legacy.append(part['text'])
    # The official Responses output message distinguishes preambles from
    # final answer. Do not let a completed preamble become a customer draft.
    text=''.join(final if explicit_final else legacy).strip()
    if not text:
        raise WaCopilotResponseError('empty_output',usage)
    if len(text)>16000 or any(0xd800<=ord(char)<=0xdfff or char=='\x00' for char in text):
        raise WaCopilotResponseError('invalid_shape')
    return text,usage


def account_wa_response(tenant,call_key,kind,generator,*args,**options):
    from tenant_ai_spend_budget import account_response

    def one_call(*provider_args,**provider_options):
        try:
            return generator(*provider_args,**provider_options,wa_manual_outcome=True)
        except WaCopilotResponseError as failure:
            # Distinguish no usable text from transport ambiguity. The existing
            # ledger alone decides whether reported usage fits its reservation.
            return failure,failure.usage

    text,usage=account_response(tenant,call_key,kind,one_call,*args,**options)
    if isinstance(text,WaCopilotResponseError):
        raise text
    return text,usage


def public_failure(error):
    explanations={
        'output_limit':'Chat AI не завершил черновик в заданном лимите.',
        'content_filter':'Chat AI не вернул черновик из-за фильтра безопасности.',
        'refusal':'Chat AI отказался подготовить черновик.',
        'not_completed':'Chat AI не завершил обработку запроса.',
        'invalid_shape':'Chat AI вернул некорректный ответ.',
        'empty_output':'Chat AI не вернул текст черновика.',
    }
    return explanations[error.outcome]+' Запрос не будет отправлен повторно автоматически.'
