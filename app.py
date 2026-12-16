import tempfile
from html import escape
from pathlib import Path
import streamlit as st
from agent import build_agent  # also loads .env
from tools import ingest

st.set_page_config(page_title="Nova · AI Agent", page_icon="✨", layout="wide")

CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=Sora:wght@600;700&display=swap');
.stApp {background: radial-gradient(900px 500px at 15% -10%, #6D5EF03D, transparent),
        radial-gradient(800px 500px at 100% 0%, #22D3EE26, transparent), #0B0D14;}
[data-testid="stHeader"] {background: transparent;}
.block-container {max-width: 920px; padding-top: 3.5rem;}
[data-testid="stSidebar"] {background: #11131D; border-right: 1px solid #ffffff14;}
.brand {font: 700 1.5rem Sora, sans-serif; margin-bottom: .2rem;}
.muted {color: #9CA3B8; font-size: .9rem;}
.hero {text-align: center; padding: 2rem 0 1.6rem;}
.orb {width: 68px; height: 68px; margin: 0 auto 1rem; border-radius: 22px; font-size: 2rem; line-height: 68px;
      background: linear-gradient(135deg, #7C6CF6, #22D3EE); box-shadow: 0 0 45px #7C6CF680;}
.title {font: 700 2.5rem/1.2 Sora, sans-serif;
        background: linear-gradient(90deg, #fff, #B7AEFF, #67E8F9);
        -webkit-background-clip: text; -webkit-text-fill-color: transparent;}
.grid {display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px;}
.card {padding: 1.2rem; border-radius: 18px; background: #ffffff0A; border: 1px solid #ffffff17;
       transition: transform .2s, border-color .2s;}
.card:hover {transform: translateY(-3px); border-color: #8B7CF699;}
.card i {font-style: normal; font-size: 1.6rem;}
.card b {display: block; margin: .5rem 0 .2rem;}
.chip {padding: .45rem .7rem; margin: .3rem 0; border-radius: 10px; background: #8B7CF61F;
       border: 1px solid #8B7CF640; font-size: .85rem; overflow-wrap: anywhere;}
[data-testid="stChatMessage"] {background: #ffffff08; border: 1px solid #ffffff12;
       border-radius: 18px; padding: 1rem 1.2rem;}
[data-testid="stFileUploaderDropzone"] {border: 1px dashed #8B7CF680; border-radius: 14px;}
[data-testid="stChatInput"] > div {border-radius: 26px; border-color: #8B7CF666;}
.stButton button {width: 100%; border-radius: 12px;}
</style>"""
st.markdown(CSS, unsafe_allow_html=True)

state = st.session_state
if "agent" not in state:
    state.workdir = tempfile.mkdtemp()
    state.agent = build_agent(state.workdir)
    state.messages, state.loaded = [], {}
work = Path(state.workdir)

with st.sidebar:
    st.markdown('<div class="brand">✨ Nova</div><div class="muted">Your personal AI agent</div>',
                unsafe_allow_html=True)
    st.divider()
    files = st.file_uploader("📚 Knowledge base", accept_multiple_files=True,
                             type=["pdf", "docx", "txt", "md", "csv", "xlsx", "xls", "db", "sqlite", "png", "jpg", "mp3"])
    for f in files or []:
        if f.file_id not in state.loaded:
            path = work / Path(f.name).name
            path.write_bytes(f.getvalue())
            try:
                if path.suffix.lower() not in (".png", ".jpg", ".mp3"):
                    with st.spinner(f"Reading {f.name}..."):
                        ingest(str(path), str(work / "kb.sqlite"))
                state.loaded[f.file_id] = f.name
                st.toast(f"{f.name} is ready", icon="✅")
            except Exception as e:
                st.error(f"Could not read {f.name}: {e}")
    for name in state.loaded.values():
        st.markdown(f'<div class="chip">📄 {escape(name)}</div>', unsafe_allow_html=True)
    st.divider()
    if st.button("＋ New chat", type="primary"):
        for key in ("agent", "workdir", "messages", "loaded"):
            del state[key]
        st.rerun()


def show(msg, n):
    with st.chat_message(msg["role"], avatar="🧑‍💻" if msg["role"] == "user" else "✨"):
        st.markdown(msg["text"])
        for i, img in enumerate(msg.get("images", [])):
            st.image(img)
            st.download_button("⬇️ Download image", Path(img).read_bytes(), Path(img).name,
                               "image/jpeg", key=f"dl_{n}_{i}")


typed = st.chat_input("Message Nova...")
welcome = st.empty()
if not state.messages and not typed:
    cards = [("🌐", "Web search", "Finds and reads up-to-date information online."),
             ("🎨", "Image creation", "Turns your description into a picture."),
             ("📚", "Chat with your files", "Answers from PDF, Word, text, Excel, CSV and databases."),
             ("🌦️", "Live weather", "Current conditions and a 3 day forecast for any city."),
             ("👁️", "Media understanding", "Reads uploaded images and audio, and YouTube links."),
             ("💬", "Everyday assistant", "Answers questions and remembers this conversation.")]
    html = "".join(f'<div class="card"><i>{i}</i><b>{t}</b><div class="muted">{d}</div></div>'
                   for i, t, d in cards)
    welcome.markdown('<div class="hero"><div class="orb">✨</div><div class="title">Hi, I’m Nova</div>'
                     '<div class="muted">Here is what I can do for you</div></div>'
                     f'<div class="grid">{html}</div>', unsafe_allow_html=True)

for n, m in enumerate(state.messages):
    show(m, n)

if typed:
    state.messages.append({"role": "user", "text": typed})
    show(state.messages[-1], len(state.messages) - 1)
    before = set(work.glob("image_*.jpg"))
    names = [p.name for p in work.iterdir()]
    task = f"{typed}\n\n(Working folder: {work}. Files: {names})"
    with st.spinner("Nova is thinking..."):
        try:
            answer = str(state.agent.run(task, reset=False))
        except Exception as e:
            answer = f"⚠️ The request failed: {e}"
    images = [str(p) for p in set(work.glob("image_*.jpg")) - before]
    state.messages.append({"role": "assistant", "text": answer, "images": images})
    show(state.messages[-1], len(state.messages) - 1)