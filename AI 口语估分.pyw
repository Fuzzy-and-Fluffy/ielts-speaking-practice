"""Manual audio assessment companion for the offline IELTS examiner page."""
import json
import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from tkinter.scrolledtext import ScrolledText

# Direct launch and runpy callers both load the scorer from this installation.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assessment_source
from speaking_assessment import CRITERIA, KINDS, MODEL, InputIssue, format_result, prepare, send_once


class Panel:
    def __init__(self, root):
        self.root = root
        root.title("AI 口语估分")
        root.geometry("710x660")
        root.minsize(540, 550)
        box = ttk.Frame(root, padding=18)
        box.pack(fill="both", expand=True)
        box.columnconfigure(1, weight=1)
        box.rowconfigure(9, weight=1)
        ttk.Label(box, text="AI 口语估分", font=("Microsoft YaHei UI", 20)).grid(columnspan=3, sticky="w")
        ttk.Label(box, text=f"OpenAI · {MODEL}　｜　请选择同一场模拟口试导出的三个文件。").grid(row=1, columnspan=3, sticky="w", pady=8)
        self.paths = [""] * 3
        self.file_buttons = []
        self.labels = []
        for i, (label, ext) in enumerate(KINDS):
            ttk.Label(box, text=label).grid(row=i+2, column=0, sticky="w", pady=4)
            current = tk.StringVar(value="尚未选择")
            self.labels.append(current)
            ttk.Label(box, textvariable=current, wraplength=270).grid(row=i+2, column=1, sticky="w", padx=8)
            button = ttk.Button(box, text="选择 " + ext[1:].upper(), command=lambda n=i: self.select(n))
            button.grid(row=i+2, column=2, sticky="e")
            self.file_buttons.append(button)
        ttk.Label(box, text="OpenAI API 密钥").grid(row=5, column=0, sticky="w", pady=8)
        self.key = ttk.Entry(box, show="•", exportselection=False)
        self.key.grid(row=5, column=1, sticky="ew", padx=8)
        ttk.Label(box, text="留空使用环境变量").grid(row=5, column=2)
        self.consent = tk.BooleanVar(value=False)
        self.check = ttk.Checkbutton(box, variable=self.consent, command=self.update_button,
            text="考生与考官均同意将所选录音、题目标记及评分要求发给 OpenAI，\n并同意本次请求使用账户的 API 额度。")
        self.check.grid(row=6, columnspan=3, sticky="w", pady=8)
        self.send = ttk.Button(box, text="发送一次并估分", command=self.submit)
        self.send.grid(row=7, columnspan=3, sticky="w", pady=4)
        self.status = tk.StringVar(value="取得双方同意后，勾选上方选项并点击发送。")
        ttk.Label(box, textvariable=self.status, wraplength=480).grid(row=8, columnspan=3, sticky="w", pady=6)
        self.result = ScrolledText(box, height=8, wrap="word", state="disabled")
        self.result.grid(row=9, columnspan=3, sticky="nsew")
        actions = ttk.Frame(box)
        actions.grid(row=10, columnspan=3, sticky="w", pady=8)
        self.copy = ttk.Button(actions, text="复制结果", command=self.copy_result, state="disabled")
        self.copy.pack(side="left")
        self.save = ttk.Button(actions, text="另存结果", command=self.save_result, state="disabled")
        self.save.pack(side="left", padx=8)
        self.busy = self.completed = self.valid = False
        self.output = ""
        self.messages = queue.Queue()
        self.update_button()

    def select(self, index):
        label, ext = KINDS[index]
        selected = filedialog.askopenfilename(title="选择" + label, filetypes=[(label, "*" + ext)])
        if selected and selected != self.paths[index]:
            self.paths[index] = selected
            self.labels[index].set(Path(selected).name)
            self.consent.set(False)
            self.completed = False
            self.set_output("")
            self.status.set("请核对所选文件，并重新确认双方同意。")
            self.update_button()

    def set_output(self, value):
        self.output = value
        self.result.configure(state="normal")
        self.result.delete("1.0", "end")
        self.result.insert("1.0", value)
        self.result.configure(state="disabled")
        for widget in (self.copy, self.save):
            widget.configure(state="normal" if value else "disabled")

    def update_button(self):
        ready = all(self.paths) and self.consent.get() and not self.busy and not self.completed
        self.send.configure(state="normal" if ready else "disabled")

    def submit(self):
        if self.busy or self.completed or not self.consent.get() or not all(self.paths):
            return
        key = (self.key.get() or os.environ.get("OPENAI_API_KEY", "")).strip()
        if not key or not key.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in key):
            self.status.set("请输入有效的 OpenAI API 密钥，或在本机设置 OPENAI_API_KEY 后重新打开。")
            return
        self.busy = True
        self.consent.set(False)
        self.update_button()
        for widget in (*self.file_buttons, self.key, self.check):
            widget.configure(state="disabled")
        self.status.set("正在检查文件并等待 OpenAI 评分，请保持窗口打开。")
        threading.Thread(target=self.work, args=(tuple(self.paths), key), daemon=True).start()
        self.root.after(100, self.poll)

    def work(self, paths, key):
        try:
            payload, audio, _, timeline = prepare(paths, include_context=True)
            source = assessment_source.load(paths[0], assessment_source.fingerprint(audio), audio=audio)
            del audio
            reply, model = send_once(payload, key)
            result, valid = format_result(reply, candidate_turns=source.turns, timeline=timeline)
            parsed = json.loads(result)
            if source.status != "missing":
                parsed["sourceTranscript"] = source.status
            if not valid or parsed["status"] == "incomplete":
                parsed["providerReply"] = reply
                status = "本次未取得分数。可保存 JSON 查看模型回包，无需再次发送录音。"
            else:
                status = "结果已就绪。复制后粘贴到考官页面查看估分。"
            if source.status == "rejected":
                status += " 本机逐字稿无法与本场录音核对，请检查对应录音与来源。"
            result = json.dumps(parsed, ensure_ascii=False, indent=2)
            self.messages.put((result, True, status + "　模型 " + str(model)))
        except InputIssue as error:
            self.messages.put(("", False, str(error)))
        except Exception:
            self.messages.put(("", False, "处理失败。请检查导出文件及 API 用量，确认后再决定是否送评。"))

    def poll(self):
        try:
            output, self.valid, status = self.messages.get_nowait()
        except queue.Empty:
            self.root.after(100, self.poll)
            return
        self.busy = False
        self.completed = bool(output)
        self.set_output(output)
        self.status.set(status)
        for widget in (*self.file_buttons, self.key, self.check):
            widget.configure(state="normal")
        self.update_button()

    def copy_result(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.output)
        self.status.set("已复制评分结果。" if self.valid else "已复制模型原文，请检查格式。")

    def save_result(self):
        ext = ".json" if self.valid else ".txt"
        dest = filedialog.asksaveasfilename(defaultextension=ext, initialfile="IELTS-assessment" + ext,
                                            filetypes=[("评分结果", "*" + ext)])
        if dest:
            try:
                Path(dest).write_text(self.output, encoding="utf-8")
                self.status.set("评分结果已保存在所选位置。")
            except OSError:
                self.status.set("无法保存结果。请另选文件夹，或点击复制结果。")


if __name__ == "__main__":
    window = tk.Tk()
    Panel(window)
    window.mainloop()
