// Approximate listening notes for the prerecorded English samples.
// Styles follow the self-introductions at https://cdn.openai.com/API/voice-previews/<voice>.flac
// Accent groups were cross-checked on each complete preview and both halves with
// https://huggingface.co/Jzuluaga/accent-id-commonaccent_ecapa
// Perceived register: https://doi.org/10.1515/phon-2025-0065 and https://github.com/Connected-Mate/gptvoice#voices
const TALK_VOICE_NOTES = {
  alloy: [
    "Sounds American · Androgynous tone · Smooth, even delivery",
    "偏美式口音 · 中性声线 · 语调平稳，节奏均匀"
  ],
  ash: [
    "Sounds American · Masculine tone · Low and reassuring",
    "偏美式口音 · 偏男声 · 声线较低，语气让人安心"
  ],
  ballad: [
    "Sounds British · Masculine tone · Light, curious delivery",
    "偏英式口音 · 偏男声 · 声线轻快，有好奇感"
  ],
  coral: [
    "Sounds American · Feminine tone · Bright and even-tempered",
    "偏美式口音 · 偏女声 · 音色明亮，语气平和"
  ],
  echo: [
    "Sounds American · Masculine tone · Friendly, casual delivery",
    "偏美式口音 · 偏男声 · 随和，像在和朋友聊天"
  ],
  sage: [
    "Sounds American · Feminine tone · Gentle and calming",
    "偏美式口音 · 偏女声 · 语气轻柔、安静"
  ],
  shimmer: [
    "Sounds North American · Feminine tone · Soft, with a playful lilt",
    "偏北美口音 · 偏女声 · 声音柔和，语调略带俏皮"
  ],
  verse: [
    "Sounds American · Masculine tone · Relaxed, lilting delivery",
    "偏美式口音 · 偏男声 · 说话放松，语调有起伏"
  ],
  marin: [
    "Sounds American · Feminine tone · Warm and upbeat",
    "偏美式口音 · 偏女声 · 音色明亮，语气热情"
  ],
  cedar: [
    "Sounds American · Masculine tone · Relaxed and confident",
    "偏美式口音 · 偏男声 · 声线较低，语气从容"
  ]
};
