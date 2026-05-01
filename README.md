# JobPilot / 1000Jobs - Greenhouse Auto-Apply Micro-Agent

## Overview

JobPilot is a local browser automation micro-agent built to navigate and complete a Greenhouse-hosted job application form. The system exposes a local REST API endpoint that accepts a job URL, applicant information, resume path, and structured applicant details as a JSON payload.

The agent then launches a browser using Playwright, opens the job application page, detects the form dynamically, fills applicant fields, uploads the resume PDF, handles dropdowns using rule-based logic, and uses OpenAI only when an open-ended question requires a generated answer.

The final state of the application is `ready_to_submit`, meaning the form is filled and ready for human review before final submission.

---

## High-Level Explanation

The system works by launching a browser using Playwright, navigating to the job page, detecting the form dynamically, and then filling it using a hybrid approach of rule-based logic and AI.

Each question is first analyzed by extracting its label or surrounding text. Then the system classifies whether it is a dropdown, text input, file upload, or already-handled basic field.

For dropdowns, the system extracts all options from the UI and uses a scoring function to match the best option instead of hardcoding values.

Whenever possible, questions are answered directly from structured data provided in the request payload using a keyword matching system.

Only when no payload match is found and the question is open-ended, the system sends the question to OpenAI along with the applicant context to generate a professional answer.

---

## Tech Stack

- Python
- FastAPI
- Playwright
- OpenAI API
- GPT-4o mini
- Postman
- Uvicorn
- python-dotenv
- Pydantic
- Cursor Code Editor

---

## Project Structure

```text
jobpilot/
│
├── main.py              # FastAPI server and /apply endpoint
├── agent.py             # Browser automation and form filling logic
├── resume.pdf           # Local resume file used for upload
├── .env                 # Environment variables
├── requirements.txt     # Python dependencies
└── README.md            # Project documentation
```

---

## Main Features

### 1. REST API Wrapper

The project exposes a local REST API using FastAPI.

Endpoint:

```http
POST /apply
```

Example local URL:

```text
http://localhost:8080/apply
```

This endpoint receives the job URL and applicant data, then starts the browser automation process.

---

### 2. JSON Payload Input

The API accepts a JSON payload containing:

- Target job URL
- Applicant name
- Applicant email
- Applicant phone
- Resume PDF path
- Applicant markdown context
- Additional applicant details
- Browser review time before closing

Example:

```json
{
  "job_url": "https://job-boards.greenhouse.io/modernhealth/jobs/8465250002",
  "applicant_name": "Waleed Murad",
  "applicant_middle_name": "A.",
  "applicant_email": "example@email.com",
  "applicant_phone": "0501234567",
  "resume_path": "C:/Users/YourName/Desktop/jobpilot/resume.pdf",
  "wait_before_close_seconds": 30,
  "applicant_markdown": "Product manager with strong B2B SaaS and platform experience.",
  "applicant_details": {
    "preferred_first_name": "Waleed",
    "country": "United Arab Emirates",
    "location_city": "Dubai",
    "linkedin_url": "https://www.linkedin.com/in/example",
    "github_url": "https://github.com/example",
    "portfolio_url": "https://example.com",
    "school": "University of Wollongong",
    "degree": "Bachelor's Degree",
    "discipline": "Computer Science",
    "eligible_to_work": "Yes",
    "needs_sponsorship": "No",
    "work_authorization": "I am authorized to work and do not require sponsorship",
    "english_proficiency": "Fluent",
    "salary_expectation": "Open to discussion",
    "healthcare_experience": "No",
    "gender_identity": "Man",
    "ethnicity": "Prefer not to say",
    "veteran_status": "No",
    "disability_status": "Prefer not to say"
  }
}
```

---

## How It Works Behind the Scenes

### Step 1: API Receives the Request

The user sends a POST request from Postman to:

```text
http://localhost:8080/apply
```

The request body contains the job URL and applicant details.

