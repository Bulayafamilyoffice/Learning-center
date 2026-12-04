import json
import re
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(page_title="My Learning Platform", page_icon="🎓", layout="wide")

COURSES_FILE = Path("courses.xlsx")
PROGRESS_DIR = Path("progress")
REQUIRED_COLS = ["module", "title", "url"]
OPTIONAL_COLS = ["duration", "status", "notes", "resources", "quiz_question", "quiz_answer"]
SHEET_NAME = "Courses"


# ---------- Data ----------
@st.cache_data(ttl=60)
def load_courses(path: str, mtime: float) -> pd.DataFrame:
    """mtime is part of the cache key, so editing the file refreshes instantly."""
    df = pd.read_excel(path, sheet_name=SHEET_NAME, dtype=str).fillna("")
    df.columns = [c.strip().lower() for c in df.columns]

    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"courses.xlsx is missing column(s): {', '.join(missing)}")
    for col in OPTIONAL_COLS:
        if col not in df.columns:
            df[col] = ""

    for col in df.columns:
        df[col] = df[col].astype(str).str.strip()

    # Notes typed with a literal "\\n" should become real line breaks in Markdown
    df["notes"] = df["notes"].str.replace("\\n", "\n", regex=False)

    df = df[(df["module"] != "") & (df["title"] != "")].reset_index(drop=True)
    # Unique ID so duplicate titles in different modules don't clash
    df["lesson_id"] = df["module"] + " :: " + df["title"]
    return df


def split_links(value: str) -> list[str]:
    """Allow several resource links separated by newline, comma or semicolon."""
    return [p.strip() for p in re.split(r"[\n;,]+", value) if p.strip()]


# ---------- Progress persistence ----------
def progress_path(learner: str) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9_.@-]", "_", learner.strip().lower())
    return PROGRESS_DIR / f"{safe}.json"


def load_progress(learner: str) -> set:
    path = progress_path(learner)
    if learner and path.exists():
        try:
            return set(json.loads(path.read_text()))
        except (json.JSONDecodeError, OSError):
            return set()
    return set()


def save_progress(learner: str, completed: set) -> None:
    if not learner:
        return  # anonymous: progress lasts only for this session
    try:
        PROGRESS_DIR.mkdir(exist_ok=True)
        progress_path(learner).write_text(json.dumps(sorted(completed)))
    except OSError:
        st.sidebar.warning("Couldn't save progress to disk.")


# ---------- Load courses ----------
if not COURSES_FILE.exists():
    st.error("Could not find 'courses.xlsx'. Put it in the same folder as app.py.")
    st.stop()

try:
    df = load_courses(str(COURSES_FILE), COURSES_FILE.stat().st_mtime)
except Exception as e:
    st.error(f"Couldn't read courses.xlsx: {e}")
    st.stop()

# Learners only see Published lessons (blank status counts as Published).
# Instructors can preview drafts by opening the app with ?preview=1
preview = st.query_params.get("preview") == "1"
if not preview:
    df = df[df["status"].str.lower().isin(["published", ""])].reset_index(drop=True)

if df.empty:
    st.warning("No published lessons yet. Check back soon!")
    st.stop()

modules = df["module"].drop_duplicates().tolist()  # keeps spreadsheet order


# ---------- Navigation state ----------
def goto(pos: int) -> None:
    """Single place that keeps lesson position and sidebar widgets in sync."""
    pos = max(0, min(pos, len(df) - 1))
    st.session_state.pos = pos
    st.session_state.module_sel = df.loc[pos, "module"]
    st.session_state.lesson_sel = pos


def on_module_change() -> None:
    first = df.index[df["module"] == st.session_state.module_sel][0]
    goto(int(first))


def on_lesson_change() -> None:
    goto(int(st.session_state.lesson_sel))


def toggle_complete(lesson_id: str) -> None:
    done = st.session_state.completed
    done.symmetric_difference_update({lesson_id})
    save_progress(st.session_state.learner, done)


if "pos" not in st.session_state:
    goto(0)
if "completed" not in st.session_state:
    st.session_state.completed = set()
    st.session_state.learner = ""
    st.session_state.loaded_for = None

