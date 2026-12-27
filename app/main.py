import html
import hashlib
import io
import json
import os
import re
import secrets
import time
from urllib.parse import quote

import pandas as pd
import requests
import streamlit as st
from langchain_community.document_loaders import WebBaseLoader
from pypdf import PdfReader
from langchain_core.output_parsers import JsonOutputParser

from chains import Chain
from database import (
    ensure_user_workspace,
    fetch_all_campaigns,
    get_user_hash,
    init_db,
    save_campaign,
    update_campaign_status,
    update_user_profile,
)
from graph_agent import MultiAgentOutreachGraph
from mailer import send_outreach_email, send_verification_otp
from portfolio import Portfolio
from utils import clean_text, extract_contact_signals


@st.cache_data(ttl=900)
def fetch_live_opportunities() -> list[dict]:
    headers = {"User-Agent": "OutreachStudio/1.0 (live opportunity browser)"}

    def clean_description(value: str) -> str:
        without_tags = re.sub(r"<[^>]+>", " ", str(value or ""))
        return re.sub(r"\s+", " ", html.unescape(without_tags)).strip()

    try:
        response = requests.get(
            "https://remotive.com/api/remote-jobs?limit=25",
            headers=headers,
            timeout=8,
        )
        response.raise_for_status()
        jobs = response.json().get("jobs", [])
        return [
            {
                "title": str(job.get("title") or "Untitled role"),
                "company_name": str(job.get("company_name") or "Company not listed"),
                "category": str(job.get("category") or "Remote opportunity"),
                "location": str(job.get("candidate_required_location") or "Remote"),
                "publication_date": str(job.get("publication_date") or "Recently posted"),
                "url": str(job.get("url") or ""),
                "clean_desc": clean_description(job.get("description", "")),
            }
            for job in jobs
            if job.get("url")
        ]
    except Exception:
        try:
            response = requests.get(
                "https://www.arbeitnow.com/api/job-board-api",
                headers=headers,
                timeout=8,
            )
            response.raise_for_status()
            jobs = response.json().get("data", [])
            return [
                {
                    "title": str(job.get("title") or "Untitled role"),
                    "company_name": str(job.get("company_name") or "Company not listed"),
                    "category": "Job opportunity",
                    "location": str(job.get("location") or "Location not listed"),
                    "publication_date": str(job.get("created_at") or "Recently posted"),
                    "url": str(job.get("url") or ""),
                    "clean_desc": clean_description(job.get("description", "")),
                }
                for job in jobs
                if job.get("url")
            ]
        except Exception:
            return []


def _load_opportunity_in_workspace(prefill: str):
    st.session_state["prefill_job_input"] = prefill
    st.session_state["sidebar_nav"] = "Outreach Workspace"


