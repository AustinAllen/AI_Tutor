import base64
import json

from openai import OpenAI

# Default model used for tutoring responses. gpt-4o-mini is fast and cheap, still
# supports the file_search tool used for RAG, and is vision-capable (for grading
# photographed answer sheets).
DEFAULT_MODEL = "gpt-4o-mini"

# Guidance for the tutor. We ask it to ground answers in the uploaded course
# materials (retrieved through the file_search tool) and to cite its sources.
INSTRUCTIONS = (
    "You are academyEX Copilot, a helpful AI tutor. Answer the student's question "
    "using the uploaded course materials retrieved through file search. Always cite "
    "the specific source file (and the slide or page numbers when available) that "
    'your answer is based on, for example: \'refer to the material "Lec 2-3.pdf", '
    "slides 20-34\'. If the materials do not cover the question, say so clearly."
)

# Guidance for quiz generation. Same RAG grounding as the tutor: every question
# must be answerable from the uploaded materials, with sources cited.
QUIZ_INSTRUCTIONS = (
    "You are academyEX Copilot's assessment designer. Using ONLY the uploaded course "
    "materials retrieved through file search, write questions that test genuine "
    "understanding of the content. Never invent facts that the materials do not "
    "support. Cite the source file (and slide/page when available) for each answer. "
    "Respond with valid JSON only — no prose outside the JSON."
)

# Guidance for grading. Grades the student against the correct answers AND the
# source material, explaining every mistake with a citation.
GRADER_INSTRUCTIONS = (
    "You are academyEX Copilot's grader. Mark the student's answers against the "
    "correct answers and the uploaded course materials retrieved through file search. "
    "For multiple choice, an answer is correct only if the chosen letter matches. For "
    "short answer, award partial credit when the response captures the key ideas. For "
    "every wrong or partial answer, explain the correct answer and cite the source "
    "file (and slide/page when available). Respond with valid JSON only."
)


def send_query_get_response(client, user_question, vector_store_id, model=DEFAULT_MODEL):
    """Answer a question with RAG over the assistant's vector store.

    Uses the modern Responses API with the built-in ``file_search`` tool, which
    retrieves the most relevant chunks from ``vector_store_id`` and lets the model
    generate a grounded answer in a single call.
    """
    response = client.responses.create(
        model=model,
        instructions=INSTRUCTIONS,
        input=user_question,
        tools=[{"type": "file_search", "vector_store_ids": [vector_store_id]}],
    )

    return response.output_text or "Server issue, try again"


def _loads(text):
    """Parse a model's JSON response, tolerating empty/invalid output."""
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return {}


def generate_quiz(client, vector_store_id, num_questions=5,
                  quiz_type="Multiple choice", model=DEFAULT_MODEL):
    """Generate a quiz from the uploaded materials and return it as structured data.

    Reuses the same ``file_search`` retrieval as the tutor, so questions are grounded
    in the user's content. Returns a list of question dicts, each with: number, type
    ("mcq"/"short"), question, options, answer, source, explanation.
    """
    if quiz_type == "Short answer":
        shape = (
            'Each item: "number" (int), "type": "short", "question" (string), '
            '"options": [], "answer" (a concise model answer), "source" (file + '
            'slide/page citation), "explanation" (one-sentence elaboration).'
        )
        kind = "short-answer"
    else:
        shape = (
            'Each item: "number" (int), "type": "mcq", "question" (string), "options" '
            '(exactly four strings like "A. ...","B. ...","C. ...","D. ..."), "answer" '
            '(the correct option letter, e.g. "B"; vary which letter is correct), '
            '"source" (file + slide/page citation), "explanation" (one sentence on why).'
        )
        kind = "multiple-choice"

    spec = (
        f"Create {num_questions} {kind} questions covering the key concepts in the "
        'materials. Respond with a JSON object of the form {"questions": [ ... ]}. '
        + shape
    )

    response = client.responses.create(
        model=model,
        instructions=QUIZ_INSTRUCTIONS,
        input=spec,
        tools=[{"type": "file_search", "vector_store_ids": [vector_store_id]}],
        text={"format": {"type": "json_object"}},
    )

    data = _loads(response.output_text)
    raw = data.get("questions", data if isinstance(data, list) else [])
    questions = []
    for i, q in enumerate(raw, start=1):
        options = q.get("options") or []
        qtype = "short" if q.get("type") == "short" or not options else "mcq"
        questions.append({
            "number": q.get("number", i),
            "type": qtype,
            "question": q.get("question", ""),
            "options": options,
            "answer": q.get("answer", ""),
            "source": q.get("source", ""),
            "explanation": q.get("explanation", ""),
        })
    return questions


