import asyncio
import concurrent.futures
import logging
import os
import re
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI
from playwright.async_api import Page, Frame, async_playwright

load_dotenv()

logger = logging.getLogger(__name__)
client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

TYPE_DELAY_MS = 45
ACTION_DELAY = 0.5
MAX_LLM_SECONDS = 18
MAX_DYNAMIC_ANSWER_CHARS = 350


class AgentExecutionError(Exception):
    def __init__(self, message: str, code: str, http_status: int = 500):
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status


def normalize(text: str) -> str:
    text = re.sub(r"[^a-z0-9\s]+", " ", (text or "").lower())
    return " ".join(text.split())


def truncate_answer(text: str, max_chars: int = MAX_DYNAMIC_ANSWER_CHARS) -> str:
    text = (text or "").strip()
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rsplit(" ", 1)[0] + "..."


def log_answer_source(field_type: str, question: str, answer: str, source: str):
    logger.info(
        "[%s] Question: %s | Answer: %s | Source: %s",
        field_type,
        question[:120],
        str(answer)[:150],
        source,
    )


async def type_text(locator, text: str) -> bool:
    try:
        await locator.scroll_into_view_if_needed(timeout=3000)
        await locator.click(timeout=3000)
        await locator.press("Control+a")
        await locator.press("Backspace")
        await locator.type(str(text), delay=TYPE_DELAY_MS)

        try:
            value = await locator.input_value()
            return bool(value.strip())
        except Exception:
            return True

    except Exception:
        return False


async def ask_openai(question: str, applicant_context: str) -> str:
    logger.info(
        "[AI_REQUEST] Sending question to OpenAI because no direct payload/rule answer was found: %s",
        question[:120],
    )

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": (
                    "You are helping a job applicant answer application questions. "
                    "Answer professionally, naturally, and concisely in 2-3 sentences. "
                    f"Applicant context: {applicant_context}"
                ),
            },
            {"role": "user", "content": question},
        ],
    )

    answer = (response.choices[0].message.content or "").strip()

    if not answer:
        raise AgentExecutionError(
            "OpenAI returned an empty answer.",
            "llm_empty_answer",
            502,
        )

    logger.info("[AI_RESPONSE] OpenAI generated answer: %s", answer[:180])

    return truncate_answer(answer)


def profile_answer(question: str, details: dict[str, Any] | None) -> str | None:
    if not details:
        return None

    q = normalize(question)

    rules = [
        (["linkedin"], ["linkedin_url"]),
        (["github"], ["github_url"]),
        (["portfolio"], ["portfolio_url"]),
        (["website"], ["other_website", "portfolio_url"]),
        (["middle", "name"], ["middle_name"]),
        (["preferred", "first", "name"], ["preferred_first_name"]),
        (["country"], ["country", "country_of_residence"]),
        (["city"], ["location_city", "current_city_country"]),
        (["school"], ["school"]),
        (["degree"], ["degree"]),
        (["discipline"], ["discipline"]),
        (["salary"], ["salary_expectation"]),
        (["compensation"], ["compensation_expectation"]),
        (["b2b"], ["years_b2b"]),
        (["product", "marketing", "experience"], ["product_marketing_experience"]),
        (["healthcare"], ["healthcare_experience"]),
        (["sponsor"], ["needs_sponsorship", "work_authorization"]),
        (["authorization"], ["work_authorization", "needs_sponsorship"]),
        (["eligible", "work"], ["eligible_to_work"]),
        (["english"], ["english_proficiency"]),
        (["heard"], ["how_heard_job", "how_heard_about_company"]),
        (["gender"], ["gender_identity"]),
        (["race"], ["ethnicity"]),
        (["ethnicity"], ["ethnicity"]),
        (["disability"], ["disability_status"]),
        (["veteran"], ["veteran_status"]),
        (["start", "date"], ["available_start_date"]),
    ]

    for keywords, keys in rules:
        if all(k in q for k in keywords):
            for key in keys:
                value = details.get(key)
                if value is not None and str(value).strip():
                    logger.info(
                        "[PAYLOAD_MATCH] Matched question '%s' to applicant_details key '%s'",
                        question[:100],
                        key,
                    )
                    return str(value).strip()

    return None


