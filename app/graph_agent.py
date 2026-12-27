import os
import re
from typing import TypedDict, List, Dict, Any
from langchain_groq import ChatGroq
from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import JsonOutputParser
from langgraph.graph import StateGraph, END
from dotenv import load_dotenv
from utils import extract_contact_signals

load_dotenv()

class OutreachState(TypedDict):
    raw_text: str
    sender_name: str
    mode: str
    tone: str
    job: Dict[str, Any]
    matched_items: List[Dict[str, Any]]
    avg_similarity: float
    email_draft: str
    followup_draft: str
    quality_score: int
    critique_notes: str
    revision_count: int
    agent_trace: List[str]
    company_name: str
    company_domain: str
    extracted_emails: List[str]
    suggested_emails: List[str]
    source_url: str
    pre_extracted_emails: List[str]

class MultiAgentOutreachGraph:
    def __init__(self, portfolio):
        self.portfolio = portfolio
        self.user_hash = getattr(portfolio, "user_hash", "default")
        self.llm = ChatGroq(
            temperature=0,
            groq_api_key=os.getenv("GROQ_API_KEY"),
            model_name="openai/gpt-oss-120b"
        )
        self.graph = self._build_graph()

    def _extract_node(self, state: OutreachState) -> OutreachState:
        prompt = PromptTemplate.from_template(
            """
            ### SCRAPED JOB TEXT:
            {page_data}
            ### INSTRUCTION:
            Extract the primary job posting into a single valid JSON object with keys:
            `role`, `experience`, `skills` (list of strings), `description`,
            `company_name` (string, such as "Stripe" or "Unknown"), and
            `company_domain` (string such as "stripe.com" or "" when unknown).
            ### VALID JSON (NO PREAMBLE):
            """
        )
        chain = prompt | self.llm
        res = chain.invoke({"page_data": state["raw_text"]})
        parser = JsonOutputParser()
        parsed = parser.parse(res.content)
        if isinstance(parsed, list):
            parsed = parsed[0]

        company_name = str(parsed.get("company_name") or "Unknown").strip()
        if company_name.lower() in {"unknown", "n/a", "none"}:
            company_name = "Unknown"
        company_domain = str(parsed.get("company_domain") or "").strip()
        company_domain = re.sub(r"^https?://", "", company_domain, flags=re.IGNORECASE)
        company_domain = company_domain.split("/", 1)[0].split(":", 1)[0].lower()
        if company_domain.startswith("www."):
            company_domain = company_domain[4:]

        contact_signals = extract_contact_signals(
            state.get("raw_text", ""), source_url=state.get("source_url", "")
        )
        extracted_emails = []
        seen_emails = set()
        for email in state.get("pre_extracted_emails", []) + contact_signals["extracted_emails"]:
            if email.lower() not in seen_emails:
                seen_emails.add(email.lower())
                extracted_emails.append(email)

        email_domain = ""
        for email in extracted_emails:
            candidate_domain = email.rsplit("@", 1)[-1].lower()
            if candidate_domain not in {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com"}:
                email_domain = candidate_domain
                break
        company_domain = email_domain or contact_signals["inferred_domain"] or company_domain

        suggested_emails = []
        if company_domain:
            prefixes = (
                ["partnerships", "hello", "founders", "business"]
                if state["mode"] == "B2B Consulting / Agency"
                else ["talent", "careers", "hr", "recruiting"]
            )
            suggested_emails = [f"{prefix}@{company_domain}" for prefix in prefixes]
            suggested_emails.append(f"firstname.lastname@{company_domain}")

        trace = state.get("agent_trace", [])
        trace.append(
            f"Step 1 — Requirement Extraction: Identified role '{parsed.get('role', 'Unknown')}' " +
            f"and {len(parsed.get('skills', []))} key competencies."
        )
        return {
            **state,
            "job": parsed,
            "company_name": company_name,
            "company_domain": company_domain,
            "extracted_emails": extracted_emails,
            "suggested_emails": suggested_emails,
            "agent_trace": trace,
        }

    def _retrieve_node(self, state: OutreachState) -> OutreachState:
        self.portfolio.load_portfolio()
        skills = state["job"].get("skills", [])
        query_text = ", ".join(skills) if skills else state["job"].get("role", "")

        results = self.portfolio.collection.query(
            query_texts=[query_text],
            n_results=3,
            include=["documents", "metadatas", "distances"]
        )

        matched_items = []
        similarities = []
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]
        dists = results.get("distances", [[]])[0]

        for doc, meta, dist in zip(docs, metas, dists):
            # Convert L2/cosine distance to bounded percentage confidence
            sim_pct = max(0.0, min(100.0, round((1.0 - (dist / 2.0)) * 100.0, 1)))
            similarities.append(sim_pct)
            matched_items.append({
                "techstack": doc,
                "link": meta.get("links", "N/A"),
                "similarity_pct": sim_pct
            })

        avg_sim = round(sum(similarities) / len(similarities), 1) if similarities else 0.0
        trace = state.get("agent_trace", [])
        trace.append(
            f"Step 2 — Portfolio Matching: Retrieved {len(matched_items)} relevant profile highlights "
            f"(Average Relevance: {avg_sim}%)."
        )
        return {**state, "matched_items": matched_items, "avg_similarity": avg_sim, "agent_trace": trace}

    def _writer_node(self, state: OutreachState) -> OutreachState:
        rev = state.get("revision_count", 0)
        critique_instruction = ""
        if rev > 0 and state.get("critique_notes"):
            critique_instruction = f"\n### CRITIC FEEDBACK TO FIX IN THIS REVISION:\n{state['critique_notes']}\n"

        persona_desc = (
            f"You are {state['sender_name']}, applying directly for this role. Highlight hands-on projects strictly from the verified portfolio below."
            if state["mode"] == "Job Application"
            else f"You are {state['sender_name']}, a B2B engineering consultant pitching delivery capacity backed strictly by the verified portfolio below."
        )

        prompt = PromptTemplate.from_template(
            """
            ### JOB DETAILS:
            {job_description}
            ### VERIFIED PORTFOLIO EVIDENCE (DO NOT INVENT UNLISTED PROJECTS):
            {portfolio_items}
            ### INSTRUCTION:
            {persona}
            Tone: {tone}.
            {critique_instruction}
            Return a JSON object with exactly two keys:
            - `primary_email`: Compelling, concise cold email (<160 words) with Subject line, referencing specific verified portfolio links/projects.
            - `followup_email`: Brief Day-4 follow-up email (<80 words) adding value without repeating the first email.
            ### VALID JSON (NO PREAMBLE):
            """
        )
        chain = prompt | self.llm
        res = chain.invoke({
            "job_description": str(state["job"]),
            "portfolio_items": str(state["matched_items"]),
            "persona": persona_desc,
            "tone": state["tone"],
            "critique_instruction": critique_instruction
        })
        parsed = JsonOutputParser().parse(res.content)

        trace = state.get("agent_trace", [])
        label = "Initial Outreach Draft" if rev == 0 else f"Revised Outreach Draft (Pass {rev})"
        trace.append(
            f"Step 3 — Content Synthesis: Completed {label} "
            "(Primary Message + Follow-Up)."
        )
        return {
            **state,
            "email_draft": parsed.get("primary_email", ""),
            "followup_draft": parsed.get("followup_email", ""),
            "agent_trace": trace
        }

    def _critic_node(self, state: OutreachState) -> OutreachState:
        prompt = PromptTemplate.from_template(
            """
            ### VERIFIED PORTFOLIO:
            {portfolio_items}
            ### GENERATED EMAIL:
            {email_draft}
            ### INSTRUCTION:
            Audit the email against three criteria:
            1. Zero Hallucination: Does it ONLY claim skills/projects present in the Verified Portfolio?
            2. Personalization: Does it connect specific job requirements to concrete portfolio evidence?
            3. Conciseness & Impact: Is it crisp, non-generic, and free of spam clichés?

            Return valid JSON with:
            - `score`: integer 1 to 10
            - `critique`: 1-sentence actionable feedback
            ### VALID JSON (NO PREAMBLE):
            """
        )
        chain = prompt | self.llm
        res = chain.invoke({
            "portfolio_items": str(state["matched_items"]),
            "email_draft": state["email_draft"]
        })
        parsed = JsonOutputParser().parse(res.content)
        score = int(parsed.get("score", 8))
        critique = parsed.get("critique", "Looks solid.")
        rev = state.get("revision_count", 0) + 1

        trace = state.get("agent_trace", [])
        decision = "Approved for Dispatch" if (score >= 8 or rev >= 2) else "Flagged for Revision"
        trace.append(
            f"Step 4 — Quality Assurance Audit: Scored {score}/10 "
            f"({decision}) — {critique}"
        )

        return {
            **state,
            "quality_score": score,
            "critique_notes": critique,
            "revision_count": rev,
            "agent_trace": trace
        }

    def _should_retry(self, state: OutreachState) -> str:
        if state["quality_score"] < 8 and state["revision_count"] < 2:
            return "rewrite"
        return "end"

    def _build_graph(self):
        workflow = StateGraph(OutreachState)
        workflow.add_node("extract", self._extract_node)
        workflow.add_node("retrieve", self._retrieve_node)
        workflow.add_node("write", self._writer_node)
        workflow.add_node("critic", self._critic_node)

        workflow.set_entry_point("extract")
        workflow.add_edge("extract", "retrieve")
        workflow.add_edge("retrieve", "write")
        workflow.add_edge("write", "critic")
        workflow.add_conditional_edges(
            "critic",
            self._should_retry,
            {
                "rewrite": "write",
                "end": END
            }
        )
        return workflow.compile()

    def run(
        self,
        raw_text: str,
        sender_name: str,
        mode: str,
        tone: str,
        source_url: str = "",
        pre_extracted_emails: List[str] = None,
    ) -> OutreachState:
        initial_state: OutreachState = {
            "raw_text": raw_text,
            "sender_name": sender_name,
            "mode": mode,
            "tone": tone,
            "job": {},
            "matched_items": [],
            "avg_similarity": 0.0,
            "email_draft": "",
            "followup_draft": "",
            "quality_score": 0,
            "critique_notes": "",
            "revision_count": 0,
            "agent_trace": [],
            "company_name": "",
            "company_domain": "",
            "extracted_emails": [],
            "suggested_emails": [],
            "source_url": source_url,
            "pre_extracted_emails": pre_extracted_emails or [],
        }
        return self.graph.invoke(initial_state)
