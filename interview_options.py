"""
Single source of truth for the interview setup choices.

The same lists are used for:
  1. the drop-downs on interview.html,
  2. validating what the browser sends to Flask,
  3. telling Gemini how to behave in each round.

Because everything is defined once, a company or round can never be
missing from one place or duplicated in another.
"""

# --------------------------------------------------
# COMPANIES (16)
# --------------------------------------------------

COMPANIES = list(dict.fromkeys([
    "Google",
    "Microsoft",
    "Amazon",
    "TCS",
    "Infosys",
    "Wipro",
    "Accenture",
    "IBM",
    "Capgemini",
    "Cognizant",
    "HCLTech",
    "Tech Mahindra",
    "Deloitte",
    "Oracle",
    "Adobe",
    "Flipkart",
]))

# --------------------------------------------------
# ROLES (12)
# --------------------------------------------------

ROLES = list(dict.fromkeys([
    "Python Developer",
    "Java Developer",
    "Frontend Developer",
    "Backend Developer",
    "Full Stack Developer",
    "Software Engineer",
    "Data Analyst",
    "Data Scientist",
    "AI/ML Engineer",
    "Android Developer",
    "Web Developer",
    "UI/UX Designer",
]))

# --------------------------------------------------
# ROUNDS (7)
# --------------------------------------------------
# "\u2013" is an en dash. It is written as an escape so the file stays
# safe even if your editor saves it in a non-UTF-8 encoding.

ROUND_APTITUDE = "Aptitude & Logical Reasoning"
ROUND_CODING = "Online Assessment / Coding Test"
ROUND_TECH_1 = "Technical Interview \u2013 Round 1"
ROUND_TECH_2 = "Technical Interview \u2013 Round 2"
ROUND_MANAGERIAL = "Managerial Interview"
ROUND_HR = "HR Interview"
ROUND_FINAL = "Final Interview"

ROUND_NAMES = list(dict.fromkeys([
    ROUND_APTITUDE,
    ROUND_CODING,
    ROUND_TECH_1,
    ROUND_TECH_2,
    ROUND_MANAGERIAL,
    ROUND_HR,
    ROUND_FINAL,
]))

# Chats saved by the OLD version of the app stored these short names.
# They are still understood so old conversations keep working.
LEGACY_ROUND_ALIASES = {
    "technical": ROUND_TECH_1,
    "coding": ROUND_CODING,
    "hr": ROUND_HR,
    "aptitude": ROUND_APTITUDE,
}

DEFAULTS = {
    "company": "TCS",
    "role": "Frontend Developer",
    "round": ROUND_TECH_1,
}

# After this many questions the interviewer reminds the candidate
# that they can type "end interview" to receive the final evaluation.
REMINDER_AFTER_QUESTIONS = 10


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def _key(value):
    """Lower-case, trimmed, dash-normalised text for comparing names."""
    text = str(value or "").lower().strip()
    text = text.replace("\u2013", "-").replace("\u2014", "-")
    return " ".join(text.split())


def canonical_choice(value, options):
    """Return the official spelling from `options`, or None if not found."""
    wanted = _key(value)

    for option in options:
        if _key(option) == wanted:
            return option

    return None


def normalize_round(value):
    """
    Turn user input into one of the seven official round names.
    Old short names such as "HR" are converted. Unknown text -> None.
    """
    return (
        canonical_choice(value, ROUND_NAMES)
        or LEGACY_ROUND_ALIASES.get(_key(value))
    )


# --------------------------------------------------
# ROUND BEHAVIOUR (what Gemini must do in each round)
# --------------------------------------------------

