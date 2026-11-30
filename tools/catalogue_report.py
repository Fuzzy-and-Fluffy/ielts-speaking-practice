"""Write a private, offline old-vs-new question inventory for the selected local bank."""
import argparse
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from local_bank import load_catalogue


def write_report(bank, output):
    audit = []
    load_catalogue(bank, audit)
    data = json.dumps(audit, ensure_ascii=False).replace("<", "\\u003c")
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>当季口语题库对照 · 2026 年 9–12 月</title><style>
:root{font:17px/1.55 system-ui,sans-serif;color:#173736;background:#fafbf8}
body{max-width:64rem;margin:auto;padding:1rem}h1{font-size:clamp(1.5rem,5vw,2.3rem)}
input,select{font:inherit;max-width:100%;padding:.4rem;border:1px solid #9caaa4;border-radius:.5rem;background:white}
label{display:inline-grid;margin:0 .65rem .6rem 0}li{padding:.65rem 0;border-top:1px solid #d5ddd6;list-style:none}
p{margin:.3rem 0}ul{padding:0}small{color:#435c53}a{color:#175d50;margin-right:.6rem}
</style><h1>当季口语题库对照</h1><p>2026 年 9–12 月 · 中国大陆 · 与导入前这台电脑上的题库比较</p>
<p id="summary"></p><label>范围<select id="which"><option value="new">本次新增</option><option value="old">原题合并及补充来源</option>
<option value="all">全部核对条目</option></select></label><label>部分<select id="part"><option value="">全部</option>
<option>Part 1 topic</option><option>Part 1</option><option>Part 2</option><option>Part 3</option></select></label>
<label>查找题目或来源<input type="search" id="find"></label><p id="count" aria-live="polite"></p><ul id="items"></ul>
<script>""" + (ROOT / "catalog.js").read_text(encoding="utf-8") + "\nconst inventory = " + data + """;
const get = id => document.getElementById(id);
const parts = {'Part 1 topic':'Part 1 话题','Part 1':'Part 1 问句','Part 2':'Part 2 题卡','Part 3':'Part 3 追问'};
for (const o of get('part').options) if (o.value) {o.value=o.textContent; o.textContent=parts[o.value]}
function node(tag,text) {const e=document.createElement(tag);e.textContent=text;return e}
const unified = new Map();
for(const row of inventory){
    const key=row.part+'|'+QuestionCatalog.textKey(row.text);
    if(!unified.has(key)) unified.set(key,{...row,topics:new Set(),variants:[],evidence:[]});
    const dest=unified.get(key);
    dest.added &&= row.added;
    dest.touched ||= row.touched;
    dest.topics.add(row.topic);
    dest.variants.push(...row.variants);
    for(const e of row.evidence)if(!dest.evidence.some(v=>JSON.stringify(v)===JSON.stringify(e)))dest.evidence.push(e);
}
const globallyRanked = QuestionCatalog.rank([...unified.values()].filter(x=>x.touched));
get('summary').textContent = Object.entries(parts).map(([key,label]) =>
    label + '新增 ' + globallyRanked.filter(x=>x.part===key && x.added).length).join(' · ');
function draw(){
  const term=get('find').value.trim().toLowerCase();
  const rows=globallyRanked.filter(x=>(get('which').value==='all'||x.added===(get('which').value==='new'))
    && (!get('part').value || x.part===get('part').value)
    && [x.text,x.topic,...x.variants,...x.evidence.map(e=>e.source)].join(' ').toLowerCase().includes(term));
  get('count').textContent=rows.length+' 条';
  const list=document.createDocumentFragment();
  for(const r of rows){
    const li=document.createElement('li'), counts=QuestionCatalog.counts(r);
    li.append(node('small',[parts[r.part], r.added?'新增':'已合并',counts.sources+' 个收录来源'].join(' · ')),node('p',r.text));
    if(r.topic!==r.text)li.append(node('small','所属话题 · '+[...r.topics].join(' / ')));
    const evidence=document.createElement('details');
    const cited=r.evidence.filter(e=>!QuestionCatalog.isLead(e));
    const names=[...new Set(cited.map(QuestionCatalog.publisherName))];
    if(r.evidence.some(QuestionCatalog.isLead))names.push('待核线索');
    evidence.append(node('summary',names.join('、')));
    for (const e of r.evidence){
      const line=document.createElement('p');
      const kinds={search:'关键词搜索 · 原帖待核',pending:'原帖待核',reprint:'转载记录',socialPost:'帖子正文',originalPost:'原帖正文',sharedPost:'原帖正文 · 可能需要登录小红书',topicPage:'题目详情',roundup:'考点回忆汇总',prepArticle:'备考文章',catalogue:'当季题单',dataset:'题库数据文件'};
      const title=[kinds[QuestionCatalog.citationKind(e)],e.source,e.region,e.date,e.wording==='translation'?'回忆译文':e.dateKind==='practice'?'改写练习':null].filter(Boolean).join(' · ');
      if(/^https?:\\/\\//i.test(e.url)){const a=node('a',title);a.href=e.url;a.target='_blank';a.rel='noopener noreferrer';line.append(a)}
      else line.textContent=title;
      evidence.append(line);
    }
    li.append(evidence);list.append(li);
  }
  get('items').replaceChildren(list);
}
for (const key of ['which','part','find'])get(key).addEventListener('input',draw);
draw();</script></html>"""
    output.write_text(page, encoding="utf-8")
    return audit


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bank", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = write_report(args.bank, args.output)
    print(f"Wrote comparison for {len(rows)} topic and question records.")