def dropdown_desired_answer(question: str, details: dict[str, Any] | None) -> str | None:
    q = normalize(question)

    if "work authorization" in q or "sponsorship" in q:
        return "I am authorized to work for any employer"

    if "product marketing experience" in q or "5 years" in q:
        return "Yes"

    if "healthcare" in q:
        return details.get("healthcare_experience", "No") if details else "No"

    if "gender" in q:
        return details.get("gender_identity", "Man") if details else "Man"

    if "hispanic" in q or "latino" in q:
        return "No"

    if "race" in q or "ethnicity" in q:
        return "Prefer not to say"

    if "pronoun" in q:
        return "He/Him"

    if "disability" in q:
        return "Prefer not to say"

    if "veteran" in q:
        return "No"

    if "country" in q:
        return details.get("country", "United Arab Emirates") if details else "United Arab Emirates"

    return profile_answer(question, details)


def option_score(desired: str, option: str) -> int:
    d = normalize(desired)
    o = normalize(option)

    if not d or not o:
        return 0

    if d == o:
        return 100

    score = 0

    if d in o or o in d:
        score += 45

    d_tokens = set(d.split())
    o_tokens = set(o.split())
    score += len(d_tokens & o_tokens) * 12

    if d in ["yes", "y"] and o in ["yes", "y"]:
        score += 100

    if d in ["no", "n"] and o in ["no", "n"]:
        score += 100

    if "authorized" in d and "authorized" in o:
        score += 70

    if "any employer" in d and "any employer" in o:
        score += 70

    if "united arab emirates" in d or "uae" in d:
        if "united arab emirates" in o or "uae" in o or "+971" in o:
            score += 100

    if "prefer not" in d and "prefer not" in o:
        score += 100

    if "man" in d and ("man" in o or "male" in o):
        score += 80

    return score


async def question_text_for_control(control) -> str:
    try:
        return await control.evaluate(
            """
            el => {
                const id = el.id;
                const labelByFor = id ? document.querySelector(`label[for="${id}"]`) : null;
                const labelParent = el.closest("label");
                const block = el.closest("div, section, fieldset, li");
                const blockText = block ? block.innerText : "";

                return (
                    labelByFor?.innerText ||
                    labelParent?.innerText ||
                    blockText ||
                    ""
                ).trim();
            }
            """
        )
    except Exception:
        return ""


async def get_dropdown_options(scope: Page | Frame):
    option_locator = scope.locator(
        "[role='option']:visible, "
        "[id*='option']:visible, "
        "div[class*='option']:visible"
    )

    for _ in range(20):
        if await option_locator.count() > 0:
            break
        await asyncio.sleep(0.2)

    options = []
    count = min(await option_locator.count(), 50)

    for i in range(count):
        option = option_locator.nth(i)

        try:
            text = ((await option.inner_text()) or "").strip()
            clean = normalize(text)

            if not clean:
                continue

            if "no options" in clean:
                continue

            if clean in ["select", "select one", "choose"]:
                continue

            options.append((option, text))

        except Exception:
            continue

    logger.info("[DROPDOWN_OPTIONS] Found %s valid dropdown option(s).", len(options))
    return options


async def select_dropdown(scope: Page | Frame, control, desired: str | None, question: str) -> bool:
    try:
        await control.scroll_into_view_if_needed(timeout=3000)
        await control.click(timeout=3000)
        await asyncio.sleep(ACTION_DELAY)

        options = await get_dropdown_options(scope)

        if not options:
            logger.warning("No dropdown options found for: %s", question[:80])
            try:
                await scope.keyboard.press("Escape")
            except Exception:
                pass
            return False

        best_option = None
        best_text = ""
        best_score = -1

        for option, option_text in options:
            score = option_score(desired or "", option_text)
            logger.info(
                "[DROPDOWN_SCORE] Question: %s | Desired: %s | Option: %s | Score: %s",
                question[:90],
                str(desired)[:80],
                option_text[:100],
                score,
            )

            if score > best_score:
                best_score = score
                best_option = option
                best_text = option_text

        if best_option is None:
            best_option, best_text = options[0]
            best_score = 0

        await best_option.click(timeout=3000)
        await asyncio.sleep(ACTION_DELAY)

        log_answer_source(
            field_type="DROPDOWN",
            question=question,
            answer=best_text,
            source=f"Selected from dropdown options using desired answer '{desired}' with score {best_score}",
        )

        return True

    except Exception as e:
        logger.warning("Dropdown selection failed for %s: %s", question[:80], str(e))
        try:
            await scope.keyboard.press("Escape")
        except Exception:
            pass
        return False