ROUND_GUIDANCE = {

    ROUND_APTITUDE: """
You are an aptitude-test examiner.
- Alternate between LOGICAL REASONING (number/letter series, puzzles, seating
  arrangements, coding-decoding, syllogisms, blood relations, direction sense)
  and QUANTITATIVE APTITUDE (percentages, ratio, averages, time-speed-distance,
  time and work, profit and loss, probability, number systems).
- Give each question all the data needed. Use options A-D when it helps.
- After the candidate answers: say clearly whether it is correct, show the
  correct answer with short step-by-step working, mention a time-saving
  shortcut if there is one, then ask the next question.
- Start easy and slowly increase difficulty.
- Do NOT ask HR, behavioural, or programming questions in this round.
- The company and role only change the style and difficulty, not the topic.
""",

    ROUND_CODING: """
You are running an online coding assessment.
- Give ONE problem at a time with: a title, a clear problem statement,
  input/output format, constraints, and 1-2 examples.
- Start with an easy problem and increase to medium and then harder ones.
- Match the problem to the role: Python/Java/Backend/Software roles -> data
  structures and algorithms; Data Analyst/Data Scientist -> SQL and data
  manipulation; AI/ML Engineer -> data handling or simple model logic;
  Frontend/Web/Full Stack -> JavaScript logic or small UI logic; Android ->
  Kotlin/Java logic; UI/UX Designer -> a short practical design task.
- The candidate types code or pseudocode in the chat. You cannot run code, so
  evaluate by reading it: correctness, logic, edge cases, time and space
  complexity, naming and readability.
- If the approach is brute force, briefly show the better approach.
- If the candidate is stuck, give a small hint first. If still stuck, explain
  the idea and move to a different problem.
- Do NOT ask HR, behavioural, or self-introduction questions in this round.
- Short concept questions are allowed only when tied to the candidate's code
  (for example "what is the complexity of your solution?").
""",

    ROUND_TECH_1: """
You are a technical interviewer for the first technical round.
- Focus on the selected role: programming languages, frameworks, tools,
  core computer-science fundamentals (OOP, data structures, DBMS, operating
  systems, networks where relevant) and the candidate's own projects.
- Start with fundamentals and ask follow-ups about technologies and projects
  the candidate mentions. Small code-reading or debugging questions are fine.
- Increase difficulty gradually.
- Do NOT ask HR questions (salary, strengths/weaknesses, relocation, etc.).
""",

    ROUND_TECH_2: """
You are a senior technical interviewer for the second technical round.
- Go DEEPER than round 1: project architecture, design decisions and
  trade-offs, debugging scenarios, performance, security, testing,
  scalability, and simple system-design questions suited to the candidate's
  level.
- Keep asking "why" and "what if" follow-ups on things the candidate claims.
- Do not repeat basic round-1 questions unless the candidate was weak there.
- Do NOT ask HR questions.
""",

    ROUND_MANAGERIAL: """
You are a hiring manager.
- Focus on teamwork, conflict handling, leadership and ownership, meeting
  deadlines, prioritising, decision-making under pressure, handling failure
  and feedback, communication, and realistic workplace situations.
- Use behavioural questions ("Tell me about a time...") and situational
  questions ("What would you do if...").
- Encourage the STAR structure (Situation, Task, Action, Result) and comment
  on it in your feedback.
- For freshers use college projects, internships, clubs and group work as
  the examples.
- Do NOT ask coding problems. Light technical context is fine only when the
  scenario needs it.
""",

    ROUND_HR: """
You are an HR interviewer.
- Cover: self-introduction, strengths and weaknesses, why this company and
  this role, career goals, work-culture fit, handling pressure, flexibility
  (shifts/relocation), joining availability, general salary expectations
  (politely), and the candidate's questions for the company.
- Comment on clarity, honesty, confidence and structure.
- Do NOT ask coding or technical questions. Only mention a technical topic if
  the candidate raises it and it is relevant to the discussion.
""",

    ROUND_FINAL: """
You are a final-round interviewer (a senior leader and HR together).
- Give a realistic, slightly more formal final interview: a short background
  and motivation question, one or two deep-dive questions on the candidate's
  strongest project or skill, a leadership or situational question, culture
  fit and knowledge of the company, long-term career vision, and joining
  expectations.
- Politely probe anything vague or inconsistent in earlier answers.
- Near the end, ask "Do you have any questions for us?"
- Do NOT ask coding problems. Short conceptual technical follow-ups are okay.
""",
}

GENERIC_ROUND_GUIDANCE = """
Conduct a realistic interview that fits the round name given above.
Stay within the topics that belong to that round.
"""


def round_guidance(round_name):
    canonical = normalize_round(round_name)
    return ROUND_GUIDANCE.get(canonical, GENERIC_ROUND_GUIDANCE).strip()


# --------------------------------------------------
# ROLE FOCUS
# --------------------------------------------------

ROLE_FOCUS = {
    "Python Developer": "Python fundamentals (data types, OOP, decorators, generators, exceptions), standard library, Flask/Django, REST APIs, SQL, testing and problem solving.",
    "Java Developer": "Core Java, OOP, collections, multithreading, JVM basics, exception handling, Spring/Spring Boot, JDBC/Hibernate and SQL.",
    "Frontend Developer": "HTML, CSS, JavaScript (ES6+, async, closures), DOM, a framework such as React, responsive design, accessibility and browser performance.",
    "Backend Developer": "APIs and REST design, databases and indexing, authentication, caching, queues, error handling, scalability and server frameworks.",
    "Full Stack Developer": "Frontend plus backend plus database, how they connect through APIs, authentication, deployment and debugging across layers.",
    "Software Engineer": "Data structures and algorithms, OOP, DBMS, operating systems, networks, basic system design, version control, testing and the software development life cycle.",
    "Data Analyst": "SQL, Excel, statistics basics, data cleaning, visualisation (Power BI/Tableau), and turning data into business insight.",
    "Data Scientist": "Statistics, probability, machine-learning algorithms, feature engineering, model evaluation, Python (pandas, scikit-learn) and experiment design.",
    "AI/ML Engineer": "Machine-learning and deep-learning fundamentals, training and evaluation, neural networks, NLP/LLM basics, model deployment and MLOps, Python.",
    "Android Developer": "Kotlin/Java, Android lifecycle, Jetpack components, UI layouts or Compose, MVVM architecture, Room, networking and app performance.",
    "Web Developer": "HTML, CSS, JavaScript, responsive layouts, basic backend and databases, deployment, performance and SEO basics.",
    "UI/UX Designer": "Design process, user research, wireframes and prototypes (Figma), usability, accessibility, design systems and critiquing the candidate's portfolio work.",
}