FastAPI validates the request using a Pydantic model called `ApplyRequest`.

---

### Step 2: The Agent Starts

The API calls the `run_agent()` function from `agent.py`.

The agent starts Playwright and launches a Chromium browser.

---

### Step 3: The Job Page Opens

The agent navigates to the job URL provided in the request payload.

It then checks for:

- Cookie banners
- Privacy modals
- Apply buttons
- Embedded application forms

If the job page has an “Apply” button, the agent clicks it.

---

### Step 4: Form Detection

The agent dynamically detects where the application form exists.

It checks:

- Main page content
- Embedded iframe content

This is important because Greenhouse forms can appear in different structures depending on the company website.

---

### Step 5: Basic Applicant Fields Are Filled

The agent fills standard fields such as:

- First name
- Last name
- Email
- Phone number

These values come directly from the JSON request body.

Example:

```json
"applicant_name": "Waleed Murad",
"applicant_email": "example@email.com",
"applicant_phone": "0501234567"
```

---

### Step 6: Resume Upload

The agent searches for a file input field:

```html
<input type="file" />
```

Then it uploads the resume using the local file path provided in the payload:

```json
"resume_path": "C:/Users/YourName/Desktop/jobpilot/resume.pdf"
```

---

### Step 7: Phone Country Selection

Some Greenhouse forms include a country dropdown next to the phone number.

The agent handles this separately and selects the country once.

The country is taken from:

```json
"country": "United Arab Emirates"
```

The agent opens the country dropdown, searches for the best matching option, and selects it.

---

### Step 8: Dynamic Question Handling

After filling the basic fields, the agent scans the rest of the form.

It looks for:

- Text inputs
- Textareas
- Dropdowns
- Native HTML select fields
- Custom Greenhouse dropdown fields

Each form control is analyzed by extracting its label or surrounding text.

---

## Question Handling Logic

### Basic Fields

Fields like name, email, phone, resume, and country are handled separately.

They are skipped later to avoid duplicate filling.

---

### Text Questions

For text-based questions, the system first tries to answer from the JSON payload.

Example:

If the form asks:

```text
LinkedIn Profile
```

The system looks inside:

```json
"linkedin_url": "https://www.linkedin.com/in/example"
```

Then it fills the field directly.

No AI is used for this.

---

### Dropdown Questions

For dropdowns, the system does not blindly type into the field.

Instead, it:

1. Detects that the field is a dropdown.
2. Opens the dropdown.
3. Extracts all visible options.
4. Determines the desired answer using rules and payload data.
5. Scores every available option.
6. Selects the option with the highest score.

Example:

Question:

```text
Do you have at least 5 years of professional Product Marketing experience?
```

Desired answer:

```text
Yes
```

Available options:

```text
Yes
No
```

The scoring function selects:

```text
Yes
```

---

## AI Usage

The AI is used only when needed.

The system does not send every question to OpenAI.

AI is only used when:

1. The question is open-ended.
2. There is no direct answer available in the JSON payload.
3. The question contains hints such as:
   - why
   - describe
   - tell us
   - explain
   - experience
   - certification
   - how did you hear
   - cover letter

Example:

```text
Have you completed any Product Marketing Certification programs? If you have, please describe.
```

In this case, the question is sent to OpenAI together with applicant context.

The model used is:

```text
gpt-4o-mini
```

GPT-4o mini was selected because it provides a good balance between affordability, speed, and answer quality.

---

## Why Rule-Based Logic + AI?

The system uses a hybrid approach.

For structured questions like dropdowns, rule-based logic is more reliable because the answer must match one of the available options.

For open-ended questions, AI is useful because the answer needs to be written naturally and professionally.

This makes the system:

- More reliable
- More cost-efficient
- Easier to debug
- Less dependent on AI for simple fields

---

## Logging and Debugging

The project includes detailed terminal logs.

The logs show:

