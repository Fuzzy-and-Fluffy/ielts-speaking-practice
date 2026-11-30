"""Check the actual review UI with synthetic Realtime events, without a provider call."""
import os
from pathlib import Path
from playwright.sync_api import expect, sync_playwright


def main():
    page_path = Path(__file__).resolve().parents[1] / "IELTS Speaking.html"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("IELTS_BROWSER", "chrome"))
        page = browser.new_page(locale="zh-CN")
        page.goto(page_path.as_uri() + "#talk")
        result = page.locator("#talk-review-result")
        page.evaluate("""() => {
          window.sent = [];
          window.testChannel = {readyState: 'open', send: msg => sent.push(JSON.parse(msg))};
          window.finishReview = (tag, data) => TalkReview.observe({type:'response.done', response:{
            metadata:{review:tag},status:'completed',output:[{content:[{type:'output_text',text:JSON.stringify(data)}]}]
          }});
          TalkReview.request(testChannel);
        }""")
        expect(result).to_contain_text("完整发言")
        assert page.evaluate("sent.length") == 0
        page.evaluate("""() => {
          TalkReview.reset();
          TalkReview.observe({type:'conversation.item.added',item:{role:'assistant',id:'assistant-only'}});
          for (const item_id of ['first','deleted','second','second']) {
            TalkReview.observe({type:'input_audio_buffer.committed',item_id});
          }
          TalkReview.observe({type:'conversation.item.deleted',item_id:'deleted'});
          TalkReview.request(testChannel);
          TalkReview.request(testChannel);
        }""")
        events = page.evaluate("sent")
        assert len(events) == 1
        response = events[0]["response"]
        assert response["conversation"] == "none" and response["output_modalities"] == ["text"]
        assert [x["id"] for x in response["input"]] == ["first", "second"]
        tag = response["metadata"]["review"]
        feedback = {name: {"band": 6.5, "feedback": "练习反馈"} for name in ["fluency","vocabulary","grammar"]}
        feedback.update(pronunciation={"band": None,"feedback":"这一段听不清重音"}, edits=[{
            "original":"I very like it","better":"I really like it","why":"程度副词的搭配"}],
            sound=None, next="明天试着再说一次")
        page.evaluate("data => finishReview('unrelated',data)", feedback)
        expect(result).not_to_contain_text("练习反馈")
        page.evaluate("([id,data]) => finishReview(id,data)", [tag, feedback])
        for fragment in ("2 段", "6.5", "样本不足", "I really like it", "明天试着再说一次"):
            expect(result).to_contain_text(fragment)
        page.evaluate("""() => { TalkReview.reset(); TalkReview.observe({type:'input_audio_buffer.committed',
          item_id:'short'}); TalkReview.request(testChannel); finishReview(sent.at(-1).event_id, {}); }""")
        expect(result).to_contain_text("未能生成完整复盘")
        browser.close()
    print("PASS: learner-only isolated audio references, deduplication, four criteria, corrections and insufficient evidence.")


if __name__ == "__main__":
    main()