def inject_studio_css():
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@600;700&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap');
        :root {--studio-accent:#5B54B6; --studio-ink:#1E1B4B; --studio-muted:#64748B; --studio-line:#E9E5FF;}
        html, body, [class*="css"], [data-testid="stAppViewContainer"] {font-family:'Inter',sans-serif; color:#1E1B4B;}
        [data-testid="stAppViewContainer"] {background-color:#F4F6FF !important; background-image:radial-gradient(rgba(79,70,229,.28) 1.5px,transparent 1.5px),radial-gradient(rgba(147,51,234,.18) 1.5px,transparent 1.5px),radial-gradient(circle at 15% 15%,rgba(99,102,241,.20) 0%,transparent 45%),radial-gradient(circle at 85% 85%,rgba(236,72,153,.16) 0%,transparent 45%) !important; background-size:28px 28px,28px 28px,100% 100%,100% 100% !important; background-position:0 0,14px 14px,0 0,0 0 !important; background-attachment:fixed !important;}
        [data-testid="stMain"], .main, [data-testid="stAppViewBlockContainer"] {background:transparent !important;}
        [data-testid="stHeader"] {background:transparent !important;}
        h1,h2,h3,h4 {font-family:'Plus Jakarta Sans',sans-serif !important; color:#3B368C !important; font-weight:700 !important;}
        .stAppDeployButton,#MainMenu,footer {visibility:hidden;}
        .block-container {padding-top:3.25rem; padding-bottom:4rem; max-width:1180px;}
        .studio-eyebrow {color:#64748B; font-size:.72rem; letter-spacing:.08em; font-weight:600; text-transform:uppercase; margin-bottom:.7rem;}
        .studio-title {font-family:'Plus Jakarta Sans',sans-serif; font-size:2rem; line-height:1.2; font-weight:700; color:#3B368C; margin:0 0 .55rem;}
        .studio-subtitle {font-family:'Inter',sans-serif; color:#64748B; font-size:1rem; line-height:1.6; margin:0 0 1.6rem;}
        .section-heading {font-family:'Plus Jakarta Sans',sans-serif; color:#3B368C; font-size:1.25rem; font-weight:700; margin:.4rem 0 1rem;}
        .workspace-card,.opportunity-card,.auth-card,.info-card,[data-testid="stMetric"],[data-testid="stExpander"],div[data-testid="stVerticalBlockBorderWrapper"] {background:#F8FAFC !important; border:1px solid #E9E5FF !important; border-radius:18px !important; box-shadow:0 6px 20px rgba(78,74,158,.06) !important;}
        .workspace-card {height:100%; min-height:340px; padding:1.35rem; background:rgba(255,255,255,.92) !important; border-top:4px solid #0284C7 !important;}
        .workspace-card.featured {background:rgba(255,255,255,.92) !important; border-top:4px solid #4F46E5 !important;}
        .workspace-badge {display:inline-block; color:#5B54B6; background:#EEF2FF; border:1px solid #DDD6FE; border-radius:999px; padding:.35rem .7rem; font-size:.68rem; font-weight:700; letter-spacing:.08em; margin-bottom:1rem;}
        .workspace-card h2 {font:700 1.28rem 'Plus Jakarta Sans',sans-serif; margin:0 0 .7rem; color:#3B368C;}
        .workspace-card p {color:#475569; line-height:1.6; min-height:4.7rem; margin:0 0 .8rem;}
        .workspace-card ul {padding-left:1.15rem; color:#334155; line-height:1.85; margin-bottom:0;}
        .opportunity-card {padding:1.35rem; margin-bottom:.9rem; background:rgba(255,255,255,.92) !important; border-left:4px solid #4F46E5 !important;}
        .opportunity-card.tone-0 {border-left-color:#4F46E5 !important;}
        .opportunity-card.tone-1 {border-left-color:#7C3AED !important;}
        .opportunity-card.tone-2 {border-left-color:#0284C7 !important;}
        .opportunity-card.tone-3 {border-left-color:#DB2777 !important;}
        .opportunity-title {font:700 1.08rem 'Plus Jakarta Sans',sans-serif; color:#3B368C; margin-bottom:.2rem;}
        .opportunity-meta {font:.84rem 'Inter',sans-serif; color:#64748B;}
        .opportunity-tag {display:inline-block; background:#EEF2FF; color:#4338CA; border:1px solid #DDD6FE; border-radius:999px; padding:.22rem .55rem; margin-right:.35rem; font-size:.75rem;}
        .opportunity-summary {color:#475569; line-height:1.5; margin:.8rem 0 1rem;}
        .auth-card {max-width:480px; margin:1.5rem auto; padding:1.35rem; background:#F4F2FF !important;}
        .info-card {padding:1.35rem; margin:.5rem 0 1rem; background:#EEF2FF !important;}
        .skill-tag {display:inline-block; background:#EEF2FF; color:#5B54B6; border-radius:999px; padding:.3rem .65rem; margin:.18rem .25rem .18rem 0; font:.78rem 'JetBrains Mono',monospace;}
        .relevance-score {font:.78rem 'JetBrains Mono',monospace; color:#5B54B6;}
.workspace-pill {display:inline-block; background:rgba(255,255,255,.16); color:#FFFFFF; border:1px solid rgba(255,255,255,.28); border-radius:999px; padding:.28rem .58rem; font:.68rem 'Inter',sans-serif; font-weight:700; letter-spacing:.06em;}
.summary-badge {display:inline-block; background:#FFFFFF; border:1px solid #E9E5FF; border-radius:999px; padding:.45rem .7rem; color:#64748B; font: .75rem 'JetBrains Mono',monospace; white-space:nowrap;}
.suggestion-pill {font-size:.75rem !important; padding:.2rem .45rem !important;}
        [data-testid="stMetricLabel"],[data-testid="stMetricValue"] {font-family:'JetBrains Mono',monospace;}
        [data-testid="stProgressBar"] > div > div {background:#5B54B6;}
        div.stButton > button[kind="primary"],button[kind="primary"] {background:#5B54B6 !important; color:#FFFFFF !important; border:none !important; border-radius:12px !important; font-weight:600 !important; box-shadow:0 4px 14px rgba(91,84,182,.25) !important;}
        div.stButton > button[kind="primary"]:hover,button[kind="primary"]:hover {background:#4E4A9E !important; color:#FFFFFF !important;}
        div.stButton > button[kind="secondary"],button[kind="secondary"] {background:#F4F2FF !important; color:#3B368C !important; border:1px solid #DDD6FE !important; border-radius:12px !important; font-weight:500 !important;}
        div.stButton > button {border-radius:10px;}
        [data-testid="stTextInput"] input,[data-testid="stTextArea"] textarea,[data-testid="stSelectbox"] [data-baseweb="select"] > div {background:#FFFFFF !important; border:1px solid #DDD6FE !important; border-radius:12px !important; color:#1E1B4B !important;}
        [data-testid="stTextInput"] input:focus,[data-testid="stTextArea"] textarea:focus,[data-testid="stSelectbox"] [data-baseweb="select"] > div:focus-within {border-color:#5B54B6 !important; box-shadow:0 0 0 2px rgba(91,84,182,.16) !important;}
        [data-testid="stSidebar"],[data-testid="stSidebar"] > div:first-child {background:linear-gradient(180deg,#3730A3 0%,#4338CA 52%,#4F46E5 100%) !important; border-right:none !important;}
        [data-testid="stSidebar"] p,[data-testid="stSidebar"] span,[data-testid="stSidebar"] label,[data-testid="stSidebar"] a,[data-testid="stSidebar"] div {color:#FFFFFF !important;}
        [data-testid="stSidebar"] h1,[data-testid="stSidebar"] h2,[data-testid="stSidebar"] h3,[data-testid="stSidebar"] [data-testid="stCaptionContainer"],[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] {color:#FFFFFF !important;}
        [data-testid="stSidebar"] input,[data-testid="stSidebar"] [data-baseweb="select"] * {color:#1E1B4B !important;}
        [data-testid="stSidebar"] [data-testid="stRadio"] label {background:transparent !important; color:#C7D2FE !important; border-radius:0 10px 10px 0 !important; border-left:4px solid transparent; padding:.45rem 1rem .45rem .85rem !important; font-weight:500 !important;}
        [data-testid="stSidebar"] [data-testid="stRadio"] label:hover {color:#FFFFFF !important;}
        [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) {background:rgba(255,255,255,.14) !important; color:#FFFFFF !important; border-left:4px solid #FFFFFF !important; border-radius:0 10px 10px 0 !important; padding-left:.85rem !important; font-weight:600 !important;}
        [data-testid="stSidebar"] [data-testid="stSelectbox"] [data-baseweb="select"] {background:#FFFFFF !important;}
        [data-testid="stSidebar"] [data-testid="stExpander"] {background:rgba(255,255,255,.12) !important; border:1px solid rgba(255,255,255,.25) !important; border-radius:12px !important; color:#FFFFFF !important;}
        [data-testid="stSidebar"] [data-testid="stExpander"] summary,[data-testid="stSidebar"] [data-testid="stExpander"] summary span {background:rgba(255,255,255,.12) !important; color:#FFFFFF !important; border-radius:12px !important;}
        [data-testid="stSidebar"] .stButton > button {background:rgba(255,255,255,.16) !important; border:1px solid rgba(255,255,255,.35) !important; border-radius:10px !important; color:#FFFFFF !important;}
        [data-testid="stSidebar"] .stButton > button p {color:#FFFFFF !important; font-weight:600 !important;}
        [data-testid="stSidebar"] .stButton > button:hover {background:rgba(255,255,255,.28) !important; border-color:#FFFFFF !important;}
        [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] strong {color:#FFFFFF !important; font-family:'Plus Jakarta Sans',sans-serif; font-weight:700;}
        .sidebar-brand {font:700 1.1rem 'Plus Jakarta Sans',sans-serif; color:#FFFFFF; letter-spacing:.01em; margin:0 0 1.1rem .2rem;}
        .workspace-header {width:100%; box-sizing:border-box; background:linear-gradient(120deg,#4338CA 0%,#6D28D9 55%,#9333EA 100%); color:#FFFFFF; border-radius:16px; padding:1.05rem 1.5rem; margin-bottom:1.4rem; box-shadow:0 10px 25px rgba(99,102,241,.22); display:flex; justify-content:space-between; align-items:center; gap:1rem;}
        .workspace-header * {color:#FFFFFF;}
        .workspace-header-label {font:700 1.35rem 'Plus Jakarta Sans',sans-serif; color:#FFFFFF;}
        .workspace-header-subtitle {display:none;}
        .workspace-header-right {display:flex; justify-content:flex-end; align-items:center; gap:.55rem; flex-wrap:wrap;}
        .workspace-header-pill {border:1px solid rgba(255,255,255,.45); background:rgba(255,255,255,.16); border-radius:999px; padding:.45rem .75rem; font-size:.78rem; color:#FFFFFF !important; white-space:nowrap; backdrop-filter:blur(10px);}
        .workspace-header-user {font-size:.78rem; font-weight:600; color:#FFFFFF !important; text-transform:none;}
        [data-testid="stMain"] button[kind="primary"] {background:linear-gradient(135deg,#4F46E5 0%,#7C3AED 100%) !important; color:#FFFFFF !important; border:none !important; border-radius:12px !important; box-shadow:0 6px 16px rgba(79,70,229,.28) !important;}
        [data-testid="stMain"] button[kind="primary"] p {color:#FFFFFF !important;}
        [data-testid="stMain"] button[kind="secondary"] {background:#FFFFFF !important; color:#4338CA !important; border:1px solid #C7D2FE !important; border-radius:12px !important;}
        [data-testid="stTabs"] button[aria-selected="true"] {color:#4F46E5 !important;}
        [data-testid="stTabs"] [data-baseweb="tab-highlight"] {background:linear-gradient(90deg,#4F46E5,#9333EA) !important; height:3px !important;}
        div[data-testid="stExpander"] {border-radius:14px !important;}
        [data-testid="stTabs"] button {font-weight:500;}
        [data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"], [data-testid="stSidebar"] .stButton > button {background:rgba(15,23,42,.35) !important; border:1px solid rgba(255,255,255,.35) !important; color:#FFFFFF !important;}
        [data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"]:hover, [data-testid="stSidebar"] .stButton > button:hover {background:rgba(15,23,42,.55) !important; border-color:#FFFFFF !important;}
        [data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"] *, [data-testid="stSidebar"] .stButton > button * {color:#FFFFFF !important;}
        [data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] {background:rgba(15,23,42,.28) !important; border:1px dashed rgba(255,255,255,.45) !important; border-radius:12px !important;}
        [data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] * {color:#FFFFFF !important;}
        [data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] svg {fill:#FFFFFF !important; stroke:#FFFFFF !important;}
        [data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button {background:rgba(255,255,255,.18) !important; color:#FFFFFF !important; border:1px solid rgba(255,255,255,.4) !important;}
        [data-testid="stSidebar"] input[type="radio"] {accent-color:#FFFFFF !important;}
        [data-testid="stSidebar"] button {background-color:rgba(15,23,42,.45) !important; color:#FFFFFF !important; border:1px solid rgba(255,255,255,.38) !important; border-radius:10px !important;}
        [data-testid="stSidebar"] button:hover {background-color:rgba(15,23,42,.70) !important; border-color:#FFFFFF !important;}
        [data-testid="stSidebar"] button p, [data-testid="stSidebar"] button span {color:#FFFFFF !important; font-weight:600 !important;}
        [data-baseweb="tab-highlight"] {background-color:#4F46E5 !important;}
        [data-baseweb="tab"][aria-selected="true"] {color:#4F46E5 !important;}
        [data-testid="stSidebar"] .stButton > button, [data-testid="stSidebar"] button[kind="secondary"] {background:#FFFFFF !important; border:1px solid #E2E8F0 !important; border-radius:10px !important; color:#09090B !important;}
        [data-testid="stSidebar"] .stButton > button p, [data-testid="stSidebar"] .stButton > button span, [data-testid="stSidebar"] .stButton > button div {color:#09090B !important; font-weight:600 !important;}
        [data-testid="stSidebar"] .stButton > button:hover {background:#F1F5F9 !important; transform:translateY(-1px); box-shadow:0 4px 12px rgba(15,23,42,.18) !important;}
        [data-testid="stMain"] button[kind="primary"], [data-testid="stMain"] button[kind="secondary"], [data-testid="stMain"] .stButton > button {transition:transform .22s cubic-bezier(.16,1,.3,1),box-shadow .22s cubic-bezier(.16,1,.3,1),border-color .22s ease,background-color .22s ease !important;}
        [data-testid="stMain"] button {transition:transform .22s cubic-bezier(.16,1,.3,1),box-shadow .22s cubic-bezier(.16,1,.3,1),border-color .22s ease,background-color .22s ease !important;}
        [data-testid="stMain"] button:hover {transform:translateY(-1px); box-shadow:0 6px 16px rgba(79,70,229,.12);}
        [data-testid="stMain"] button[kind="primary"] {background:linear-gradient(135deg,#4F46E5 0%,#6D28D9 55%,#7C3AED 100%) !important; color:#FFFFFF !important; border:none !important; border-radius:12px !important; box-shadow:0 6px 18px rgba(79,70,229,.28) !important;}
        [data-testid="stMain"] button[kind="primary"]:hover {transform:translateY(-2px) scale(1.005) !important; box-shadow:0 12px 26px rgba(79,70,229,.38) !important; filter:brightness(1.06);}
        [data-testid="stMain"] button[kind="primary"]:active {transform:translateY(0) scale(.99) !important;}
        [data-testid="stMain"] button[kind="primary"] * {color:#FFFFFF !important;}
        [data-testid="stMain"] button[kind="secondary"] {background:rgba(255,255,255,.95) !important; color:#3730A3 !important; border:1px solid #C7D2FE !important; border-radius:12px !important;}
        [data-testid="stMain"] button[kind="secondary"]:hover {transform:translateY(-2px) !important; background:#EEF2FF !important; border-color:#6366F1 !important; color:#312E81 !important; box-shadow:0 8px 20px rgba(99,102,241,.14) !important;}
        [data-testid="stMain"] button[kind="secondary"] * {color:inherit !important;}
        [data-testid="stMain"] .workspace-card,[data-testid="stMain"] .opportunity-card,[data-testid="stMain"] .auth-card,[data-testid="stMain"] .info-card,[data-testid="stMain"] [data-testid="stMetric"],[data-testid="stMain"] [data-testid="stExpander"],[data-testid="stMain"] [data-testid="stDataFrame"],[data-testid="stMain"] div[data-testid="stVerticalBlockBorderWrapper"] {background:rgba(255,255,255,.92) !important; backdrop-filter:blur(12px); border:1px solid rgba(199,210,254,.85) !important; border-radius:16px !important; box-shadow:0 4px 16px rgba(30,27,75,.05) !important; transition:transform .22s cubic-bezier(.16,1,.3,1),box-shadow .22s cubic-bezier(.16,1,.3,1),border-color .22s ease,background-color .22s ease !important;}
        [data-testid="stMain"] .workspace-card:hover,[data-testid="stMain"] .opportunity-card:hover,[data-testid="stMain"] .auth-card:hover,[data-testid="stMain"] .info-card:hover,[data-testid="stMain"] [data-testid="stMetric"]:hover,[data-testid="stMain"] [data-testid="stExpander"]:hover,[data-testid="stMain"] [data-testid="stDataFrame"]:hover,[data-testid="stMain"] div[data-testid="stVerticalBlockBorderWrapper"]:hover {transform:translateY(-3px) !important; border-color:#818CF8 !important; box-shadow:0 14px 32px rgba(79,70,229,.14),0 0 0 1px rgba(129,140,248,.25) !important;}
        [data-testid="stMain"] .opportunity-card {border-left:4px solid #4F46E5 !important;}
        [data-testid="stMain"] .opportunity-card {border-left:4px solid #4F46E5 !important;}
        [data-testid="stMain"] .opportunity-card.tone-0 {border-left-color:#4F46E5 !important;}
        [data-testid="stMain"] .opportunity-card.tone-1 {border-left-color:#7C3AED !important;}
        [data-testid="stMain"] .opportunity-card.tone-2 {border-left-color:#0284C7 !important;}
        [data-testid="stMain"] .opportunity-card.tone-3 {border-left-color:#DB2777 !important;}
        [data-testid="stMain"] [data-testid="stRadio"] input {display:none;}
        [data-testid="stMain"] .st-key-workspace_subtab label {border:1px solid transparent; border-radius:999px !important; padding:.55rem .9rem !important; transition:transform .22s cubic-bezier(.16,1,.3,1),box-shadow .22s cubic-bezier(.16,1,.3,1),border-color .22s ease,background-color .22s ease !important;}
        [data-testid="stMain"] .st-key-workspace_subtab label:hover {background:rgba(99,102,241,.08) !important;}
        [data-testid="stMain"] .st-key-workspace_subtab label:has(input:checked) {color:#4F46E5 !important; background:#FFFFFF !important; border-color:#C7D2FE; box-shadow:0 4px 12px rgba(79,70,229,.12); font-weight:600;}
        [data-testid="stMain"] input,[data-testid="stMain"] textarea,[data-testid="stMain"] [data-testid="stSelectbox"] [data-baseweb="select"] > div {background:rgba(255,255,255,.94) !important; border-color:rgba(199,210,254,.85) !important; transition:transform .22s cubic-bezier(.16,1,.3,1),box-shadow .22s cubic-bezier(.16,1,.3,1),border-color .22s ease,background-color .22s ease !important;}
        [data-testid="stMain"] input:hover,[data-testid="stMain"] textarea:hover,[data-testid="stMain"] [data-testid="stSelectbox"] [data-baseweb="select"] > div:hover {border-color:#818CF8 !important; box-shadow:0 4px 14px rgba(99,102,241,.08) !important;}
        [data-testid="stMain"] [data-testid="stTextInput"]:focus-within,[data-testid="stMain"] [data-testid="stTextArea"]:focus-within,[data-testid="stMain"] [data-testid="stSelectbox"]:focus-within {border-color:#4F46E5 !important; box-shadow:0 0 0 3px rgba(79,70,229,.16) !important;}
        [data-testid="stMain"] [data-testid="stTabs"] button {transition:color .22s ease,background-color .22s ease,box-shadow .22s ease !important;}
        [data-testid="stMain"] [data-testid="stTabs"] button:hover {color:#4F46E5 !important; background:rgba(99,102,241,.06) !important;}
        [data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button {background:#FFFFFF !important; border:1px solid #E2E8F0 !important; color:#09090B !important;}
        [data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button *, [data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button svg {color:#09090B !important; fill:#09090B !important; font-weight:600 !important;}
        [data-testid="stMain"] [data-testid="stVerticalBlockBorderWrapper"],[data-testid="stMain"] [data-testid="stExpander"] {background:rgba(255,255,255,.94) !important; border:1px solid #C7D2FE !important; border-radius:18px !important; box-shadow:0 8px 24px rgba(30,27,75,.06) !important; transition:transform .22s ease,box-shadow .22s ease,border-color .22s ease !important;}
        [data-testid="stMain"] [data-testid="stVerticalBlockBorderWrapper"]:hover,[data-testid="stMain"] [data-testid="stExpander"]:hover {transform:translateY(-3px) !important; border-color:#4F46E5 !important; box-shadow:0 16px 36px rgba(79,70,229,.16) !important;}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _clear_otp_state():
    st.session_state["otp_pending_email"] = None
    st.session_state["otp_code"] = None
    st.session_state["otp_expires_at"] = 0.0
    st.session_state["otp_attempts"] = 0


def _render_workspace_selector():
    st.markdown(
        """
        <style>
        [data-testid="stAppViewContainer"] {background-color:#F4F6FF !important; background-image:radial-gradient(rgba(79,70,229,.28) 1.5px,transparent 1.5px),radial-gradient(rgba(147,51,234,.18) 1.5px,transparent 1.5px),radial-gradient(circle at 15% 15%,rgba(99,102,241,.20) 0%,transparent 45%),radial-gradient(circle at 85% 85%,rgba(236,72,153,.16) 0%,transparent 45%) !important; background-size:28px 28px,28px 28px,100% 100%,100% 100% !important; background-position:0 0,14px 14px,0 0,0 0 !important; background-attachment:fixed !important;}
        .entry-hero-badge {background:linear-gradient(90deg,#4F46E5,#9333EA,#EC4899); color:#FFFFFF; padding:.35rem .95rem; border-radius:999px; font-size:.75rem; font-weight:700; letter-spacing:.08em; display:inline-block; margin-bottom:.75rem;}
        .entry-hero-title {background:linear-gradient(120deg,#1E1B4B 0%,#4F46E5 52%,#9333EA 100%); -webkit-background-clip:text; background-clip:text; -webkit-text-fill-color:transparent; color:#4F46E5;}
        .entry-workspace-card {border-radius:20px !important; padding:1.35rem !important; transition:all .25s ease !important;}
        .entry-workspace-card:hover {transform:translateY(-4px);}
        .entry-workspace-card.enterprise {background:linear-gradient(180deg,rgba(255,255,255,.95) 0%,rgba(238,242,255,.92) 100%) !important; border:1px solid #C7D2FE !important; border-top:5px solid #4F46E5 !important; box-shadow:0 14px 34px rgba(79,70,229,.12) !important;}
        .entry-workspace-card.career {background:linear-gradient(180deg,rgba(255,255,255,.95) 0%,rgba(240,249,255,.92) 100%) !important; border:1px solid #BAE6FD !important; border-top:5px solid #0284C7 !important; box-shadow:0 14px 34px rgba(2,132,199,.12) !important;}
        .entry-workspace-card.enterprise .workspace-badge {color:#4338CA; background:#EEF2FF; border:1px solid #C7D2FE;}
        .entry-workspace-card.career .workspace-badge {color:#0369A1; background:#E0F2FE; border:1px solid #BAE6FD;}
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div style="text-align:center; max-width:760px; margin:0 auto 2rem;">'
        '<div class="entry-hero-badge">OUTREACH STUDIO</div>'
        '<div class="studio-title entry-hero-title">Choose your outreach workspace</div>'
        '<div class="studio-subtitle">Select how you want to use Outreach Studio. You will verify your Google email next to unlock your dedicated dashboard.</div></div>',
        unsafe_allow_html=True,
    )
    left, right = st.columns(2, gap="large")
    with left:
        st.markdown(
            '<div class="workspace-card entry-workspace-card enterprise featured"><span class="workspace-badge">PRIMARY ENTERPRISE MODE</span>'
            '<h2>B2B Agency or Company</h2>'
            '<p>Pitch engineering services, consulting capabilities, and proven case studies to prospective business clients.</p>'
            '<ul><li>Service &amp; case-study vector matching</li><li>Executive value pitch + Day-4 follow-up sequence</li>'
            '<li>B2B deal pipeline tracker (Lead Drafted to Closed Won)</li></ul></div>',
            unsafe_allow_html=True,
        )
        if st.button("Continue as B2B Agency / Company", type="primary", use_container_width=True, key="select_b2b"):
            st.session_state["selected_workspace"] = "b2b"
            st.rerun()
    with right:
        st.markdown(
            '<div class="workspace-card entry-workspace-card career"><span class="workspace-badge">CAREER OUTREACH MODE</span>'
            '<h2>Individual Job Aspirant</h2>'
            '<p>Apply directly to open roles with personalized notes grounded in your resume and technical projects.</p>'
            '<ul><li>Automatic PDF resume parsing &amp; skill matching</li><li>One-click Gmail dispatch with PDF resume attached</li>'
            '<li>Application status tracker (Drafted to Interview)</li></ul></div>',
            unsafe_allow_html=True,
        )
        if st.button("Continue as Job Aspirant", use_container_width=True, key="select_individual"):
            st.session_state["selected_workspace"] = "individual"
            st.rerun()


def _render_email_gate():
    if st.button("Change workspace", key="change_workspace"):
        st.session_state["selected_workspace"] = None
        _clear_otp_state()
        st.rerun()

    workspace = st.session_state["selected_workspace"]
    workspace_label = "B2B Agency or Company" if workspace == "b2b" else "Individual Job Aspirant"
    badge = "B2B AGENCY WORKSPACE" if workspace == "b2b" else "JOB ASPIRANT WORKSPACE"
    _, center, _ = st.columns([1.15, 1.7, 1.15])
    with center:
        with st.container(border=True):
            st.markdown(
                f'<div class="workspace-badge">{badge}</div>'
                '<div class="section-heading">Verify your Google email</div>'
                '<div class="studio-subtitle">Enter an authentic Gmail or Google Workspace address to receive a 6-digit access code.</div>',
                unsafe_allow_html=True,
            )

            pending_email = st.session_state["otp_pending_email"]
            if pending_email is None:
                email = st.text_input("Google email address", placeholder="you@gmail.com", key="otp_email_input")
                if st.button("Send verification code", type="primary", use_container_width=True, key="send_otp"):
                    email = email.strip()
                    valid_format = re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", email)
                    domain = email.rsplit("@", 1)[-1].lower() if "@" in email else ""
                    blocked_domains = {"test.com", "example.com", "fake.com", "mailinator.com", "tempmail.com", "yopmail.com"}
                    if not valid_format or domain in blocked_domains:
                        st.warning("Email not found or unreachable. Please check the spelling and enter a valid Gmail or Google Workspace address.")
                    else:
                        code = f"{secrets.randbelow(1000000):06d}"
                        try:
                            with st.spinner("Sending your access code..."):
                                send_verification_otp(email, code, workspace_label)
                            st.session_state["otp_pending_email"] = email
                            st.session_state["otp_code"] = code
                            st.session_state["otp_expires_at"] = time.time() + 300
                            st.session_state["otp_attempts"] = 0
                            st.rerun()
                        except Exception as exc:
                            st.session_state["otp_pending_email"] = None
                            st.warning(str(exc) or "Email not found. Please check the spelling and enter a valid Gmail address.")
            else:
                st.info(f"A 6-digit verification code was sent to {pending_email}.")
                entered_code = st.text_input("Enter 6-digit verification code", max_chars=6, key="otp_code_input")
                if st.session_state["otp_attempts"] >= 3:
                    st.error("This code is locked after three incorrect attempts. Use a different email to try again.")
                elif st.button("Verify & open workspace", type="primary", use_container_width=True, key="verify_otp"):
                    if time.time() > st.session_state["otp_expires_at"]:
                        _clear_otp_state()
                        st.error("This code has expired. Enter your email again to request a new one.")
                    elif entered_code == st.session_state["otp_code"]:
                        user_profile = ensure_user_workspace(
                            pending_email,
                            preferred_workspace=st.session_state["selected_workspace"],
                        )
                        st.session_state["authenticated_email"] = pending_email
                        st.session_state["user_profile"] = user_profile
                        _clear_otp_state()
                        st.rerun()
                    else:
                        st.session_state["otp_attempts"] += 1
                        remaining = max(0, 3 - st.session_state["otp_attempts"])
                        st.error("That code does not match. " + (f"{remaining} attempts remain." if remaining else "This code is now locked."))

                if st.button("Use a different email", key="different_email"):
                    _clear_otp_state()
                    st.rerun()


def create_streamlit_app(llm=None, portfolio=None, agent_graph=None, clean_text=clean_text):
    init_db()
    defaults = {
        "selected_workspace": None,
        "authenticated_email": None,
        "otp_pending_email": None,
        "otp_code": None,
        "otp_expires_at": 0.0,
        "otp_attempts": 0,
        "latest_result": None,
        "user_profile": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value

    inject_studio_css()

    if st.session_state["selected_workspace"] is None:
        _render_workspace_selector()
        return
    if st.session_state["authenticated_email"] is None:
        _render_email_gate()
        return

    authenticated_email = st.session_state["authenticated_email"]
    user_profile = st.session_state.get("user_profile") or ensure_user_workspace(
        authenticated_email,
        preferred_workspace=st.session_state["selected_workspace"],
    )
    st.session_state["user_profile"] = user_profile
    user_hash = get_user_hash(authenticated_email)
    llm, portfolio, agent_graph = load_user_resources(authenticated_email)

    workspace = st.session_state["selected_workspace"]
    is_b2b = workspace == "b2b"
    mode = "B2B Consulting / Agency" if is_b2b else "Job Application"
    use_agent = True
    portfolio.load_portfolio()
    portfolio_ready = portfolio.has_portfolio()
    resume_bytes = None
    resume_filename = None
    saved_resume_path = user_profile.get("resume_path")
    if saved_resume_path and os.path.exists(saved_resume_path):
        with open(saved_resume_path, "rb") as resume_file:
            resume_bytes = resume_file.read()
        resume_filename = os.path.basename(saved_resume_path)

    if is_b2b:
        default_name = user_profile.get("display_name") or "Shashank Consulting"
        voice_options = ["Executive & brief", "Direct & crisp", "Consultative & strategic"]
        uploaded_label = "Service Catalog & Case Studies (CSV/PDF)"
        uploader_help = "Upload a service catalog or case studies to ground your pitch in real evidence."
    else:
        default_name = user_profile.get("display_name") or "Shashank"
        voice_options = ["Direct & crisp", "Builder & energetic", "Executive & brief"]
        uploaded_label = "Your Resume (PDF) or Projects (CSV)"
        uploader_help = "Add a resume or projects file so your application reflects your real work."

    tone_map = {
        "Direct & crisp": "Professional & Direct",
        "Builder & energetic": "Enthusiastic & Builder-Focused",
        "Executive & brief": "Executive & Concise",
        "Consultative & strategic": "Consultative & strategic",
    }
    saved_tone = user_profile.get("voice_tone")
    saved_voice = next((label for label, value in tone_map.items() if value == saved_tone), voice_options[0])

    with st.sidebar:
        st.markdown('<div class="sidebar-brand">OUTREACH STUDIO</div>', unsafe_allow_html=True)
        st.markdown(
            f'<span class="workspace-pill">{"B2B AGENCY" if is_b2b else "JOB ASPIRANT"}</span>',
            unsafe_allow_html=True,
        )
        st.caption(authenticated_email)
        st.radio(
            "Navigation",
            ["Outreach Workspace", "Live Opportunities"],
            key="sidebar_nav",
        )
        status_label = f"Resume ready: {resume_filename}" if resume_filename and not is_b2b else ("Portfolio indexed" if portfolio_ready else "Portfolio not uploaded")
        status_indicator = st.empty()
        status_indicator.caption(status_label)
        if not portfolio_ready:
            st.warning("No resume or portfolio uploaded yet. Open 'Profile, resume & settings' below to upload your PDF or CSV before generating emails.")
        with st.expander("Profile & resume settings", expanded=not portfolio.has_portfolio()):
            sender_name = st.text_input(
                "Agency Name" if is_b2b else "Display Name",
                value=default_name,
                key=f"display_name_{user_hash}",
            )
            offering = st.selectbox(
                "Service Offering Focus",
                ["Custom Software & AI Delivery", "Dedicated Engineering Augmentation", "MVP & Product Development"],
                key=f"offering_{user_hash}",
            ) if is_b2b else ""
            voice = st.selectbox(
                "Voice tone", voice_options, index=voice_options.index(saved_voice),
                key=f"voice_{user_hash}_{workspace}",
            )
            tone = tone_map[voice]
            update_user_profile(
                authenticated_email,
                display_name=sender_name,
                preferred_workspace=workspace,
                voice_tone=tone,
            )
            user_profile.update({"display_name": sender_name, "preferred_workspace": workspace, "voice_tone": tone})
            st.session_state["user_profile"] = user_profile
            uploaded_file = st.file_uploader(
                uploaded_label, type=["csv", "pdf"], help=uploader_help,
                key=f"profile_upload_{workspace}",
            )
            if uploaded_file is not None:
                try:
                    upload_bytes = uploaded_file.getvalue()
                    upload_signature = hashlib.sha256(upload_bytes).hexdigest()
                    processed_signature_key = f"uploaded_profile_signature_{user_hash}"
                    if uploaded_file.name.lower().endswith(".csv"):
                        profile_df = pd.read_csv(io.BytesIO(upload_bytes))
                        if {"Techstack", "Links"}.issubset(profile_df.columns):
                            if st.session_state.get(processed_signature_key) != upload_signature:
                                portfolio.update_from_df(profile_df)
                                update_user_profile(authenticated_email, portfolio_csv_path=portfolio.file_path)
                                user_profile["portfolio_csv_path"] = portfolio.file_path
                                st.session_state[processed_signature_key] = upload_signature
                                st.success("Your indexed highlights are up to date.")
                                st.rerun()
                        else:
                            st.error("The CSV needs Techstack and Links columns.")
                    else:
                        resume_bytes = upload_bytes
                        resume_filename = uploaded_file.name
                        user_directory = f"app/resources/users/{user_hash}"
                        os.makedirs(user_directory, exist_ok=True)
                        stored_document_name = os.path.basename(uploaded_file.name)
                        if is_b2b:
                            stored_document_name = f"case_study_{stored_document_name}"
                        document_path = os.path.join(user_directory, stored_document_name)
                        with open(document_path, "wb") as resume_file:
                            resume_file.write(upload_bytes)
                        if not is_b2b:
                            update_user_profile(authenticated_email, resume_path=document_path)
                            user_profile["resume_path"] = document_path
                            st.session_state["user_profile"] = user_profile
                        if st.session_state.get(processed_signature_key) != upload_signature:
                            with st.spinner("Reading the PDF and refreshing your indexed highlights..."):
                                reader = PdfReader(io.BytesIO(upload_bytes))
                                pdf_text = "\n".join(page.extract_text() or "" for page in reader.pages)
                                items = llm.extract_portfolio_from_resume(pdf_text)
                                profile_df = pd.DataFrame(items)
                                if {"Techstack", "Links"}.issubset(profile_df.columns):
                                    portfolio.update_from_df(profile_df)
                                    update_user_profile(authenticated_email, portfolio_csv_path=portfolio.file_path)
                                    user_profile["portfolio_csv_path"] = portfolio.file_path
                                    st.session_state[processed_signature_key] = upload_signature
                                    st.success(f"Added {len(profile_df)} highlights to your profile index.")
                                    st.rerun()
                except Exception as exc:
                    st.error(f"We could not process that file: {exc}")
            portfolio_ready = portfolio.has_portfolio()
            status_label = f"Resume ready: {resume_filename}" if resume_filename and not is_b2b else ("Portfolio indexed" if portfolio_ready else "Portfolio not uploaded")
            status_indicator.caption(status_label)
            with st.expander("View indexed items", expanded=False):
                if not portfolio.has_portfolio():
                    st.info("No items indexed yet. Upload a PDF or CSV above to populate your profile.")
                else:
                    try:
                        st.dataframe(pd.read_csv(portfolio.file_path), use_container_width=True, hide_index=True)
                    except Exception:
                        st.info("Your indexed highlights are unavailable right now.")
        if st.button("Sign out", use_container_width=True, key="sign_out"):
            st.session_state["authenticated_email"] = None
            st.session_state["selected_workspace"] = None
            st.session_state["latest_result"] = None
            st.session_state["user_profile"] = None
            _clear_otp_state()
            st.rerun()

    page_title = "Live Opportunities" if st.session_state.get("sidebar_nav") == "Live Opportunities" else "Outreach Workspace"
    display_name = html.escape(str(user_profile.get("display_name") or default_name))
    identity_email = html.escape(authenticated_email)
    st.markdown(
        '<div class="workspace-header">'
        '<div><div class="workspace-header-label">' + page_title + '</div>'
        '<div class="workspace-header-subtitle">Outreach Studio — Grounded Multi-Agent Copilot</div></div>'
        '<div class="workspace-header-right">'
        '<span class="workspace-header-pill workspace-header-user">' + display_name + ' &bull; ' + identity_email + '</span>'
        '</div></div>',
        unsafe_allow_html=True,
    )

    if st.session_state.get("sidebar_nav", "Outreach Workspace") == "Live Opportunities":
        if is_b2b:
            live_eyebrow = "ACTIVE HIRING SIGNALS"
            live_heading = "Companies actively scaling teams"
            live_subtitle = "Identify organizations currently hiring technical talent and pitch your agency's delivery capacity."
        else:
            live_eyebrow = "LIVE JOB BOARD"
            live_heading = "Newly available roles"
            live_subtitle = "Browse fresh openings, open the official listing, or copy the link directly into your outreach workspace."
        st.markdown(
            f'<div class="studio-eyebrow">{live_eyebrow}</div>'
            f'<div class="studio-title">{live_heading}</div>'
            f'<div class="studio-subtitle">{live_subtitle}</div>',
            unsafe_allow_html=True,
        )
        filter_col, refresh_col = st.columns([2.5, 1])
        with filter_col:
            search_query = st.text_input(
                "Search by role, skill, or company",
                placeholder="e.g., Python, React, Full Stack, AI...",
                key="opportunity_search",
            ).strip().casefold()
        with refresh_col:
            st.write("")
            if st.button("Refresh feed", use_container_width=True, key="refresh_opportunities"):
                fetch_live_opportunities.clear()
                st.rerun()

        opportunities = fetch_live_opportunities()
        if search_query:
            opportunities = [
                job for job in opportunities
                if search_query in " ".join(str(job.get(field, "")) for field in (
                    "title", "company_name", "category", "location", "clean_desc",
                )).casefold()
            ]
        if not opportunities:
            st.info("No live opportunities are available right now. Refresh the feed or try another search.")
        else:
            for index, job in enumerate(opportunities[:12]):
                description = job.get("clean_desc", "")
                summary = description[:180].rstrip()
                if len(description) > 180:
                    summary += "..."
                title = html.escape(job.get("title", "Untitled role"))
                company_name = html.escape(job.get("company_name", "Company not listed"))
                location = html.escape(job.get("location", "Location not listed"))
                category = html.escape(job.get("category", "Opportunity"))
                posted = html.escape(job.get("publication_date", "Recently posted")[:10])
                summary = html.escape(summary or "Open the listing for full role requirements.")
                st.markdown(
                    f'<div class="opportunity-card tone-{index % 4}">'
                    f'<div class="opportunity-title">{title}</div>'
                    f'<div class="opportunity-meta">{company_name} &nbsp; '
                    f'<span class="opportunity-tag">{location}</span>'
                    f'<span class="opportunity-tag">{category}</span> · {posted}</div>'
                    f'<div class="opportunity-summary">{summary}</div></div>',
                    unsafe_allow_html=True,
                )
                visit_col, url_col, use_col = st.columns([1.2, 2.2, 1.3])
                with visit_col:
                    st.link_button("Visit job page", job["url"], width="stretch")
                with url_col:
                    st.code(job["url"], language=None)
                with use_col:
                    prefill = (
                        f"{job['url']}\n\nRole: {job['title']} at {job['company_name']}\n"
                        f"{job.get('clean_desc', '')[:1500]}"
                    )
                    job_key = hashlib.sha256(job["url"].encode("utf-8")).hexdigest()[:12]
                    st.button(
                        "Use in outreach",
                        type="primary",
                        width="stretch",
                        key=f"use_opportunity_{job_key}_{index}",
                        on_click=_load_opportunity_in_workspace,
                        args=(prefill,),
                    )
        return

    if is_b2b:
        eyebrow = "B2B AGENCY & CONSULTING STUDIO"
        masthead = "Win business clients with proof-backed outreach."
        target_heading = "1. Target prospect or opportunity"
        input_tabs = ["Prospect / RFP URL", "Client brief or requirement"]
        link_button, text_button = "Fetch & draft pitch", "Generate B2B pitch"
        email_tabs = ["Day 1 — Executive Pitch", "Day 4 — Case Study Follow-Up"]
        statuses = ["Lead Drafted", "Pitched", "Discovery Call", "Proposal Sent", "Closed Won"]
    else:
        eyebrow = "JOB ASPIRANT STUDIO"
        masthead = "Land interviews with tailored, project-backed notes."
        target_heading = "1. Target role"
        input_tabs = ["Job posting URL", "Job description"]
        link_button, text_button = "Fetch & draft application", "Generate application"
        email_tabs = ["Day 1 — Application Note", "Day 4 — Hiring Manager Follow-Up"]
        statuses = ["Drafted", "Applied", "Replied", "Interview"]

    st.markdown(
        f'<div class="studio-eyebrow">{eyebrow}</div>'
        f'<div class="studio-title">{masthead}</div>'
        f'<div class="studio-subtitle">A focused workspace for {"your next client conversation" if is_b2b else "your next role"}, built around verified work and thoughtful follow-through.</div>',
        unsafe_allow_html=True,
    )
    workspace_view = st.radio(
        "Workspace View", ["Write & Send", "Sent & Saved"], horizontal=True,
        label_visibility="collapsed", key="workspace_subtab",
    )

    if workspace_view == "Write & Send":
        with st.container(border=True):
            st.markdown(f'<div class="section-heading">{target_heading}</div>', unsafe_allow_html=True)
            target_input_key = f"target_input_{workspace}"
            prefill_job_input = st.session_state.pop("prefill_job_input", None)
            if prefill_job_input is not None:
                st.session_state[target_input_key] = prefill_job_input
            target_input = st.text_area(
                "Paste job/prospect URL or description text",
                placeholder="https://company.com/careers/role — or paste the full description here...",
                height=145,
                value=st.session_state.get(target_input_key, ""),
                key=target_input_key,
            )
            raw_content = ""
            source_url = ""
            contact_signals = {"extracted_emails": [], "inferred_domain": ""}
            trigger_run = False
            input_time = 0.0
            if st.button("Generate draft", type="primary", key=f"generate_draft_{workspace}", use_container_width=True):
                if not portfolio.has_portfolio():
                    st.warning("Please upload your resume (PDF) or service portfolio (CSV) in the left sidebar first so your email is backed by your real experience.")
                    st.stop()
                input_text = target_input.strip()
                if not input_text:
                    st.warning("Paste a job or prospect URL, or add the description text.")
                elif input_text.startswith(("http://", "https://")):
                    try:
                        started = time.time()
                        with st.spinner("Reading the opportunity..."):
                            loader = WebBaseLoader([input_text])
                            raw_html = loader.load().pop().page_content
                            source_url = input_text
                            contact_signals = extract_contact_signals(raw_html, source_url=input_text)
                            raw_content = clean_text(raw_html)
                        input_time = round(time.time() - started, 2)
                        if len(raw_content) < 50:
                            st.warning("There was not enough text on that page. Paste the details instead.")
                        else:
                            trigger_run = True
                    except Exception as exc:
                        st.error(f"We could not read that page. Paste the details instead. Details: {exc}")
                else:
                    started = time.time()
                    contact_signals = extract_contact_signals(input_text, source_url="")
                    raw_content = clean_text(input_text)
                    input_time = round(time.time() - started, 2)
                    trigger_run = True
    
        if trigger_run and raw_content:
            try:
                started = time.time()
                if use_agent:
                    with st.spinner("Matching your experience and reviewing the draft..."):
                        outreach_sender = f"{sender_name}, focused on {offering}" if is_b2b else sender_name
                        state = agent_graph.run(
                            raw_text=raw_content,
                            sender_name=outreach_sender,
                            mode=mode,
                            tone=tone,
                            source_url=source_url,
                            pre_extracted_emails=contact_signals["extracted_emails"],
                        )
                    job = state.get("job", {})
                    matched_items = state.get("matched_items", [])
                    avg_sim = state.get("avg_similarity", 0.0)
                    quality_score = state.get("quality_score", 8)
                    email_draft = state.get("email_draft", "")
                    followup_draft = state.get("followup_draft", "")
                    trace = state.get("agent_trace", [])
                    company_name = state.get("company_name", "Unknown")
                    company_domain = state.get("company_domain", "")
                    extracted_emails = state.get("extracted_emails", contact_signals["extracted_emails"])
                    suggested_emails = state.get("suggested_emails", [])
                    save_campaign(
                        user_email=authenticated_email,
                        role=job.get("role", "Unknown Opportunity"), mode=mode, tone=tone,
                        engine="LangGraph Multi-Agent", skills=job.get("skills", []),
                        matched_projects=matched_items, similarity_score=avg_sim,
                        quality_score=quality_score, critique_notes=state.get("critique_notes", ""),
                        email_draft=email_draft, followup_draft=followup_draft,
                    )
                else:
                    with st.spinner("Finding the key requirements..."):
                        portfolio.load_portfolio()
                        jobs = llm.extract_jobs(raw_content)
                    job = jobs[0]
                    company_metadata = {}
                    try:
                        company_prompt = (
                            "From this job posting or client brief, identify the target organization. "
                            "Return JSON with company_name (or Unknown) and company_domain (or empty string).\n\n"
                            f"TEXT:\n{raw_content}"
                        )
                        company_response = agent_graph.llm.invoke(company_prompt)
                        company_metadata = JsonOutputParser().parse(company_response.content)
                    except Exception:
                        company_metadata = {}
                    company_name = str(job.get("company_name") or company_metadata.get("company_name") or "Unknown").strip()
                    if company_name.lower() in {"unknown", "n/a", "none"}:
                        company_name = "Unknown"
                    company_domain = contact_signals["inferred_domain"]
                    if not company_domain:
                        company_domain = str(job.get("company_domain") or company_metadata.get("company_domain") or "").strip()
                        company_domain = re.sub(r"^https?://", "", company_domain, flags=re.IGNORECASE)
                        company_domain = company_domain.split("/", 1)[0].split(":", 1)[0].lower()
                        if company_domain.startswith("www."):
                            company_domain = company_domain[4:]
                    if company_name == "Unknown" and company_domain:
                        company_name = company_domain.split(".")[0].replace("-", " ").title()
                    extracted_emails = contact_signals["extracted_emails"]
                    prefixes = (
                        ["partnerships", "hello", "founders", "business"]
                        if is_b2b else ["talent", "careers", "hr", "recruiting"]
                    )
                    suggested_emails = (
                        [f"{prefix}@{company_domain}" for prefix in prefixes]
                        + [f"firstname.lastname@{company_domain}"]
                        if company_domain else []
                    )
                    skills = job.get("skills", [])
                    rag_started = time.time()
                    links = portfolio.query_links(skills)
                    rag_time = round(time.time() - rag_started, 3)
                    classic_mode = "Job Applicant" if mode == "Job Application" else mode
                    outreach_sender = f"{sender_name}, focused on {offering}" if is_b2b else sender_name
                    with st.spinner("Writing your tailored message..."):
                        email_draft = llm.write_mail(job, links, sender_name=outreach_sender, mode=classic_mode, tone=tone)
                    matched_items = []
                    avg_sim = 0.0
                    quality_score = 8
                    followup_draft = ""
                    trace = []
                    save_campaign(
                        user_email=authenticated_email,
                        role=job.get("role", "Unknown Opportunity"), mode=mode, tone=tone,
                        engine="Classic Fast Chain", skills=skills, matched_projects=links,
                        similarity_score=0.0, quality_score=8,
                        critique_notes="Generated via Classic Fast Chain", email_draft=email_draft,
                    )
                elapsed = round(time.time() - started, 2)
                campaigns = [c for c in fetch_all_campaigns(authenticated_email) if c["mode"] == mode]
                if is_b2b and campaigns and campaigns[0]["status"] == "Drafted":
                    update_campaign_status(authenticated_email, campaigns[0]["id"], "Lead Drafted")
                st.session_state["latest_result"] = {
                    "type": "langgraph" if use_agent else "classic",
                    "campaign_id": campaigns[0]["id"] if campaigns else None,
                    "job": job, "matched_items": matched_items,
                    "links": [] if use_agent else links,
                    "avg_sim": avg_sim, "quality_score": quality_score,
                    "total_time": elapsed, "trace": trace,
                    "email_draft": email_draft, "followup_draft": followup_draft,
                    "company_name": company_name,
                    "company_domain": company_domain,
                    "extracted_emails": extracted_emails,
                    "suggested_emails": suggested_emails,
                }
                st.session_state[f"recipient_{workspace}"] = extracted_emails[0] if extracted_emails else ""
            except Exception as exc:
                st.error(f"We could not create the draft: {exc}")

        result = st.session_state.get("latest_result")
        if result:
            st.divider()
            job = result["job"]
            target_role = html.escape(str(job.get("role", "Opportunity")))
            company = html.escape(str(result.get("company_name") or ""))
            title_text = f"{target_role} · {company}" if company and company.lower() != "unknown" else target_role
            title_col, badge_col = st.columns([4, 1])
            with title_col:
                st.markdown(f'<div class="section-heading">{title_text}</div>', unsafe_allow_html=True)
            with badge_col:
                st.markdown(
                    f'<div style="text-align:right"><span class="summary-badge">Quality {result["quality_score"]}/10 · {result["avg_sim"]}% match</span></div>',
                    unsafe_allow_html=True,
                )

            with st.expander("Inspect match evidence & quality audit", expanded=False):
                a, b, c, d = st.columns(4)
                a.metric("Quality check", f"{result['quality_score']} / 10")
                b.metric("Profile match", f"{result['avg_sim']}%")
                evidence_count = len(result.get("matched_items", [])) or len(result.get("links", []))
                c.metric("Evidence used", evidence_count)
                d.metric("Turnaround", f"{result['total_time']} sec")
                skills = job.get("skills", []) or []
                if skills:
                    st.markdown("**Extracted skills**")
                    st.markdown("".join(f'<span class="skill-tag">{html.escape(str(skill))}</span>' for skill in skills), unsafe_allow_html=True)
                st.markdown("**Matched portfolio**")
                if result["type"] == "langgraph":
                    for item in result.get("matched_items", []):
                        st.markdown(html.escape(str(item.get("techstack", "Profile highlight"))))
                        relevance = float(item.get("similarity_pct", 0))
                        st.progress(max(0, min(100, int(relevance))))
                        st.markdown(
                            f'<span class="relevance-score">{relevance}% match</span> · '
                            f'{html.escape(str(item.get("link", "No link provided")))}',
                            unsafe_allow_html=True,
                        )
                else:
                    for item in result.get("links", []):
                        st.markdown(f"- {item}")
                st.markdown("**Agent execution log**")
                if result.get("trace"):
                    for line in result["trace"]:
                        st.markdown(line)
                else:
                    st.caption("The Fast single-pass pipeline does not produce an agent review log.")

            email_editor_key = f"primary_{workspace}_{result.get('campaign_id')}"
            followup_editor_key = f"followup_{workspace}_{result.get('campaign_id')}"
            if email_editor_key not in st.session_state:
                st.session_state[email_editor_key] = result["email_draft"]
            if followup_editor_key not in st.session_state:
                st.session_state[followup_editor_key] = result.get("followup_draft", "")
            edited_email = st.text_area(
                "Edit your email", height=390, key=email_editor_key,
            )
            edited_followup = st.text_area(
                "Edit your follow-up", height=340, key=followup_editor_key,
            )

            recipient_key = f"recipient_{workspace}"
            found_emails = result.get("extracted_emails", [])
            suggested_emails = result.get("suggested_emails", [])
            role_suggestions = [email for email in suggested_emails if not email.startswith("firstname.lastname@")] if not found_emails else []
            if found_emails:
                st.caption(f"Found contact email on page: {found_emails[0]}")
            elif role_suggestions:
                st.caption("Suggested: " + " · ".join(role_suggestions))
                pattern_hint = next((email for email in suggested_emails if email.startswith("firstname.lastname@")), "")
                company_name = result.get("company_name") or "Unknown company"
                search_subject = quote(company_name if company_name != "Unknown" else result.get("company_domain", "company"), safe="")
                search_terms = f"{search_subject}%20founder%20OR%20engineering" if is_b2b else f"{search_subject}%20recruiter"
                linkedin_url = f"https://www.linkedin.com/search/results/people/?keywords={search_terms}"
                if pattern_hint:
                    st.caption(f"Common address pattern: {pattern_hint} · [Search decision-makers on LinkedIn]({linkedin_url})")
                buttons = st.columns(len(role_suggestions))
                for index, email_option in enumerate(role_suggestions):
                    if buttons[index].button(
                        f"Use {email_option.split('@')[0]}",
                        key=f"quick_fill_{workspace}_{index}",
                        help=email_option,
                    ):
                        st.session_state[recipient_key] = email_option
                        st.rerun()

            more_subject = ""
            proposal_link = ""
            with st.expander("More options", expanded=False):
                more_subject = st.text_input("Subject line override", key=f"subject_{workspace}")
                if is_b2b:
                    proposal_link = st.text_input("Proposal or Deck Link", key="proposal_link")
                st.download_button(
                    "Download .txt",
                    data=f"DAY 1\n\n{edited_email}\n\nDAY 4\n\n{edited_followup}",
                    file_name="outreach_draft.txt",
                    mime="text/plain",
                    use_container_width=True,
                )

            send_col, button_col = st.columns([3, 1])
            with send_col:
                recipient = st.text_input("Recipient email", key=recipient_key)
            with button_col:
                st.write("")
                send_clicked = st.button("Send email", type="primary", use_container_width=True, key=f"send_{workspace}")
            attach_key = f"attach_resume_{workspace}"
            if resume_bytes:
                st.checkbox(
                    f"Attach PDF resume ({resume_filename})",
                    value=bool(st.session_state.get(attach_key, True)),
                    key=attach_key,
                )
            else:
                st.session_state[attach_key] = False

            if send_clicked:
                try:
                    body_to_send = edited_email
                    if is_b2b and proposal_link.strip():
                        body_to_send += f"\n\nProposal or deck: {proposal_link.strip()}"
                    with st.spinner("Sending your email..."):
                        send_outreach_email(
                            recipient_email=recipient,
                            raw_email_text=body_to_send,
                            custom_subject=more_subject,
                            attachment_bytes=resume_bytes if st.session_state.get(attach_key, False) else None,
                            attachment_name=resume_filename if st.session_state.get(attach_key, False) else None,
                        )
                    if result.get("campaign_id"):
                        update_campaign_status(authenticated_email, result["campaign_id"], "Pitched" if is_b2b else "Applied")
                    st.success(f"Email sent to {recipient}.")
                except Exception as exc:
                    st.error(f"Email could not be sent: {exc}")
    if workspace_view == "Sent & Saved":
        st.markdown("### Sent & Saved")
        campaigns = [c for c in fetch_all_campaigns(authenticated_email) if c["mode"] == mode]
        if not campaigns:
            st.info("Saved outreach for this workspace will appear here.")
        else:
            history_df = pd.DataFrame([
                {"ID": c["id"], "Created": c["timestamp"], "Target": c["role"], "Voice": c["tone"],
                 "Pipeline": c["engine"], "Profile match": c["similarity_score"],
                 "Quality": f"{c['quality_score']}/10", "Status": c["status"]}
                for c in campaigns
            ])
            st.dataframe(history_df, use_container_width=True, hide_index=True)
            col_record, col_status, col_update = st.columns([2.2, 1.5, 0.9])
            with col_record:
                selected_id = st.selectbox(
                    "Select record", options=[c["id"] for c in campaigns],
                    format_func=lambda record_id: next(f"{c['role']} · {c['timestamp']}" for c in campaigns if c["id"] == record_id),
                )
            selected = next(c for c in campaigns if c["id"] == selected_id)
            with col_status:
                current = selected["status"] if selected["status"] in statuses else statuses[0]
                new_status = st.selectbox("Status", statuses, index=statuses.index(current))
            with col_update:
                st.write("")
                update_clicked = st.button("Update", key=f"update_campaign_{selected_id}", use_container_width=True)
            if update_clicked:
                update_campaign_status(authenticated_email, selected_id, new_status)
                st.success("Pipeline stage updated.")
                st.rerun()
            with st.expander("View saved email text", expanded=False):
                st.markdown("#### Reviewer note")
                st.markdown(f'<div class="info-card">{html.escape(str(selected["critique_notes"]))}</div>', unsafe_allow_html=True)
                st.text_area("Day 1 draft", value=selected["email_draft"], height=220, key=f"history_{workspace}_{selected_id}")
                if selected.get("followup_draft"):
                    st.text_area("Day 4 follow-up", value=selected["followup_draft"], height=150, key=f"history_followup_{workspace}_{selected_id}")
@st.cache_resource
def _load_user_resources_by_hash(user_hash: str):
    chain = Chain()
    portfolio = Portfolio(user_hash=user_hash)
    agent_graph = MultiAgentOutreachGraph(portfolio)
    return chain, portfolio, agent_graph


def load_user_resources(user_email: str):
    user_hash = get_user_hash(user_email)
    return _load_user_resources_by_hash(user_hash)


if __name__ == "__main__":
    st.set_page_config(layout="wide", page_title="Outreach Studio")
    create_streamlit_app()

