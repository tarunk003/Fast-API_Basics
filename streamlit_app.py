"""
Streamlit UI for the PDF RAG pipeline.

Run with:
    streamlit run streamlit_app.py

Talks to your existing FastAPI backend over HTTP -- no direct DB/pipeline
imports, so this can run from anywhere the API is reachable.
"""

import time

import requests
import streamlit as st

# --- Adjust these to match your actual FastAPI routes if they differ ---
API_BASE_URL = "http://127.0.0.1:8000"
LOGIN_ENDPOINT = f"{API_BASE_URL}/auth/login"
SIGNUP_ENDPOINT = f"{API_BASE_URL}/auth/signup"
UPLOAD_ENDPOINT = f"{API_BASE_URL}/documents/upload"
DOCUMENT_STATUS_ENDPOINT = f"{API_BASE_URL}/documents/{{document_id}}"
ASK_ENDPOINT = f"{API_BASE_URL}/rag/ask"

st.set_page_config(page_title="PDF Chatbot", page_icon="📄", layout="wide")


def _auth_headers() -> dict:
    token = st.session_state.get("access_token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def _login(email: str, password: str) -> bool:
    try:
        resp = requests.post(LOGIN_ENDPOINT, json={"email": email, "password": password}, timeout=15)
        resp.raise_for_status()
        st.session_state.access_token = resp.json()["access_token"]
        return True
    except requests.HTTPError:
        st.error(f"Login failed: {resp.status_code} -- {resp.text}")
        return False
    except requests.RequestException as exc:
        st.error(f"Could not reach the API: {exc}")
        return False


def _signup(email: str, password: str, confirm_password: str, full_name: str) -> bool:
    try:
        resp = requests.post(
            SIGNUP_ENDPOINT,
            json={
                "email": email,
                "password": password,
                "confirm_password": confirm_password,
                "full_name": full_name or None,
            },
            timeout=90,
        )
        resp.raise_for_status()
        st.session_state.access_token = resp.json()["access_token"]
        return True
    except requests.HTTPError:
        st.error(f"Sign up failed: {resp.status_code} -- {resp.text}")
        return False
    except requests.RequestException as exc:
        st.error(f"Could not reach the API: {exc}")
        return False


def _upload_document(file) -> dict | None:
    try:
        resp = requests.post(
            UPLOAD_ENDPOINT,
            headers=_auth_headers(),
            files={"file": (file.name, file.getvalue(), "application/pdf")},
            timeout=180,  # long timeout for large PDFs
        )
        resp.raise_for_status()
        return resp.json()
    except requests.HTTPError:
        st.error(f"Upload failed: {resp.status_code} -- {resp.text}")
        return None
    except requests.RequestException as exc:
        st.error(f"Could not reach the API: {exc}")
        return None


def _poll_document_status(document_id: str, max_wait_seconds: int = 3600) -> dict | None:
    """Poll until status is 'ready' or 'failed', or we give up after max_wait_seconds.

    max_wait_seconds defaults to 1 hour: the backend currently processes
    documents synchronously in a single worker process (Docling + OCR run
    on the CPU with no dedicated worker pool), so a document with several
    embedded images to OCR can genuinely take a long time. Once that's
    moved to a proper background task queue, this can come back down.
    """
    url = DOCUMENT_STATUS_ENDPOINT.format(document_id=document_id)
    progress_placeholder = st.empty()
    start = time.time()

    while time.time() - start < max_wait_seconds:
        try:
            resp = requests.get(url, headers=_auth_headers(), timeout=3600)
            resp.raise_for_status()
            data = resp.json()
        except requests.Timeout:
            # The server can be slow to respond while a heavy background
            # job (Docling + OCR) is running -- that's not a real failure,
            # so just retry on the next loop iteration instead of giving
            # up on the whole poll.
            elapsed = int(time.time() - start)
            progress_placeholder.info(f"Server is busy processing, still waiting... ({elapsed}s elapsed)")
            time.sleep(2)
            continue
        except requests.RequestException as exc:
            # A real connection failure (server down, DNS error, etc.) --
            # this one is worth giving up on immediately.
            st.error(f"Could not poll document status: {exc}")
            return None

        status = data.get("status")
        elapsed = int(time.time() - start)
        progress_placeholder.info(f"Processing... status: **{status}** ({elapsed}s elapsed)")

        if status in ("ready", "failed"):
            progress_placeholder.empty()
            return data

        time.sleep(2)

    progress_placeholder.warning("Still processing after 1 hour -- check back later or view manually.")
    return None


def _ask_question(query: str, document_id: str | None, top_k: int) -> dict | None:
    payload = {"query": query, "top_k": top_k}
    if document_id:
        payload["document_id"] = document_id

    try:
        resp = requests.post(ASK_ENDPOINT, headers=_auth_headers(), json=payload, timeout=60)
        resp.raise_for_status()
        return resp.json()
    except requests.HTTPError:
        st.error(f"Query failed: {resp.status_code} -- {resp.text}")
        return None
    except requests.RequestException as exc:
        st.error(f"Could not reach the API: {exc}")
        return None


# --- Session state defaults ---
st.session_state.setdefault("access_token", None)
st.session_state.setdefault("current_document_id", None)
st.session_state.setdefault("current_document_status", None)

st.title("📄 PDF Chatbot")

# --- Login / Signup ---
with st.sidebar:
    st.header("Account")
    if st.session_state.access_token:
        st.success("Logged in")
        if st.button("Log out"):
            st.session_state.access_token = None
            st.rerun()
    else:
        mode = st.radio("Auth mode", ["Log in", "Sign up"], horizontal=True, label_visibility="collapsed")

        if mode == "Log in":
            email = st.text_input("Email", key="login_email")
            password = st.text_input("Password", type="password", key="login_password")
            if st.button("Log in", type="primary"):
                if _login(email, password):
                    st.rerun()
        else:
            full_name = st.text_input("Full name (optional)", key="signup_name")
            email = st.text_input("Email", key="signup_email")
            password = st.text_input("Password", type="password", key="signup_password")
            confirm_password = st.text_input(
                "Confirm password", type="password", key="signup_confirm_password"
            )
            if st.button("Sign up", type="primary"):
                if not email or not password or not confirm_password:
                    st.error("Please fill in email, password, and confirm password.")
                elif password != confirm_password:
                    st.error("Passwords do not match.")
                else:
                    if _signup(email, password, confirm_password, full_name):
                        st.success("Account created!")
                        st.rerun()

    st.divider()
    st.caption(f"API: {API_BASE_URL}")

if not st.session_state.access_token:
    st.info("Log in from the sidebar to continue.")
    st.stop()

# --- Upload ---
st.header("1. Upload a PDF")
uploaded_file = st.file_uploader("Choose a PDF", type=["pdf"])

if uploaded_file is not None and st.button("Upload and process", type="primary"):
    with st.spinner("Uploading..."):
        result = _upload_document(uploaded_file)

    if result:
        st.session_state.current_document_id = result["id"]
        st.session_state.current_document_status = result["status"]
        st.success(f"Uploaded. Document ID: `{result['id']}`")

        final_status = _poll_document_status(result["id"])
        if final_status:
            st.session_state.current_document_status = final_status["status"]
            if final_status["status"] == "ready":
                st.success(f"Ready -- {final_status.get('page_count', '?')} pages processed.")
            else:
                st.error("Processing failed -- check your server logs.")

if st.session_state.current_document_id:
    st.caption(
        f"Current document: `{st.session_state.current_document_id}` "
        f"(status: {st.session_state.current_document_status})"
    )

st.divider()

# --- Ask ---
st.header("2. Ask a question")

restrict_to_current = st.checkbox(
    "Restrict search to the document uploaded above",
    value=bool(st.session_state.current_document_id),
)

# Advanced settings tucked away so most users never need to touch them.
with st.expander("Advanced settings"):
    top_k = st.slider("Number of chunks to retrieve", min_value=1, max_value=15, value=8)

query = st.text_input("Your question", placeholder="e.g. What is the logo about?")

if st.button("Ask", type="primary") and query.strip():
    document_id = st.session_state.current_document_id if restrict_to_current else None

    with st.spinner("Retrieving and generating..."):
        result = _ask_question(query, document_id, top_k)

    if result:
        st.subheader("Answer")
        st.markdown(result["answer"])

        st.subheader(f"Sources ({len(result['sources'])})")
        for src in result["sources"]:
            chunk_type = src.get("chunk_type", "text")
            icon = "🖼️" if chunk_type == "image" else "📝"
            with st.expander(
                f"{icon} Chunk #{src['chunk_id']} -- page {src['page_number']} "
                f"-- {chunk_type} -- score {src['score']:.4f}"
            ):
                st.text(src["chunk_text"])
                if chunk_type == "image" and src.get("image_url"):
                    st.image(src["image_url"], caption="Source image", width=300)