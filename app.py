"""RoleCanvas - a beginner-friendly job search + resume tailoring helper.

Run locally with:  streamlit run app.py
Secrets (never hard-code them here) go in .streamlit/secrets.toml:

    ADZUNA_APP_ID = "your_app_id"
    ADZUNA_APP_KEY = "your_app_key"
"""

import json
import re
from datetime import datetime
from pathlib import Path

import requests
import streamlit as st
import streamlit.components.v1 as components
from fpdf import FPDF

st.set_page_config(page_title="RoleCanvas",
    page_icon="rolecanvas-logo.png",
    layout="wide",)

DATA_FILE = Path(__file__).with_name("rolecanvas_data.json")  # local save file
STATUSES = ["Saved", "Applied", "Interview"]
PAGES = ["Job Search", "My Profile", "Resume Studio", "Saved Jobs"]

# Adzuna country code -> (label, currency symbol)
COUNTRIES = {
    "in": ("India", "₹"),
    "gb": ("United Kingdom", "£"),
    "us": ("United States", "$"),
    "au": ("Australia", "A$"),
    "ca": ("Canada", "C$"),
    "sg": ("Singapore", "S$"),
    "de": ("Germany", "€"),
    "fr": ("France", "€"),
    "nl": ("Netherlands", "€"),
    "nz": ("New Zealand", "NZ$"),
    "za": ("South Africa", "R"),
}

JOB_TYPE_PARAMS = {
    "Any": None,
    "Full-time": "full_time",
    "Part-time": "part_time",
    "Contract": "contract",
    "Permanent": "permanent",
}

ENTRY_WORDS = [
    "fresher", "freshers", "entry level", "entry-level", "junior", "graduate",
    "trainee", "intern", "internship", "apprentice", "no experience",
    "0-1 year", "0-2 year", "0 to 1 year", "0 to 2 year",
]
SENIOR_WORDS = [
    "senior", "sr.", "lead ", "principal", "manager", "head of", "director",
    "architect", "vp ", "expert",
]

DISCLAIMER = (
    "**Please note:** the fresher / experience label is an *approximate guess* made "
    "from words in the job title and description snippet. Salary and other job "
    "details are often missing or estimated. Always read the full listing on the "
    "original site before applying."
)