async def select_native_dropdown(control, desired: str | None, question: str) -> bool:
    try:
        options = await control.evaluate(
            """
            el => Array.from(el.options || [])
                .map(o => ({ value: o.value, text: (o.textContent || "").trim() }))
                .filter(o => o.value && o.text && !o.text.toLowerCase().includes("select"))
            """
        )

        if not options:
            return False

        best = options[0]
        best_score = -1

        if desired:
            for opt in options:
                score = option_score(desired, opt["text"])
                logger.info(
                    "[NATIVE_DROPDOWN_SCORE] Question: %s | Desired: %s | Option: %s | Score: %s",
                    question[:90],
                    str(desired)[:80],
                    opt["text"][:100],
                    score,
                )

                if score > best_score:
                    best_score = score
                    best = opt

        await control.select_option(value=best["value"])

        log_answer_source(
            field_type="NATIVE_DROPDOWN",
            question=question,
            answer=best["text"],
            source=f"Selected from native dropdown using desired answer '{desired}' with score {best_score}",
        )

        return True

    except Exception:
        return False


async def is_dropdown_control(control) -> bool:
    try:
        info = await control.evaluate(
            """
            el => {
                const tag = el.tagName.toLowerCase();
                const role = el.getAttribute("role") || "";
                const aria = el.getAttribute("aria-haspopup") || "";
                const readonly = el.hasAttribute("readonly");
                const cls = el.className || "";
                return { tag, role, aria, readonly, cls };
            }
            """
        )

        tag = info["tag"]
        role = info["role"].lower()
        aria = info["aria"].lower()
        cls = str(info["cls"]).lower()

        if tag == "select":
            return True

        if role == "combobox":
            return True

        if "listbox" in aria:
            return True

        if "select" in cls:
            return True

        return False

    except Exception:
        return False


async def safe_fill_by_label(scope: Page | Frame, labels: list[str], value: str, field_name: str) -> bool:
    for label in labels:
        try:
            locator = scope.get_by_label(label, exact=False).first

            if await locator.count() > 0 and await locator.is_visible():
                if await type_text(locator, value):
                    log_answer_source(
                        field_type="IDENTITY_FIELD",
                        question=field_name,
                        answer=value,
                        source=f"Filled from request body using label '{label}'",
                    )
                    return True

        except Exception:
            continue

    return False


async def safe_fill_by_selectors(scope: Page | Frame, selectors: list[str], value: str, field_name: str) -> bool:
    for selector in selectors:
        try:
            locator = scope.locator(selector).first

            if await locator.count() > 0 and await locator.is_visible():
                if await type_text(locator, value):
                    log_answer_source(
                        field_type="IDENTITY_FIELD",
                        question=field_name,
                        answer=value,
                        source=f"Filled from request body using selector '{selector}'",
                    )
                    return True

        except Exception:
            continue

    return False


async def upload_resume(scope: Page | Frame, resume_path: str) -> bool:
    if not os.path.isfile(resume_path):
        raise AgentExecutionError(
            f"Resume file not found: {resume_path}",
            "resume_not_found",
            400,
        )

    file_inputs = scope.locator("input[type='file']")
    count = await file_inputs.count()

    for i in range(count):
        try:
            await file_inputs.nth(i).set_input_files(resume_path)
            logger.info("[UPLOAD] Resume uploaded from request body path: %s", resume_path)
            return True
        except Exception:
            continue

    logger.warning("Resume input was not found.")
    return False


async def dismiss_modals(page: Page):
    selectors = [
        "button:has-text('Accept')",
        "button:has-text('Accept All')",
        "button:has-text('I Agree')",
        "button:has-text('Got it')",
        "button[aria-label='Close']",
    ]

    for selector in selectors:
        try:
            btn = page.locator(selector).first

            if await btn.count() > 0 and await btn.is_visible():
                await btn.click()
                await asyncio.sleep(ACTION_DELAY)
                logger.info("[MODAL] Dismissed modal/cookie banner using selector: %s", selector)
                return

        except Exception:
            continue


