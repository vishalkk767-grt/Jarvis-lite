#!/usr/bin/env python3
"""Jarvis Lite - Termux voice assistant. Wake word: "Jarvis"."""
import os, re, sys, json, time, difflib, subprocess, datetime, urllib.parse
from pathlib import Path
import requests

BASE = Path(__file__).resolve().parent
TMP = BASE / "tmp"
TMP.mkdir(exist_ok=True)


def load_env():
    f = BASE / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


load_env()
KEY = os.environ.get("GROQ_API_KEY", "")
CHAT_MODEL = os.environ.get("CHAT_MODEL", "llama-3.3-70b-versatile")
STT_MODEL = os.environ.get("STT_MODEL", "whisper-large-v3-turbo")
MIN_PEAK_DB = float(os.environ.get("MIN_PEAK_DB", "-30"))  # isse kam awaaz = silence
TTS_LANG = os.environ.get("TTS_LANG", "hi")
GROQ = "https://api.groq.com/openai/v1"

WAKE_LATIN = re.compile(r"j[ae]r+[vw][iy][sz]h?")
WAKE_HI = ["जार्विस", "जारविस", "जार्वीस", "जारवीस", "जर्विस", "जरविस", "जार्विश", "जारविश"]

APPS = {
    "whatsapp": "com.whatsapp", "youtube": "com.google.android.youtube",
    "chrome": "com.android.chrome", "instagram": "com.instagram.android",
    "facebook": "com.facebook.katana", "gmail": "com.google.android.gm",
    "maps": "com.google.android.apps.maps", "play store": "com.android.vending",
    "telegram": "org.telegram.messenger", "photos": "com.google.android.apps.photos",
    "phonepe": "com.phonepe.app", "paytm": "net.one97.paytm",
    "gpay": "com.google.android.apps.nbu.paisa.user", "spotify": "com.spotify.music",
}
INTENTS = {
    "camera": "android.media.action.STILL_IMAGE_CAMERA",
    "settings": "android.settings.SETTINGS",
    "dialer": "android.intent.action.DIAL",
    "phone": "android.intent.action.DIAL",
}


def sh(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip()
    except Exception:
        return ""


def speak(text):
    print("JARVIS:", text, flush=True)
    if text:
        subprocess.run(["termux-tts-speak", "-l", TTS_LANG, text[:600]])


def record(sec):
    raw, wav = TMP / "rec.m4a", TMP / "rec.wav"
    for p in (raw, wav):
        p.unlink(missing_ok=True)
    subprocess.run(["termux-microphone-record", "-q"], capture_output=True)
    subprocess.run(["termux-microphone-record", "-f", str(raw), "-l", str(sec),
                    "-e", "aac", "-r", "16000", "-c", "1"], capture_output=True)
    time.sleep(sec + 0.8)
    subprocess.run(["termux-microphone-record", "-q"], capture_output=True)
    if not raw.exists():
        return None
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw),
                    "-ar", "16000", "-ac", "1", str(wav)])
    return wav if wav.exists() else None


