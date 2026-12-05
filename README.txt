INTERVIEW ARENA 2.1 SETUP

1. Back up your current project (copy the whole folder, including database/chatbot.db).
2. Copy these files into your project folder, keeping the folders:
     app.py
     ai_engine.py
     config.py
     interview_options.py        <- NEW file
     test.py
     README.txt
     .env.example
     templates/interview.html
     templates/chat.html
     static/js/script.js
   database.py is NOT changed. Your database and old chats keep working.
3. Activate your existing venv in PowerShell:
   .\venv\Scripts\Activate.ps1
4. Install. Your dependency file must be named requirements.txt
   (if yours is named requirement.txt, rename it first):
   python -m pip install -r requirements.txt
5. Create .env in the project root by copying .env.example.
   Add your real Gemini API key. Never share .env and never commit it.
   If your old .env sets GEMINI_MAX_OUTPUT_TOKENS=450, delete that line
   (450 is too small and can cut answers off before the next question).
6. Run:
   python app.py
7. Open http://127.0.0.1:5000

RUN THE TESTS (optional, they do not use your API key or your real database):
   python -m pip install pytest
   python -m pytest test.py -v

NOTES
- SQLite is created automatically at database/chatbot.db.
- This is a local single-user app, not a multi-account website.
- memory.json is not used by the app. Keep it as a backup.
- If the default model is unavailable to your API key, set GEMINI_MODEL in .env
  to a model that your Gemini API project shows as available.
- The rounds are practice categories. Real companies may follow a different
  sequence, and the questions are not official company questions.
- Debug mode is for local development only; turn it off for deployment.