- When the browser starts
- Which job URL is opened
- When the form is detected
- Which fields are filled
- Whether the answer came from the JSON payload or OpenAI
- Which dropdown options were found
- How dropdown options were scored
- Which dropdown option was selected
- Whether the resume was uploaded
- Whether the final state was reached

Example logs:

```text
[REQUEST] Job URL: https://job-boards.greenhouse.io/modernhealth/jobs/8465250002
[FORM] Application form detected. Starting fill process.
[IDENTITY_FIELD] Question: first_name | Answer: Waleed | Source: Filled from request body
[UPLOAD] Resume uploaded from request body path
[DROPDOWN_DETECTED] Question: Work Authorization
[DROPDOWN] Answer: I am authorized to work for any employer
[AI_REQUEST] Sending question to OpenAI because no direct payload/rule answer was found
[AI_RESPONSE] OpenAI generated answer
[SUCCESS] Final state reached
```

---

## Installation Guide

### 1. Clone or Download the Project

Open the project folder in your code editor.

Recommended editor:

```text
Cursor
```

---

### 2. Create a Virtual Environment

Run this command in the project root folder:

```bash
python -m venv venv
```

This creates an isolated Python environment for the project.

---

### 3. Activate the Virtual Environment

#### Windows PowerShell

```bash
.\venv\Scripts\Activate.ps1
```

#### Windows Command Prompt

```bash
venv\Scripts\activate.bat
```

#### Mac / Linux

```bash
source venv/bin/activate
```

After activation, you should see something like:

```text
(venv)
```

in your terminal.

---

### 4. Install Required Python Libraries

Run:

```bash
pip install fastapi uvicorn pydantic playwright python-dotenv openai
```

Optional: create a `requirements.txt` file with:

```text
fastapi
uvicorn
pydantic
playwright
python-dotenv
openai
```

Then install using:

```bash
pip install -r requirements.txt
```

---

### 5. Install Playwright Browser

After installing Playwright, run:

```bash
playwright install chromium
```

This installs the Chromium browser used by the automation agent.

---

### 6. Create a `.env` File

Create a file named:

```text
.env
```

in the root level of the project.

Add your OpenAI API key inside it:

```env
OPENAI_API_KEY=your_openai_api_key_here
```

---

### 7. Add Your Resume PDF

Place your resume PDF somewhere on your computer.

Example:

```text
C:/Users/YourName/Desktop/jobpilot/resume.pdf
```

Then use the same path in the Postman JSON body.

---

## Running the Server

Start the FastAPI server by running:

```bash
python main.py
```

The server will run on:

```text
http://localhost:8080
```

You should see output similar to:

```text
Uvicorn running on http://0.0.0.0:8080
```

---

## Testing with Postman

### Method

```text
POST
```

### URL

```text
http://localhost:8080/apply
```

### Headers

```text
Content-Type: application/json
```

### Body

Choose:

```text
raw → JSON
```

Example body:

```json
{
  "job_url": "https://job-boards.greenhouse.io/modernhealth/jobs/8465250002",
  "applicant_name": "Waleed Murad",
  "applicant_middle_name": "A.",
  "applicant_email": "lido.murad@gmail.com",
  "applicant_phone": "0501234567",
  "resume_path": "C:/Users/kagha/OneDrive/Desktop/jobpilot/resume.pdf",
  "wait_before_close_seconds": 30,
  "applicant_markdown": "Product manager with strong B2B SaaS and platform experience. Prefer practical, concise responses aligned to role requirements.",
  "applicant_details": {
    "preferred_first_name": "Waleed",
    "middle_name": "A.",
    "country": "United Arab Emirates",
    "location_city": "Dubai",
    "current_city_country": "Dubai, United Arab Emirates",
    "country_of_residence": "United Arab Emirates",
    "eligible_to_work": "Yes",
    "legally_authorized_region": "Yes",
    "needs_sponsorship": "No",
    "work_authorization": "I am authorized to work and do not require sponsorship",
    "english_proficiency": "Fluent",
    "linkedin_url": "https://www.linkedin.com/in/waleed-murad",
    "github_url": "https://github.com/waleedmurad",
    "portfolio_url": "https://waleedmurad.dev",
    "other_website": "https://medium.com/@waleedmurad",
    "current_company": "Bayern Munich Corporate Office",
    "school": "University of Wollongong",
    "degree": "Bachelor's Degree",
    "discipline": "Computer Science",
    "salary_expectation": "Open to discussion",
    "compensation_expectation": "Open to discussion",
    "years_b2b": "6",
    "product_marketing_experience": "6+ years building and scaling B2B product initiatives.",
    "relevant_pm_experience": "Led cross-functional SaaS product strategy and execution.",
    "how_heard_geotab": "LinkedIn",
    "how_heard_job": "LinkedIn job posting",
    "how_heard_about_company": "LinkedIn",
    "healthcare_experience": "No",
    "partner_reseller_status": "No",
    "post_employment_restrictions": "No",
    "background_check_consent": "Yes",
    "available_start_date": "Immediately",
    "previously_employed_geotab": "No",
    "former_employee": "No",
    "veteran_status": "No",
    "ethnicity": "Prefer not to say",
    "gender_identity": "Man",
    "manages_direct_reports": "No",
    "disability_status": "Prefer not to say",
    "consent_to_demographic_survey": "Yes"
  }
}
```

---

## Example Success Response

```json
{
  "status": "success",
  "result": {
    "success": true,
    "state": "ready_to_submit",
    "job_url": "https://job-boards.greenhouse.io/modernhealth/jobs/8465250002",
    "fields_filled": 4,
    "resume_uploaded": true,
    "dropdown_answers_count": 6,
    "dynamic_answers_count": 3,
    "waited_before_close_seconds": 30,
    "message": "Application reached final review state before submission."
  }
}
```

---

## Error Handling

The system includes controlled errors using `AgentExecutionError`.

Examples:

### Resume Not Found

```json
{
  "detail": {
    "status": "error",
    "error_code": "resume_not_found",
    "message": "Resume file not found"
  }
}
```

### Form Not Found

```json
{
  "detail": {
    "status": "error",
    "error_code": "form_not_found",
    "message": "Could not find the application form."
  }
}
```

### Unexpected Failure

```json
{
  "detail": {
    "status": "error",
    "error_code": "unexpected_failure",
    "message": "Unexpected error details"
  }
}
```

---

## Important Notes

This project is designed to run locally.

The browser opens visibly using:

```python
headless=False
```

This is useful for reviewing the automation process and recording the demo video.

The agent does not automatically click the final submit button. It stops at:

```text
ready_to_submit
```

This allows a human to review the application before submission.

## Design Choices

### Why FastAPI?

FastAPI was chosen because it is lightweight, fast, easy to use, and ideal for building local REST APIs in Python.

### Why Playwright?

Playwright was chosen because it provides reliable browser automation and supports modern web applications with dynamic DOM structures.

### Why OpenAI GPT-4o mini?

GPT-4o mini was selected because it is affordable, fast, and strong enough for generating concise professional answers to open-ended application questions.

### Why Rule-Based Logic?

Rule-based logic is used for predictable fields such as name, email, links, country, and dropdowns.

This avoids unnecessary AI calls and improves reliability.

### Why Stop Before Submit?

The system stops before final submission so that a human can review the completed form. This makes the process safer and easier to validate during testing.

---

## Current Limitations

This is a prototype and can be improved further.

Known limitations:

- Different Greenhouse forms may use slightly different layouts.
- Some custom dropdown components may require additional selectors.
- Some questions may require more advanced semantic understanding.
- The current matching system is keyword-based and can be improved with embeddings or stronger classification.

## Author

Built by Waleed Murad as a final-stage technical task for the internship opportunity.
Thank you for your time and take care of yourself!