def loud_enough(wav):
    r = subprocess.run(["ffmpeg", "-i", str(wav), "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.search(r"max_volume:\s*(-?[\d.]+) dB", r.stderr)
    return bool(m) and float(m.group(1)) > MIN_PEAK_DB


def transcribe(wav, lang=None):
    try:
        with open(wav, "rb") as fh:
            r = requests.post(
                f"{GROQ}/audio/transcriptions",
                headers={"Authorization": f"Bearer {KEY}"},
                files={"file": ("a.wav", fh, "audio/wav")},
                data={"model": STT_MODEL, "temperature": "0",
                      "prompt": "Jarvis. Hinglish commands: call, WhatsApp, YouTube, torch on.", **({"language": lang} if lang else {})},
                timeout=30)
        if r.status_code == 429:
            time.sleep(5)
            return ""
        return r.json().get("text", "").strip() if r.ok else ""
    except Exception as e:
        print("stt error:", e)
        return ""


def split_wake(text):
    m = WAKE_LATIN.search(text.lower())
    if m:
        return text[m.end():]
    for w in WAKE_HI:
        i = text.find(w)
        if i >= 0:
            return text[i + len(w):]
    return None


# ---------- phone actions ----------
def find_number(name):
    digits = re.sub(r"[\s\-]", "", name)
    if re.fullmatch(r"\+?\d{6,15}", digits):
        return digits
    try:
        contacts = json.loads(sh(["termux-contact-list"], 30))
    except Exception:
        return None
    names = {c["name"].lower(): c["number"] for c in contacts if c.get("number")}
    m = difflib.get_close_matches(name.lower(), list(names), 1, 0.5)
    return names[m[0]] if m else None


def view(uri):
    sh(["am", "start", "-a", "android.intent.action.VIEW", "-d", uri])


def run_action(d):
    a, g = d.get("action", "chat"), d.get("args") or {}
    q = urllib.parse.quote_plus
    if a == "open_app":
        n = str(g.get("name", "")).lower().strip()
        if n in INTENTS:
            sh(["am", "start", "-a", INTENTS[n]])
            return None
        for k, pkg in APPS.items():
            if k in n or n in k:
                sh(["am", "start", "-a", "android.intent.action.MAIN", "-c",
                    "android.intent.category.LAUNCHER", "-p", pkg])
                return None
        return "यह ऐप मेरी लिस्ट में नहीं है"
    if a == "call":
        num = find_number(str(g.get("name", "")))
        if not num:
            return "यह कॉन्टैक्ट नहीं मिला"
        sh(["termux-telephony-call", num])
    elif a == "sms":
        num = find_number(str(g.get("name", "")))
        if not num:
            return "यह कॉन्टैक्ट नहीं मिला"
        sh(["termux-sms-send", "-n", num, str(g.get("text", ""))])
    elif a == "whatsapp":
        num = find_number(str(g.get("name", "")))
        if not num:
            return "यह कॉन्टैक्ट नहीं मिला"
        num = re.sub(r"\D", "", num)
        if len(num) == 10:
            num = "91" + num
        view(f"https://wa.me/{num}?text={q(str(g.get('text', '')))}")
    elif a == "youtube_search":
        view("https://www.youtube.com/results?search_query=" + q(str(g.get("query", ""))))
    elif a == "web_search":
        view("https://www.google.com/search?q=" + q(str(g.get("query", ""))))
    elif a == "open_url":
        view(str(g.get("url", "")))
    elif a == "navigate":
        view("google.navigation:q=" + q(str(g.get("place", ""))))
    elif a == "torch":
        sh(["termux-torch", "on" if str(g.get("state", "on")) == "on" else "off"])
    elif a == "volume":
        lvl = max(0, min(100, int(g.get("level", 50))))
        sh(["termux-volume", "music", str(round(lvl / 100 * 15))])
    elif a == "brightness":
        lvl = max(0, min(100, int(g.get("level", 50))))
        sh(["termux-brightness", str(round(lvl / 100 * 255))])
    elif a == "set_alarm":
        sh(["am", "start", "-a", "android.intent.action.SET_ALARM",
            "--ei", "android.intent.extra.alarm.HOUR", str(int(g.get("hour", 7))),
            "--ei", "android.intent.extra.alarm.MINUTES", str(int(g.get("minute", 0))),
            "--ez", "android.intent.extra.alarm.SKIP_UI", "true"])
    elif a == "battery":
        try:
            b = json.loads(sh(["termux-battery-status"]))
            return f"बैटरी {b['percentage']} प्रतिशत है"
        except Exception:
            return "बैटरी की जानकारी नहीं मिली"
    elif a == "time":
        return datetime.datetime.now().strftime("अभी %I बजकर %M मिनट हुए हैं, तारीख %d-%m-%Y")
    return None


def system_prompt():
    now = datetime.datetime.now().strftime("%A %d %B %Y, %I:%M %p")
    return f"""You are Jarvis, a voice assistant on the user's Android phone. Now: {now}.
Reply ONLY with JSON: {{"action": "...", "args": {{}}, "say": "..."}}
Actions:
- open_app {{name}}  (whatsapp, youtube, chrome, instagram, camera, settings, maps, gmail, telegram, phonepe, gpay...)
- call {{name}}  (contact name in English letters, or a phone number)
- sms {{name, text}}
- whatsapp {{name, text}}  (opens chat with message prefilled)
- youtube_search {{query}}, web_search {{query}}, open_url {{url}}, navigate {{place}}
- torch {{state: "on"|"off"}}, volume {{level: 0-100}}, brightness {{level: 0-100}}
- set_alarm {{hour: 0-23, minute: 0-59}}
- battery {{}}, time {{}}
- stop {{}}  (user says goodbye / band karo / stop)
- chat {{}}  (normal question or talk: answer in "say")
Rules: "say" is max 2 short sentences, Hindi in Devanagari script (common English words may stay in English). User speaks Hindi/English/Hinglish."""


history = []


def handle(cmd):
    print("COMMAND:", cmd, flush=True)
    msgs = [{"role": "system", "content": system_prompt()}] + history[-6:] + \
           [{"role": "user", "content": cmd}]
    try:
        r = requests.post(f"{GROQ}/chat/completions",
                          headers={"Authorization": f"Bearer {KEY}"},
                          json={"model": CHAT_MODEL, "messages": msgs, "temperature": 0.3,
                                "response_format": {"type": "json_object"}}, timeout=30)
        data = json.loads(r.json()["choices"][0]["message"]["content"])
    except Exception as e:
        print("llm error:", e)
        speak("माफ़ कीजिए, कुछ गड़बड़ हो गई")
        return True
    say = data.get("say", "")
    action = data.get("action", "chat")
    if action in ("battery", "time"):
        speak(run_action(data) or say)
    else:
        speak(say)
        try:
            err = run_action(data)
        except Exception as e:
            print("action error:", e)
            err = "यह काम नहीं हो पाया"
        if err:
            speak(err)
    history.append({"role": "user", "content": cmd})
    history.append({"role": "assistant", "content": say})
    return action != "stop"


def main():
    if not KEY:
        sys.exit("GROQ_API_KEY .env file me daalo")
    sh(["termux-wake-lock"])
    speak("जार्विस तैयार है")
    while True:
        wav = record(4)
        if not wav or not loud_enough(wav):
            continue
        text = transcribe(wav)
        if not text:
            continue
        print("heard:", text, flush=True)
        cmd = split_wake(text)
        if cmd is None:
            continue
        if len(cmd.strip(" ,.!?।")) < 3:
            speak("जी, बोलिए")
            wav = record(6)
            cmd = transcribe(wav, "hi") if wav and loud_enough(wav) else ""
        if cmd.strip():
            if not handle(cmd.strip()):
                break
    sh(["termux-wake-unlock"])


if __name__ == "__main__":
    main()