# ---------- Sidebar ----------
st.sidebar.title("🎓 Course Curriculum")

learner = st.sidebar.text_input(
    "Your name or email (to save your progress)",
    value=st.session_state.learner,
    placeholder="e.g. jane@example.com",
).strip()
if learner != st.session_state.loaded_for:
    st.session_state.learner = learner
    st.session_state.loaded_for = learner
    st.session_state.completed = load_progress(learner)

completed = st.session_state.completed
valid_ids = set(df["lesson_id"])
completed &= valid_ids  # drop stale IDs if lessons were renamed or removed

st.sidebar.selectbox("Module", modules, key="module_sel", on_change=on_module_change)

module_idx = df.index[df["module"] == st.session_state.module_sel].tolist()


def label(i: int) -> str:
    mark = "✅" if df.loc[i, "lesson_id"] in completed else "▫️"
    return f"{mark} {df.loc[i, 'title']}"


st.sidebar.radio(
    "Lesson",
    module_idx,
    format_func=label,
    key="lesson_sel",
    on_change=on_lesson_change,
)

# Progress (overall + this module)
total = len(df)
done_count = len(completed)
mod_ids = set(df.loc[module_idx, "lesson_id"])
mod_done = len(completed & mod_ids)

st.sidebar.divider()
st.sidebar.write(f"**Overall:** {done_count}/{total} lessons")
st.sidebar.progress(done_count / total)
st.sidebar.write(f"**This module:** {mod_done}/{len(mod_ids)} lessons")
st.sidebar.progress(mod_done / len(mod_ids))
if not learner:
    st.sidebar.caption("Enter your name above to keep progress between visits.")

# ---------- Main content ----------
pos = st.session_state.pos
lesson = df.loc[pos]
is_done = lesson["lesson_id"] in completed

st.title(lesson["title"])
meta = f"Module: {lesson['module']}"
if preview and lesson["status"]:
    meta += f" | Status: {lesson['status']}"
if lesson["duration"]:
    meta += f" | Duration: {lesson['duration']}"
meta += f" | Lesson {pos + 1} of {total}"
st.caption(meta)

if lesson["url"]:
    try:
        st.video(lesson["url"])
    except Exception:
        st.error("This video couldn't be loaded.")
        st.markdown(f"[Open the video link directly]({lesson['url']})")
else:
    st.warning("No video URL provided for this lesson.")

# Quick-check quiz
if lesson["quiz_question"]:
    with st.expander("🧠 Quick check", expanded=False):
        st.write(lesson["quiz_question"])
        answer = st.text_input("Your answer", key=f"quiz_{pos}")
        if answer.strip():
            expected = lesson["quiz_answer"].strip().lower()
            if answer.strip().lower() == expected:
                st.success("Correct! ✅")
            else:
                st.error("Not quite, try again.")

# Controls: Previous | Complete | Next
c_prev, c_done, c_next = st.columns([1, 2, 1])
c_prev.button(
    "⬅ Previous", disabled=pos == 0, use_container_width=True,
    on_click=goto, args=(pos - 1,),
)
c_done.button(
    "Mark Incomplete" if is_done else "✔ Mark as Completed",
    type="secondary" if is_done else "primary",
    use_container_width=True,
    on_click=toggle_complete, args=(lesson["lesson_id"],),
)
c_next.button(
    "Next ➡", disabled=pos >= total - 1, use_container_width=True,
    on_click=goto, args=(pos + 1,),
)

if done_count == total:
    st.balloons()
    st.success("🎉 You've completed the whole course!")

# Notes & Resources
tab_notes, tab_resources = st.tabs(["📝 Lesson Notes", "🔗 Resources & Links"])

with tab_notes:
    if lesson["notes"]:
        st.markdown(lesson["notes"])
    else:
        st.info("No notes added for this lesson yet.")

with tab_resources:
    links = split_links(lesson["resources"])
    if links:
        for i, link in enumerate(links, 1):
            if link.startswith(("http://", "https://")):
                st.markdown(f"- [Resource {i}]({link})")
            else:
                st.markdown(f"- {link}")
    else:
        st.info("No extra resources for this lesson.")