async def click_apply_if_needed(page: Page):
    selectors = [
        "a:has-text('Apply for this job')",
        "button:has-text('Apply for this job')",
        "a:has-text('Apply Now')",
        "button:has-text('Apply Now')",
        "a:has-text('Apply')",
        "button:has-text('Apply')",
    ]

    for selector in selectors:
        try:
            btn = page.locator(selector).first

            if await btn.count() > 0 and await btn.is_visible():
                await btn.scroll_into_view_if_needed()
                await btn.click()
                await asyncio.sleep(1)
                logger.info("[NAVIGATION] Clicked apply button using selector: %s", selector)
                return

        except Exception:
            continue


async def detect_form_scope(page: Page) -> Page | Frame | None:
    selectors = [
        "form",
        "input[name*='first_name']",
        "input[type='email']",
        "input[type='file']",
        "label:has-text('First Name')",
        "label:has-text('Email')",
    ]

    for selector in selectors:
        if await page.locator(selector).count() > 0:
            logger.info("[FORM_SCOPE] Application form detected on main page using selector: %s", selector)
            return page

    for frame in page.frames:
        if frame == page.main_frame:
            continue

        try:
            for selector in selectors:
                if await frame.locator(selector).count() > 0:
                    logger.info("[FORM_SCOPE] Application form detected inside iframe using selector: %s", selector)
                    return frame
        except Exception:
            continue

    return None


async def fill_identity_fields(
    scope: Page | Frame,
    name: str,
    middle_name: str | None,
    email: str,
    phone: str,
    details: dict[str, Any] | None,
) -> int:
    name_parts = name.strip().split()
    first_name = name_parts[0] if name_parts else ""
    last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""

    filled = 0

    if await safe_fill_by_selectors(
        scope,
        [
            "input[name='job_application[first_name]']",
            "input#first_name",
            "input[autocomplete='given-name']",
        ],
        first_name,
        "first_name",
    ) or await safe_fill_by_label(scope, ["first name", "given name"], first_name, "first_name"):
        filled += 1

    if await safe_fill_by_selectors(
        scope,
        [
            "input[name='job_application[last_name]']",
            "input#last_name",
            "input[autocomplete='family-name']",
        ],
        last_name,
        "last_name",
    ) or await safe_fill_by_label(scope, ["last name", "family name", "surname"], last_name, "last_name"):
        filled += 1

    if await safe_fill_by_selectors(
        scope,
        [
            "input[name='job_application[email]']",
            "input#email",
            "input[type='email']",
        ],
        email,
        "email",
    ) or await safe_fill_by_label(scope, ["email"], email, "email"):
        filled += 1

    if await safe_fill_by_selectors(
        scope,
        [
            "input[name='job_application[phone]']",
            "input#phone",
            "input[type='tel']",
        ],
        phone,
        "phone",
    ) or await safe_fill_by_label(scope, ["phone", "mobile", "telephone"], phone, "phone"):
        filled += 1

    preferred = (details or {}).get("preferred_first_name")
    if preferred:
        await safe_fill_by_label(scope, ["preferred first name"], str(preferred), "preferred_first_name")

    resolved_middle = middle_name or (details or {}).get("middle_name")
    if resolved_middle:
        await safe_fill_by_label(scope, ["middle name"], str(resolved_middle), "middle_name")

    logger.info("[IDENTITY_SUMMARY] Filled %s core identity field(s).", filled)
    return filled


