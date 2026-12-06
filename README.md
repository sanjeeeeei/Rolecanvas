# RoleCanvas

RoleCanvas is a job search and resume preparation project built with Python and Streamlit. It helps job seekers find listings, save roles, track application status, and prepare a resume draft for a selected job.

## Features

- Search job listings by country, city, and keyword
- Filter by salary and job type
- Save jobs and track them as Saved, Applied, or Interview
- Prepare a resume prompt using profile details and a selected listing
- Edit the returned resume draft and download it as a PDF

The resume feature prepares a prompt for a free AI chat such as ChatGPT, Gemini, or Claude. The user reviews the AI response and edits it before downloading. It does not submit job applications.

## Built with

- Python
- Streamlit
- Adzuna job search API
- Requests
- FPDF2

## Run locally

1. Install Python.
2. Install the project packages:

   ```bash
   pip install -r requirements.txt
   ```

3. Create `.streamlit/secrets.toml` and add your own Adzuna credentials:

   ```toml
   ADZUNA_APP_ID = "your-app-id"
   ADZUNA_APP_KEY = "your-app-key"
   ```

4. Start the app:

   ```bash
   streamlit run app.py
   ```

Never publish your real API credentials or `secrets.toml` file.

## Data and listing notes

Job listing information is provided by Adzuna and may not include salary, experience level, or a full description. The fresher/entry-level label is approximate. Apply links open the original listing.

This is a portfolio demo. Use sample information in a public deployment; the app does not yet provide separate accounts and private storage for each visitor.

## Project status

Built as a one-day development project and tested locally.
