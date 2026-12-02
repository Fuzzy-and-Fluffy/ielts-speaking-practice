const byId = id => document.getElementById(id);
function setting(key, fallback) {
  try { return localStorage.getItem("ielts." + key) || fallback; } catch { return fallback; }
}
function saveSetting(key, value) {
  try { localStorage.setItem("ielts." + key, value); } catch { /* The interview also runs offline with storage disabled. */ }
}
let lang = setting("lang", navigator.language.startsWith("zh") ? "zh" : "en");
const t = (en, zh) => lang === "zh" ? zh : en;
const lengths = [30, 240, 30, 60, 120, 30, 270, 0];
const english = ["Introduction", "Interview", "Introduce the cue card", "Preparation", "Long turn", "Rounding off", "Discussion", "Closing"];
const chinese = ["开场与身份确认", "日常问答", "介绍题卡", "考生准备", "个人陈述", "简短追问", "深入讨论", "结束语"];
const groups = [0,0,1,1,1,1,2,3];
const names = () => lang === "zh" ? chinese : english;
const stamp = seconds => String(Math.floor(seconds / 60)).padStart(2,"0") + ":" + String(seconds % 60).padStart(2,"0");
function countdownText(milliseconds) {
  const seconds = Math.ceil(milliseconds / 1000);
  return (milliseconds <= 0 ? "+" : "") + stamp(Math.abs(seconds));
}
function shuffled(items) {
  const result = [...items];
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [result[i], result[j]] = [result[j], result[i]];
  }
  return result;
}
let paper, stage, q, deadline, remaining, started, everStarted, finished;
let startingInterview = false;
let readOnResume = false;
// Examiner playback and connection errors can also hold a timer at null.
// Only a deliberate pause requires a new Resume action before reopening the live mic.
let interviewPaused = false;
let lastExaminerVoice = "";
let sharedPart1Clock = false;
function liveAnswerComplete(nextChoice) {
  if (!ExaminerReader.live() || workspaceView !== "mock" || finished || deadline === null) return;
  if (stage === 0 || stage === 4) { byId("advance").click(); return; }
  if (stage !== 1 && stage !== 6) return;
  const count = stage === 1 ? paper.questions.length : discussionQuestions().length;
  const next = q + 1;
  if (sectionBalance() <= 0 || next >= count) { byId("advance").click(); return; }
  if (stage === 6 && !paper.manual && Number.isInteger(nextChoice) && nextChoice > 0 && nextChoice < count - next) {
    // Only the unasked portion of this paper can move. The bank and the asked prefix stay in order.
    const discussion = paper.followups || paper.card.discussion;
    const [chosen] = discussion.splice(next + nextChoice, 1);
    discussion.splice(next, 0, chosen);
    previewPaper = null;
  }
  selectQuestion(next);
}
const sourceStatus = new Map(), localities = new Set();
if (typeof BANK !== "undefined" && Array.isArray(BANK.part1) && Array.isArray(BANK.cards)) {
  for (const item of [...BANK.part1, ...BANK.cards]) {
    for (const record of [...QuestionCatalog.evidenceFor(item), ...Object.values(item.questionEvidence || {}).flat()]) {
      localities.add(QuestionCatalog.regionKey(record));
      const name = QuestionCatalog.publisherName(record);
      if (name) sourceStatus.set(name, sourceStatus.get(name) || !QuestionCatalog.isLead(record));
    }
  }
}
const poolOptions = [...sourceStatus.keys()];
const regionOptions = [...localities].filter(key => !["mainland-unspecified", "unspecified"].includes(key)).sort();
for (const key of ["mainland-unspecified", "unspecified"]) if (localities.has(key)) regionOptions.push(key);
const mainlandOptions = regionOptions.filter(key => key !== "unspecified");
let selectedPools = [...poolOptions], selectedRegions = [...regionOptions];
let libraryPart = "part1", part1ByQuestion = false;
const pickedShort = new Map(), pickedFollowups = new Map();
let pickedCard = null;
let workspaceView;
const workspaceViews = ["library", "mock", "talk"];
let previewPaper, previewLanguage;
const publisherLabels = {
  "ShiShi AP Center":["ShiShi AP Center","石室 AP 中心"],
  "Guangzhou Global Education":["Guangzhou Global Education","广州环球教育"],
  "New Oriental":["New Oriental","新东方"],
  "Andrew's Open English Forum":["Andrew's Open English Forum","Andrew 英语论坛"],
  "小红书":["Xiaohongshu","小红书"]
};
const regionLabels = {
  all:["All regions","全部地区"], mainland:["Mainland China","中国大陆"],
  "mainland-unspecified":["Mainland China · city unspecified","中国大陆（未注明城市）"],
  unspecified:["Other or unspecified location","其他或未注明地区"],
  beijing:["Beijing","北京"], guangzhou:["Guangzhou","广州"], hangzhou:["Hangzhou","杭州"],
  nanjing:["Nanjing","南京"], shandong:["Shandong","山东"], zhengzhou:["Zhengzhou","郑州"]
};
function regionLabel(key) {
  return regionLabels[key] ? t(...regionLabels[key]) : key.charAt(0).toUpperCase() + key.slice(1);
}
function publisherLabel(name) {
  const label = publisherLabels[name] ? t(...publisherLabels[name]) : name;
  return sourceStatus.get(name) ? label : label + t(" (unverified)", "（待核线索）");
}
function regionNames(regions) {
  if (mainlandOptions.length && regions.length === mainlandOptions.length && !regions.includes("unspecified")) return regionLabel("mainland");
  return regions.map(regionLabel).join(" + ");
}
function selectedNames(pools, regions) {
  const names = pools.length === poolOptions.length ? t("All sources","全部来源") : pools.map(publisherLabel).join(" + ");
  return [names, regions.length < regionOptions.length && regionNames(regions)].filter(Boolean).join(" · ");
}
function inSelectedPool(item) {
  return QuestionCatalog.matches(item, selectedPools, selectedRegions);
}
function allowedQuestions(item, field) {
  return (item[field] || []).filter(text => QuestionCatalog.allowsQuestion(item, text, selectedPools, selectedRegions));
}
function topicInScope(item) {
  return inSelectedPool(item) || allowedQuestions(item, "questions").length > 0;
}
function evidenceOf(item) {
  return QuestionCatalog.evidenceFor(item);
}
function evidenceText(record) {
  const linkTypes = {
    search:["Keyword search · original post unverified", "关键词搜索 · 原帖待核"],
    pending:["Original post unverified", "原帖待核"],
    reprint:["Reprinted report", "转载记录"],
    socialPost:["Post details", "帖子正文"],
    originalPost:["Original post", "原帖正文"],
    sharedPost:["Original post · Xiaohongshu sign-in may be required", "原帖正文 · 可能需要登录小红书"],
    topicPage:["Topic details", "题目详情"],
    roundup:["Test-centre roundup", "考点回忆汇总"],
    prepArticle:["Preparation article", "备考文章"],
    dataset:["Question-bank file", "题库数据文件"],
    catalogue:["Seasonal catalogue", "当季题单"]
  };
  const type = linkTypes[QuestionCatalog.citationKind(record)];
  const labels = {
    exam: ["Exam date", "考试日期"], published: ["Publication date", "发布日期"],
    updated: ["Updated", "更新日期"], season: ["Season", "考季"]
  };
  const dateLabel = QuestionCatalog.isLead(record) ? ["Date listed in the lead", "线索标注日期"] : labels[record.dateKind];
  const date = dateLabel && record.date ? t(...dateLabel) + " " + record.date : record.date;
  const wording = record.wording === "translation" ? t("Translated from the report", "回忆译文") :
    record.dateKind === "practice" ? t("Practice wording", "练习问法") : "";
  return [type && t(...type), record.source, record.region, date, wording].filter(Boolean).join(" · ");
}
const QUESTION_PACE_MS = 30_000;
let questionStartBalance = 0;
const sectionBalance = () => deadline === null ? remaining : deadline - performance.now();
const stageSeconds = () => sharedPart1Clock && stage <= 1 ? lengths[0] + lengths[1] : lengths[stage];
function selectQuestion(index) {
  ExaminerReader.stop(true, false);
  q = index;
  questionStartBalance = sectionBalance();
  render();
  if (deadline !== null) ExaminerReader.read();
  else readOnResume = true;
}
function nextTopicIndex() {
  return paper.questions.findIndex((item,index) => index > q && item.topic !== paper.questions[q].topic);
}
function chosenPracticeScope() {
  if (workspaceView !== "mock") return null;
  const selected = [...byId("mockScopeOptions").querySelectorAll("input:checked")].map(input => input.value);
  return selected.length === 3 ? null : selected;
}
function scopedPool(scope) {
  let unknown = false;
  function entry(part, text) {
    const state = PracticeProgress.status(part, text);
    if (state === "unknown") {
      unknown = true;
      return null;
    }
    return {text, key:QuestionCatalog.textKey(text), preferred:scope.includes(state)};
  }
  function questions(parent, field, part) {
    const rows = new Map();
    for (const text of allowedQuestions(parent, field)) {
      const row = entry(part, text);
      if (row && (!rows.has(row.key) || (row.preferred && !rows.get(row.key).preferred))) rows.set(row.key, row);
    }
    return [...rows.values()];
  }
  const topics = BANK.part1.map(topic => ({parent:topic, rows:questions(topic, "questions", 1)}));
  const groups = BANK.cards.map(card => ({
    card, cue:card.prompt && inSelectedPool(card) ? entry(2, card.prompt) : null,
    rows:questions(card, "discussion", 3)
  }));
  // Without complete status information, offer only confirmed matches until a retry.
  const eligible = row => row && scope.length && (row.preferred || !unknown);
  for (const topic of topics) topic.rows = topic.rows.filter(eligible);
  for (const group of groups) {
    if (!eligible(group.cue)) group.cue = null;
    group.rows = group.rows.filter(row => eligible(row) && row.key !== group.cue?.key);
  }
  return {topics:topics.filter(topic => topic.rows.length),
    groups:groups.filter(group => group.cue || group.rows.length), unknown};
}
function drawScoped(scope) {
  const pool = scopedPool(scope);
  // Shuffle ties, then favour a matching cue and its own matching discussion.
  const withCues = pool.groups.filter(group => group.cue);
  const candidates = withCues.length ? withCues : pool.groups;
  const ranked = shuffled(candidates).map(group => {
    const matches = group.rows.filter(row => row.preferred).length;
    return {group, matches, cue:Number(!!group.cue?.preferred), linked:Number(!!group.rows.length),
      previous:Number(group.card.prompt === paper?.card?.prompt)};
  }).sort((a,b) => b.linked - a.linked || b.cue - a.cue ||
    b.matches - a.matches || a.previous - b.previous);
  const group = ranked[0]?.group;
  const linked = group ? [...shuffled(group.rows.filter(row => row.preferred)),
    ...shuffled(group.rows.filter(row => !row.preferred))] : [];
  const card = group?.cue ? {...group.card, discussion:linked.map(row => row.text)} : null;
  const used = new Set(linked.map(row => row.key));
  if (card) used.add(group.cue.key);
  const buckets = shuffled(pool.topics).map(topic => ({...topic, rows:shuffled(topic.rows), selected:[]}));
  const chosen = [];
  let slots = 9;
  function take(bucket, preferred, limit) {
    for (const row of bucket.rows) {
      if (!slots || bucket.selected.length >= limit) break;
      if (row.preferred !== preferred || used.has(row.key)) continue;
      bucket.selected.push(row);
      used.add(row.key);
      slots--;
    }
  }
  // Start with three topics, reserving their preferred questions before filling any gaps.
  const unchosen = [...buckets];
  while (chosen.length < 3 && unchosen.length) {
    const rankedTopics = unchosen.map(bucket => {
      const rows = bucket.rows.filter(row => !used.has(row.key));
      return {bucket, capacity:Math.min(3, rows.length),
        matches:Math.min(3, rows.filter(row => row.preferred).length)};
    }).sort((a,b) => b.matches - a.matches || b.capacity - a.capacity);
    const best = rankedTopics[0];
    if (!best.capacity) break;
    chosen.push(best.bucket);
    unchosen.splice(unchosen.indexOf(best.bucket), 1);
    take(best.bucket, true, 3);
  }
  const ordered = [...chosen, ...unchosen];
  // A sparse topic can be kept without shortening the paper. Use every available
  // preferred slot first; exceed three per topic only when the other topics run short.
  for (const preferred of [true, false]) {
    for (const limit of [3, 9]) {
      for (const bucket of ordered) take(bucket, preferred, limit);
    }
  }
  const drawn = ordered.filter(bucket => bucket.selected.length);
  const questions = drawn.flatMap(({parent,selected}) => selected.map(row =>
    ({topic:parent.topic, text:row.text, evidence:QuestionCatalog.questionRecords(parent,row.text)})));
  const supplementCount = [...drawn.flatMap(topic => topic.selected), ...(card ? [group.cue] : []), ...linked]
    .filter(row => !row.preferred).length;
  return {scope, scopePending:pool.unknown, supplementCount, card, questions,
    topics:drawn.map(bucket => bucket.parent),
    regions:[...selectedRegions], pools:[...selectedPools],
    followups:linked.map(row => ({text:row.text, parents:[card || group.card],
      evidence:QuestionCatalog.questionRecords(group.card,row.text)}))};
}
function generate() {
  const scope = chosenPracticeScope();
  if (scope) {
    paper = drawScoped(scope);
    resetTiming();
    return;
  }
  const topics = shuffled(BANK.part1.filter(item => allowedQuestions(item, "questions").length)).slice(0,3);
  const cards = BANK.cards.filter(card => inSelectedPool(card) && card.prompt);
  const linked = cards.filter(card => allowedQuestions(card, "discussion").length);
  const candidates = linked.length ? linked : cards;
  const choices = candidates.length > 1 ? candidates.filter(card => card.prompt !== paper?.card?.prompt) : candidates;
  const chosen = shuffled(choices)[0];
  const card = chosen ? {...chosen, discussion:[...new Set(allowedQuestions(chosen, "discussion"))]} : null;
  paper = {card, topics, regions:[...selectedRegions], pools:[...selectedPools], questions: topics.flatMap(topic =>
    shuffled(allowedQuestions(topic, "questions")).slice(0,3).map(text => ({topic:topic.topic, text, evidence:QuestionCatalog.questionRecords(topic, text)})))};
  resetTiming();
}
function resetTiming() {
  ExaminerReader.stop();
  paper.examinerVoice = ExaminerReader.drawVoice(lastExaminerVoice);
  lastExaminerVoice = paper.examinerVoice;
  readOnResume = false;
  interviewPaused = false;
  stage = q = 0;
  deadline = null;
  sharedPart1Clock = ExaminerReader.enabled() && paper.questions.length > 0;
  remaining = stageSeconds() * 1000;
  started = everStarted = finished = false;
}
function discussionQuestions() {
  return paper.followups ? paper.followups.map(row => row.text) : paper.card?.discussion || [];
}
function manualStages() {
  return [0, ...(paper.questions.length ? [1] : []), ...(paper.card ? [2,3,4,5] : []),
    ...(discussionQuestions().length ? [6] : []), 7];
}
function nextStage() {
  return paper.manual || paper.scope ? manualStages().find(s => s > stage) : stage + 1;
}
function buildPickedPaper() {
  const shorts = [...pickedShort.values()];
  const topics = [...new Set(shorts.map(row => row.parents[0]))];
  const questions = topics.flatMap(topic => shorts.filter(row => row.parents[0] === topic)
    .map(row => ({topic:topic.topic, text:row.text, evidence:row.evidence, topicOnly:!!row.topicOnly})));
  paper = {manual:true, card:pickedCard, topics, questions, followups:[...pickedFollowups.values()], regions:[...selectedRegions], pools:[...selectedPools]};
  resetTiming();
}
function paperText() {
  const items = [...paper.topics, ...(paper.card ? [paper.card] : [])];
  const followups = paper.followups || discussionQuestions().map(text =>
    ({text, evidence:QuestionCatalog.questionRecords(paper.card, text)}));
  const entries = [
    ...items.map(item => ({text:item.topic || item.prompt, evidence:evidenceOf(item)})),
    ...paper.questions.filter(row => !row.topicOnly), ...followups
  ];
  const sources = entries.flatMap(row => row.evidence.map(record =>
    [row.text, evidenceText(record), record.url].filter(Boolean).join(" · ")));
  const origins = [...new Set(entries.flatMap(row => row.evidence)
    .filter(record => !QuestionCatalog.isLead(record)).map(QuestionCatalog.publisherName).filter(Boolean))];
  return [
    [origins.join(" + "), "Sep–Dec 2026"].filter(Boolean).join(" · "),
    "Part 1", ...paper.questions.map((x,i) => (i+1) + ". " + x.text),
    "Part 2", ...(paper.card ? [paper.card.prompt, ...(paper.card.bullets || [])] : []),
    "Part 3", ...discussionQuestions().map((x,i) => (i+1) + ". " + x),
    ...(sources.length ? ["", ...(items.some(item => item.report) && BANK.recall?.wording ? [BANK.recall.wording] : []), ...sources] : [])
  ].join("\n");
}
function summaryItem(container, item, text) {
  const heading = document.createElement("span");
  heading.lang = "en";
  heading.className = "summaryText";
  heading.textContent = text;
  container.append(heading);
  appendEvidence(container, item);
}
function appendEvidence(container, item) {
  const evidence = evidenceOf(item);
  const leads = evidence.filter(QuestionCatalog.isLead);
  const sources = evidence.filter(record => !QuestionCatalog.isLead(record));
  appendRecordList(container, sources, t("Source records", "来源记录"));
  appendRecordList(container, leads, t("Unverified leads", "待核线索"));
}
function appendRecordList(container, evidence, title) {
  if (!evidence.length) return;
  const details = document.createElement("details");
  details.open = false;
  details.className = "sourceEvidence";
  const summary = document.createElement("summary");
  summary.textContent = title + t(" (" + evidence.length + ")", "（" + evidence.length + "）");
  details.append(summary);
  for (const record of evidence) {
    const line = document.createElement("div");
    if (record.url && /^https?:\/\//i.test(record.url)) {
      const link = document.createElement("a");
      link.href = record.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = evidenceText(record);
      line.append(link);
    } else {
      line.textContent = evidenceText(record);
    }
    details.append(line);
  }
  container.append(details);
}
function textElement(tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}
function libraryCounts(item) {
  const {sources} = QuestionCatalog.counts(item);
  return textElement("span", t(sources + (sources === 1 ? " source" : " sources"),
    sources + " 个收录来源"), "libraryCount");
}
function refreshPicks() {
  const count = pickedShort.size + Number(!!pickedCard) + pickedFollowups.size;
  byId("pickedCount").textContent = t("Selected", "已选") + " · P1 " + pickedShort.size + " / P2 " + Number(!!pickedCard) + " / P3 " + pickedFollowups.size;
  byId("buildPicked").textContent = t("Use selected questions", "用所选题组卷");
  byId("buildPicked").disabled = !count;
  byId("clearPicked").hidden = !count;
  byId("clearPicked").textContent = t("Clear selection", "清空选择");
}
function pickLabel(title, checked, onChange, isCard = false) {
  const label = document.createElement("label");
  label.className = "libraryPick";
  const input = document.createElement("input");
  input.type = "checkbox";
  input.checked = checked;
  if (isCard) input.name = "draftCard";
  const caption = textElement("span", title);
  caption.lang = "en";
  label.append(input, caption);
  input.onchange = () => {
    onChange(input.checked);
    if (isCard && input.checked) {
      for (const other of document.querySelectorAll('input[name="draftCard"]')) {
        if (other !== input) other.checked = false;
      }
    }
    refreshPicks();
  };
  return label;
}
function pickQuestion(group, row) {
  return pickLabel(row.text, group.has(row.key), checked => {
    if (checked) group.set(row.key, row);
    else group.delete(row.key);
  });
}
function libraryRow(item, title, label) {
  const row = document.createElement("li");
  const heading = textElement("h3", "", "libraryTitle");
  heading.lang = "en";
  heading.append(label || title);
  row.append(heading, libraryCounts(item));
  return row;
}
function practiceLabel(part, text) {
  const status = PracticeProgress.status(part, text);
  const caption = status === "done" ? t("Practised in a mock", "已模考") :
    status === "prepared" ? t("Prepared · no mock yet", "已准备 · 未模考") :
    status === "new" ? t("Not practised", "未练习") : t("History pending", "记录待确认");
  return textElement("span", caption, "practiceStatus " + status);
}
function appendPreparation(container, part, texts, topic) {
  const available = texts.filter(text => PracticeProgress.status(part, text) !== "done");
  if (!available.length) return;
  const value = available.some(text => PracticeProgress.status(part, text) !== "prepared");
  const label = topic ? (value ? t("Prepare this topic", "标记整组已准备") : t("Clear topic preparation", "取消整组准备")) :
    (value ? t("Mark as prepared", "标记已准备") : t("Clear preparation", "取消准备"));
  const button = textElement("button", label, "practicePrepare");
  button.type = "button";
  button.dataset.preparation = topic ? "topic" : "question";
  button.setAttribute("aria-label", label + " · " + (topic || texts[0]));
  button.disabled = !PracticeProgress.editable();
  button.onclick = () => PracticeProgress.prepare(part, topic ? [...available, topic] : available, value);
  container.append(button);
}
function renderLibrary() {
  const list = byId("libraryList");
  const isPart1 = libraryPart === "part1";
  const isPart3 = libraryPart === "part3";
  const items = QuestionCatalog.rank(isPart1 ? BANK.part1.filter(topicInScope) : isPart3 ? BANK.cards : BANK.cards.filter(inSelectedPool));
  const rows = document.createDocumentFragment();
  const filter = byId("practice-filter");
  byId("practice-label").textContent = t("Practice history", "练习记录");
  filter.options[0].text = t("All questions", "全部题目");
  filter.options[1].text = t("Not practised", "未练习");
  filter.options[2].text = t("Prepared · no mock yet", "已准备 · 未模考");
  filter.options[3].text = t("Practised in a mock", "已模考");
  const message = PracticeProgress.message();
  byId("practice-warning").textContent = message;
  byId("practice-retry").hidden = !message;
  byId("practice-retry").textContent = t("Retry", "重试");
  const matches = (part, text) => filter.value === "all" || PracticeProgress.status(part, text) === filter.value;
  const part = isPart1 ? 1 : isPart3 ? 3 : 2;
  const entries = isPart1 || isPart3 ? QuestionCatalog.questions(isPart1 ? BANK.part1 : BANK.cards, isPart1 ? "questions" : "discussion", selectedPools, selectedRegions).filter(row => matches(part, row.text)) : [];
  const flat = isPart3 || isPart1 && part1ByQuestion;
  if (flat) {
    for (const entry of entries) {
      const row = libraryRow(entry, entry.text, pickQuestion(isPart1 ? pickedShort : pickedFollowups, entry));
      row.append(practiceLabel(part, entry.text));
      appendPreparation(row, part, [entry.text]);
      for (const parent of entry.parents) {
        const hasParent = isPart1 || inSelectedPool(parent);
        const link = textElement(hasParent ? "button" : "span", (isPart1 ? t("Topic · ", "所属话题 · ") : t("Cue card · ", "所属题卡 · ")) +
          (parent.topic || parent.prompt), "libraryParent");
        if (hasParent) link.type = "button";
        if (hasParent) link.onclick = () => {
          if (isPart1) part1ByQuestion = false;
          showLibraryPart(isPart1 ? "part1" : "part2");
          const id = "library-" + (isPart1 ? "topic-" + BANK.part1.indexOf(parent) : "card-" + BANK.cards.indexOf(parent));
          if (!byId(id)) { filter.value = "all"; renderLibrary(); }
          byId(id)?.focus();
        };
        row.append(link);
      }
      appendEvidence(row, entry);
      rows.append(row);
    }
  } else {
    for (const item of items) {
      let label;
      const topicOnly = isPart1 && !allowedQuestions(item, "questions").length;
      const children = isPart1 ? entries.filter(question => question.parents[0] === item) : [];
      if (isPart1 && !topicOnly) {
        if (!children.length && filter.value !== "all") continue;
      } else if (!matches(part, item.topic || item.prompt)) continue;
      if (!isPart1) {
        label = pickLabel(item.prompt, pickedCard === item, checked => { pickedCard = checked ? item : null; }, true);
      } else if (topicOnly) {
        const topicEntry = {topicOnly:true, key:"topic:" + item.topic, text:item.topic, parents:[item], evidence:evidenceOf(item)};
        label = pickQuestion(pickedShort, topicEntry);
      }
      const row = libraryRow(item, item.topic || item.prompt, label);
      if (!isPart1 || topicOnly) row.append(practiceLabel(part, item.topic || item.prompt));
      appendPreparation(row, part, isPart1 && item.questions.length ? item.questions : [item.topic || item.prompt],
                        isPart1 ? item.topic : null);
      row.id = "library-" + (isPart1 ? "topic-" + BANK.part1.indexOf(item) : "card-" + BANK.cards.indexOf(item));
      row.tabIndex = -1;
      if (!isPart1) {
        const bullets = document.createElement("ul");
        bullets.lang = "en";
        for (const bullet of item.bullets || []) bullets.append(textElement("li", bullet));
        if (bullets.childElementCount) row.append(bullets);
      } else {
        const lines = document.createElement("ul");
        lines.className = "questionChoices";
        for (const entry of children) {
          const line = document.createElement("li");
          line.append(pickQuestion(pickedShort, entry), libraryCounts(entry), practiceLabel(part, entry.text));
          appendPreparation(line, part, [entry.text]);
          appendEvidence(line, entry);
          lines.append(line);
        }
        if (lines.childElementCount) row.append(lines);
        if (topicOnly) row.append(textElement("span", t("Only the topic is listed by the selected sources", "所选来源仅收录话题"), "libraryWording"));
      }
      appendEvidence(row, item);
      rows.append(row);
    }
  }
  list.replaceChildren(rows);
  const n = list.childElementCount;
  const unit = isPart3 ? t(" follow-ups", " 道追问") : !isPart1 ? t(" cue cards", " 张题卡") :
    flat ? t(" questions", " 道问句") : t(" topics", " 组话题");
  byId("libraryScope").textContent = [selectedNames(selectedPools, selectedRegions), n + unit].filter(Boolean).join(" · ");
  byId("part1Layout").hidden = !isPart1;
  byId("topicsView").textContent = t("By topic", "按话题");
  byId("questionsView").textContent = t("By question", "逐题排序");
  byId("topicsView").setAttribute("aria-pressed", String(!part1ByQuestion));
  byId("questionsView").setAttribute("aria-pressed", String(part1ByQuestion));
  byId("libraryEmpty").hidden = n > 0;
  byId("libraryEmpty").textContent = !selectedPools.length ? t("Select a question source to view the list.", "请先勾选题目来源。")
    : !selectedRegions.length ? t("Select a location to view the list.", "请先勾选回忆地区。")
    : filter.value !== "all" ? t("No questions match these filters.", "当前筛选下没有符合条件的题目。")
    : t("No questions in this view for the selected filters.", "所选来源与地区在这一视图暂无题目。");
  for (const part of ["part1", "part2", "part3"]) {
    byId("library-" + part).setAttribute("aria-pressed", String(part === libraryPart));
  }
  refreshPicks();
}
function markCurrentPractice() {
  if (!everStarted || finished || workspaceView !== "mock" || deadline === null || interviewPaused) return;
  if (stage === 1) PracticeProgress.mark(1, paper.questions[q].text);
  if (stage === 4) PracticeProgress.mark(2, paper.card.prompt);
  if (stage === 6) PracticeProgress.mark(3, discussionQuestions()[q]);
}
function showLibraryPart(part) {
  libraryPart = part;
  renderLibrary();
}
function renderPreview() {
  if (paper === previewPaper && lang === previewLanguage) return;
  previewPaper = paper;
  previewLanguage = lang;
  byId("paperTitle").textContent = t("This paper","本套话题");
  byId("paperSource").textContent = t("Sep–Dec 2026","2026 年 9–12 月") + " · " +
    (paper.manual ? t("Selected questions", "手动选题") : selectedNames(paper.pools, paper.regions));
  byId("summaryPart1").textContent = t("Part 1 · Interview topics","Part 1 · 日常话题");
  byId("summaryPart2").textContent = t("Part 2 · Cue card","Part 2 · 个人陈述");
  byId("summaryPart3").textContent = t("Part 3 · Discussion questions","Part 3 · 深入讨论");
  const topics = byId("summaryTopics");
  topics.replaceChildren();
  for (const topic of paper.topics) {
    const row = document.createElement("li");
    summaryItem(row, topic, topic.topic);
    if (paper.manual || paper.scope) {
      const questions = document.createElement("ul");
      for (const question of paper.questions.filter(x => x.topic === topic.topic && !x.topicOnly)) {
        const entry = textElement("li", question.text);
        appendEvidence(entry, question);
        questions.append(entry);
      }
      if (questions.childElementCount) row.append(questions);
    }
    topics.append(row);
  }
  const cue = byId("summaryCue");
  cue.replaceChildren();
  if (paper.card) summaryItem(cue, paper.card, paper.card.prompt);
  const discussion = byId("summaryDiscussion");
  discussion.replaceChildren();
  for (const [i, text] of discussionQuestions().entries()) {
    const row = textElement("li", text);
    if (paper.followups) {
      const follow = paper.followups[i];
      row.append(textElement("div", follow.parents.map(card => card.prompt).join(" / "), "libraryCount"));
      appendEvidence(row, follow);
    }
    discussion.append(row);
  }
  byId("previewPart1").hidden = !paper.topics.length;
  byId("previewPart2").hidden = !paper.card;
  byId("previewPart3").hidden = !discussion.childElementCount;

}
const hintsEN = [
  "Greet the candidate and check their name. This time counts towards Part 1.",
  "Ask one question at a time. Move on when the section time is up.",
  "Read the instructions. Give the candidate the topic, paper and a pencil.",
  "Start the minute once the candidate has the card. Let them make notes in silence.",
  "Invite the candidate to begin, then start the timer. Stop them at two minutes.",
  "Collect the card and notes, then move on to the discussion.",
  "Explore reasons and examples. Move on when you have heard enough.",
  "Read the closing line before ending the recording."
];
const hintsZH = [
  "问候考生并确认称呼。这 30 秒计入第一部分。",
  "一次问一题。时间到就可以转场，不必问完整套。",
  "读完说明，把题卡、纸和笔交给考生。",
  "考生看到题卡后开始计时，留出完整的一分钟做笔记。",
  "读出开始提示，考生开口时启动计时。两分钟到时请礼貌收尾。",
  "收回题卡和笔记，准备进入第三部分。",
  "围绕回答追问原因或例子，按时间结束讨论。",
  "先读出结束语，再结束本场录音。"
];
function addText(value, cls = "", language = "en") {
  const p = document.createElement("p");
  p.lang = language; p.className = cls; p.textContent = value;
  byId("words").append(p);
}
function cueCard() {
  addText(paper.card.prompt,"lead");
  const ul = document.createElement("ul");
  for (const item of paper.card.bullets || []) {
    const li = document.createElement("li"); li.textContent = item; ul.append(li);
  }
  if (ul.childElementCount) byId("words").append(ul);
}
function discussionParent() {
  return paper.followups ? paper.followups[q].parents.find(card => card === paper.card) || paper.followups[q].parents[0] : paper.card;
}
// Bank identifiers belong in review materials; the examiner asks the question itself.
function spokenQuestion(text) {
  return text.replace(/^\s*(?:(?:Q(?:uestion)?\s*\d+\b[.、:：)）\-–—]?|\d+[.、:：)）])\s*)+/i, "");
}
// Spoken material comes from the paper, independently of what the candidate may see.
function examinerLines() {
  const live = ExaminerReader.live();
  if (stage === 0) {
    if (ExaminerReader.enabled()) return ["Hello.", "Can you tell me your full name, please?"];
    return ["Hello. My name is [your name]. Can you tell me your full name, please?",
      "What would you like me to call you?", "May I see your identification, please? Thank you."];
  }
  if (stage === 1) {
    const item = paper.questions[q];
    const lines = [];
    if (q === 0) lines.push("First, I’d like to ask you a few questions about yourself.");
    if (item.topicOnly && live) return [...lines, "Tell me a little about " + item.topic.toLowerCase() + "."];
    if (!q || item.topic !== paper.questions[q-1].topic) {
      lines.push((q ? "Now let’s talk about " : "Let’s start with ") + item.topic.toLowerCase() + ".");
    }
    return [...lines, ExaminerReader.enabled() ? spokenQuestion(item.text) : item.text];
  }
  if (stage === 2) {
    const lines = ["Here’s your topic. I’d like you to speak about it for one to two minutes.",
      "You have a minute to prepare, and you can make some notes."];
    return live ? lines : [...lines, paper.card.prompt];
  }
  if (stage === 3) return [];
  if (stage === 4) return ["All right. Would you like to begin now, please?"];
  if (stage === 5) return [live ? "Thank you." : "Thank you. May I have the card and your notes back, please?"];
  if (stage === 6) {
    const parent = discussionParent();
    const lines = [];
    if (!q) lines.push(parent === paper.card && parent.bridge && !["this topic", "your experience"].includes(parent.bridge)
      ? "We’ve been talking about " + parent.bridge + ". Let’s consider some broader questions about that."
      : "Now I’d like to ask you some broader questions.");
    const question = discussionQuestions()[q];
    return [...lines, ExaminerReader.enabled() ? spokenQuestion(question) : question];
  }
  return ["Thank you. That is the end of the speaking test."];
}
function renderScript() {
  byId("words").replaceChildren();
  const candidate = ExaminerReader.live() && !finished;
  const showCard = stage === 3 || stage === 4;
  let label = t("Examiner script","考官朗读");
  if (finished) {
    label = t("After the interview","考后复盘");
    addText(t("Interview complete.","模拟面试已结束。"),"lead",lang);
    if (byId("mock-record-toggle").checked) addText(RecordingDisk.available()
      ? t("Replay individual questions below and check the recording’s save status.","可在下方逐题回听，查看录音保存状态和文件夹。")
      : t("Replay the questions below and download your recording before closing this tab.","可在下方逐题回听。关闭页面前请先下载录音。"),"",lang);
  } else if (candidate) {
    label = showCard ? t("Candidate cue card","考生题卡") : t("Examiner","考官");
    if (showCard) cueCard();
  } else {
    const lines = examinerLines();
    if (stage === 1) label = "Part 1 · " + paper.questions[q].topic + " · " + (q+1) + " / " + paper.questions.length;
    if (stage === 3) label = t("Candidate cue card","考生题卡");
    if (stage === 6) label = "Part 3 · " + discussionParent().prompt + " · " + (q+1) + " / " + discussionQuestions().length;
    const lead = [1,6].includes(stage) ? lines.length-1 : [0,2,7].includes(stage) ? 0 : -1;
    lines.forEach((line,index) => addText(line, index === lead ? "lead" : ""));
    if (showCard) cueCard();
  }
  byId("readLabel").textContent = label;
  byId("words").hidden = candidate && !showCard;
  byId("questionPace").hidden = stage !== 1 || candidate;
  byId("skipTopic").hidden = stage !== 1;
  if (stage === 1) {
    const next = nextTopicIndex();
    byId("paceAdvice").textContent = t("30 seconds. Let the candidate finish their thought, then move on.","已到 30 秒。可以等考生说完这句话，再问下一题或换话题。");
    byId("paceScript").textContent = next >= 0
      ? "Thank you. Now let’s move on and talk about " + paper.questions[next].topic.toLowerCase() + "."
      : paper.card ? "Thank you. Let’s move on to the second part of the test." : "Thank you. Let’s move on.";
    byId("skipTopic").textContent = next >= 0 ? t("Next topic","换到下个话题") : paper.card ? t("Move to Part 2","进入第二部分") : t("Next stage","进入下一环节");
  }
  const questionCount = stage === 1 ? paper.questions.length : stage === 6 ? discussionQuestions().length : 0;
  byId("questionbar").hidden = !questionCount;
  byId("prevQ").disabled = q === 0; byId("nextQ").disabled = q+1 >= questionCount;
  byId("prevQ").textContent = t("Previous question","上一题"); byId("nextQ").textContent = t("Next question","下一题");
}
function clockUpdate() {
  if (!paper || !paper.manual && !paper.scope && (!paper.questions.length || !paper.card?.discussion?.length)) return;
  const recorded = Recorder.liveSeconds();
  const capturing = recorded !== null;
  const label = capturing ? t("Recording","录音中") : t("Not recording","未录音");
  if (byId("recLabel").textContent !== label) byId("recLabel").textContent = label;
  byId("recDot").hidden = byId("recElapsed").hidden = !capturing;
  if (capturing) byId("recElapsed").textContent = stamp(recorded);
  const balance = sectionBalance();
  if (stage === 1) {
    const paceLeft = QUESTION_PACE_MS - (questionStartBalance - balance);
    byId("paceClock").textContent = countdownText(paceLeft);
    byId("paceLabel").textContent = paceLeft <= 0 ? t("Question overtime","本题超时") : t("Question pacing guide","本题节奏参考");
    byId("paceCue").hidden = paceLeft > 0;
  }
  const expired = started && balance <= 0;
  // Parts 1 and 3 aim for 4:30. Finish at an answer boundary when possible,
  // with 30 seconds of leeway up to the five-minute section limit.
  const discussionLimit = [0,1,6].includes(stage) && balance <= -30_000;
  if (expired && deadline !== null && workspaceView === "mock" && !document.hidden &&
      ((stage === 4 && ExaminerReader.enabled()) || (ExaminerReader.live() && (stage === 3 || discussionLimit)))) {
    byId("advance").click();
    return;
  }
  byId("clock").textContent = stage === 7 ? "—" : countdownText(balance);
  const seconds = stageSeconds();
  byId("fill").style.width = (seconds ? Math.max(0,balance) / (seconds*10) : 100) + "%";
  let status = t("Ready","待开始");
  if (finished) status = t("Complete","已完成");
  else if (interviewPaused && ExaminerReader.live()) status = t("Paused","已暂停");
  else if (stage === 7) status = "";
  else if (ExaminerReader.active()) status = t("Examiner voice", "考官读题");
  else if (expired) status = deadline === null ? t("Overtime · Paused","超时 · 已暂停") : t("Overtime","超时");
  else if (started) status = deadline === null ? t("Paused","已暂停") : t("Running","计时中");
  if (byId("status").textContent !== status) byId("status").textContent = status;
  byId("toggle").hidden = stage === 7 && !(interviewPaused && ExaminerReader.live() && !finished);
  byId("toggle").textContent = deadline !== null || ExaminerReader.active() ? t("Pause timer","暂停计时") : started || (interviewPaused && ExaminerReader.live()) ? t("Resume timer","继续计时") : stage === 0 ? t("Start interview","开始面试") : t("Start timer","开始计时");
}
function renderOptions(container, options, selected, labelFor) {
  if (!container.childElementCount) {
    for (const value of options) {
      const label = document.createElement("label"), input = document.createElement("input");
      input.type = "checkbox";
      input.value = value;
      label.append(input, document.createElement("span"));
      container.append(label);
    }
  }
  for (const input of container.querySelectorAll("input")) {
    input.checked = selected.includes(input.value);
    input.nextElementSibling.textContent = labelFor(input.value);
  }
}
function selectionSummary(selected, options, labelFor, allLabel) {
  if (!selected.length) return t("None selected", "未选择");
  if (selected.length === options.length) return allLabel;
  if (selected.length === 1) return labelFor(selected[0]);
  return t(selected.length + " selected", "已选 " + selected.length + " 项");
}
function renderMockScope() {
  const control = byId("mockScope");
  control.hidden = workspaceView !== "mock";
  if (control.hidden) return;
  byId("mockScopeLabel").textContent = t("Preferred practice states", "优先抽取");
  byId("mockScopeNew").textContent = t("Not practised", "未练习");
  byId("mockScopePrepared").textContent = t("Prepared · no mock yet", "已准备 · 未模考");
  byId("mockScopeDone").textContent = t("Mock completed", "已模考");
  const scope = chosenPracticeScope();
  byId("mockScopeValue").textContent = scope === null ? t("All questions", "全部题目") :
    [...control.querySelectorAll("input:checked + span")].map(label => label.textContent).join(" + ") || t("None", "未选择");
  byId("mockScopeRetry").hidden = true;
  if (!scope) return;
  const pool = scopedPool(scope);
  const available = pool.topics.length || pool.groups.length;
  byId("generate").disabled = !available;
  const note = byId("sourceAvailability");
  const history = pool.unknown && scope.length
    ? PracticeProgress.message() || t("Reading practice history…", "正在读取练习记录…") : "";
  byId("mockScopeRetry").hidden = !history;
  byId("mockScopeRetry").textContent = t("Retry history", "重新读取练习记录");
  const empty = !scope.length ? t("Select at least one practice state.", "请至少选择一种练习状态。") :
    !available && !history ? t("No questions match. Change the practice states, source or location.", "没有符合条件的题目，请调整练习状态、来源或地区。") : "";
  note.textContent = [empty, history].filter(Boolean).join(" ");
  note.hidden = !note.textContent;
}
function renderSourceControls() {
  renderOptions(byId("publisherOptions"), poolOptions, selectedPools, publisherLabel);
  const regionChoices = mainlandOptions.length ? ["mainland", ...regionOptions] : regionOptions;
  renderOptions(byId("regionOptions"), regionChoices, selectedRegions, regionLabel);
  const mainland = byId("regionOptions").querySelector('input[value="mainland"]');
  if (mainland) {
    mainland.checked = mainlandOptions.every(key => selectedRegions.includes(key));
    mainland.indeterminate = !mainland.checked && mainlandOptions.some(key => selectedRegions.includes(key));
  }
  byId("poolValue").textContent = selectionSummary(selectedPools, poolOptions, publisherLabel, t("All sources","全部来源"));
  byId("regionValue").textContent = selectionSummary(selectedRegions, regionOptions, regionLabel, regionLabel("all"));
  for (const prefix of ["pool", "region"]) {
    byId(prefix + "-all").textContent = t("Select all", "全选");
    byId(prefix + "-none").textContent = t("Select none", "全不选");
  }
  byId("regionLabel").textContent = t("Reported location", "回忆地区");
  const canDrawPart1 = BANK.part1.some(item => allowedQuestions(item, "questions").length);
  const hasTopics = canDrawPart1 || BANK.part1.some(inSelectedPool);
  const hasCards = BANK.cards.some(item => inSelectedPool(item) && item.prompt);
  const hasDiscussion = BANK.cards.some(item => allowedQuestions(item, "discussion").length);
  const canDrawDiscussion = hasDiscussion && BANK.cards.some(item =>
    item.prompt && inSelectedPool(item) && allowedQuestions(item, "discussion").length);
  const missing = [!hasTopics && "Part 1", !hasCards && "Part 2", !hasDiscussion && "Part 3"].filter(Boolean);
  const messages = [];
  if (!selectedPools.length) {
    messages.push(t("Select a question source to generate a paper.", "请至少勾选一个题目来源再组卷。"));
  } else if (!selectedRegions.length) {
    messages.push(t("Select a reported location to generate a paper.", "请至少勾选一个回忆地区再组卷。"));
  } else if (missing.length === 3) {
    messages.push(t("No questions match these sources and this location. Change the filters.",
      "所选来源与地区组合暂无题目，请调整筛选。"));
  } else {
    if (missing.length) messages.push(t("The filters have no entries for " + missing.join(", ") + ".",
      "当前筛选下暂缺 " + missing.join("、") + "。"));
    if (hasTopics && !canDrawPart1) messages.push(t("Part 1 has topic names only. Pick a topic in the library to practise.",
      "Part 1 仅收录话题名称，可在题库勾选话题练习。"));
    if (hasDiscussion && !canDrawDiscussion) messages.push(t(
      "The matching Part 3 questions belong to cue cards outside these filters. Pick the follow-ups directly in the library.",
      "符合筛选的 Part 3 追问属于其他题卡，可到题库手动勾选这些追问。"));
  }
  const note = byId("sourceAvailability");
  note.hidden = workspaceView === "talk" || !messages.length;
  note.textContent = messages.join(" ");
  byId("generate").disabled = !canDrawPart1 && !hasCards;
  renderMockScope();
  byId("filterLabel").textContent = t("Question sources","题目来源");
  byId("libraryParts").setAttribute("aria-label", t("Speaking test part", "口试部分"));
}
function render() {
  LocalBankImport.render();
  document.documentElement.lang = lang;
  byId("language").value = lang;
  byId("tab-library").textContent = t("Question bank","题库");
  byId("tab-mock").textContent = t("Speaking mock test","口语模拟面试");
  byId("tab-talk").textContent = t("Free conversation","自由对话");
  byId("workspaceTabs").setAttribute("aria-label", t("Workspace", "工作台"));
  const candidate = workspaceView === "mock" && ExaminerReader.live() && !finished;
  byId("role").textContent = workspaceView === "mock" ? (candidate ? t("Live interview","实时面试") : t("Examiner desk","考官工作台")) : t("Sep–Dec 2026","2026 年 9–12 月");
  byId("headline").textContent = workspaceView === "mock" ? t("Speaking mock test","雅思口语模拟面试") : t("Speaking question bank","口语题库");
  byId("generate").textContent = t("Random paper","随机组卷");
  if (hasBank) renderSourceControls();
  byId("langLabel").textContent = t("Language","语言"); byId("sizeLabel").textContent = t("Type","字号");
  byId("size").setAttribute("aria-label",t("Text size","字号"));
  const size = setting("size","100");
  byId("size").replaceChildren();
  ["90","100","112","125"].forEach((v,i) => byId("size").add(new Option(t(["Small","Standard","Large","Extra large"][i],["小","标准","大","特大"][i]),v)));
  byId("size").value = size; document.documentElement.style.fontSize = size + "%";
  byId("publicBanksTitle").textContent = t("Browse public question sources", "查看公开题库与考场回忆");
  byId("sourceJoe").textContent = t("Joe Speaking · questions by region and part", "Joe Speaking · 按地区和 Part 看具体问句");
  byId("sourceZip").textContent = t("Zip IELTS · seasonal topic list", "Zip IELTS · 当季新题与保留题目录");
  byId("sourceShishi").textContent = t("ShiShi AP Center · classroom versions of reported topics", "石室 AP 中心 · 回忆话题及课堂版追问");
  byId("sourceGuangzhou").textContent = t("Guangzhou Global Education · October reports by test centre", "广州环球教育 · 10 月按考点整理的考生回忆");
  byId("creditsLink").textContent = t("Sources and credits", "来源与致谢");
  byId("footerText").textContent = t("Local mock · v__APP_VERSION__","本机模拟面试 · v__APP_VERSION__");
  if (workspaceView === "library" && hasBank) renderLibrary();
  if (!paper || workspaceView !== "mock") return;
  if (!candidate) renderPreview();
  const missing = [];
  if (!paper.questions.length) missing.push("Part 1");
  if (!paper.card) missing.push("Part 2");
  if (!discussionQuestions().length) missing.push("Part 3");
  const empty = missing.length === 3;
  const partial = missing.length > 0 && !paper.manual;
  const unavailable = empty || partial && !paper.scope;
  byId("paperPreview").hidden = empty || candidate;
  byId("aiArea").hidden = byId("mockLinks").hidden = candidate && everStarted;
  byId("mockPanel").classList.toggle("candidate", candidate);

  byId("paperAvailability").hidden = !partial && !paper.scope;
  byId("paperAvailability").textContent = !partial ? "" : paper.scope
    ? (empty ? t("No questions in this selection. Change the practice states, source or location.",
                 "所选范围内暂无题目，请调整练习状态、来源或地区。")
             : t("This mock skips " + missing.join(", ") + ".", "本场跳过 " + missing.join("、") + "。"))
    : empty
    ? t("No questions are available from this source yet. Choose another source to practise.",
        "本套试卷暂无题目。请调整来源后重新组卷。")
    : t("This source has no questions for " + missing.join(", ") + ". Choose another source for a complete interview.",
        "该来源暂缺 " + missing.join("、") + "。可查看已收录的话题，或选择其他来源进行完整模考。");
  if (paper.scope && !empty) {
    const added = paper.supplementCount;
    const preferred = paper.questions.length + Number(!!paper.card) + discussionQuestions().length - added;
    const fill = t("Preferred: " + preferred + " · Randomly added: " + added + ".",
      "符合优先状态 " + preferred + " 道，随机补题 " + added + " 道。");
    byId("paperAvailability").textContent = [fill, byId("paperAvailability").textContent].filter(Boolean).join(" ");
  }
  byId("mock-record-settings").hidden = byId("interviewDesk").hidden = byId("agenda").hidden = unavailable;
  const recordSwitch = byId("mock-record-toggle");
  byId("recordingSection").hidden = byId("audioLink").hidden = unavailable || !recordSwitch.checked || (!everStarted && !startingInterview);
  recordSwitch.disabled = startingInterview || everStarted;
  byId("mock-record-label").textContent = RecordingDisk.available()
    ? t("Record and score interview", "面试录音并自动估分") : t("Record interview", "面试录音");
  byId("mock-record-value").textContent = recordSwitch.checked ? t("On", "开") : t("Off", "关");
  byId("mock-record-notice").textContent = RecordingDisk.available()
    ? t("Turn on with both speakers’ consent. Ending the interview saves the files and sends the audio to OpenAI for a paid assessment.",
        "双方同意后开启。结束面试时自动保存，并将录音发送给 OpenAI 评分，使用账户的 API 额度。")
    : t("File mode: download the recording after the interview. Open the desktop app for automatic saving and scoring.",
        "文件模式下需在结束后下载录音。使用桌面版可自动保存和评分。");
  ExaminerReader.renderControls();
  const useVoice = ExaminerReader.enabled();
  byId("mock-key-label").textContent = useVoice ? t("OpenAI key for this interview", "本场面试的 OpenAI 密钥") :
    t("One-time OpenAI key for scoring", "本次评分的 OpenAI 密钥");
  byId("mock-key-field").hidden = !(recordSwitch.checked || useVoice) || !RecordingDisk.available() || finished ||
    (!useVoice && (everStarted || startingInterview)) || byId("mock-key-field").dataset.saved === "true";
  byId("mock-start-status").textContent = recordSwitch.checked && !everStarted ? Recorder.startMessage() : "";
  byId("mock-start-status").hidden = !byId("mock-start-status").textContent;
  byId("mock-end").hidden = !everStarted || finished || stage === 7;
  byId("mock-end").textContent = t("End interview","结束面试");
  byId("toggle").disabled = startingInterview || (useVoice && !everStarted && !ExaminerReader.hasKey());
  byId("scoreSection").hidden = unavailable || !finished;
  if (unavailable) return;
  byId("phaseNum").textContent = groups[stage] < 3 ? t("Part ","第 ") + (groups[stage]+1) + t(" / 3"," 部分 / 共 3 部分") : t("End of test","面试收尾");
  byId("stageTitle").textContent = candidate && !stage ? t("Introduction","开场") : names()[stage];
  byId("hint").textContent = finished || candidate ? "" : (lang === "zh" ? hintsZH : hintsEN)[stage];
  if (!finished && stage === 4 && ExaminerReader.enabled()) byId("hint").textContent =
    t("Your two minutes begin when the examiner finishes speaking.", "考官读完提示后开始两分钟陈述计时。");
  if (!finished && stage === 3 && ExaminerReader.live()) byId("hint").textContent =
    t("Use this minute to prepare. The examiner will tell you when to begin.", "请用这一分钟准备。时间到后，考官会提示你开始陈述。");
  byId("advance").hidden = finished || (!everStarted && stage === 0);
  byId("advance").textContent = stage === 7 ? t("Finish interview","结束面试") : t("Next · ","进入 · ") + names()[nextStage()];
  byId("agendaTitle").textContent = t("Interview timing","面试时间安排");
  byId("steps").replaceChildren();
  const sections = [t("Introduction & interview","开场与日常问答"),t("Cue card & long turn","题卡与个人陈述"),t("Discussion","深入讨论"),t("Closing","结束语")];
  sections.forEach((name,i) => {
    if ((paper.manual || paper.scope) && !manualStages().some(s => groups[s] === i)) return;
    const li = document.createElement("li"); const small = document.createElement("small");
    li.textContent = i === 0 && !paper.questions.length ? names()[0] : name;
    small.textContent = [paper.questions.length ? "04:30" : "00:30","04:00","04:30","—"][i]; li.append(small);
    if (groups[stage] === i) { li.className = "current"; li.setAttribute("aria-current","step"); }
    byId("steps").append(li);
  });
  byId("audioTitle").textContent = t("Recording & question replay","录音与逐题回听");
  byId("audioLink").textContent = t("Microphone","麦克风录音");
  renderScript(); clockUpdate();
  if (!ExaminerReader.enabled()) markCurrentPractice();
  const recordingLabel = stage === 1 ? "Part 1 · " + paper.questions[q].text : stage === 6 ? "Part 3 · " + discussionQuestions()[q] : stage === 4 ? "Part 2 · " + paper.card.prompt : english[stage];
  const paperContents = paperText();
  Recorder.render(byId("recorder"), {
    lang, label:recordingLabel, finished,
    paper:paperContents, brief:Scorecard.prompt(lang,paperContents)
  });
  Recorder.mark(stage + "-" + q, recordingLabel);
  if (finished) Scorecard.render(byId("score"),lang,paperText());
}
function saveExaminerPreference(key, value) {
  saveSetting(key, value);
  window.chrome?.webview?.postMessage(key + "=" + value);
}
function restoreExaminerPreferences() {
  const mode = setting("examinerMode", "off");
  const voiceAvailable = RecordingDisk.available() && typeof RTCPeerConnection !== "undefined";
  byId("examiner-voice-toggle").checked = voiceAvailable && (mode === "read" || mode === "live");
  byId("examiner-live-toggle").checked = voiceAvailable && mode === "live" && !!navigator.mediaDevices?.getUserMedia;
  byId("mock-record-toggle").checked = setting("recordInterview", "off") === "on";
}
byId("mock-record-toggle").onchange = () => {
  saveExaminerPreference("recordInterview", byId("mock-record-toggle").checked ? "on" : "off");
  if (!byId("mock-record-toggle").checked && !ExaminerReader.enabled()) byId("mock-once-key").value = "";
  render();
};
byId("mock-once-key").addEventListener("input", () => {
  if (!everStarted && ExaminerReader.enabled()) byId("toggle").disabled = !ExaminerReader.hasKey();
});
function changeExaminerMode(event) {
  ExaminerReader.stop(true);
  if (event.target.id === "examiner-live-toggle" && ExaminerReader.live()) byId("examiner-voice-toggle").checked = true;
  if (!ExaminerReader.enabled()) byId("examiner-live-toggle").checked = false;
  if (stage === 0 && !everStarted) {
    sharedPart1Clock = ExaminerReader.enabled() && paper.questions.length > 0;
    remaining = stageSeconds() * 1000;
  }
  saveExaminerPreference("examinerMode", ExaminerReader.live() ? "live" : ExaminerReader.enabled() ? "read" : "off");
  if (ExaminerReader.live() && interviewPaused && deadline !== null) {
    remaining = sectionBalance(); deadline = null;
  }
  if (!ExaminerReader.enabled() && !byId("mock-record-toggle").checked) byId("mock-once-key").value = "";
  render();
  const startNewMode = event.target.checked && ExaminerReader.enabled();
  if (everStarted && startNewMode && (deadline !== null || stage === 7)) ExaminerReader.read();
  else readOnResume = startNewMode;
}
byId("examiner-live-toggle").onchange = byId("examiner-voice-toggle").onchange = changeExaminerMode;
byId("examiner-repeat").onclick = () => ExaminerReader.read();
byId("toggle").onclick = async () => {
  if (startingInterview || finished) return;
  if (!everStarted && byId("mock-record-toggle").checked) {
    startingInterview = true;
    const ready = Recorder.start();
    render();
    const recording = await ready;
    startingInterview = false;
    if (!recording) { render(); return; }
  }
  if (deadline === null && !ExaminerReader.active()) {
    const shouldRead = !everStarted || readOnResume || ExaminerReader.live();
    readOnResume = false;
    interviewPaused = false;
    ExaminerReader.stop();
    started = everStarted = true; deadline = performance.now() + remaining;
    render();
    if (shouldRead) ExaminerReader.read();
    return;
  }
  readOnResume = ExaminerReader.active();
  interviewPaused = true;
  remaining = sectionBalance(); deadline = null;
  ExaminerReader.stop();
  render();
};
function finishInterview() {
  if (!everStarted || finished) return;
  ExaminerReader.stop();
  if (!byId("mock-record-toggle").checked) byId("mock-once-key").value = "";
  finished = true;
  stage = 7;
  deadline = null;
  Recorder.finish();
  render();
}
byId("mock-end").onclick = finishInterview;
byId("advance").onclick = () => {
  if (stage === 7) { finishInterview(); return; }
  else {
    const carry = stage === 0 && sharedPart1Clock ? sectionBalance() : null;
    ExaminerReader.stop(false, false);
    readOnResume = false;
    stage = nextStage();
    if (stage === 1 && carry !== null && carry <= 0 && ExaminerReader.live()) stage = nextStage();
    q = 0; remaining = stage === 1 && carry !== null ? carry : stageSeconds() * 1000;
    started = ![3,4,7].includes(stage) || (stage === 4 && ExaminerReader.enabled()) || (stage === 3 && ExaminerReader.live());
    deadline = started && !(ExaminerReader.live() && interviewPaused) ? performance.now() + remaining : null;
    if (deadline !== null) interviewPaused = false;
    if (stage === 1) questionStartBalance = remaining;
  }
  render();
  ExaminerReader.read();
};
byId("prevQ").onclick = () => selectQuestion(q-1);
byId("nextQ").onclick = () => selectQuestion(q+1);
byId("skipTopic").onclick = () => {
  const next = nextTopicIndex();
  if (next >= 0) selectQuestion(next);
  else byId("advance").click();
};
function changePaper(makePaper = generate) {
  if (startingInterview) return;
  if (Recorder.liveSeconds() !== null || Recorder.microphoneBusy() && !Recorder.isFinalizing()) {
    alert(t("Finish the microphone request or stop the recording before starting a new paper.","请先处理麦克风权限请求或结束本场录音，再组卷。"));
    return;
  }
  if (Recorder.isFinalizing()) {
    alert(t("Your recording is being saved. Please wait before starting a new paper.","正在保存本场录音，请稍后再生成新试卷。"));
    return;
  }
  if ((everStarted && !finished || Recorder.hasUnsavedAudio() || Scorecard.hasNotes()) && !confirm(t("Start a new paper? Any unsaved recording or assessment in this tab will be cleared.","要生成新试卷吗？本页中尚未保存的录音和评分结果将被清空。"))) return;
  Recorder.reset(); Scorecard.reset();
  byId("mock-once-key").value = "";
  makePaper();
  if (workspaceView === "mock") render();
  else navigateWorkspace("mock");
}
byId("mockScopeOptions").onchange = () => {
  if (!everStarted && !startingInterview && !paper?.manual && !Recorder.hasUnsavedAudio() && !Scorecard.hasNotes()) {
    generate();
  }
  render();
};
byId("mockScopeRetry").onclick = PracticeProgress.refresh;
byId("generate").onclick = () => changePaper();
byId("buildPicked").onclick = () => changePaper(buildPickedPaper);
byId("clearPicked").onclick = () => {
  pickedShort.clear();
  pickedCard = null;
  pickedFollowups.clear();
  renderLibrary();
};
byId("topicsView").onclick = () => { part1ByQuestion = false; renderLibrary(); };
byId("practice-filter").onchange = renderLibrary;
byId("practice-retry").onclick = PracticeProgress.refresh;
window.addEventListener("practicehistorychange", () => {
  if (workspaceView === "mock" && hasBank && chosenPracticeScope()) {
    if (paper?.scopePending && !everStarted && !startingInterview) {
      generate();
      render();
    } else {
      renderSourceControls();
    }
  }
  if (workspaceView === "library" && hasBank) renderLibrary();
});
byId("questionsView").onclick = () => { part1ByQuestion = true; renderLibrary(); };
function applyFilters() {
  renderSourceControls();
  if (workspaceView === "library") renderLibrary();
}
byId("publisherOptions").onchange = () => {
  selectedPools = [...byId("publisherOptions").querySelectorAll("input:checked")].map(input => input.value);
  applyFilters();
};
byId("regionOptions").onchange = event => {
  if (event.target.value === "mainland") {
    selectedRegions = regionOptions.filter(key => key === "unspecified" ? selectedRegions.includes(key) : event.target.checked);
  } else {
    selectedRegions = [...byId("regionOptions").querySelectorAll('input:checked:not([value="mainland"])')].map(input => input.value);
  }
  applyFilters();
};
for (const [id, options, set] of [
  ["pool", poolOptions, value => { selectedPools = value; }],
  ["region", regionOptions, value => { selectedRegions = value; }]
]) {
  byId(id + "-all").onclick = () => { set([...options]); applyFilters(); };
  byId(id + "-none").onclick = () => { set([]); applyFilters(); };
}
document.addEventListener("click", event => {
  for (const menu of document.querySelectorAll(".filterDropdown[open]")) {
    if (!menu.contains(event.target)) menu.open = false;
  }
});
byId("sourceControls").addEventListener("keydown", event => {
  const menu = event.target.closest(".filterDropdown[open]");
  if (menu && event.key === "Escape") {
    event.preventDefault();
    menu.open = false;
    menu.querySelector("summary").focus();
  }
});
function viewFromLocation() {
  const target = location.hash.slice(1);
  if (target === "talk") return "talk";
  if (target === "mock" || byId(target)?.closest("#mockPanel, #aiArea")) return "mock";
  return "library";
}
function pauseExaminer() {
  if (!ExaminerReader.enabled() || !everStarted || finished) return;
  interviewPaused = true;
  readOnResume ||= ExaminerReader.active();
  remaining = sectionBalance(); deadline = null;
  ExaminerReader.stop();
  ExaminerReader.renderControls();
  clockUpdate();
}
document.addEventListener("visibilitychange", () => { if (document.hidden && workspaceView === "mock") pauseExaminer(); });
window.addEventListener("pagehide", pauseExaminer);
function showWorkspace(view) {
  if (view === workspaceView) return;
  const previous = workspaceView;
  if (previous === "mock") pauseExaminer();
  workspaceView = view;
  window.dispatchEvent(new CustomEvent("workspaceviewchange", {detail:{view, previous}}));
  for (const entry of workspaceViews) {
    const tab = byId("tab-" + entry);
    tab.setAttribute("aria-selected", String(entry === view));
    tab.tabIndex = entry === view ? 0 : -1;
  }
  document.querySelector(".heading").hidden = view === "talk";
  byId("sourceControls").hidden = !hasBank || view === "talk";
  byId("bankError").hidden = (hasBank && !localOnlyBank) || view === "talk";
  byId("mockLinks").hidden = view !== "mock";
  byId("aiArea").hidden = view !== "mock";
  byId("localBankTools").hidden = view !== "library" || !RecordingDisk.available();
  byId("publicBanks").hidden = view !== "library";
  byId("questionLibrary").hidden = view !== "library" || !hasBank;
  byId("mockPanel").hidden = view !== "mock" || !hasBank;
  byId("talkPanel").hidden = view !== "talk";
  if (view === "mock" && hasBank && !paper) generate();
  render();
  if ((view === "library" || view === "mock") && hasBank) void PracticeProgress.refresh();

}
function navigateWorkspace(view) {
  showWorkspace(view);
  if (location.hash !== "#" + view) location.hash = view;
}
window.addEventListener("hashchange", () => showWorkspace(viewFromLocation()));
for (const [index, view] of workspaceViews.entries()) {
  const tab = byId("tab-" + view);
  tab.onclick = () => navigateWorkspace(view);
  tab.onkeydown = event => {
    const keyboard = {
      ArrowLeft:(index + workspaceViews.length - 1) % workspaceViews.length,
      ArrowRight:(index + 1) % workspaceViews.length,
      Home:0, End:workspaceViews.length - 1
    };
    if (!(event.key in keyboard)) return;
    event.preventDefault();
    const next = workspaceViews[keyboard[event.key]];
    navigateWorkspace(next);
    byId("tab-" + next).focus();
  };
}
for (const part of ["part1", "part2", "part3"]) {
  byId("library-" + part).onclick = () => showLibraryPart(part);
}
byId("language").onchange = e => {
  lang = e.target.value; saveSetting("lang",lang);
  if ((!hasBank || localOnlyBank) && !byId("installBank").disabled) setupBankImport();
  render();
  window.dispatchEvent(new CustomEvent("workspacelanguagechange", {detail:{lang}}));
};
byId("size").onchange = e => { saveSetting("size",e.target.value); render(); };
const hasBank = typeof BANK !== "undefined" && BANK.source?.season === "2026-09" &&
  Array.isArray(BANK.part1) && Array.isArray(BANK.cards);