async def fill_phone_country_once(scope: Page | Frame, applicant_details: dict[str, Any] | None) -> bool:
    desired_country = "United Arab Emirates"

    if applicant_details:
        desired_country = applicant_details.get("country", "United Arab Emirates")

    possible_controls = scope.locator(
        "[role='combobox']:visible, "
        "[aria-haspopup='listbox']:visible"
    )

    count = min(await possible_controls.count(), 25)

    for i in range(count):
        control = possible_controls.nth(i)

        try:
            text = normalize(await question_text_for_control(control))

            if "country" not in text:
                continue

            await control.scroll_into_view_if_needed(timeout=3000)
            await control.click(timeout=3000)
            await asyncio.sleep(0.3)

            await scope.keyboard.press("Control+a")
            await scope.keyboard.press("Backspace")
            await scope.keyboard.type(desired_country, delay=TYPE_DELAY_MS)
            await asyncio.sleep(0.8)

            options = await get_dropdown_options(scope)

            if not options:
                continue

            best_option = None
            best_text = ""
            best_score = -1

            for option, option_text in options:
                score = option_score(desired_country, option_text)
                logger.info(
                    "[PHONE_COUNTRY_SCORE] Desired: %s | Option: %s | Score: %s",
                    desired_country,
                    option_text,
                    score,
                )

                if score > best_score:
                    best_score = score
                    best_option = option
                    best_text = option_text

            if best_option:
                await best_option.click(timeout=3000)
                await asyncio.sleep(ACTION_DELAY)

                log_answer_source(
                    field_type="PHONE_COUNTRY",
                    question="Phone country code",
                    answer=best_text,
                    source=f"Selected once from applicant_details country '{desired_country}' with score {best_score}",
                )
                return True

        except Exception:
            continue

    logger.warning("Phone country dropdown was not selected.")
    return False


async def process_all_questions(
    scope: Page | Frame,
    applicant_context: str,
    details: dict[str, Any] | None,
) -> tuple[int, int]:
    dropdown_count = 0
    text_count = 0
    handled_questions: set[str] = set()

    controls = scope.locator(
        "xpath=//select | "
        "//*[@role='combobox'] | "
        "//*[@aria-haspopup='listbox'] | "
        "//textarea | "
        "//input[not(@type='hidden') and not(@type='file') and not(@type='email') and not(@type='tel')]"
    )

    count = min(await controls.count(), 180)

    logger.info("[QUESTION_SCAN] Found %s possible question control(s).", count)

    for i in range(count):
        try:
            control = controls.nth(i)

            if not await control.is_visible():
                continue

            question = await question_text_for_control(control)
            question_norm = normalize(question)
            question_key = question_norm[:120]

            if not question_norm:
                continue

            skip_words = [
                "first name",
                "last name",
                "email",
                "phone",
                "resume",
                "cv",
                "country code",
                "country",
            ]

            if any(word in question_norm for word in skip_words):
                logger.info("[SKIP] Skipped already-handled/basic field: %s", question[:100])
                continue

            if question_key in handled_questions:
                logger.info("[SKIP] Skipped duplicate question/control: %s", question[:100])
                continue

            dropdown = await is_dropdown_control(control)

            if dropdown:
                desired = dropdown_desired_answer(question, details)

                logger.info(
                    "[DROPDOWN_DETECTED] Question: %s | Desired answer before option matching: %s",
                    question[:120],
                    desired,
                )

                tag = await control.evaluate("el => el.tagName.toLowerCase()")

                if tag == "select":
                    success = await select_native_dropdown(control, desired, question)
                else:
                    success = await select_dropdown(scope, control, desired, question)

                if success:
                    dropdown_count += 1
                    handled_questions.add(question_key)

                continue

            answer = profile_answer(question, details)
            source = "Body payload applicant_details"

            if not answer:
                open_ended_hints = [
                    "why",
                    "describe",
                    "tell us",
                    "explain",
                    "experience",
                    "certification",
                    "how did you hear",
                    "cover letter",
                ]

                if not any(hint in question_norm for hint in open_ended_hints):
                    logger.info("[SKIP] No payload answer and not open-ended: %s", question[:100])
                    continue

                answer = await asyncio.wait_for(
                    ask_openai(question, applicant_context),
                    timeout=MAX_LLM_SECONDS,
                )
                source = "OpenAI generated answer"

            if await type_text(control, answer):
                log_answer_source(
                    field_type="TEXT",
                    question=question,
                    answer=answer,
                    source=source,
                )

                text_count += 1
                handled_questions.add(question_key)

        except Exception as e:
            logger.warning("Skipped one question due to error: %s", str(e))
            continue

    logger.info(
        "[QUESTION_SUMMARY] Dropdown answers: %s | Text/dynamic answers: %s",
        dropdown_count,
        text_count,
    )

    return dropdown_count, text_count