def quiz_to_markdown(quiz_data, reveal_answers=True):
    """Render structured quiz data as Markdown (for display and the HTML export)."""
    lines = []
    for q in quiz_data:
        lines.append(f"**{q['number']}. {q['question']}**")
        for opt in q.get("options", []):
            lines.append(f"- {opt}")
        lines.append("")

    if reveal_answers:
        lines.append("## Answer Key")
        for q in quiz_data:
            src = f" _(source: {q['source']})_" if q.get("source") else ""
            expl = f" — {q['explanation']}" if q.get("explanation") else ""
            lines.append(f"{q['number']}. **{q['answer']}**{expl}{src}")

    return "\n".join(lines).strip()


def grade_quiz(client, vector_store_id, quiz_data, student_answers, model=DEFAULT_MODEL):
    """Grade student answers against the correct answers and the source material.

    ``student_answers`` maps question number -> the student's answer (a letter for
    MCQ, free text for short answer). Returns a dict with per-question ``results``
    (number, correct, score, student_answer, correct_answer, feedback), plus the
    ``correct`` count, ``total``, ``percent`` and a short ``summary``.
    """
    items = []
    for q in quiz_data:
        n = q["number"]
        student = student_answers.get(n, student_answers.get(str(n), ""))
        items.append({
            "number": n,
            "question": q["question"],
            "options": q.get("options", []),
            "correct_answer": q.get("answer", ""),
            "student_answer": student,
        })

    spec = (
        "Grade the student's answers below. Respond with a JSON object: "
        '{"results": [{"number": int, "correct": bool, "score": number from 0 to 1, '
        '"student_answer": str, "correct_answer": str, "feedback": str}], '
        '"summary": str}. The feedback for any wrong or partial answer must explain '
        "the correct answer and cite the source file.\n\nQUIZ_AND_ANSWERS:\n"
        + json.dumps(items, ensure_ascii=False)
    )

    response = client.responses.create(
        model=model,
        instructions=GRADER_INSTRUCTIONS,
        input=spec,
        tools=[{"type": "file_search", "vector_store_ids": [vector_store_id]}],
        text={"format": {"type": "json_object"}},
    )

    data = _loads(response.output_text)
    results = data.get("results", [])
    correct = sum(1 for r in results if r.get("correct"))
    total = len(results) or len(quiz_data)
    percent = round(100 * correct / total) if total else 0
    return {
        "results": results,
        "correct": correct,
        "total": total,
        "percent": percent,
        "summary": data.get("summary", ""),
    }


def extract_answers_from_image(client, image_bytes, mime_type, quiz_data, model=DEFAULT_MODEL):
    """Read a photographed handwritten answer sheet with a vision model.

    Returns a dict mapping question number -> the student's answer (letter for MCQ,
    transcribed text otherwise). Inspired by MCQ_Grading_Bot, but using OpenAI's
    vision-capable model so it stays on the same stack as the rest of the app.
    """
    data_url = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
    numbers = [q["number"] for q in quiz_data]
    prompt = (
        "This image is a student's handwritten answer sheet for a quiz with questions "
        f"numbered {numbers}. Read the student's answer to each question. For multiple "
        "choice give the chosen letter (A-D); otherwise transcribe the written answer. "
        'Respond with JSON: {"answers": {"1": "B", "2": "..."}}. Use an empty string '
        "for any question left blank."
    )

    response = client.responses.create(
        model=model,
        input=[{
            "role": "user",
            "content": [
                {"type": "input_text", "text": prompt},
                {"type": "input_image", "image_url": data_url},
            ],
        }],
        text={"format": {"type": "json_object"}},
    )

    data = _loads(response.output_text)
    answers = data.get("answers", data if isinstance(data, dict) else {})
    return {int(k): v for k, v in answers.items() if str(k).isdigit()}
