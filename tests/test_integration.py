"""Real-model smoke tests: `uv run pytest -m integration`.

Each test skips itself if its service/model isn't available, so this can run
on any machine without failing spuriously.
"""

import pytest

pytestmark = pytest.mark.integration


def test_piper_whisper_roundtrip(config, tmp_path):
    """Synthesize speech with Piper, transcribe it back with whisper."""
    if not config.tts.voice_path.exists():
        pytest.skip(f"piper voice not downloaded: {config.tts.voice_path}")
    from npc.audio.recorder import AudioClip
    from npc.stt import WhisperTranscriber
    from npc.tts import PiperSpeaker

    speaker = PiperSpeaker(config.tts.voice_path)
    samples, rate = speaker.synthesize("Hello traveler, welcome to the elder world.")
    assert len(samples) > rate * 0.5  # at least half a second of audio

    transcriber = WhisperTranscriber(config.stt.model, "auto", config.stt.device)
    text = transcriber.transcribe(AudioClip(samples=samples, sample_rate=rate))
    assert "hello" in text.lower()
    assert "traveler" in text.lower() or "traveller" in text.lower()


def test_end_of_speech_is_noticed_while_music_plays(config):
    """The real Silero model, on real speech over a chord as loud as talking."""
    if not config.tts.voice_path.exists():
        pytest.skip(f"piper voice not downloaded: {config.tts.voice_path}")
    import numpy as np
    from faster_whisper.vad import get_vad_model

    from npc.audio.recorder import SAMPLE_RATE, SpeechEnd
    from npc.tts import PiperSpeaker

    speech, rate = PiperSpeaker(config.tts.voice_path).synthesize(
        "Good evening. Have you seen any strangers on the road tonight?")
    speech = np.interp(np.arange(0, len(speech), rate / SAMPLE_RATE),
                       np.arange(len(speech)), speech)
    room = np.concatenate([speech, np.zeros(3 * SAMPLE_RATE)])
    t = np.arange(len(room)) / SAMPLE_RATE
    chord = sum(np.sin(2 * np.pi * f * t) for f in (110, 165, 220, 277, 330))
    heard = np.clip(room + chord * 400, -32768, 32767).astype(np.int16)

    speech_end = SpeechEnd(1.2, get_vad_model())
    step = SAMPLE_RATE // 5
    ended = next(n / SAMPLE_RATE for n in range(step, len(heard), step)
                 if speech_end.check(heard[:n]))
    assert len(speech) / SAMPLE_RATE < ended < len(speech) / SAMPLE_RATE + 2


def test_ollama_chat_smoke(config):
    from npc.llm import OllamaClient

    client = OllamaClient(config.llm.host, config.llm.model)
    if not client.is_up():
        pytest.skip("ollama not running")
    if not client.has_model():
        pytest.skip(f"model {config.llm.model} not pulled")

    reply = client.chat(
        "You are a terse innkeeper NPC. Answer with one short sentence of dialogue.",
        [{"role": "user", "content": 'PLAYER (spoken): "Do you have rooms free?"'}],
    )
    assert isinstance(reply, str) and len(reply) > 0
