# Outreach Studio (AI Cold Email & B2B Outreach Copilot)

Outreach Studio helps teams and job seekers research opportunities, create personalized outreach, and track campaign outcomes.

## Core features

- Dual workspaces for B2B Agency and Job Aspirant workflows
- Google OTP email verification
- ChromaDB RAG knowledge base
- Four-node LangGraph multi-agent loop with a Critic quality gate
- Live Opportunities feed
- Gmail SMTP dispatch
- SQLite campaign tracking

## Tech stack

Python, Streamlit, LangGraph, Groq, ChromaDB, and SQLite.

## Setup and run

1. Create and activate a Python virtual environment.
2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Create a `.env` file in the project root with the required credentials:

   ```dotenv
   GROQ_API_KEY=your_groq_api_key
   SMTP_EMAIL=your_email_address
   SMTP_PASSWORD=your_smtp_app_password
   ```

   Set `GROQ_API_KEY`, `SMTP_EMAIL`, and `SMTP_PASSWORD` locally in `.env` or in Streamlit Cloud Secrets. Never commit real credentials.

4. Start the app:

   ```bash
   streamlit run app/main.py
   ```
