import base64, mimetypes, os, sqlite3, time
from pathlib import Path

import pandas as pd
import requests
from google import genai
from google.genai import types
from pypdf import PdfReader
from rank_bm25 import BM25Okapi
from smolagents import tool, DuckDuckGoSearchTool, VisitWebpageTool


def ingest(path: str, db: str) -> None:
    """Load an uploaded file into the knowledge base (tables or searchable text)."""
    p = Path(path)
    ext = p.suffix.lower()
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE IF NOT EXISTS _docs(source TEXT, part INT, text TEXT)")
    clean = lambda s: "".join(c if c.isalnum() else "_" for c in s).lower()
    save = lambda df, name: df.to_sql(clean(name), con, if_exists="replace", index=False)
    if ext == ".csv":
        save(pd.read_csv(p), p.stem)
    elif ext in (".xlsx", ".xls"):
        for sheet, df in pd.read_excel(p, sheet_name=None).items():
            save(df, f"{p.stem}_{sheet}")
    elif ext in (".db", ".sqlite", ".sqlite3"):
        src = sqlite3.connect(p)
        for (t,) in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            save(pd.read_sql(f'SELECT * FROM "{t}"', src), f"{p.stem}_{t}")
        src.close()
    else:
        if ext == ".pdf":
            pages = [pg.extract_text() or "" for pg in PdfReader(p).pages]
        elif ext == ".docx":
            from docx import Document
            pages = ["\n".join(x.text for x in Document(p).paragraphs)]
        else:
            pages = [p.read_text(errors="ignore")]
        con.execute("DELETE FROM _docs WHERE source=?", (p.name,))
        for n, text in enumerate(pages, 1):
            for i in range(0, len(text), 1000):
                con.execute("INSERT INTO _docs VALUES (?,?,?)", (p.name, n, text[i:i + 1200]))
    con.commit()
    con.close()


def build_tools(workdir: str):
    db = os.path.join(workdir, "kb.sqlite")

    @tool
    def get_weather(city: str) -> str:
        """Get current weather and a 3 day forecast for a city.

        Args:
            city: City name only, for example 'Pune'.
        """
        geo = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                           params={"name": city, "count": 1}, timeout=20).json()
        if not geo.get("results"):
            return "City not found."
        g = geo["results"][0]
        data = requests.get("https://api.open-meteo.com/v1/forecast", timeout=20, params={
            "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto",
            "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": 3}).json()
        return f"{g['name']}, {g.get('country')}: now {data['current']}; forecast {data['daily']}"

    @tool
    def generate_image(prompt: str) -> str:
        """Generate an image from a text description. The app displays it to the user.

        Args:
            prompt: Detailed description of the image.
        """
        acc, token = os.getenv("CF_ACCOUNT_ID"), os.getenv("CF_API_TOKEN")
        if not (acc and token):
            return "Image generation is not configured (set CF_ACCOUNT_ID and CF_API_TOKEN)."
        r = requests.post(
            f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/@cf/black-forest-labs/flux-1-schnell",
            headers={"Authorization": f"Bearer {token}"}, json={"prompt": prompt}, timeout=90)
        if not r.ok:
            return f"Image generation failed: {r.text[:300]}"
        out = os.path.join(workdir, f"image_{time.time_ns()}.jpg")
        Path(out).write_bytes(base64.b64decode(r.json()["result"]["image"]))
        return f"Image created at {out}"

    @tool
    def analyze_file(source: str, question: str) -> str:
        """Answer a question about an image, audio, video, PDF, code or text file, or a YouTube URL.

        Args:
            source: Local file path or YouTube URL.
            question: What to find out from it.
        """
        if source.startswith("http"):
            if "youtu" not in source:
                return "Use visit_webpage for normal web pages."
            part = types.Part(file_data=types.FileData(file_uri=source))
        else:
            path = Path(source).resolve()
            if not path.is_relative_to(Path(workdir).resolve()):
                return "Only files in the working folder can be read."
            mime = mimetypes.guess_type(path.name)[0] or "text/plain"
            if mime.startswith(("image/", "audio/", "video/")) or mime == "application/pdf":
                part = types.Part.from_bytes(data=path.read_bytes(), mime_type=mime)
            else:
                part = path.read_text(errors="ignore")[:100_000]
        model = os.getenv("MODEL_ID", "gemini/gemini-3.5-flash-lite").split("/")[-1]
        return genai.Client().models.generate_content(model=model, contents=[part, question]).text

    @tool
    def list_knowledge_base() -> str:
        """List the tables (with columns) and documents the user uploaded."""
        if not os.path.exists(db):
            return "No files uploaded."
        con = sqlite3.connect(db)
        out = [s for (s,) in con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name!='_docs'")]
        out += [f"Document: {s}" for (s,) in con.execute("SELECT DISTINCT source FROM _docs")]
        con.close()
        return "\n".join(out)

    @tool
    def query_tables(sql: str) -> str:
        """Run a read-only SQLite query on the uploaded Excel, CSV or database tables.

        Args:
            sql: A SELECT statement.
        """
        con = sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True)
        try:
            return pd.read_sql(sql, con).head(100).to_string(index=False)
        finally:
            con.close()

    @tool
    def search_documents(query: str) -> str:
        """Search the text of uploaded PDF, Word and text documents.

        Args:
            query: Keywords to look for.
        """
        if not os.path.exists(db):
            return "No files uploaded."
        con = sqlite3.connect(db)
        rows = con.execute("SELECT source, part, text FROM _docs").fetchall()
        con.close()
        if not rows:
            return "No documents uploaded."
        scores = BM25Okapi([r[2].lower().split() for r in rows]).get_scores(query.lower().split())
        best = sorted(range(len(rows)), key=lambda i: scores[i], reverse=True)[:5]
        return "\n\n".join(f"[{rows[i][0]} p.{rows[i][1]}] {rows[i][2]}" for i in best)

    return [DuckDuckGoSearchTool(max_results=6), VisitWebpageTool(max_output_length=15000),
            get_weather, generate_image, analyze_file,
            list_knowledge_base, query_tables, search_documents]