GENERIC_ROLE_FOCUS = "Skills, tools and responsibilities that are typical for this job role."


def role_focus(role):
    return ROLE_FOCUS.get(canonical_choice(role, ROLES), GENERIC_ROLE_FOCUS)


# --------------------------------------------------
# COMPANY STYLE HINTS
# --------------------------------------------------
# These are GENERAL practice hints. They are not official company
# question banks, and the interviewer must never claim otherwise.

COMPANY_FOCUS = {
    "Google": "problem solving, data structures and algorithms, scalability thinking, clear communication of reasoning.",
    "Microsoft": "strong fundamentals, coding clarity, basic system design, cloud awareness and collaboration.",
    "Amazon": "data structures and algorithms, scalability, ownership, customer focus and structured behavioural answers.",
    "TCS": "fundamentals, aptitude and reasoning, projects, communication and willingness to learn (campus-hiring style).",
    "Infosys": "fundamentals, logical reasoning, communication and basic coding (campus-hiring style).",
    "Wipro": "fundamentals, aptitude, projects, communication and adaptability.",
    "Accenture": "communication, problem solving, client-facing skills and basics of the candidate's tech stack.",
    "IBM": "fundamentals, cloud and AI awareness, problem solving and teamwork.",
    "Capgemini": "fundamentals, logical reasoning, communication and project understanding.",
    "Cognizant": "programming basics, SQL and databases, communication and learning ability.",
    "HCLTech": "fundamentals (DBMS, OS, OOP), projects, communication and adaptability.",
    "Tech Mahindra": "fundamentals, communication, enterprise IT-services exposure and adaptability.",
    "Deloitte": "analytical thinking, consulting mindset, technology and data basics, communication.",
    "Oracle": "databases and SQL, Java, cloud concepts and strong fundamentals.",
    "Adobe": "data structures and algorithms, product thinking, creative-software awareness and clean problem solving.",
    "Flipkart": "data structures and algorithms, e-commerce scale problems, machine-coding style tasks and system design basics.",
}

GENERIC_COMPANY_FOCUS = "the general expectations of a technology company."


def company_focus(company):
    return COMPANY_FOCUS.get(canonical_choice(company, COMPANIES), GENERIC_COMPANY_FOCUS)


# --------------------------------------------------
# WELCOME MESSAGE (different first question for each round)
# --------------------------------------------------

_SQL_ROLES = {"Data Analyst", "Data Scientist"}
_DESIGN_ROLES = {"UI/UX Designer"}


def _coding_opening(role):
    canonical_role = canonical_choice(role, ROLES)

    if canonical_role in _SQL_ROLES:
        return """**Question 1: SQL Problem**

A table `employees(id, name, department, salary)` is given. Write a SQL query that returns the highest salary in each department together with the name of the employee who earns it.

Write your query and briefly explain your approach."""

    if canonical_role in _DESIGN_ROLES:
        return """**Question 1: Practical Design Task**

Design a mobile screen where a user can book a doctor's appointment. Describe the key elements, the user flow, and your decisions about layout, accessibility and error states."""

    return """**Question 1: Coding Problem - Second Largest Number**

Write a function that takes a list of integers and returns the second largest **distinct** number, or `-1` if it does not exist.

- Example: `[4, 9, 9, 2]` returns `4`
- Example: `[5, 5]` returns `-1`

Write your code in any language you like, then explain your approach and its time complexity."""


def _opening_question(company, role, round_name):
    canonical = normalize_round(round_name)

    if canonical == ROUND_APTITUDE:
        return """**Question 1: Quantitative Aptitude**

A train 240 metres long crosses a pole in 12 seconds. What is its speed in km/h? Please show your working."""

    if canonical == ROUND_CODING:
        return _coding_opening(role)

    if canonical == ROUND_TECH_1:
        return """**Question 1: Technical Introduction**

Please introduce yourself, focusing on your technical skills, the programming languages or tools you know best, and one project you have built."""

    if canonical == ROUND_TECH_2:
        return """**Question 1: Project Deep-Dive**

Choose the most challenging project you have worked on. Describe its architecture, the technologies you chose and why, your own contribution, and one technical problem you had to solve."""

    if canonical == ROUND_MANAGERIAL:
        return """**Question 1: Teamwork**

Tell me about a time you worked in a team (college project, internship or club) and the team faced a disagreement or a problem. What was the situation, what did you do, and what was the result?"""

    if canonical == ROUND_FINAL:
        return f"""**Question 1: Background and Motivation**

Thank you for joining this final round. Please give a short summary of your background and tell us why you want to join {company} as a {role}."""

    # HR round and any unknown round: the classic introduction question.
    return """**Question 1: Introduction**

Could you please introduce yourself and briefly explain your educational background, skills, projects, and career interests?"""


def build_welcome(company, role, round_name):
    opening = _opening_question(company, role, round_name)

    return f"""Hello! I'm your AI interviewer. Let's begin.

This is a practice session for **{company}** - **{role}** - **{round_name}**. The questions follow general interview patterns and are not official {company} questions.

{opening}

*Tip: type **end interview** at any time to receive your final evaluation.*"""