async def _run_agent_async(
    job_url: str,
    name: str,
    middle_name: str | None,
    email: str,
    phone: str,
    resume_path: str,
    applicant_markdown: str | None = None,
    applicant_details: dict[str, Any] | None = None,
    wait_before_close_seconds: int = 30,
) -> dict[str, Any]:

    logger.info("[START] Starting browser agent...")
    logger.info("[REQUEST] Job URL: %s", job_url)
    logger.info("[REQUEST] Applicant name: %s | Email: %s | Phone: %s", name, email, phone)
    logger.info("[REQUEST] Resume path: %s", resume_path)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)

        context = await browser.new_context(
            viewport={"width": 1366, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        )

        page = await context.new_page()

        try:
            logger.info("[NAVIGATION] Opening job URL: %s", job_url)
            await page.goto(job_url, wait_until="domcontentloaded", timeout=90000)
            await asyncio.sleep(1)

            await dismiss_modals(page)
            await click_apply_if_needed(page)
            await dismiss_modals(page)

            scope = await detect_form_scope(page)

            if scope is None:
                raise AgentExecutionError(
                    "Could not find the application form.",
                    "form_not_found",
                    422,
                )

            logger.info("[FORM] Application form detected. Starting fill process.")

            fields_filled = await fill_identity_fields(
                scope,
                name,
                middle_name,
                email,
                phone,
                applicant_details,
            )

            await fill_phone_country_once(scope, applicant_details)

            resume_uploaded = await upload_resume(scope, resume_path)

            applicant_context = (
                applicant_markdown.strip()
                if applicant_markdown and applicant_markdown.strip()
                else f"Applicant name: {name}. Email: {email}."
            )

            logger.info("[CONTEXT] Applicant context prepared for AI: %s", applicant_context[:180])

            dropdown_answers, dynamic_answers = await process_all_questions(
                scope,
                applicant_context,
                applicant_details,
            )

            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await asyncio.sleep(1)

            if fields_filled < 3:
                raise AgentExecutionError(
                    "Required identity fields were not filled reliably.",
                    "insufficient_field_fill",
                    422,
                )

            wait_seconds = max(0, min(180, int(wait_before_close_seconds)))

            if wait_seconds > 0:
                logger.info("[REVIEW] Keeping browser open for review: %s seconds", wait_seconds)
                await asyncio.sleep(wait_seconds)

            logger.info(
                "[SUCCESS] Final state reached. Fields: %s | Resume uploaded: %s | Dropdowns: %s | Dynamic/Text: %s",
                fields_filled,
                resume_uploaded,
                dropdown_answers,
                dynamic_answers,
            )

            return {
                "success": True,
                "state": "ready_to_submit",
                "job_url": job_url,
                "fields_filled": fields_filled,
                "resume_uploaded": resume_uploaded,
                "dropdown_answers_count": dropdown_answers,
                "dynamic_answers_count": dynamic_answers,
                "waited_before_close_seconds": wait_seconds,
                "message": "Application reached final review state before submission.",
            }

        finally:
            await browser.close()
            logger.info("[CLEANUP] Browser closed.")


def run_agent_sync(
    job_url: str,
    name: str,
    middle_name: str | None,
    email: str,
    phone: str,
    resume_path: str,
    applicant_markdown: str | None = None,
    applicant_details: dict[str, Any] | None = None,
    wait_before_close_seconds: int = 30,
):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    try:
        return loop.run_until_complete(
            _run_agent_async(
                job_url=job_url,
                name=name,
                middle_name=middle_name,
                email=email,
                phone=phone,
                resume_path=resume_path,
                applicant_markdown=applicant_markdown,
                applicant_details=applicant_details,
                wait_before_close_seconds=wait_before_close_seconds,
            )
        )
    finally:
        loop.close()


async def run_agent(
    job_url: str,
    name: str,
    middle_name: str | None,
    email: str,
    phone: str,
    resume_path: str,
    applicant_markdown: str | None = None,
    applicant_details: dict[str, Any] | None = None,
    wait_before_close_seconds: int = 30,
):
    loop = asyncio.get_event_loop()

    with concurrent.futures.ThreadPoolExecutor() as pool:
        return await loop.run_in_executor(
            pool,
            run_agent_sync,
            job_url,
            name,
            middle_name,
            email,
            phone,
            resume_path,
            applicant_markdown,
            applicant_details,
            wait_before_close_seconds,
        )