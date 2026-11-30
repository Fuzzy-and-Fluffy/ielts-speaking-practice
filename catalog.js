const QuestionCatalog = (() => {
  function evidenceFor(item) {
    if (Array.isArray(item.evidence)) return item.evidence;
    if (item.catalogOnly) return [];
    if (!item.report) return [{source:"Speaking Studio", date:"2026-09–2026-12", dateKind:"season",
      url:typeof BANK === "undefined" ? "" : BANK.source.url}];
    const report = typeof BANK !== "undefined" && BANK.recall?.reports?.[item.report];
    return report ? [{...report, source:report.source || report.kind, date:report.date || report.period}] : [];
  }

  function publisherName(record) {
    const label = (record.publisher || record.source || "").trim();
    if (/^小红书(?:考生回忆)?(?:$|\s*·)/.test(label)) return "小红书";
    return label;
  }

  function locality(record) {
    const city = (record.region || "").match(/^([^,;]+),\s*mainland china\b/i);
    return city ? city[1].trim().toLowerCase() : "";
  }

  function regionKey(record) {
    return locality(record) || (/mainland china|中国大陆/i.test(record.region || "") ? "mainland-unspecified" : "unspecified");
  }

  function matchesRecord(record, publishers, region) {
    if (!publishers.includes("all") && !publishers.includes(publisherName(record))) return false;
    if (Array.isArray(region)) return region.includes(regionKey(record));
    if (region === "all") return true;
    if (region === "mainland") return regionKey(record) !== "unspecified";
    return regionKey(record) === region;
  }

  function matches(item, publishers, region = "all") {
    return evidenceFor(item).some(record => matchesRecord(record, publishers, region));
  }

  function citationKind(record) {
    if (record.citationStatus === "unverified") return "pending";
    let url;
    try { url = new URL(record.url); } catch { return ""; }
    const host = url.hostname.toLowerCase();
    if (/(^|\.)(rednote\.com|xiaohongshu\.com)$/.test(host)) {
      if (/^\/(search_result|search)(\/|$)/i.test(url.pathname)) return "search";
      if (/^\/(explore|discovery\/item)\/[a-f0-9]{24}\/?$/i.test(url.pathname)) {
        return url.searchParams.has("xsec_token") ? "sharedPost" : "originalPost";
      }
      return "pending";
    }
    if (host === "www.yeyulingfeng.com") return "reprint";
    if (host === "www.sina.cn") return "socialPost";
    if (host === "ieltsspeak.cn" && url.pathname.startsWith("/topics/") ||
        host === "shishiapcs.github.io" && url.hash) return "topicPage";
    if (host === "m.guangzhou.gedu.org") return "roundup";
    if (host.endsWith(".xdf.cn")) return "prepArticle";
    if (host === "github.com" && record.source === "Speaking Studio") return "dataset";
    if (record.dateKind === "season" || record.dateKind === "updated") return "catalogue";
    return "";
  }

  function isLead(record) {
    const kind = citationKind(record);
    return kind === "search" || kind === "pending";
  }

  function counts(item) {
    const publishers = new Set(), explicit = new Set(), unkeyed = new Set(), identified = new Set();
    for (const record of evidenceFor(item)) {
      if (isLead(record)) continue;
      const publisher = publisherName(record);
      if (publisher) publishers.add(publisher.trim().toLowerCase());
      if (record.dateKind !== "exam" || !/^\d{4}-\d{2}-\d{2}$/.test(record.date)) continue;
      const region = (record.region || "").normalize("NFKC").trim().toLowerCase().replace(/\s+/g, " ")
        .replace(/guangdong industry polytechnic(?= test cent)/g, "guangqinggong");
      const known = region && !/unspecified|unknown|不详|考点待核/.test(region) &&
        /\([^()]+\)|cent[er]{2}|university|college|institution|polytechnic|考点|考场|大学|学院|\b(idp|bc)\b/i.test(region);
      const key = record.date + "|" + region;
      if (record.sessionId) {
        explicit.add(record.date + "|" + record.sessionId);
        if (known) identified.add(key);
      } else if (known) {
        unkeyed.add(key);
      }
    }
    return {exams: explicit.size + [...unkeyed].filter(k => !identified.has(k)).length, sources: publishers.size};
  }

  function rank(items) {
    return items.map(item => ({item, ...counts(item)}))
      .sort((a, b) => b.exams - a.exams || b.sources - a.sources)
      .map(entry => entry.item);
  }

  function textKey(text) {
    return text.normalize("NFKC").trim().toLowerCase().replace(/[‘’]/g, "'")
      .replace(/\s+/g, " ").replace(/[?.!]+$/, "").trim();
  }

  function questionRecords(parent, text) {
    if (parent.questionEvidence?.[text]) return parent.questionEvidence[text];
    const evidence = evidenceFor(parent);
    if (parent.catalogOnly) return [];
    if (parent.report) return evidence.slice(0,1).map(record => ({...record, dateKind:"practice", wording:"adapted"}));
    return evidence.filter(record => publisherName(record) === "Speaking Studio");
  }

  function allowsQuestion(parent, text, publishers, region = "all") {
    return questionRecords(parent, text).some(record => matchesRecord(record, publishers, region));
  }

  function questions(items, field, pools = ["all"], region = "all") {
    const grouped = new Map();
    for (const parent of items) {
      for (const text of parent[field] || []) {
        const key = textKey(text);
        if (!key) continue;
        if (!grouped.has(key)) grouped.set(key, {key,text,parents:[],evidence:[]});
        const row = grouped.get(key);
        const records = questionRecords(parent, text);
        if (!row.parents.includes(parent) && records.some(r => matchesRecord(r, pools, region))) row.parents.push(parent);
        for (const record of records) {
          if (!row.evidence.some(r => r.source === record.source && r.date === record.date &&
            r.region === record.region && r.url === record.url && r.sessionId === record.sessionId &&
            r.dateKind === record.dateKind && r.wording === record.wording)) row.evidence.push(record);
        }
      }
    }
    return rank([...grouped.values()].filter(row => row.parents.length));
  }

  return {matches, counts, rank, evidenceFor, locality, regionKey, questionRecords, questions, textKey, allowsQuestion, publisherName, citationKind, isLead};
})();
