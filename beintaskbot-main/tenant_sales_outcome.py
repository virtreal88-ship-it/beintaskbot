"""Structured outcome for sales callback tasks, independent of the employee's notes."""

OPTIONS=('contacted','no_answer','interested','callback','demo','declined')
LINKED='deal_linked'


def options(task):
    if not task.get('sales_handoff') or task.get('status')!='open':
        return []
    return [*OPTIONS,*([LINKED] if task.get('deal_id') and task.get('linked_deal_active') else [])]


def project(task):
    if not task.get('sales_handoff'):
        task.pop('sales_outcome',None)
    elif (task.get('capabilities') or {}).get('complete'):
        task['sales_outcome_options']=options(task)
    task.pop('linked_deal_active',None)
    return task
