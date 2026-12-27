import os
from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import JsonOutputParser
from langchain_core.exceptions import OutputParserException

load_dotenv()

class Chain:
    def __init__(self):
        self.llm = ChatGroq(
            temperature=0.2,
            groq_api_key=os.getenv("GROQ_API_KEY"),
            model_name="openai/gpt-oss-120b"
        )

    def extract_jobs(self, cleaned_text):
        prompt_extract = PromptTemplate.from_template(
            """
            ### SCRAPED TEXT FROM WEBSITE:
            {page_data}
            ### INSTRUCTION:
            The scraped text is from the careers page of a website.
            Extract the job postings and return them in valid JSON format containing the 
            following keys: `role`, `experience`, `skills` (as a list of strings), and `description`.
            Only return the valid JSON with no extra text.
            ### VALID JSON (NO PREAMBLE):
            """
        )
        chain_extract = prompt_extract | self.llm
        res = chain_extract.invoke(input={"page_data": cleaned_text})
        try:
            json_parser = JsonOutputParser()
            res = json_parser.parse(res.content)
        except OutputParserException:
            raise OutputParserException("Context too big. Unable to parse jobs.")
        return res if isinstance(res, list) else [res]
    def extract_portfolio_from_resume(self, resume_text):
        prompt_resume = PromptTemplate.from_template(
            """
            ### RESUME TEXT:
            {resume_data}
            ### INSTRUCTION:
            Extract the candidate's projects, work experience, and technical skills from the resume above.
            Return a valid JSON list of objects where each object has exactly two keys:
            - `Techstack`: a concise string of technologies, tools, and project outcomes (e.g., "Python, LangChain, ChromaDB - Built RAG Cold Email Copilot")
            - `Links`: the GitHub/project URL if mentioned in the resume, otherwise "Resume Highlight"
            Only return valid JSON with no extra text.
            ### VALID JSON (NO PREAMBLE):
            """
        )
        chain_resume = prompt_resume | self.llm
        res = chain_resume.invoke({"resume_data": resume_text})
        try:
            json_parser = JsonOutputParser()
            parsed = json_parser.parse(res.content)
        except OutputParserException:
            raise OutputParserException("Unable to parse portfolio items from resume.")
        return parsed if isinstance(parsed, list) else [parsed]

    def write_mail(self, job, links, sender_name="Candidate", mode="Job Applicant", tone="Professional & Direct"):
        if mode == "Job Applicant":
            persona = f"You are {sender_name}, a skilled software engineer applying for the role above."
            goal = "Write a concise, high-impact cold email (under 160 words) to the hiring manager expressing interest in the role, highlighting alignment with their required tech stack, and referencing 1-2 relevant projects from the PORTFOLIO LINKS as proof of hands-on skills."
        else:
            persona = f"You are {sender_name}, a Business Development Executive at a specialized software engineering firm."
            goal = "Write a concise B2B outreach email (under 160 words) explaining how our engineering team can help accelerate their roadmap for this role, backed by 1-2 relevant case studies from the PORTFOLIO LINKS."

        prompt_email = PromptTemplate.from_template(
            """
            ### JOB DESCRIPTION:
            {job_description}
            
            ### PORTFOLIO LINKS:
            {link_list}
            
            ### INSTRUCTION:
            {persona}
            {goal}
            Tone: {tone}.
            Rules:
            - Start with a sharp subject line (`Subject: ...`).
            - Open with a specific reference to the role's technical requirements—avoid generic clichés.
            - Do not use square-bracket placeholders like [Company Name] or [Hiring Manager].
            - End with a clear, polite call to action.
            - No preamble before the Subject line.
            
            ### EMAIL:
            """
        )
        chain_email = prompt_email | self.llm
        res = chain_email.invoke({
            "job_description": str(job),
            "link_list": links,
            "persona": persona,
            "goal": goal,
            "tone": tone
        })
        return res.content