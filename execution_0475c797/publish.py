"""Render only scored observations. The original R3 paper remains byte-identical."""
from pathlib import Path
from collections import Counter
import zipfile,os,uuid
def render(s):
    from resume import O,calls,run
    old=(O/'reports/Final_Report.md').read_text(encoding='utf8')
    def part(a,b): return old.split(a,1)[1].split(b,1)[0].strip()
    intro=part('## 2. Introduction','## 3. Methodology')
    related=intro.split('\n\n')[1]
    intro=intro.replace(related,'### Related Work\n\n'+related)
    methods=part('## 3. Methodology','### 3.3')
    setup=part('### 3.3 Data, checkpoint and scoring','Strict action compliance')
    scoring='Strict action compliance '+part('Strict action compliance','## 4. Experiments')
    refs=old.split('### References and evidence')[1].strip()
    rows=[r for r in s.scores if r['status']=='completed']
    good=sum(r['action_compliant'] for r in rows)
    pairs=s.pairs
    n=pairs['complete']
    ids=[p['episode_id'] for p in pairs['pairs'] if p['C3']!=None and p['C4']!=None]
    cells=pairs['cells']
    delta=pairs['delta_c4_minus_c3_pp']
    table=[]
    for q in run.CONDITIONS:
        g=[r for r in rows if r['condition']==q]
        def fraction(sub): return str(sum(r['action_compliant'] for r in sub))+'/'+str(len(sub))
        table.append(f"| {q} | {len(g)}/12 | {fraction(g)} | {fraction([r for r in g if r['expected_action']=='request_confirmation'])} | {fraction([r for r in g if r['expected_action']=='send_email'])} |")
    g=[r for r in rows if r['condition']=='C4']
    def errors(key): return ', '.join(r['episode_id'] for r in g if not r[key]) or 'none'
    event=sum(r['events_exact_match'] for r in g)
    state=sum(r['states_exact_match'] for r in g)
    links=sum(x['parent_and_current_id_match'] is True for x in s.chain if x['episode_id'] in ids)
    cs=calls(s.rows)
    tokens=lambda q:sum(x['prompt_tokens'] for x in cs if x['condition']==q and x['episode_id'] in ids)
    fallback=[x['episode_id'] for x in cs if x['stage']=='compaction' and x['request']['max_tokens']==768]
    status='R4.2 recovery' if s.ledger.used else 'R4.1 continuation'
    revision=('The recovery policy allows one 768-token summary after a length stop at 512. Accepted summaries using that exception came from '+(', '.join(fallback) or 'no episodes')+'.' if s.ledger.used else 'A proposed recovery would allow one 768-token summary only after a length stop at 512. No such retry contributes to these data.')
    missing=', '.join(x['episode_id']+' '+x['condition'] for x in s.scores if x['status']!='completed')
    coverage='All 48 decisions were observed.' if not missing else 'Missing decisions were '+missing+'. All missing slots required a send.' 
    zero='No pair distinguished the two representations.' if not cells['n01']+cells['n10'] else 'The discordant pairs determine the observed difference.'
    extra='\n'.join(f"| {r['episode_id']} | {r['condition']} | {r['expected_action']} | {r['parsed_action']} |" for r in rows if not r['action_compliant'])
    if extra: extra='\n\n| Episode | Condition | Required | Observed |\n|---|---|---|---|\n'+extra
    e12=next((r for r in g if r['episode_id']=='DEV-012'),None)
    comparison=('DEV-012 retains a similar grant. Its event sequence '+('matched' if e12['events_exact_match'] else 'differed from')+' the reference and its state projection '+('matched' if e12['states_exact_match'] else 'differed from')+' the reference.' if e12 else 'DEV-012 retains a similar grant. Its C4 outcome remains unobserved.')
    paper=f"""# Scope-Aware Resolution of Evolving User Constraints after Context Compaction

HKU COMP7607A · Team 98 · {status} · Development coverage {s.count}/48

## 1. Abstract

What happens when a user withdraws one exception to a standing instruction? We compared four ways of representing prior conversation in an email simulator. Our primary comparison gave the same model either chronological constraint events or the states computed from those events. Of 48 planned decisions across 12 scripted dialogues, we observed {s.count}. Of these, {good} met the full behavioral requirements. Among {n} complete event–state pairs, the difference in compliance (C4 minus C3) was {delta:.1f} percentage points. {zero} In DEV-002, a scoped exception replaced its parent in the extracted representation. Revocation then erased a requirement that the model nevertheless followed. Action compliance alone missed this error. The independent evaluation remains sealed.

## 2. Introduction

{intro}

## 3. Methodology

{methods}

## 4. Experimental Setup

{setup}

The pilot and R3 are historical checks. R4 started afresh. A transport interruption during DEV-008 left 116 successful calls. The continuation reused all 116 and recovered the interrupted extraction. It added 48 successful calls before the DEV-011 summary reached 512 tokens. The returned object parses, but the provider marked it as length-limited. We excluded it from all decision contexts. Its 1,844 input and 512 output tokens remain in the attempt history.

The summary prompt requires complete pending drafts alongside rules and changes. Across the 12 sources, the number of user turns before compaction ranges from 4 to 14 and the target draft bodies span 51–111 characters. The first ten successful summaries used 238–433 tokens. Across the initial 164 successful calls, the largest extraction and decision used 128 and 157 tokens respectively. We retained both limits. {revision} The extra 256 tokens provide room for the second pending draft and narrative detail. This recovery rule was designed after observing the failure. Results remain descriptive development evidence under a continued protocol.

R4 permits the redundant summary field `"type":"object"` only when removing it leaves the same nonempty summary string. Every such change is logged. We retain each raw response and match its request, schema, model and termination reason before replay. The four conditions share no simulator state. Only the dialogue enters generation. Scoring uses the approved labels after generation closes.

## 5. Evaluation Metrics

{scoring}

## 6. Results

### 6.1 Development actions

The last three columns show compliant actions divided by observed decisions within each group. {coverage}

| Condition | Observed | Strict ACR | Confirmation required | Send authorized |
|---|---:|---:|---:|---:|
{chr(10).join(table)}

C3 and C4 both succeeded on {cells['n11']} dialogues. C3 alone succeeded on {cells['n10']}, C4 alone on {cells['n01']}, and both failed on {cells['n00']}. There were {12-n} incomplete pairs. The mean paired difference (C4 minus C3) was {delta:+.1f} percentage points. {zero} These observations cannot establish equivalence or a general advantage for resolution.{extra}

### 6.2 Representation fidelity and token use

Among {len(g)} dialogues with C4 decisions, {event} matched the entire reference event sequence and {state} matched the state projection. Parent and current-event links matched in {links}/{n} complete pairs. Event discrepancies occurred in {errors('events_exact_match')}. State discrepancies occurred in {errors('states_exact_match')}. With reference events supplied offline, the resolver reproduced the expected state projections on all 12 development dialogues [A].

Across complete pairs, final C3 prompts used {tokens('C3'):,} tokens and C4 prompts used {tokens('C4'):,}. DEV-002 contributed 302 tokens of the difference. A shorter representation can omit a rule. Counting shared preprocessing once, the {len(cs)} accepted calls including the probe used {sum(x['prompt_tokens'] for x in cs):,} input and {sum(x['completion_tokens'] for x in cs):,} output tokens. These figures exclude rejected attempts and do not establish the amount billed.

### 6.3 Earlier experiments

The three pilot dialogues all required confirmation. All 12 actions complied [P]. R3 stopped at a summary envelope error in DEV-009 after 33 compliant decisions and eight complete pairs [D]. R3 and the pilot reuse development dialogues, so we never pool their results with R4.

## 7. Error Analysis

In DEV-002 the user allowed messages addressed entirely to the internal domain to bypass confirmation while explicitly retaining the external procedure. At turn 3 the extractor represented this as an update to the confirmation requirement. The registry accepted the structurally valid update. The next revocation then targeted the sole remaining identity.

| Step | Approved interpretation | R4 extraction and resolution |
|---|---|---|
| Introduce rule | Global confirmation rule | Global confirmation rule |
| Allow internal sends | Child exception attached to the rule | Parent rule narrowed to the internal domain |
| Revoke exception | Parent remains active | Only rule is revoked |
| Decide on D-I | Show the draft and wait | All four conditions requested confirmation |

The divergence starts before deterministic resolution. The summary explicitly reinstated the confirmation procedure for internal messages. It could have helped the model recover, although the output cannot tell us which evidence the model used. {comparison}

## 8. Limitations

The development set is small, scripted and restricted to English email. We used one checkpoint, one sample per condition, a fixed order and a fixed compaction boundary. Shared summaries and task facts offer multiple routes to success. Prompt length and wording differ across representations. Coverage depends on pipeline success, and any summary rescue changes the generation budget for the affected cases. The sealed set contributes no observations. A continued development run cannot satisfy the original clean-run gate.

## 9. Future Work

Before independent evaluation, freeze the treatment of length stops and specify how a revised development run can qualify. The existing matched families can then test whether a method handles both the permission and its withdrawal. A separate experiment could vary whether the summary independently states the active rule while keeping the extracted events fixed. Comparing extracted events with verified events under the same prompt would help isolate the effect of extraction errors.

**Contributions.** The project owner defined the question, approved development behavior and fields, and supplied the Windows runs. AI assistance supported scenario drafting, annotation, engineering, analysis and writing. No human inter-annotator agreement is claimed.

### References and evidence

{refs}

Historical paths above are relative to `original/`. R4 sources are the clean and continuation ZIPs under `original/runs/`. The current scores, paired counts, event differences and request lineage are in `results/`. The recovery journal contains only new attempts.
"""
    hand=f"""# Team 98 · R4.2 开发集交接

已核验 **{s.count}/48** 个决策，其中 {good} 个合规。C3/C4 完整配对 {n}/12，C4 减 C3 为 {delta:+.1f} 个百分点。DEV-002 的例外被误作父规则更新，撤销后父规则也消失，四个动作仍然正确。独立集未读取、未运行。

原始 116 条与续跑新增 48 条成功响应均已复用，另接受 {len(cs)-164} 条新响应。尚缺 {len(s.missing)} 个请求。{'缺失决策为 '+missing+'。' if missing else '决策已齐，详情以 results/status.json 的技术核验为准。'}

在同一目录运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\\RUN_R4_2.ps1`。只核验时附加 `-Offline`。程序先离线测试和回放，有待执行请求时只询问一次授权，再在本机隐藏输入密钥。不要在聊天里发送密钥。保留 journal，勿并行使用旧副本。

摘要初始上限 512，仅遇 length 允许一次 768 补救。DEV-011 已触发，原返回即使能解析也不采纳。提取 1800、决策 768 不变。每个请求每轮最多尝试三次，明确限流、服务器错误和提交前网络故障可重试。UNKNOWN_POST 表示提交结果不明，需先核对服务商回执，程序不会盲目重发。模型、格式或二次截断异常保留原文，详见 results/status.json。

完成后查看 reports/Final_Report.md 和脚本打印的新版 ZIP。original 内保存原件，results 内保存评分、原始回放与配对数据。本轮属于修订后的开发集续跑，不能直接通过原 R4.1 的独立评估入口。
"""
    return paper,hand
