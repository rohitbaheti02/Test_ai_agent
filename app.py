import tempfile
from pathlib import Path
import streamlit as st
from agent import build_agent
from tools import ingest

st.set_page_config(page_title="AI Agent", page_icon="🤖")
st.title("General AI agent")
state = st.session_state

if "agent" not in state:
    state.workdir = tempfile.mkdtemp()
    state.agent = build_agent(state.workdir)
    state.messages, state.loaded = [], set()

with st.sidebar:
    files = st.file_uploader("Add to knowledge base", accept_multiple_files=True,
                             type=["pdf", "docx", "txt", "md", "csv", "xlsx", "xls", "db", "sqlite", "png", "jpg", "mp3"])
    for f in files or []:
        if f.file_id not in state.loaded:
            path = Path(state.workdir) / Path(f.name).name
            path.write_bytes(f.getvalue())
            try:
                if path.suffix.lower() not in (".png", ".jpg", ".mp3"):
                    ingest(str(path), str(Path(state.workdir) / "kb.sqlite"))
                state.loaded.add(f.file_id)
                st.success(f"Loaded {f.name}")
            except Exception as e:
                st.error(f"Could not read {f.name}: {e}")
    if st.button("New chat"):
        state.clear()
        st.rerun()


def show(msg):
    with st.chat_message(msg["role"]):
        st.markdown(msg["text"])
        for img in msg.get("images", []):
            st.image(img)


for m in state.messages:
    show(m)

if question := st.chat_input("Ask anything"):
    state.messages.append({"role": "user", "text": question})
    show(state.messages[-1])
    work = Path(state.workdir)
    before = set(work.glob("image_*.jpg"))
    names = [p.name for p in work.iterdir()]
    task = f"{question}\n\n(Working folder: {state.workdir}. Files: {names})"
    with st.spinner("Working..."):
        try:
            answer = str(state.agent.run(task, reset=False))
        except Exception as e:
            answer = f"The request failed: {e}"
    images = [str(p) for p in set(work.glob("image_*.jpg")) - before]
    state.messages.append({"role": "assistant", "text": answer, "images": images})
    show(state.messages[-1])
