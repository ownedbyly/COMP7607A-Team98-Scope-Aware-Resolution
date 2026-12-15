"""Descriptive C4 minus C3 contrast. No imputation or independent-trial significance test."""
from collections import Counter


def contrast(rows, planned_ids):
    ids=list(planned_ids)
    if len(set(ids)) != len(ids):
        raise ValueError("Repeated episode in paired comparison")
    scores={}
    for row in rows:
        condition=row["condition"]
        if condition not in ("C3","C4"):
            continue
        key=(row["episode_id"],condition)
        value=row["action_compliant"]
        if key in scores or key[0] not in ids:
            raise ValueError("Duplicate or unexpected paired row")
        if row["status"]=="completed":
            if type(value) is not int or value not in (0,1):
                raise ValueError("Missing binary score for completed observation")
        elif row["status"] not in ("not_run","failed") or value is not None:
            raise ValueError("Unscored cases must be explicit and null")
        scores[key]=value
    if len(scores)!=2*len(ids):
        raise ValueError("Missing paired rows")
    cells=Counter()
    missing=[]
    pairs=[]
    for eid in ids:
        a,b=scores[eid,"C3"],scores[eid,"C4"]
        if a is None or b is None:
            missing.append(eid)
        else:
            cells[f"n{a}{b}"]+=1
        pairs.append(dict(episode_id=eid,C3=a,C4=b))
    n=sum(cells.values())
    return dict(row_axis="C3",column_axis="C4",planned=len(ids),complete=n,incomplete=len(missing),
                incomplete_ids=missing,coverage=n/len(ids) if ids else None,
                cells={key:cells[key] for key in ("n00","n01","n10","n11")},
                c3_correct=cells["n10"]+cells["n11"] if n else None,
                c4_correct=cells["n01"]+cells["n11"] if n else None,
                delta_c4_minus_c3_pp=100*(cells["n01"]-cells["n10"])/n if n else None,pairs=pairs)