const localOnlyBank = hasBank && BANK.source.mode === "local";
let studioReady = false;
function setupBankImport() {
  const install = byId("installBank"), message = byId("bankStatus");
  if (RecordingDisk.available()) {
    if (studioReady) {
      message.textContent = t("Speaking Studio is ready. Reload to use it.", "Speaking Studio 题库已就绪，刷新后可用。");
      install.textContent = t("Reload question bank", "刷新题库");
      install.disabled = false;
      install.onclick = () => LocalBankImport.reloadBank(text => { message.textContent = text; });
      return;
    }
    message.textContent = t("Import Speaking Studio’s Sep–Dec 2026 practice questions from GitHub for personal study. They will be available offline on this computer.",
      "从 GitHub 导入 Speaking Studio 2026 年 9–12 月个人学习题库。导入后可在这台电脑上离线练习。");
    install.textContent = t("Import seasonal bank", "导入当季题库");
    install.hidden = false;
    install.onclick = async () => {
      install.disabled = true;
      message.textContent = t("Downloading and verifying the question bank…", "正在下载并核对题库…");
      try {
        const response = await fetch("/api/bank/install", {method:"POST", mode:"same-origin", redirect:"error",
          headers:{"Content-Type":"application/json"}, body:"{}"});
        const receipt = await response.json();
        if (!response.ok || !receipt.ok) throw new Error(receipt.error);
        studioReady = true;
        setupBankImport();
        install.onclick();
      } catch (error) {
        message.textContent = error.message === "invalid-local-supplement"
          ? t("The local recall supplement is unreadable. Restore recall-2026-09.json in the Question Banks folder, or move it aside and retry.",
            "本机补充题库无法读取。请在 Question Banks 文件夹里恢复或移走 recall-2026-09.json，再重试。")
          : t("The bank could not be imported. Check your internet connection and try again.",
            "题库导入失败。请确认这台电脑可以连接 GitHub，再重试。");
        install.disabled = false;
      }
    };
  } else {
    message.textContent = t("Open the desktop app to import the question bank, or restore studio-bank.js beside this file.",
      "请打开桌面 App 导入题库，或将已有的 studio-bank.js 放回本网页所在文件夹。");
  }
}
if (!hasBank || localOnlyBank) setupBankImport();
restoreExaminerPreferences();
showWorkspace(viewFromLocation());
setInterval(clockUpdate,200);