# ----------------------------------------------------------------- storage --
def load_data():
    try:
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def persist():
    """Save profile + saved jobs to a local JSON file (best effort)."""
    try:
        DATA_FILE.write_text(
            json.dumps(
                {
                    "profile": st.session_state.profile,
                    "saved_jobs": st.session_state.saved_jobs,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        st.toast("Could not write the local save file; changes last for this session only.")


def init_state():
    saved = load_data()
    defaults = {
        "profile": saved.get("profile", {}),
        "saved_jobs": saved.get("saved_jobs", {}),
        "results": None,
        "search_error": None,
        "search_meta": {},
        "tailor_job": None,
        "resume_text": "",
        "page": "Job Search",
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


# --------------------------------------------------------------- callbacks --
def save_job(job):
    st.session_state.saved_jobs[job["id"]] = {"job": job, "status": "Saved"}
    persist()


def remove_job(job_id):
    st.session_state.saved_jobs.pop(job_id, None)
    persist()


def start_tailor(job):
    st.session_state.tailor_job = job
    st.session_state.page = "Resume Studio"


# ------------------------------------------------------------ Adzuna search --
def get_adzuna_keys():
    """Read keys from st.secrets. Returns (None, None) if missing."""
    try:
        app_id = str(st.secrets["ADZUNA_APP_ID"]).strip()
        app_key = str(st.secrets["ADZUNA_APP_KEY"]).strip()
        if app_id and app_key:
            return app_id, app_key
    except Exception:
        pass
    return None, None


def strip_html(text):
    return re.sub(r"<[^>]+>", "", text or "").strip()


def format_salary(item, symbol):
    low, high = item.get("salary_min"), item.get("salary_max")
    if not low and not high:
        return None
    if low and high and round(low) != round(high):
        text = f"{symbol}{low:,.0f} – {symbol}{high:,.0f} per year"
    else:
        text = f"{symbol}{(low or high):,.0f} per year"
    if str(item.get("salary_is_predicted")) == "1":
        text += " (estimated)"
    return text


def format_date(created):
    if not created:
        return None
    try:
        return datetime.fromisoformat(created.replace("Z", "+00:00")).strftime("%d %b %Y")
    except ValueError:
        return created[:10]


def classify_level(job):
    """Very rough guess: 'Likely entry-level', 'Likely needs experience' or 'Unclear'."""
    title = job["title"].lower()
    text = f"{title} {job['description']}".lower()
    if any(w in title for w in SENIOR_WORDS):
        return "Likely needs experience"
    years = [int(n) for n in re.findall(r"(\d{1,2})\s*\+?\s*(?:-|to)?\s*\d{0,2}\s*(?:years|yrs)", text)]
    if any(w in text for w in ENTRY_WORDS):
        return "Likely entry-level"
    if years and min(years) >= 2:
        return "Likely needs experience"
    return "Unclear"


def search_adzuna(country, keyword, city, min_salary, job_type, fresher, app_id, app_key):
    """Returns (jobs, error_message, hidden_count)."""
    params = {
        "app_id": app_id,
        "app_key": app_key,
        "results_per_page": 20,
        "sort_by": "date",
        "content-type": "application/json",
    }
    if keyword:
        params["what"] = keyword
    if city:
        params["where"] = city
    if min_salary and min_salary > 0:
        params["salary_min"] = int(min_salary)
    if JOB_TYPE_PARAMS[job_type]:
        params[JOB_TYPE_PARAMS[job_type]] = 1
    if fresher:
        params["what_or"] = "fresher entry level junior graduate trainee intern"

    url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/1"
    try:
        response = requests.get(url, params=params, timeout=15)
    except requests.exceptions.Timeout:
        return [], "The job search took too long. Please try again in a moment.", 0
    except requests.exceptions.RequestException:
        return [], "Could not reach Adzuna. Please check your internet connection.", 0

    if response.status_code in (401, 403):
        return [], "Adzuna rejected your API keys. Double-check ADZUNA_APP_ID and ADZUNA_APP_KEY.", 0
    if response.status_code != 200:
        return [], f"Adzuna returned an unexpected response (code {response.status_code}). Please try again later.", 0

    try:
        raw = response.json().get("results", [])
    except ValueError:
        return [], "Adzuna sent a reply the app could not read. Please try again.", 0

    symbol = COUNTRIES[country][1]
    jobs = []
    for item in raw:
        job = {
            "id": str(item.get("id", "")),
            "title": strip_html(item.get("title")) or "Untitled role",
            "company": (item.get("company") or {}).get("display_name") or "Company not listed",
            "location": (item.get("location") or {}).get("display_name") or "Location not listed",
            "salary": format_salary(item, symbol),
            "posted": format_date(item.get("created")),
            "url": item.get("redirect_url", ""),
            "description": strip_html(item.get("description")),
            "category": (item.get("category") or {}).get("label"),
            "contract": " / ".join(
                x.replace("_", " ") for x in (item.get("contract_time"), item.get("contract_type")) if x
            ),
        }
        job["level"] = classify_level(job)
        if job["id"]:
            jobs.append(job)

    hidden = 0
    if fresher:
        kept = [j for j in jobs if j["level"] != "Likely needs experience"]
        hidden = len(jobs) - len(kept)
        jobs = kept
    return jobs, None, hidden


# --------------------------------------------------------------- prompt/PDF --
def build_prompt(profile, job):
    def field(name):
        return profile.get(name, "").strip() or "(not provided)"

    details = [
        f"Job title: {job['title']}",
        f"Company: {job['company']}",
        f"Location: {job['location']}",
    ]
    if job.get("salary"):
        details.append(f"Salary: {job['salary']}")
    if job.get("category"):
        details.append(f"Category: {job['category']}")
    if job.get("contract"):
        details.append(f"Contract: {job['contract']}")
    if job.get("posted"):
        details.append(f"Posted: {job['posted']}")
    if job.get("url"):
        details.append(f"Listing link: {job['url']}")
    details.append(
        "Description (short snippet from the listing, may be incomplete): "
        + (job.get("description") or "(not available)")
    )

    return f"""You are an expert resume writer. Write a tailored, one-page resume for the job below, using ONLY the candidate details I provide.

RULES
- Do not invent employers, degrees, skills, numbers or achievements. If something is missing, leave it out.
- Put the most relevant skills and projects for this job first, and reuse keywords from the job description where they honestly apply.
- Use plain text only (no tables, no markdown symbols), with simple section headings in CAPITAL LETTERS: SUMMARY, SKILLS, PROJECTS, EXPERIENCE, EDUCATION.
- Use short bullet points starting with "- ". Start each bullet with a strong action verb.
- If the candidate is a fresher, lead with education, skills and projects.
- Reply with the resume text only, with no extra commentary.

CANDIDATE DETAILS
Name: {field('name')}
Email: {field('email')}
Phone: {field('phone')}

Education:
{field('education')}

Skills:
{field('skills')}

Projects:
{field('projects')}

Experience:
{field('experience')}

JOB DETAILS
""" + "\n".join(details)


def pdf_safe(text):
    """The built-in PDF fonts only support Latin-1, so swap common symbols."""
    swaps = {"–": "-", "—": "-", "’": "'", "‘": "'", "“": '"', "”": '"',
             "•": "-", "…": "...", "\t": "    ", "\u00a0": " ", "₹": "Rs "}
    for old, new in swaps.items():
        text = text.replace(old, new)
    return text.encode("latin-1", "replace").decode("latin-1")


def make_pdf(text):
    pdf = FPDF()
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    for raw in text.splitlines():
        line = pdf_safe(raw).rstrip()
        if not line.strip():
            pdf.ln(4)
            continue
        is_heading = line.strip().isupper() and len(line.strip()) < 40
        pdf.set_font("Helvetica", "B" if is_heading else "", 12 if is_heading else 10.5)
        pdf.multi_cell(0, 5.5, line, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def copy_button(text):
    """A button that copies text to the clipboard (runs in the browser)."""
    payload = json.dumps(text).replace("</", "<\\/")
    html = """
    <button id="b" style="padding:8px 16px;border-radius:8px;border:1px solid #888;
      background:#ff4b4b;color:white;font-size:15px;cursor:pointer;">📋 Copy prompt</button>
    <span id="m" style="font-family:sans-serif;font-size:14px;margin-left:8px;"></span>
    <script>
      const t = __PAYLOAD__;
      const m = document.getElementById("m");
      document.getElementById("b").onclick = async () => {
        try { await navigator.clipboard.writeText(t); m.textContent = "Copied!"; }
        catch (e) {
          const a = document.createElement("textarea");
          a.value = t; document.body.appendChild(a); a.select();
          try { document.execCommand("copy"); m.textContent = "Copied!"; }
          catch (e2) { m.textContent = "Copy failed - use the copy icon on the box below."; }
          document.body.removeChild(a);
        }
      };
    </script>"""
    components.html(html.replace("__PAYLOAD__", payload), height=55)


# ------------------------------------------------------------------- pages --
def render_job_card(job, index):
    with st.container(border=True):
        st.subheader(job["title"])
        st.write(f"🏢 **{job['company']}**  ·  📍 {job['location']}")
        info = []
        info.append(f"💰 {job['salary']}" if job["salary"] else "💰 Salary not provided")
        if job["posted"]:
            info.append(f"🗓️ Posted {job['posted']}")
        if job["contract"]:
            info.append(f"🕒 {job['contract']}")
        st.write("  ·  ".join(info))
        st.caption(f"Level guess (approximate): {job['level']}")
        if job["description"]:
            st.caption(job["description"][:220] + ("…" if len(job["description"]) > 220 else ""))

        c1, c2, c3 = st.columns(3)
        if job["url"]:
            c1.link_button("Apply ↗", job["url"], use_container_width=True)
        else:
            c1.button("Apply (no link)", disabled=True, key=f"noapply_{index}", use_container_width=True)
        already = job["id"] in st.session_state.saved_jobs
        c2.button(
            "Saved ✓" if already else "Save job",
            key=f"save_{index}",
            disabled=already,
            on_click=save_job,
            args=(job,),
            use_container_width=True,
        )
        c3.button(
            "Tailor my resume",
            key=f"tailor_{index}",
            on_click=start_tailor,
            args=(job,),
            use_container_width=True,
        )


def page_search():
    brand_col, text_col = st.columns([1, 8], vertical_alignment="center")

with brand_col:
    st.image("rolecanvas-logo.png", width=80)

with text_col:
    st.markdown("## RoleCanvas")
    st.caption("Find jobs. Tailor your resume. Track your applications.")

st.write("")
    st.header("🔎 Find jobs")
    app_id, app_key = get_adzuna_keys()
    if not app_id:
        st.error(
            "Adzuna API keys were not found. Create a file called `.streamlit/secrets.toml` "
            "next to app.py with these two lines, then restart the app:\n\n"
            "```toml\nADZUNA_APP_ID = \"your_app_id\"\nADZUNA_APP_KEY = \"your_app_key\"\n```\n"
            "You can get free keys at https://developer.adzuna.com/."
        )

    with st.form("search_form"):
        c1, c2 = st.columns(2)
        country = c1.selectbox(
            "Country", list(COUNTRIES), format_func=lambda c: COUNTRIES[c][0]
        )
        city = c2.text_input("City", placeholder="e.g. Chennai")
        keyword = c1.text_input("Job keyword", placeholder="e.g. python developer")
        min_salary = c2.number_input(
            "Minimum yearly salary (local currency, 0 = any)", min_value=0, step=10000, value=0
        )
        job_type = c1.selectbox("Job type", list(JOB_TYPE_PARAMS))
        fresher = st.checkbox("Fresher / entry-level only (approximate)")
        submitted = st.form_submit_button("Search jobs", type="primary", disabled=not app_id)

    if submitted:
        with st.spinner("Searching Adzuna…"):
            jobs, error, hidden = search_adzuna(
                country, keyword.strip(), city.strip(), min_salary, job_type, fresher, app_id, app_key
            )
        st.session_state.results = jobs
        st.session_state.search_error = error
        st.session_state.search_meta = {"hidden": hidden, "min_salary": min_salary}

    left, right = st.columns([3, 1])
    with right:
        with st.container(border=True):
            st.markdown("**Job data provided by**")
            st.markdown("### [Adzuna](https://www.adzuna.com/)")
            st.caption("Listings come live from Adzuna. “Apply” opens the original listing.")
        st.info(DISCLAIMER)

    with left:
        results = st.session_state.results
        if st.session_state.search_error:
            st.error(st.session_state.search_error)
        elif results is None:
            st.info("Fill in the filters above and press **Search jobs** to see live listings.")
        elif not results:
            st.warning(
                "No jobs found. Try a broader keyword, a nearby city, a lower minimum salary, "
                "or switch off the fresher filter."
            )
        else:
            meta = st.session_state.search_meta
            st.success(f"Showing {len(results)} listing(s), newest first.")
            if meta.get("hidden"):
                st.caption(f"{meta['hidden']} listing(s) that looked like they need experience were hidden.")
            if meta.get("min_salary"):
                st.caption("With a minimum salary set, listings without salary info may not appear.")
            for i, job in enumerate(results):
                render_job_card(job, i)


def page_profile():
    st.header("👤 My profile")
    st.write("This information is used to build your resume prompt. It is saved only on your computer.")
    p = st.session_state.profile
    with st.form("profile_form"):
        c1, c2, c3 = st.columns(3)
        name = c1.text_input("Full name", p.get("name", ""))
        email = c2.text_input("Email", p.get("email", ""))
        phone = c3.text_input("Phone", p.get("phone", ""))
        education = st.text_area(
            "Education", p.get("education", ""), height=110,
            placeholder="B.E. Computer Science, ABC College, 2025, CGPA 8.2",
        )
        skills = st.text_area(
            "Skills", p.get("skills", ""), height=90,
            placeholder="Python, SQL, Streamlit, Git, communication",
        )
        projects = st.text_area(
            "Projects", p.get("projects", ""), height=140,
            placeholder="Project name - what you built, tools used, result",
        )
        experience = st.text_area(
            "Experience (internships, jobs, volunteering)", p.get("experience", ""), height=140,
            placeholder="Leave blank if you are a fresher",
        )
        if st.form_submit_button("Save profile", type="primary"):
            st.session_state.profile = {
                "name": name, "email": email, "phone": phone, "education": education,
                "skills": skills, "projects": projects, "experience": experience,
            }
            persist()
            st.success("Profile saved!")


def page_resume():
    st.header("📝 Resume Studio")
    job = st.session_state.tailor_job
    if not job:
        st.info("Pick a job first: press **Tailor my resume** on any job card.")
        return

    st.subheader(f"Tailoring for: {job['title']} at {job['company']}")
    if not any(st.session_state.profile.get(k, "").strip() for k in ("education", "skills", "projects", "experience")):
        st.warning("Your profile is empty, so the prompt will be thin. Fill in **My Profile** first for better results.")

    st.markdown(
        """
**How this works (no AI key needed):**
1. Copy the prompt below.
2. Paste it into your free **ChatGPT**, **Gemini** or **Claude** chat.
3. **Read the result carefully** and fix anything that is not true for you.
4. Paste the final resume text into the draft box below, edit it, and download it as a PDF.
"""
    )
    prompt = build_prompt(st.session_state.profile, job)
    copy_button(prompt)
    st.code(prompt, language=None, wrap_lines=True)

    st.subheader("Your resume draft")
    st.text_area(
        "Paste the resume text here and edit freely",
        key="resume_text",
        height=450,
        placeholder="Paste the AI's resume text here…",
    )
    text = st.session_state.resume_text
    if text.strip():
        try:
            st.download_button(
                "⬇️ Download as PDF",
                data=make_pdf(text),
                file_name="resume.pdf",
                mime="application/pdf",
                type="primary",
            )
        except Exception:
            st.error("Sorry, the PDF could not be created. Try removing unusual symbols from the text.")
    else:
        st.caption("The PDF download button appears once there is text in the draft.")


def page_saved():
    st.header("📌 Saved jobs tracker")
    saved = st.session_state.saved_jobs
    if not saved:
        st.info("No saved jobs yet. Press **Save job** on a listing in the search page.")
        return

    cols = st.columns(3)
    for col, status in zip(cols, STATUSES):
        col.metric(status, sum(1 for v in saved.values() if v["status"] == status))

    for job_id, entry in list(saved.items()):
        job = entry["job"]
        with st.container(border=True):
            st.markdown(f"**{job['title']}** — {job['company']}")
            st.caption(
                f"📍 {job['location']}  ·  💰 {job['salary'] or 'Salary not provided'}"
                + (f"  ·  🗓️ Posted {job['posted']}" if job.get("posted") else "")
            )
            c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
            new_status = c1.selectbox(
                "Status", STATUSES, index=STATUSES.index(entry["status"]),
                key=f"status_{job_id}", label_visibility="collapsed",
            )
            if new_status != entry["status"]:
                entry["status"] = new_status
                persist()
                st.rerun()
            if job.get("url"):
                c2.link_button("Apply ↗", job["url"], use_container_width=True)
            c3.button("Tailor", key=f"st_tailor_{job_id}", on_click=start_tailor,
                      args=(job,), use_container_width=True)
            c4.button("Remove", key=f"rm_{job_id}", on_click=remove_job,
                      args=(job_id,), use_container_width=True)
    st.info(DISCLAIMER)


# -------------------------------------------------------------------- main --
init_state()

with st.sidebar:
    st.sidebar.image("rolecanvas-logo.png", width=90)
    st.title(" RoleCanvas")
    st.caption("Find jobs. Tailor your resume. Track your applications.")
    st.radio("Go to", PAGES, key="page")
    st.divider()
    st.caption("Job listings by [Adzuna](https://www.adzuna.com/)")
    st.caption("Fresher/experience labels are approximate, and salary or job details may be missing.")

page = st.session_state.page
if page == "Job Search":
    page_search()
elif page == "My Profile":
    page_profile()
elif page == "Resume Studio":
    page_resume()
else:
    page_saved()
