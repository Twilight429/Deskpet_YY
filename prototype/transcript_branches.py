"""Validate quoted alternatives against explicit, flow-scoped source links.

These links do not prove that a player chose an option or completed a route.
Any continuation within a group still requires content review; the checks reject
known branch entries, nested choices and explicit jumps across that boundary.
"""


def option_target(option):
    """Return a consistent direct talk target, or None for an unresolved action."""
    outcome=option.get('branchOutcome')
    values=[]
    if outcome is not None:
        if not isinstance(outcome,dict):raise ValueError('invalid branch outcome')
        if outcome.get('type')!='jump-talk':return None
        value=outcome.get('targetTalkId')
        if type(value) is not int or value<0:raise ValueError('invalid branch target')
        values.append(value)
    for field in ('targetTalkId','jumpToId'):
        value=option.get(field)
        if value is not None:
            if type(value) is not int or value<0:raise ValueError('invalid branch target')
            values.append(value)
    if len(set(values))>1:raise ValueError('conflicting branch targets')
    return values[0] if values else None


def flow_key(dialogue):
    value=dialogue.get('flow')
    if (not isinstance(value,dict) or not isinstance(value.get('flowListName'),str)
            or not value['flowListName'].strip()
            or any(type(value.get(k)) is not int or value[k]<0 for k in ('flowId','stateId'))):
        return None
    return value['flowListName'],value['flowId'],value['stateId']


def resolve_branch_groups(chapter,selected,groups):
    """Pin each reviewed quote group to one or more raw alternative options.

    Groups must partition the already reviewed contiguous excerpt. A target is
    meaningful only inside the same flow and must resolve to a unique line.
    Alternative conditions are OR links, never an inferred sequence of choices.
    """
    if not isinstance(groups,list) or not 1<=len(groups)<=16:
        raise ValueError('one to sixteen explicit branch groups required')
    dialogues=chapter.get('dialogues',[])
    if not isinstance(selected,list) or not selected:raise ValueError('empty branch excerpt')
    selected_set=set(selected);used=set();resolved=[]
    for group in groups:
        if not isinstance(group,dict):raise ValueError('invalid branch group')
        indices=group.get('dialogue_indices');conditions=group.get('conditions')
        if (not isinstance(indices,list) or not indices
                or any(type(i) is not int or i<0 or i>=len(dialogues) for i in indices)
                or any(b!=a+1 for a,b in zip(indices,indices[1:]))
                or not set(indices).issubset(selected_set) or used.intersection(indices)
                or not isinstance(conditions,list) or not 1<=len(conditions)<=16):
            raise ValueError('invalid or overlapping conditional dialogue range')
        used.update(indices)
        scope=flow_key(dialogues[indices[0]])
        if scope is None or any(flow_key(dialogues[i])!=scope for i in indices):
            raise ValueError('branch group crosses or lacks a source flow')
        links=[];seen_conditions=set()
        for condition in conditions:
            if not isinstance(condition,dict):raise ValueError('invalid option condition')
            pi=condition.get('prompt_dialogue_index');oi=condition.get('option_index')
            if (type(pi) is not int or pi<0 or pi>=len(dialogues) or pi in indices
                    or type(oi) is not int or oi<0 or (pi,oi) in seen_conditions):
                raise ValueError('invalid or duplicate source option reference')
            seen_conditions.add((pi,oi));prompt=dialogues[pi];options=prompt.get('options',[])
            if flow_key(prompt)!=scope or oi>=len(options):
                raise ValueError('source option is outside the quoted flow')
            target=option_target(options[oi])
            if target is None:raise ValueError('source option has no direct talk target')
            targets=[i for i,line in enumerate(dialogues)
                     if flow_key(line)==scope and type(line.get('talkId')) is int and line['talkId']==target]
            if targets!=[indices[0]]:raise ValueError('ambiguous or mismatched source branch target')
            links.append({'prompt_dialogue_index':pi,'option_index':oi,
                          'target_dialogue_index':indices[0],'target_talk_id':target,
                          'flow':{'flowListName':scope[0],'flowId':scope[1],'stateId':scope[2]}})
        known_entries=set()
        for line in dialogues:
            if flow_key(line)!=scope:continue
            for option in line.get('options',[]):
                target=option_target(option)
                if target is not None:known_entries.add(target)
        for index,next_index in zip(indices,indices[1:]):
            line=dialogues[index];following=dialogues[next_index]
            if line.get('options'):raise ValueError('branch group contains an unresolved nested choice')
            if following.get('talkId') in known_entries:
                raise ValueError('branch group crosses another option entry')
            jump=line.get('jumpToId')
            if jump is not None and (type(jump) is not int or jump<0 or jump!=following.get('talkId')):
                raise ValueError('branch group crosses an explicit dialogue jump')
        resolved.append({'dialogue_indices':indices,'conditions':links})
    if used!=selected_set:raise ValueError('branch groups do not cover the reviewed excerpt')
    if [i for group in resolved for i in group['dialogue_indices']]!=selected:
        raise ValueError('branch groups change the reviewed source order')
    return resolved
