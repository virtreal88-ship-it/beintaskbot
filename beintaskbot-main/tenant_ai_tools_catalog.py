"""Catalog for the universal AI tool layer.

Definitions do not grant access or register an executor. A tool must have an
implemented adapter and a server-authorized agent policy before it is exposed.
"""
_TOOLS = (
    ('crm.documents', 'Read a limited summary of directly related CRM documents visible to the employee.', 'dialogs:view', 'read', ()),
    ('dialog.history', 'Read the source dialogue history and its status, source and assignee.', 'dialogs:view', 'read', ('before',)),
    ('dialog.events', 'Read system events and internal comments visible in the source dialogue.', 'dialogs:view', 'read', ('before',)),
    ('dialog.related', 'Find authorized dialogues linked to the confirmed customer.', 'dialogs:view', 'read', ()),
    ('customer.search', 'Search contacts and companies within the authorized scope.', 'customers:view', 'read', ('query',)),
    ('customer.context', 'Read confirmed identity, known phone numbers and related interaction history.', 'customers:view', 'read', ()),
    ('deal.pipelines', 'List visible sales pipelines and stages.', 'deals:view', 'read', ()),
    ('deal.find', 'Find visible deals linked to the source customer.', 'deals:view', 'read', ()),
    ('deal.history', 'Read a visible deal, its status, assignee and history.', 'deals:view', 'read', ('deal_id',)),
    ('task.find', 'Find related tasks, their assignees, deadlines, states and results.', 'tasks:view', 'read', ()),
    ('task.find_similar', 'Find similar unfinished tasks before creating a task.', 'tasks:view', 'read', ('query',)),
    ('case.find', 'Find current and previous authorized customer cases.', 'support:view', 'read', ()),
    ('case.developer_tasks', 'Read linked developer tasks through the existing Linear integration.', 'support:view', 'read', ('case_id',)),
    ('employee.available', 'List eligible employees, roles, availability and assigned sources.', 'dialogs:view', 'read', ()),
    ('contact.create', 'Create a contact without assuming identity from an unverified number.', 'customers:create', 'write', ('name',)),
    ('company.create', 'Create a company using the native CRM permissions.', 'companies:create', 'write', ('name',)),
    ('contact.update', 'Update a contact within the granted customer scope.', 'customers:update', 'write', ('contact_id', 'fields')),
    ('customer.save_phone', 'Record the single phone in the admitted customer message as an unverified staff-only note; never change identity links. Requires customer and dialogue update access.', 'customers:update', 'write', ()),
    ('task.create', 'Create a standalone task linked to the originating dialogue.', 'tasks:create', 'write', ('text', 'responsible_id')),
    ('task.assign', 'Assign the task returned by the previous rule step.', 'tasks:assign', 'write', ('responsible_id',)),
    ('task.set_status', 'Change the status of the task returned by the previous rule step.', 'tasks:update', 'write', ('status',)),
    ('deal.create', 'Create a deal after checking existing customer records.', 'deals:create', 'write', ('title', 'pipeline_id', 'stage_id')),
    ('deal.move', 'Move the native deal returned by the previous rule step to an authorized stage.', 'deals:update', 'write', ('stage_id',)),
    ('deal.assign', 'Assign an existing deal to an eligible employee.', 'deals:update', 'write', ('deal_id', 'responsible_id')),
    ('case.create', 'Create a case for a distinct problem in the source dialogue.', 'support:create', 'write', ('title', 'description')),
    ('case.assign', 'Assign the case returned by the previous rule step to an eligible employee.', 'support:update', 'write', ('responsible_id',)),
    ('dialog.transfer', 'Transfer the source dialogue to an eligible employee after staff approval.', 'dialogs:update', 'write', ('responsible_id',)),
    ('dialog.close', 'Close the source dialogue using its current lifecycle rules.', 'dialogs:close', 'write', ()),
    ('reminder.create', 'Create a reminder associated with the source dialogue.', 'dialogs:update', 'write', ('text', 'due_at')),
    ('dialog.comment', 'Add an internal comment to the source dialogue.', 'dialogs:update', 'write', ('text',)),
)

MODES = frozenset({'denied', 'approval', 'automatic'})
_BY_ID = {tool[0]: tool for tool in _TOOLS}

_ARGUMENTS = {
    'before': {'type': 'string', 'description': 'Opaque pagination cursor.'},
    'query': {'type': 'string', 'description': 'Search text.'},
    'deal_id': {'type': 'string', 'description': 'Existing deal identifier.'},
    'case_id': {'type': 'string', 'description': 'Existing case identifier.'},
    'task_id': {'type': 'string', 'description': 'Existing task identifier.'},
    'contact_id': {'type': 'string', 'description': 'Existing contact identifier.'},
    'responsible_id': {'type': 'integer', 'description': 'Eligible employee identifier.'},
    'pipeline_id': {'type': 'string', 'description': 'Existing pipeline identifier.'},
    'stage_id': {'type': 'string', 'description': 'Existing stage identifier.'},
    'name': {'type': 'string', 'description': 'Contact name.'},
    'title': {'type': 'string', 'description': 'Document title.'},
    'description': {'type': 'string', 'description': 'Description of the distinct problem.'},
    'text': {'type': 'string', 'description': 'Task, reminder or internal comment text.'},
    'phone': {'type': 'string', 'description': 'Phone provided by the customer, without identity verification.'},
    'due_at': {'type': 'string', 'description': 'Deadline with timezone.'},
    'status': {'type': 'string', 'description': 'Requested task status.'},
    'fields': {'type': 'object', 'description': 'Contact fields accepted by the authorized adapter.'},
}


def catalog():
    """Stable metadata before the runtime applies grants and adapter availability."""
    return [dict(id=ident, model_name=ident.replace('.', '_'), description=description,
                 permission=permission, kind=kind, input_schema={
                     'type': 'object', 'additionalProperties': False,
                     'properties': {key: dict(_ARGUMENTS[key]) for key in required},
                     'required': list(required)},
                 modes=sorted(MODES), default_mode='denied', available=False,
                 result='Server-confirmed result or a bounded failure/approval status.')
            for ident, description, permission, kind, required in _TOOLS]


def normalize_policy(value):
    """Reject unknown grants; absent tools always remain denied."""
    if not isinstance(value, dict):
        raise ValueError('invalid_tool_policy')
    if set(value) - _BY_ID.keys() or any(not isinstance(mode, str) or mode not in MODES for mode in value.values()):
        raise ValueError('invalid_tool_policy')
    return {ident: value.get(ident, 'denied') for ident in _BY_ID}
