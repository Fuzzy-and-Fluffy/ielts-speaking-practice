# Import personal question materials

The September–December 2026 bank is built in and works offline on first launch. It has 53 short-answer topics with 380 linked questions, 81 cue cards and 663 linked discussion questions. Each card includes its cue bullets. Publisher credits and source links appear in the question library.

To add personal material, open the library and expand **Import personal study materials**. The import runs on your computer. Only select material you have permission to use.

- **Paste or choose a text file.** Supply one question, cue or cue bullet per line, then choose **Match and import questions**. The September–December 2026 index recognises known wording, ignoring case and whitespace. A line may belong to several topics. The result reports distinct matches, new additions and unmatched lines. Complete matched bullet sets retain their published order.
- **Choose JSON files.** Select seasonal question-bank files together to import their topics, wording, aliases, sources and links. Recognised filenames are listed in `bank_transfer.py`. Selecting a complete portable package replaces the active material selection and clears earlier pasted lines. Your recordings and practice history stay in their current folders. Select **Reload question bank** after saving any active practice.
- **Move a complete bank between editions.** Using the source edition and Python 3, run the command below. Use the bank folder holding your Studio and personal materials together with the catalogue folder from that same edition. Choose a new output filename. On the other computer, select the resulting JSON file in the library. Keep the package private. Exchanging third-party materials requires their owner's permission.

```shell
python tools/pack_local_bank.py --bank-dir "Question Banks" --catalog-dir "app" --output "my-season.speaking-bank.json"
```

The export reads both the current files and the active imports saved in the edition's local Question Banks folder. It includes matched lines from paste or TXT. The target edition must have the matching seasonal fingerprint index. When no match is found, confirm that the material covers the supported season and use the question's full wording.
